"""Sanitization utilities to prevent leaking sensitive PII/secrets to external AI providers."""

import re
from typing import Any, Dict, List

EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
PHONE_RE = re.compile(r"\+?\d[\d\s\-()]{7,}\d")


def sanitize_text(text: str) -> str:
    """Redact emails and phone numbers from arbitrary text before sending externally."""
    if not text:
        return ""
    cleaned = EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    cleaned = PHONE_RE.sub("[REDACTED_PHONE]", cleaned)
    return cleaned


def sanitize_project_context(project: Dict[str, Any], tasks: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Build a minimal, non-sensitive project summary for AI prompts."""
    return {
        "project_name": sanitize_text(project.get("name", "")),
        "status": project.get("status", ""),
        "description": sanitize_text(project.get("description", ""))[:500],
        "milestones": [
            {"title": sanitize_text(m.get("title", "")), "completed": bool(m.get("completed", False))}
            for m in project.get("milestones", [])
        ],
        "tasks": [
            {
                "title": sanitize_text(t.get("title", "")),
                "status": t.get("status", ""),
                "priority": t.get("priority", ""),
                "due_date": t["due_date"].isoformat() if t.get("due_date") else None,
            }
            for t in tasks[:40]
        ],
    }
