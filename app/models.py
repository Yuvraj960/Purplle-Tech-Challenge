from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, field_validator


class EventType(str, Enum):
    ENTRY = "ENTRY"
    EXIT = "EXIT"
    ZONE_ENTER = "ZONE_ENTER"
    ZONE_EXIT = "ZONE_EXIT"
    ZONE_DWELL = "ZONE_DWELL"
    BILLING_QUEUE_JOIN = "BILLING_QUEUE_JOIN"
    BILLING_QUEUE_ABANDON = "BILLING_QUEUE_ABANDON"
    REENTRY = "REENTRY"


class StoreEvent(BaseModel):
    event_id: str = Field(min_length=1, max_length=64)
    store_id: str = Field(min_length=1, max_length=64)
    camera_id: str = Field(min_length=1, max_length=64)
    visitor_id: str = Field(min_length=1, max_length=64)
    event_type: EventType
    timestamp: datetime
    zone_id: str | None = None
    dwell_ms: int | None = Field(default=None, ge=0)
    is_staff: bool = False
    confidence: float = Field(ge=0.0, le=1.0)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("zone_id")
    @classmethod
    def required_zone_for_zone_events(cls, value: str | None, info):
        event_type = info.data.get("event_type")
        if event_type in {
            EventType.ZONE_ENTER,
            EventType.ZONE_EXIT,
            EventType.ZONE_DWELL,
            EventType.BILLING_QUEUE_JOIN,
            EventType.BILLING_QUEUE_ABANDON,
        } and not value:
            raise ValueError("zone_id is required for zone and billing events")
        return value


class IngestRequest(BaseModel):
    events: list[dict[str, Any]] = Field(min_length=1, max_length=500)


class RejectedEvent(BaseModel):
    index: int
    event_id: str | None = None
    errors: list[str]


class IngestResponse(BaseModel):
    accepted: int
    duplicates: int
    rejected: int
    errors: list[RejectedEvent]


class TransactionIn(BaseModel):
    store_id: str
    transaction_id: str
    timestamp: datetime
    basket_value_inr: float = Field(ge=0)
