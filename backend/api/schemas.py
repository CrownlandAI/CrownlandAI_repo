"""Shared FastAPI request/response models used by multiple endpoints."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class InterruptRequest(BaseModel):
    """Model for interrupting an ongoing voice/streaming session."""

    session_id: Optional[str] = Field(
        default=None,
        description="Client-provided session identifier (X-Session-ID header).",
        example="4b7d4485-ff61-47d3-ad5f-eb606f69f59b",
    )
    reason: Optional[str] = Field(
        default=None,
        description="Optional hint describing why the interrupt was issued.",
        example="user",
    )


class PersonaRequest(BaseModel):
    """Payload accepted by the persona selection endpoint."""

    persona: Optional[str] = Field(
        default=None,
        description="Requested persona slug (e.g. 'young', 'altman', 'sun').",
    )
    voice: Optional[str] = Field(
        default=None,
        description="Optional voice alias/id to override the persona default.",
    )
    lang: Optional[str] = Field(
        default=None,
        description="Preferred locale hint forwarded to downstream services.",
        example="en",
    )


__all__ = ["InterruptRequest", "PersonaRequest"]
