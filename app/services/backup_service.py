"""Database backup and recovery service for MongoDB Atlas and Local Persistent DB."""

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from bson import json_util
from pymongo.database import Database

BACKUP_COLLECTIONS = [
    "users",
    "departments",
    "projects",
    "tasks",
    "comments",
    "notifications",
    "activity_logs",
    "ai_usage_logs",
]

BACKUP_DIR = Path("data/backups")


def create_backup(db: Database, label: str = "manual") -> Dict[str, Any]:
    """Export all collections to a timestamped BSON Extended JSON backup file."""
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    filename = f"taskflow_backup_{ts}_{label}.json"
    filepath = BACKUP_DIR / filename

    snapshot: Dict[str, List[Any]] = {}
    counts: Dict[str, int] = {}
    for col_name in BACKUP_COLLECTIONS:
        docs = list(db[col_name].find({}))
        snapshot[col_name] = docs
        counts[col_name] = len(docs)

    tmp_path = filepath.with_suffix(".tmp")
    tmp_path.write_text(json_util.dumps(snapshot, indent=2), encoding="utf-8")
    os.replace(tmp_path, filepath)

    return {
        "filename": filename,
        "path": str(filepath),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "record_counts": counts,
    }


def list_backups() -> List[Dict[str, Any]]:
    """List available backup files sorted newest first."""
    if not BACKUP_DIR.exists():
        return []
    files = sorted(BACKUP_DIR.glob("taskflow_backup_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    return [
        {
            "filename": f.name,
            "size_bytes": f.stat().st_size,
            "modified_at": datetime.fromtimestamp(f.stat().st_mtime, tz=timezone.utc).isoformat(),
        }
        for f in files[:25]
    ]
