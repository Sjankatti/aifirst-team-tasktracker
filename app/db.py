"""MongoDB data layer: a small unit-of-work session over pymongo.

* Documents keep integer ``_id`` values (from an atomic ``counters`` collection) so URLs stay short.
* ``Session.get / find / count`` read; ``add`` stages new objects; ``commit`` writes every new or
  changed object (change detection by snapshot), ``rollback`` discards staged changes.
* ``date`` fields are stored as midnight UTC datetimes (BSON has no date type) and converted back.

Configure with MONGODB_URI (e.g. ``mongodb+srv://user:pass@cluster0.x.mongodb.net/``) and
MONGODB_DB (default ``tasktracker``). Use ``MONGODB_URI=mongomock://`` for an in-memory database.
"""
from __future__ import annotations

import copy
import threading
from collections.abc import Iterator
from datetime import date, datetime
from typing import Any, TypeVar

from pymongo import ASCENDING, DESCENDING, ReturnDocument
from pymongo.errors import DuplicateKeyError  # noqa: F401  (re-exported for services)

from .config import settings

T = TypeVar("T", bound="Model")
_client = None
_client_lock = threading.Lock()


def get_database():
    """Process-wide client (pymongo is thread-safe and pools connections)."""
    global _client
    with _client_lock:
        if _client is None:
            uri = settings.mongodb_uri
            if uri.startswith("mongomock://"):
                import mongomock
                _client = mongomock.MongoClient()
            else:
                from pymongo import MongoClient
                _client = MongoClient(uri, serverSelectionTimeoutMS=8000, connectTimeoutMS=8000,
                                      retryWrites=True, appname="tasktracker", tz_aware=False)
        return _client[settings.mongodb_db]


def reset_client() -> None:
    global _client
    with _client_lock:
        _client = None


# ---------------------------------------------------------------- models

class Field:
    def __init__(self, default: Any = None, kind: str = "any"):
        self.default, self.kind = default, kind

    def make_default(self):
        return self.default() if callable(self.default) else copy.deepcopy(self.default)


class Model:
    """Declare fields as class attributes: ``title = Field("")``. ``id`` maps to Mongo ``_id``."""
    __collection__: str = ""
    __fields__: dict[str, Field] = {}

    def __init_subclass__(cls, **kw):
        super().__init_subclass__(**kw)
        fields = {}
        for base in reversed(cls.__mro__):
            for k, v in vars(base).items():
                if isinstance(v, Field):
                    fields[k] = v
        cls.__fields__ = fields

    def __init__(self, **kw):
        object.__setattr__(self, "_s", None)
        object.__setattr__(self, "id", kw.pop("id", None))
        for name, f in self.__fields__.items():
            object.__setattr__(self, name, kw.pop(name) if name in kw else f.make_default())
        if kw:
            raise TypeError(f"Unknown fields for {type(self).__name__}: {sorted(kw)}")

    # -- serialisation
    def to_doc(self) -> dict:
        doc = {"_id": self.id}
        for name, f in self.__fields__.items():
            v = getattr(self, name)
            if hasattr(v, "value") and not isinstance(v, (int, float, str)):
                v = v.value  # enums
            if f.kind == "date" and isinstance(v, date) and not isinstance(v, datetime):
                v = datetime(v.year, v.month, v.day)
            doc[name] = v
        return doc

    @classmethod
    def from_doc(cls: type[T], doc: dict) -> T:
        obj = cls.__new__(cls)
        object.__setattr__(obj, "_s", None)
        object.__setattr__(obj, "id", doc.get("_id"))
        for name, f in cls.__fields__.items():
            v = doc.get(name, f.make_default())
            if f.kind == "date" and isinstance(v, datetime):
                v = v.date()
            if f.kind == "datetime" and isinstance(v, datetime) and v.tzinfo is not None:
                v = v.replace(tzinfo=None)
            object.__setattr__(obj, name, v)
        return obj

    def _related(self, cls: type[T], key: str) -> T | None:
        ident = getattr(self, key)
        if ident is None or self._s is None:
            return None
        return self._s.get(cls, ident)

    def __repr__(self) -> str:
        return f"<{type(self).__name__} id={self.id}>"


# ---------------------------------------------------------------- session

