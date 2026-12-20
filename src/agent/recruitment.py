"""Recruitment intelligence over Gmail. STRICTLY READ-ONLY and independent of sending:
this module never imports SMTP, opens the mailbox read-only and only *suggests* replies/follow-ups.
Nothing here can send an email; a human sends (or approves) any outgoing message."""
import email
import email.utils
import imaplib
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.header import decode_header, make_header

from sqlalchemy import Column, DateTime, MetaData, String, Table, Text, select, text
from sqlalchemy.dialects import postgresql, sqlite

from agent.models import AppStatus
from agent.store import Store, md

emails = Table("emails", md, Column("message_id", String, primary_key=True), Column("dedup_key", String),
               Column("received", DateTime(timezone=True)), Column("sender", String), Column("subject", String),
               Column("category", String), Column("evidence", Text), Column("summary", Text),
               Column("suggested_reply", Text), Column("imap_uid", String), Column("match_score", String))

ALERT_SENDERS = ("rekrute", "emploi.ma", "noreply@", "no-reply@", "linkedin.com", "indeed", "glassdoor")
# order matters: the first matching category wins (rejection before positive: "regret to inform ... unfortunately")
RULES = [
    ("rejection", r"(nous (regrettons|avons le regret)|malheureusement|n'avons pas retenu|ne pouvons pas donner suite|"
                  r"candidature n'a pas [ée]t[ée] retenue|unfortunately|regret to inform|not (be )?moving forward|"
                  r"decided to (move|proceed) (forward )?with (other|another)|position has been filled|poste (est )?pourvu)"),
    ("document_request", r"(merci de (nous )?(fournir|envoyer|transmettre)|veuillez (nous )?(fournir|envoyer|joindre)|"
                         r"pi[èe]ces? (manquantes?|suppl[ée]mentaires?)|convention de stage|attestation|please (send|provide|attach)|"
                         r"could you (send|share)|lettre de motivation|bulletin|relev[ée] de notes)"),
    ("positive", r"(nous (avons bien )?(re[çc]u|examin\w+) (avec int[ée]r[êe]t|votre profil)|int[ée]ress[ée]s? par votre (profil|candidature)|"
                 r"votre profil (a retenu|nous int[ée]resse)|pleased to|happy to inform|shortlist|retenu(e)? pour|moving forward with your)"),
    ("auto_ack", r"(accus[ée] de r[ée]ception|nous avons bien re[çc]u votre candidature|this is an automated|thank you for applying|"
                 r"votre candidature a bien [ée]t[ée] enregistr|do not reply|merci d'avoir postul)"),
]
# A real invitation names a concrete next step. A bare mention of "entretien"/"interview"/"disponibilites" is not one.
INTERVIEW_STRONG = (r"(nous vous invitons (?:[àa]|pour) (?:un|une|passer)|we would like to (?:invite you|schedule|arrange)|"
                    r"invite you to (?:an? )?(?:interview|call)|invit\w+ [àa] un (?:entretien|call)|je vous propose (?:un|de)[^.\n]{0,20}"
                    r"(?:entretien|[ée]change|rendez-vous)|convoqu\w+|calendly\.com|meet\.google\.com/|zoom\.us/j/|"
                    r"teams\.microsoft\.com/l/meetup|(?:entretien|interview)[^.\n]{0,40}(?:le|on|[àa]|at)\s+\d|\b\d{1,2}\s?[h:]\s?\d{2}\b|"
                    r"test technique|technical (?:test|assessment)|(?:merci de|please)[^.\n]{0,25}(?:choisir|confirmer|pick|choose|select)"
                    r"[^.\n]{0,25}(?:cr[ée]neau|horaire|slot|time))")
CONDITIONAL = (r"\b(si|if|should|might|may|could|pourrions|pourrons|pourra|le cas [ée]ch[ée]ant|[ée]ventuel\w*|dans le cas o[uù]|"
               r"in case|in the event|au cas o[uù]|ult[ée]rieurement|later stage)\b")
CATEGORY_STATUS = {"rejection": "rejected", "interview": "interview", "document_request": "needs_documents",
                   "positive": "positive", "auto_ack": "acknowledged", "unknown": "replied"}
