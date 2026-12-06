"""Check-out, return and booking contracts."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.clock import to_utc_naive
from app.schemas import UtcDatetime


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CheckoutRequest(_Strict):
    due_at: datetime

    @model_validator(mode="after")
    def to_utc(self):
        self.due_at = to_utc_naive(self.due_at)
        return self


class ReturnRequest(_Strict):
    condition: Literal["ok", "broken"] = "ok"
    note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def broken_needs_note(self):
        if self.condition == "broken" and not self.note:
            raise ValueError("A note is required when returning a device as broken")
        return self


class CheckoutOut(BaseModel):
    checkout_id: int
    device_id: int
    device_name: str
    user: str
    checked_out_at: UtcDatetime
    due_at: UtcDatetime
    returned_at: UtcDatetime | None = None
    return_condition: str | None = None
    is_overdue: bool = False


class BookingCreate(_Strict):
    device_id: int = Field(gt=0)
    start_at: datetime
    end_at: datetime

    @model_validator(mode="after")
    def end_after_start(self):                       # BR-6 (part 1)
        self.start_at, self.end_at = to_utc_naive(self.start_at), to_utc_naive(self.end_at)
        if self.end_at <= self.start_at:
            raise ValueError("end_at must be after start_at")
        return self


class BookingOut(BaseModel):
    id: int
    device_id: int
    device_name: str
    user: str
    start_at: UtcDatetime
    end_at: UtcDatetime
    status: str
    created_at: UtcDatetime