class Session:
    def __init__(self, database=None):
        self.mdb = database if database is not None else get_database()
        self._identity: dict[tuple[type, int], Model] = {}
        self._snapshots: dict[tuple[type, int], dict] = {}
        self._new: list[Model] = []

    # context manager compatibility
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self) -> None:
        self._identity.clear()
        self._snapshots.clear()
        self._new.clear()

    def coll(self, cls: type[Model]):
        return self.mdb[cls.__collection__]

    def _next_id(self, cls: type[Model]) -> int:
        doc = self.mdb["counters"].find_one_and_update(
            {"_id": cls.__collection__}, {"$inc": {"seq": 1}}, upsert=True, return_document=ReturnDocument.AFTER)
        return int(doc["seq"])

    def _track(self, obj: Model, from_db: bool) -> Model:
        object.__setattr__(obj, "_s", self)
        key = (type(obj), obj.id)
        existing = self._identity.get(key)
        if existing is not None:
            return existing
        self._identity[key] = obj
        if from_db:
            self._snapshots[key] = obj.to_doc()
        return obj

    # -- reads
    def get(self, cls: type[T], ident: Any) -> T | None:
        if ident is None:
            return None
        try:
            ident = int(ident)
        except (TypeError, ValueError):
            return None
        cached = self._identity.get((cls, ident))
        if cached is not None:
            return cached
        doc = self.coll(cls).find_one({"_id": ident})
        return self._track(cls.from_doc(doc), True) if doc else None

    def find(self, cls: type[T], flt: dict | None = None, sort: list | None = None,
             limit: int = 0) -> list[T]:
        cur = self.coll(cls).find(flt or {})
        if sort:
            cur = cur.sort([(k, DESCENDING if d < 0 else ASCENDING) for k, d in sort])
        if limit:
            cur = cur.limit(limit)
        return [self._track(cls.from_doc(d), True) for d in cur]

    def find_one(self, cls: type[T], flt: dict, sort: list | None = None) -> T | None:
        rows = self.find(cls, flt, sort, limit=1)
        return rows[0] if rows else None

    def count(self, cls: type[Model], flt: dict | None = None) -> int:
        return self.coll(cls).count_documents(flt or {})

    def distinct(self, cls: type[Model], key: str, flt: dict | None = None) -> list:
        return self.coll(cls).distinct(key, flt or {})

    # -- writes
    def add(self, obj: Model) -> Model:
        if obj.id is None:
            object.__setattr__(obj, "id", self._next_id(type(obj)))
            self._new.append(obj)
        return self._track(obj, False)

    def flush(self) -> None:
        """IDs are assigned on add(); writes happen on commit()."""

    def commit(self) -> None:
        new_ids = {(type(o), o.id) for o in self._new}
        for obj in list(self._new):
            self.coll(type(obj)).insert_one(obj.to_doc())
            self._snapshots[(type(obj), obj.id)] = obj.to_doc()
        self._new.clear()
        for key, obj in list(self._identity.items()):
            if key in new_ids:
                continue
            doc = obj.to_doc()
            snap = self._snapshots.get(key)
            if snap is not None and doc != snap:
                changed = {k: v for k, v in doc.items() if k != "_id" and snap.get(k) != v}
                if changed:
                    self.coll(type(obj)).update_one({"_id": obj.id}, {"$set": changed})
                self._snapshots[key] = doc

    def expire_all(self) -> None:
        """Forget cached objects so the next read comes from the database (pending inserts are kept)."""
        for key in [k for k in self._identity if k in self._snapshots and self._identity[k] not in self._new]:
            self._identity.pop(key, None)
            self._snapshots.pop(key, None)

    def refresh(self, obj: Model) -> None:
        doc = self.coll(type(obj)).find_one({"_id": obj.id})
        if doc is None:
            return
        fresh = type(obj).from_doc(doc)
        for name in type(obj).__fields__:
            object.__setattr__(obj, name, getattr(fresh, name))
        self._snapshots[(type(obj), obj.id)] = obj.to_doc()

    def rollback(self) -> None:
        """Discard staged inserts and unsaved changes (reload on next access)."""
        for obj in self._new:
            self._identity.pop((type(obj), obj.id), None)
        self._new.clear()
        for key in list(self._identity):
            snap = self._snapshots.get(key)
            if snap is not None:
                fresh = type(self._identity[key]).from_doc(snap)
                for name in fresh.__fields__:
                    object.__setattr__(self._identity[key], name, getattr(fresh, name))

    def update_many(self, cls: type[Model], flt: dict, values: dict) -> int:
        """Direct bulk update (bypasses the unit of work)."""
        res = self.coll(cls).update_many(flt, {"$set": values})
        for key in [k for k in self._identity if k[0] is cls]:
            self._identity.pop(key, None)
            self._snapshots.pop(key, None)
        return res.modified_count

    def delete_many(self, cls: type[Model], flt: dict | None = None) -> int:
        res = self.coll(cls).delete_many(flt or {})
        for key in [k for k in self._identity if k[0] is cls]:
            self._identity.pop(key, None)
            self._snapshots.pop(key, None)
        return res.deleted_count


def SessionLocal() -> Session:  # noqa: N802  (kept for call-site compatibility)
    return Session()


def get_db() -> Iterator[Session]:
    db = Session()
    try:
        yield db
    finally:
        db.close()


def and_(*filters: dict | None) -> dict:
    parts = [f for f in filters if f]
    if not parts:
        return {}
    return parts[0] if len(parts) == 1 else {"$and": parts}


def init_db(database=None) -> None:
    """Create indexes (idempotent)."""
    from . import models as m
    mdb = database if database is not None else get_database()
    mdb[m.User.__collection__].create_index("email", unique=True)
    mdb[m.User.__collection__].create_index("manager_id")
    for keys in (["assignee_id"], ["creator_id"], ["status"], ["due_date"], ["intake_status"], ["parent_id"]):
        mdb[m.Task.__collection__].create_index(keys[0])
    mdb[m.TaskComment.__collection__].create_index("task_id")
    mdb[m.TaskEvent.__collection__].create_index("task_id")
    mdb[m.Approval.__collection__].create_index("task_id")
    mdb[m.Reminder.__collection__].create_index([("status", ASCENDING), ("remind_at", ASCENDING)])
    mdb[m.Notification.__collection__].create_index("dedupe_key", unique=True)
    mdb[m.Notification.__collection__].create_index([("user_id", ASCENDING), ("created_at", DESCENDING)])
    mdb[m.AuditEvent.__collection__].create_index([("actor_id", ASCENDING), ("_id", DESCENDING)])
    mdb[m.AIMessage.__collection__].create_index("conversation_id")
    mdb[m.AIProposal.__collection__].create_index("user_id")


def drop_all(database=None) -> None:
    mdb = database if database is not None else get_database()
    for name in mdb.list_collection_names():
        mdb.drop_collection(name)
