from datetime import UTC, datetime

from sqlalchemy import Column, DateTime, Integer, MetaData, String, Table, Text, create_engine, func, select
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
    def __init__(self, url: str = "sqlite:///agent.db"):
        if "<PASSWORD>" in url:
            raise SystemExit("DATABASE_URL still contains <PASSWORD>: edit .env first.")
        self.engine = create_engine(normalize_url(url))
        md.create_all(self.engine)

    def seen_keys(self) -> set[str]:
        with self.engine.connect() as c:
            return {r[0] for r in c.execute(select(apps.c.dedup_key))}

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