PRIORITY = {"interview": 5, "document_request": 4, "positive": 3, "rejection": 2, "unknown": 1, "auto_ack": 0}


@dataclass
class Msg:
    message_id: str
    sender: str
    subject: str
    body: str
    received: datetime
    uid: str = ""
    in_reply_to: str = ""
    bulk: bool = False   # newsletter / mailing-list / automated marketing: never attached to an application


def _dh(v: str | None) -> str:
    try:
        return str(make_header(decode_header(v or "")))
    except Exception:  # noqa: BLE001
        return v or ""


def parse_message(raw: bytes, uid: str = "") -> Msg:
    m = email.message_from_bytes(raw)
    body = ""
    for part in m.walk() if m.is_multipart() else [m]:
        if part.get_content_type() == "text/plain":
            try:
                body = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace")
                break
            except Exception:  # noqa: BLE001
                continue
    if not body:  # html-only: strip tags
        for part in m.walk() if m.is_multipart() else [m]:
            if part.get_content_type() == "text/html":
                html = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace")
                body = re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style).*?</\1>", " ", html))
                break
    dt = email.utils.parsedate_to_datetime(m["Date"]) if m["Date"] else datetime.now(UTC)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return Msg(message_id=(m["Message-ID"] or f"nomid-{uid}").strip(), sender=email.utils.parseaddr(_dh(m["From"]))[1].lower(),
               subject=_dh(m["Subject"]), body=re.sub(r"\s+", " ", body)[:6000], received=dt, uid=uid,
               in_reply_to=(m["In-Reply-To"] or "").strip(),
               bulk=bool(m["List-Unsubscribe"] or m["List-Id"] or str(m["Precedence"] or "").lower() in {"bulk", "list", "junk"}
                         or re.match(r"(newsletter|news|marketing|promo|notifications?|mailer|digest|info)[@+.-]", email.utils.parseaddr(_dh(m["From"]))[1].lower())))


def fetch_recent(address: str, app_password: str, days: int = 30, client=None) -> list[Msg]:
    """Read-only: select(readonly=True) + BODY.PEEK, so nothing is marked read, moved or deleted."""
    box = client or imaplib.IMAP4_SSL("imap.gmail.com")
    out: list[Msg] = []
    try:
        if client is None:
            box.login(address, app_password.replace(" ", ""))
        box.select("INBOX", readonly=True)
        since = (datetime.now(UTC) - timedelta(days=days)).strftime("%d-%b-%Y")
        _, data = box.search(None, f'(SINCE "{since}")')
        for uid in data[0].split()[-300:]:
            _, d = box.fetch(uid, "(BODY.PEEK[])")
            if d and d[0]:
                msg = parse_message(d[0][1], uid.decode())
                if not any(a in msg.sender for a in ALERT_SENDERS) and msg.sender != address.lower():
                    out.append(msg)
    finally:
        if client is None:
            try:
                box.logout()
            except Exception:  # noqa: BLE001
                pass
    return out


def classify(msg: Msg) -> tuple[str, str]:
    """Return (category, evidence quote). Unknown if nothing matches: never guess."""
    blob = f"{msg.subject}. {msg.body}"

    def quote(m):
        return re.sub(r"\s+", " ", blob[max(0, m.start() - 60): m.end() + 60]).strip()

    mr = re.search(RULES[0][1], blob, re.I)
    if mr:  # rejection first: "unfortunately ... we will not invite you to an interview"
        return "rejection", quote(mr)
    ack = re.search(dict(RULES)["auto_ack"], blob, re.I)
    for m in re.finditer(INTERVIEW_STRONG, blob, re.I):
        a = max(blob.rfind(".", 0, m.start()), blob.rfind("\n", 0, m.start())) + 1
        ends = [k for k in (blob.find(".", m.end()), blob.find("\n", m.end())) if k != -1]
        sentence = blob[a: min(ends) if ends else len(blob)]
        if re.search(CONDITIONAL, sentence, re.I) or ack:   # "if your profile matches we may invite you" / automatic receipt
            continue
        return "interview", quote(m)
    for cat, rx in RULES[1:]:
        m = re.search(rx, blob, re.I)
        if m:
            return cat, quote(m)
    return "unknown", ""


