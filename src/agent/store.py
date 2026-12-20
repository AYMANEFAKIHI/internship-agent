from datetime import UTC, datetime

from sqlalchemy import Column, DateTime, Integer, MetaData, String, Table, Text, create_engine, func, inspect, select, text
from sqlalchemy.dialects import postgresql, sqlite
from agent.models import AppStatus, Application, Job, Score

md = MetaData()
apps = Table("applications", md,
    Column("dedup_key", String, primary_key=True), Column("source", String), Column("external_id", String),
    Column("title", String), Column("company", String), Column("location", String), Column("url", String),
    Column("description", Text), Column("status", String), Column("score", Integer),
    Column("draft", Text), Column("contact_email", String))

events = Table("events", md, Column("id", Integer, primary_key=True, autoincrement=True),
    Column("ts", DateTime(timezone=True)), Column("dedup_key", String), Column("event", String), Column("detail", Text))

runs = Table("runs", md, Column("id", Integer, primary_key=True, autoincrement=True),
    Column("started", DateTime(timezone=True)), Column("finished", DateTime(timezone=True)),
    Column("status", String), Column("stats", Text), Column("error", Text))

schema_version = Table("schema_version", md, Column("version", Integer, primary_key=True),
    Column("applied", DateTime(timezone=True)))

# Explicit, ordered, idempotent migrations. Each entry: (version, description, [(table, column, sql_type)], [sql]).
MIGRATIONS = [
    (1, "base tables", [], []),
    (2, "evaluation columns + indexes",
     [("applications", "eligibility", "TEXT"), ("applications", "score_detail", "TEXT"),
      ("applications", "pfa_class", "VARCHAR"), ("applications", "conversation_status", "VARCHAR"),
      ("applications", "followup_at", "TIMESTAMP"), ("applications", "doc_check", "TEXT"),
      ("applications", "company_key", "VARCHAR")],
     ["CREATE INDEX IF NOT EXISTS ix_events_key_event ON events (dedup_key, event, ts)",
      "CREATE INDEX IF NOT EXISTS ix_apps_status ON applications (status)"]),
    (3, "emails table (recruitment intelligence)", [], []),  # table itself is declared in agent.recruitment
    (4, "report_deliveries table (daily report state)", [], []),  # declared in agent.report
]
import threading as _threading
_LOCAL_MIGRATION_LOCK = _threading.Lock()
MIGRATION_LOCK_KEY = 7270001  # arbitrary constant shared by every migrator
EXTRA_COLS = ("eligibility", "score_detail", "pfa_class", "conversation_status", "followup_at", "doc_check", "company_key")


def normalize_url(url: str) -> str:
    """Tolerate unencoded special characters (e.g. '@') in a Postgres password."""
    from urllib.parse import quote
    if not url.startswith(("postgresql://", "postgres://")):
        return url
    scheme, rest = url.split("://", 1)
    creds, _, host = rest.rpartition("@")
    if not creds:
        return url
    user, _, pw = creds.partition(":")
    if "%" in pw:  # already encoded
        return url
    return f"postgresql+psycopg://{quote(user, safe='')}:{quote(pw, safe='')}@{host}"


