"""Pydantic v2 models for Stage 4 Gmail Apps Script Sync Bridge."""

from __future__ import annotations

from pydantic import BaseModel, Field


class EmailStatusEvent(BaseModel):
    """Normalized application status event from Gmail/Sheet export."""

    thread_id: str = Field(min_length=1)
    message_id: str = Field(default="")
    received_at: str = Field(default="")
    sender: str = Field(default="")
    subject: str = Field(default="")
    detected_status: str = Field(default="IRRELEVANT")
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    reason: str = Field(default="")
    snippet: str = Field(default="")


class AlertJobItem(BaseModel):
    """Job alert extracted from Wellfound/Internshala/LinkedIn/Cutshort/Instahyre/Himalayas."""

    thread_id: str = Field(default="")
    received_at: str = Field(default="")
    portal: str = Field(default="email_alert")
    title: str = Field(min_length=1)
    company: str = Field(default="Unknown")
    apply_url: str = Field(min_length=1)
    canonical_url: str = Field(default="")
    snippet: str = Field(default="")


class SyncSummary(BaseModel):
    """Idempotent sync summary across status events and alert jobs."""

    statuses_processed: int = Field(default=0, ge=0)
    statuses_updated: int = Field(default=0, ge=0)
    statuses_skipped_precedence: int = Field(default=0, ge=0)
    statuses_deduped: int = Field(default=0, ge=0)
    alerts_processed: int = Field(default=0, ge=0)
    alerts_passed_filter: int = Field(default=0, ge=0)
    alerts_routed_specific: int = Field(default=0, ge=0)
    synced_at: str = Field(default="")