def match_application(msg: Msg, apps: list[dict]) -> tuple[str | None, int]:
    """Score every sent application; require >= 2 points (exact address = 3, same domain = 1, company in subject/body = 1, title in subject = 1)."""
    if msg.bulk:
        return None, 0
    dom = msg.sender.split("@")[-1]
    best, best_s = None, 0
    for a in apps:
        pts, ce = 0, (a.get("contact_email") or "").lower()
        if ce and ce == msg.sender:
            pts += 3
        elif ce and ce.split("@")[-1] == dom and dom not in {"gmail.com", "outlook.com", "hotmail.com", "yahoo.fr", "yahoo.com"}:
            pts += 1   # a shared domain is context, not proof: a newsletter from the same company must not attach
        co = (a.get("company") or "").lower()
        toks = [t for t in re.findall(r"[a-z0-9]{4,}", co) if t not in {"maroc", "morocco", "group", "groupe", "societe"}]
        if toks and any(t in f"{msg.subject} {msg.body[:1500]}".lower() for t in toks):
            pts += 1
        title = (a.get("title") or "").lower()
        if len(title) > 8 and title in f"{msg.subject}".lower():
            pts += 1
        if pts > best_s:
            best, best_s = a["dedup_key"], pts
    return (best, best_s) if best_s >= 2 else (None, best_s)


def summarize(msg: Msg, n: int = 2) -> str:
    sents = re.split(r"(?<=[.!?])\s+", msg.body)
    return " ".join(s for s in sents if len(s) > 25)[:300] or msg.subject[:300]


def suggest_reply(category: str, lang: str, company: str) -> str:
    """Draft only. Never sent automatically."""
    fr = lang == "fr"
    T = {
        "interview": ("Bonjour,\n\nMerci pour votre retour. Je suis ravi de la suite donnee a ma candidature. Je suis disponible aux "
                      "creneaux suivants : [A COMPLETER]. N'hesitez pas a me proposer un autre horaire.\n\nCordialement,\nAymane Fakihi",
                      "Hello,\n\nThank you for your message. I would be glad to schedule an interview. I am available on: [TO FILL]. "
                      "Please let me know if another time works better.\n\nBest regards,\nAymane Fakihi"),
        "document_request": ("Bonjour,\n\nMerci pour votre message. Vous trouverez ci-joint les documents demandes : [A COMPLETER].\n\n"
                             "Cordialement,\nAymane Fakihi",
                             "Hello,\n\nThank you for your message. Please find attached the requested documents: [TO FILL].\n\n"
                             "Best regards,\nAymane Fakihi"),
        "positive": ("Bonjour,\n\nMerci pour votre retour. Je reste a votre disposition pour tout echange complementaire.\n\n"
                     "Cordialement,\nAymane Fakihi",
                     "Hello,\n\nThank you for your reply. I remain available for any further discussion.\n\nBest regards,\nAymane Fakihi"),
        "rejection": ("Bonjour,\n\nMerci d'avoir pris le temps de me repondre. Je reste interesse par {c} et serais heureux d'etre "
                      "recontacte pour de futures opportunites.\n\nCordialement,\nAymane Fakihi",
                      "Hello,\n\nThank you for letting me know. I remain interested in {c} and would welcome future opportunities.\n\n"
                      "Best regards,\nAymane Fakihi"),
    }
    if category not in T:
        return ""
    return T[category][0 if fr else 1].replace("{c}", company or "votre entreprise") + "\n\n[BROUILLON : a relire, jamais envoye automatiquement]"


FOLLOWUP_DAYS = (7, 14)  # first reminder after 7 days of silence, second after 14 more; never more than two


def _sent_apps(store: Store) -> list[dict]:
    with store.engine.connect() as c:
        rows = c.execute(text("SELECT dedup_key, company, title, contact_email, status, source FROM applications "
                              "WHERE status IN ('sent','applied')")).mappings().all()
    return [dict(r) for r in rows]


