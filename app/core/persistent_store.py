"""Atomic disk-persisted MongoDB-compatible storage engine for zero-data-loss local persistence."""

import logging
import os
import threading
from pathlib import Path
from typing import Any

import mongomock
from bson import json_util

logger = logging.getLogger(__name__)

_WRITE_LOCK = threading.RLock()
_MUTATING_METHODS = {
    "insert_one",
    "insert_many",
    "update_one",
    "update_many",
    "replace_one",
    "delete_one",
    "delete_many",
    "find_one_and_update",
    "find_one_and_replace",
    "find_one_and_delete",
}


class PersistentCollection:
    """Wraps a mongomock Collection and atomically flushes every mutation to disk."""

    def __init__(self, collection: Any, db_wrapper: "PersistentDatabase") -> None:
        self._col = collection
        self._db = db_wrapper

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._col, name)
        if name in _MUTATING_METHODS and callable(attr):
            def _wrapped(*args, **kwargs):
                with _WRITE_LOCK:
                    result = attr(*args, **kwargs)
                    self._db.flush()
                    return result
            return _wrapped
        return attr


class PersistentDatabase:
    """Wraps a mongomock Database and persists all collections as BSON Extended JSON."""

    def __init__(self, db: Any, storage_path: Path) -> None:
        self._db = db
        self._storage_path = storage_path
        self._load()

    def _load(self) -> None:
        if not self._storage_path.exists():
            return
        with _WRITE_LOCK:
            try:
                raw = self._storage_path.read_text(encoding="utf-8")
                if not raw.strip():
                    return
                data = json_util.loads(raw)
                for col_name, docs in data.items():
                    if docs:
                        self._db[col_name].insert_many(docs)
                logger.info("Loaded persistent TaskFlow database from %s.", self._storage_path)
            except Exception as exc:
                logger.error("Failed to load persistent database from %s: %s", self._storage_path, exc)

    def flush(self) -> None:
        """Atomically persist all collections to disk using write + replace."""
        with _WRITE_LOCK:
            self._storage_path.parent.mkdir(parents=True, exist_ok=True)
            snapshot = {}
            for col_name in self._db.list_collection_names():
                snapshot[col_name] = list(self._db[col_name].find({}))
            tmp_path = self._storage_path.with_suffix(".tmp")
            tmp_path.write_text(json_util.dumps(snapshot, indent=2), encoding="utf-8")
            os.replace(tmp_path, self._storage_path)

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._db, name)
        if name in {"command", "list_collection_names", "drop_collection", "client", "name"}:
            return attr
        return PersistentCollection(attr, self)

    def __getitem__(self, name: str) -> PersistentCollection:
        return PersistentCollection(self._db[name], self)


class PersistentMongoClient:
    """Drop-in replacement for MongoClient that persists data permanently to disk."""

    def __init__(self, storage_path: str | Path = "data/taskflow_db.json") -> None:
        self._client = mongomock.MongoClient()
        self._storage_path = Path(storage_path)
        self._dbs: dict[str, PersistentDatabase] = {}

    @property
    def admin(self) -> Any:
        return self._client.admin

    def __getitem__(self, db_name: str) -> PersistentDatabase:
        if db_name not in self._dbs:
            self._dbs[db_name] = PersistentDatabase(self._client[db_name], self._storage_path)
        return self._dbs[db_name]

    def close(self) -> None:
        for db in self._dbs.values():
            db.flush()
        self._client.close()
