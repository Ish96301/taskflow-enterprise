"""Common Pydantic utilities, ObjectId helpers, and shared schemas."""

from datetime import datetime, timezone
from typing import Any, Dict, Generic, List, Optional, TypeVar

from bson import ObjectId
from fastapi import HTTPException, status
from pydantic import BaseModel, Field

T = TypeVar("T")


def utcnow() -> datetime:
    """Return timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


def parse_object_id(value: str, field_name: str = "id") -> ObjectId:
    """Validate and convert a string into a BSON ObjectId."""
    if not ObjectId.is_valid(value):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid {field_name}: '{value}'.",
        )
    return ObjectId(value)


def serialize_doc(doc: Dict[str, Any]) -> Dict[str, Any]:
    """Convert MongoDB _id and nested ObjectIds to string fields cleanly."""
    if not doc:
        return doc
    result: Dict[str, Any] = {}
    for key, val in doc.items():
        if key == "_id":
            result["id"] = str(val)
        elif isinstance(val, ObjectId):
            result[key] = str(val)
        elif isinstance(val, list):
            result[key] = [str(item) if isinstance(item, ObjectId) else item for item in val]
        else:
            result[key] = val
    return result


class MessageResponse(BaseModel):
    message: str


class PaginatedResponse(BaseModel, Generic[T]):
    items: List[T]
    total: int
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)