def _sent_at(store: Store, key: str) -> datetime | None:
    with store.engine.connect() as c:
        v = c.execute(text("SELECT MIN(ts) FROM events WHERE dedup_key=:k AND event IN ('sent','marked_applied','applied')"), {"k": key}).scalar()
    if isinstance(v, str):
        v = datetime.fromisoformat(v)
    if v is not None and v.tzinfo is None:
        v = v.replace(tzinfo=UTC)
    return v


def sync(store: Store, msgs: list[Msg]) -> dict:
    """Classify, match and persist. Idempotent: a Message-ID is stored once, a status change is logged once."""
    md.create_all(store.engine)
    apps = _sent_apps(store)
    d = sqlite if store.engine.dialect.name == "sqlite" else postgresql
    stats = {"seen": len(msgs), "new": 0, "matched": 0, "unmatched": 0}
    best_by_key: dict[str, tuple[int, str]] = {}
    for msg in msgs:
        cat, ev = classify(msg)
        key, pts = match_application(msg, apps)
        with store.engine.begin() as c:
            exists = c.execute(select(emails.c.message_id).where(emails.c.message_id == msg.message_id)).first()
            if exists:
                continue
            company = next((a["company"] for a in apps if a["dedup_key"] == key), "")
            lang = "fr" if (next((a["source"] for a in apps if a["dedup_key"] == key), "") in {"contacts", "rekrute", "emploi.ma"}) else "en"
            c.execute(d.insert(emails).values(
                message_id=msg.message_id, dedup_key=key, received=msg.received, sender=msg.sender, subject=msg.subject[:300],
                category=cat, evidence=ev[:400], summary=summarize(msg), suggested_reply=suggest_reply(cat, lang, company) if key else "",
                imap_uid=msg.uid, match_score=str(pts)))
        stats["new"] += 1
        if key:
            stats["matched"] += 1
            if PRIORITY[cat] >= best_by_key.get(key, (-1, ""))[0]:
                best_by_key[key] = (PRIORITY[cat], cat)
        else:
            stats["unmatched"] += 1
    for key, (_, cat) in best_by_key.items():
        status = CATEGORY_STATUS[cat]
        with store.engine.begin() as c:
            cur = c.execute(text("SELECT conversation_status FROM applications WHERE dedup_key=:k"), {"k": key}).scalar()
        if cur != status and PRIORITY.get(next((k for k, v in CATEGORY_STATUS.items() if v == cur), "unknown"), -1) <= PRIORITY[cat]:
            store.set_fields(key, conversation_status=status)
            store.log(key, "email_classified", f"{cat}")
    return stats


def schedule_followups(store: Store, now: datetime | None = None) -> list[dict]:
    """Sets followup_at for sent applications with no reply. Idempotent: one scheduled reminder per stage,
    none once the company answered, at most len(FOLLOWUP_DAYS) reminders. Only *schedules*; never sends."""
    now = now or datetime.now(UTC)
    out = []
    for a in _sent_apps(store):
        key = a["dedup_key"]
        with store.engine.connect() as c:
            # only a genuine, well-matched human answer stops the reminders: not an automatic receipt, not a weak match
            replied = c.execute(text("SELECT COUNT(*) FROM emails WHERE dedup_key=:k AND category <> 'auto_ack' "
                                     "AND CAST(match_score AS INTEGER) >= 2"), {"k": key}).scalar()
            stage = c.execute(text("SELECT COUNT(*) FROM events WHERE dedup_key=:k AND event='followup_done'"), {"k": key}).scalar()
        if replied or stage >= len(FOLLOWUP_DAYS):
            store.set_fields(key, followup_at=None) if (replied or stage >= len(FOLLOWUP_DAYS)) else None
            continue
        sent = _sent_at(store, key)
        if not sent:
            continue
        due = sent + timedelta(days=sum(FOLLOWUP_DAYS[: stage + 1]))
        store.set_fields(key, followup_at=due)
        with store.engine.connect() as c:
            already = c.execute(text("SELECT COUNT(*) FROM events WHERE dedup_key=:k AND event=:e"),
                                {"k": key, "e": f"followup_scheduled_{stage + 1}"}).scalar()
        if not already:
            store.log(key, f"followup_scheduled_{stage + 1}", due.isoformat())
        if due <= now:
            out.append({"dedup_key": key, "company": a["company"], "due": due, "stage": stage + 1})
    return out
