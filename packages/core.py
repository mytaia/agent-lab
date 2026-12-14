import hashlib
import json
import os
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from redis import Redis, RedisError
from sqlalchemy import JSON, Float, String, create_engine, select, text
from sqlalchemy.ext.mutable import MutableDict
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from packages.tools import COMMON

engine = create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True)
root = Path(os.environ.get("WORKSPACE", "./.local/workspace"))
bus = Redis.from_url(
    os.getenv("REDIS_URL", "redis://localhost"),
    decode_responses=True,
    socket_timeout=2,
    socket_connect_timeout=1,
)
stream = "lab:runs"
terminal = {"failed", "succeeded", "cancelled"}


class Base(DeclarativeBase):
    pass


class Record(Base):
    __tablename__ = "lab_records"
    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    kind: Mapped[str] = mapped_column(index=True)
    owner: Mapped[str] = mapped_column(index=True)
    parent: Mapped[str] = mapped_column(default="", index=True)
    created: Mapped[float] = mapped_column(Float, default=time.time, index=True)
    data: Mapped[dict] = mapped_column(MutableDict.as_mutable(JSON))

    def public(self):
        return {
            **{k: v for k, v in self.data.items() if not k.startswith("_")},
            self.kind + "_id": self.id,
            "created": self.created,
        }


def init():
    with engine.begin() as conn:
        if engine.dialect.name == "postgresql":
            conn.execute(text("select pg_advisory_xact_lock(873438)"))
        Base.metadata.create_all(conn)
    root.mkdir(parents=True, exist_ok=True)


@contextmanager
def db():
    with Session(engine, expire_on_commit=False) as s, s.begin():
        yield s


def add(s, owner, kind, data, parent="", key=None):
    r = Record(
        id=key or kind + "_" + uuid.uuid4().hex,
        kind=kind,
        owner=owner,
        parent=parent,
        data=data,
        created=time.time(),
    )
    s.add(r)
    return r


def rows(s, owner, kind, parent=None):
    q = select(Record).where(Record.kind == kind, Record.owner == owner)
    if parent is not None:
        q = q.where(Record.parent == parent)
    return list(s.scalars(q.order_by(Record.created)))


def events_after(s, task, cursor):
    seq = Record.data["seq"].as_integer()
    query = (
        select(Record)
        .where(
            Record.kind == "event",
            Record.parent == task.id,
            Record.owner == task.owner,
            seq > cursor,
        )
        .order_by(seq)
    )
    return [record.public() for record in s.scalars(query)]


def get(s, key, lock=False):
    return s.get(Record, key, with_for_update=lock, populate_existing=lock)


def event(s, t, name, **payload):
    d = t.data
    d["seq"] = d.get("seq", 0) + 1
    item = add(
        s,
        t.owner,
        "event",
        dict(
            seq=d["seq"],
            type=name,
            task_id=t.id,
            turn_id=d.get("turn_id"),
            run_id=d.get("run_id"),
            **payload,
        ),
        t.id,
    )

    if t.owner.startswith("application_") and name.startswith("task."):
        app = get(s, t.owner)
        if app and app.data["url"] and name in app.data["events"]:
            payload = dict(
                event_id=item.id,
                type=name,
                task_id=t.id,
                turn_id=d.get("turn_id"),
                session_id=t.parent,
                service_id=d.get("service_id"),
            )
            add(
                s,
                app.owner,
                "delivery",
                dict(
                    payload=payload,
                    status="pending",
                    attempts=0,
                    due=time.time(),
                    _destination=app.data["url"],
                ),
                app.id,
            )


def enqueue(s, t, turn):
    run = add(
        s,
        t.owner,
        "run",
        dict(status="queued", turn_id=turn.id, task_id=t.id, lease=0),
        t.id,
    )
    t.data.update(status="queued", turn_id=turn.id, run_id=run.id, error=None)
    turn.data.update(status="queued", run_id=run.id)
    event(s, t, "turn.queued")
    return run.id


def notify(run):
    try:
        bus.xadd(stream, {"id": run}, maxlen=5000)
    except RedisError:
        pass  # DB queue is authoritative


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def path(file):
    return root / file.id


def default_graph():
    types = ["start", "inspect", "input", "report", "end"]
    return dict(
        nodes=[
            dict(id=str(i), kind=k, x=80, y=35 + i * 100) for i, k in enumerate(types)
        ],
        edges=[
            dict(source=str(i), target=str(i + 1), branch="")
            for i in range(len(types) - 1)
        ],
    )


def defaults():
    return dict(
        models=[dict(id="local", name="本地表格分析", model="local")],
        agents=[
            dict(
                id="analyst",
                name="数据分析助手",
                model="local",
                prompt="根据已确认的口径分析数据。",
                skills=["analysis"],
                tools=["inspect", "report"],
            ),
            dict(
                id="general",
                name="通用助手",
                model="default",
                prompt="你是企业工作助手，使用中文提供准确的回答。",
                skills=[],
                tools=COMMON.copy(),
            ),
        ],
        skills=[
            dict(
                id="analysis",
                name="表格分析",
                instructions="先检查字段，再确认分组和求和列。只使用实际计算结果。",
            )
        ],
        workflows=[
            dict(id="sales", name="表格分析与报告", version=1, **default_graph())
        ],
    )


def configured(s, owner, kind):
    base = defaults()[kind]
    return base + [
        r.data for r in rows(s, owner, "config", kind) if r.data.get("published", True)
    ]