class Store:
    def __init__(self, url: str = "sqlite:///agent.db", auto_migrate: bool = True):
        if "<PASSWORD>" in url:
            raise SystemExit("DATABASE_URL still contains <PASSWORD>: edit .env first.")
        nu = normalize_url(url)
        # sqlite (dev/tests only): wait for concurrent writers instead of failing with "database is locked"
        self.engine = create_engine(nu, connect_args={"timeout": 30} if nu.startswith("sqlite") else {})
        if auto_migrate:
            self.migrate()

    def _versions(self) -> set[int] | None:
        """Applied versions, or None if the bookkeeping table does not exist yet."""
        try:
            with self.engine.connect() as c:
                return {r[0] for r in c.execute(select(schema_version.c.version))}
        except Exception:  # noqa: BLE001 - table missing
            return None

    def migrate(self) -> list[int]:
        """Apply pending migrations once, in order. Safe to run repeatedly and concurrently.

        Fast path: when every version is already recorded nothing is locked and nothing is written, so read-only
        commands never alter the schema. Otherwise a PostgreSQL session-level advisory lock serializes migrators
        (one waits, then sees the work done and applies nothing). Supabase's Session pooler (port 5432) keeps
        session state, so the lock holds; the transaction pooler (6543) would not."""
        import agent.recruitment  # noqa: F401  (registers the emails table on md)
        import agent.report  # noqa: F401  (registers report_deliveries)
        wanted = {m[0] for m in MIGRATIONS}
        have = self._versions()
        if have is not None and wanted <= have:
            return []
        pg = self.engine.dialect.name == "postgresql"
        with self.engine.connect() as lock_conn:
            lock_conn = lock_conn.execution_options(isolation_level="AUTOCOMMIT")
            if pg:
                lock_conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": MIGRATION_LOCK_KEY})
            else:
                _LOCAL_MIGRATION_LOCK.acquire()  # sqlite (dev/tests): in-process lock; no cross-process lock needed
            try:
                md.create_all(self.engine)
                done: list[int] = []
                have = self._versions() or set()  # re-read under the lock
                for ver, _desc, cols, stmts in MIGRATIONS:
                    if ver in have:
                        continue
                    with self.engine.begin() as c:  # one transaction per migration (PostgreSQL DDL is transactional)
                        for table, col, typ in cols:
                            existing = {x["name"] for x in inspect(c).get_columns(table)}
                            if col not in existing:
                                c.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {typ}"))
                        for st in stmts:
                            c.execute(text(st))
                        c.execute(schema_version.insert().values(version=ver, applied=datetime.now(UTC)))
                    done.append(ver)
                return done
            finally:
                if pg:
                    lock_conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": MIGRATION_LOCK_KEY})
                else:
                    _LOCAL_MIGRATION_LOCK.release()

    # --- run bookkeeping: a run is only "ok" if it is explicitly finished as ok -------------------
    def start_run(self) -> int:
        with self.engine.begin() as c:
            r = c.execute(runs.insert().values(started=datetime.now(UTC), status="running", stats="{}"))
            return r.inserted_primary_key[0]

    def finish_run(self, run_id: int, status: str, stats: dict, error: str = "") -> None:
        import json
        with self.engine.begin() as c:
            c.execute(runs.update().where(runs.c.id == run_id).values(
                finished=datetime.now(UTC), status=status, stats=json.dumps(stats), error=error[:2000]))

    def last_runs(self, n: int = 10) -> list[dict]:
        with self.engine.connect() as c:
            return [dict(r) for r in c.execute(select(runs).order_by(runs.c.id.desc()).limit(n)).mappings()]

    def set_fields(self, key: str, **fields) -> None:
        """Update evaluation columns (eligibility, pfa_class, doc_check, ...) for one application."""
        bad = set(fields) - set(EXTRA_COLS)
        if bad:
            raise ValueError(f"unknown columns: {bad}")
        if not fields:
            return
        with self.engine.begin() as c:
            c.execute(text("UPDATE applications SET " + ", ".join(f"{k}=:{k}" for k in fields) + " WHERE dedup_key=:key"),
                      {**fields, "key": key})

    def seen_keys(self) -> set[str]:
        with self.engine.connect() as c:
            return {r[0] for r in c.execute(select(apps.c.dedup_key))}

    def content_keys(self) -> set[str]:
        from agent.models import content_key
        with self.engine.connect() as c:
            return {content_key(r[0] or "", r[1] or "", r[2] or "", r[3] or "", r[4] or "")
                    for r in c.execute(select(apps.c.company, apps.c.title, apps.c.location, apps.c.source, apps.c.external_id))}

    def save(self, a: Application) -> None:
        row = dict(dedup_key=a.job.dedup_key, source=a.job.source, external_id=a.job.external_id,
                   title=a.job.title, company=a.job.company, location=a.job.location, url=a.job.url,
                   description=a.job.description, status=a.status.value, score=a.score.value if a.score else None,
                   draft=a.draft, contact_email=a.job.contact_email)
        d = postgresql if self.engine.dialect.name == "postgresql" else sqlite
        stmt = d.insert(apps).values(**row)
        stmt = stmt.on_conflict_do_update(index_elements=["dedup_key"], set_={"status": row["status"], "score": row["score"], "draft": row["draft"]})
        with self.engine.begin() as c:
            c.execute(stmt)
        extra = {k: v for k, v in dict(eligibility=a.eligibility, pfa_class=a.pfa_class, score_detail=a.score_detail, doc_check=a.doc_check,
                                        company_key=a.job.company.lower()).items() if v}
        if extra:
            self.set_fields(a.job.dedup_key, **extra)

    def get(self, key: str) -> Application | None:
        with self.engine.connect() as c:
            r = c.execute(select(apps).where(apps.c.dedup_key == key)).mappings().first()
        return self._to_app(r) if r else None

    def by_status(self, status: AppStatus) -> list[Application]:
        with self.engine.connect() as c:
            rows = c.execute(select(apps).where(apps.c.status == status.value)
                             .order_by(apps.c.score.desc())).mappings().all()
        return [self._to_app(r) for r in rows]

    @staticmethod
    def _to_app(r) -> Application:
        cols = ("source", "external_id", "title", "company", "location", "url", "description", "contact_email")
        return Application(job=Job(**{k: r[k] for k in cols}), status=AppStatus(r["status"]),
                           score=Score(value=r["score"] or 0), draft=r["draft"])

    def pending(self) -> list[Application]:
        return self.by_status(AppStatus.PENDING_APPROVAL)

    def log(self, key: str, event: str, detail: str = "") -> None:
        """Append-only evidence log."""
        with self.engine.begin() as c:
            c.execute(events.insert().values(ts=datetime.now(UTC), dedup_key=key, event=event, detail=detail[:2000]))

    def count_today(self, event: str) -> int:
        start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        with self.engine.connect() as c:
            return c.execute(select(func.count()).select_from(events)
                             .where(events.c.event == event, events.c.ts >= start)).scalar_one()

    def count_status(self, *statuses: AppStatus) -> int:
        with self.engine.connect() as c:
            return c.execute(select(func.count()).select_from(apps)
                             .where(apps.c.status.in_([x.value for x in statuses]))).scalar_one()
