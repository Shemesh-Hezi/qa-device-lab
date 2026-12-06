from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas import UtcDatetime

Platform = Literal["iOS", "Android"]
StatusValue = Literal["available", "booked", "checked_out", "broken", "retired"]   # "booked" is computed

OS_PATTERN = r"^\d{1,3}(\.\d{1,3}){0,2}$"          # 18 / 18.1 / 18.1.2
SERIAL_PATTERN = r"^[A-Za-z0-9-]{3,50}$"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class DeviceCreate(_Strict):
    name: str = Field(min_length=1, max_length=100)
    model: str = Field(min_length=1, max_length=100)
    platform: Platform
    os_version: str = Field(pattern=OS_PATTERN)
    serial_number: str = Field(pattern=SERIAL_PATTERN)
    location: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=500)

    @field_validator("serial_number")
    @classmethod
    def upper_serial(cls, v: str) -> str:
        return v.upper()


class DeviceUpdate(_Strict):
    """Every field optional; status changes go through /status, check-out and return."""
    name: str | None = Field(default=None, min_length=1, max_length=100)
    model: str | None = Field(default=None, min_length=1, max_length=100)
    platform: Platform | None = None
    os_version: str | None = Field(default=None, pattern=OS_PATTERN)
    serial_number: str | None = Field(default=None, pattern=SERIAL_PATTERN)
    location: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=500)

    @field_validator("serial_number")
    @classmethod
    def upper_serial(cls, v: str | None) -> str | None:
        return v.upper() if v else v


class StatusChange(_Strict):
    status: Literal["available", "broken", "retired"]
    note: str | None = Field(default=None, max_length=500)


class DeviceOut(BaseModel):
    id: int
    name: str
    model: str
    platform: str
    os_version: str
    serial_number: str
    location: str | None
    status: StatusValue
    notes: str | None
    holder: str | None = None          # username of who has it now
    due_at: UtcDatetime | None = None
    is_overdue: bool = False           # BR-7
    booked_by: str | None = None       # set when status is "booked"
    booked_until: UtcDatetime | None = None
    booking_id: int | None = None
    next_booking_by: str | None = None          # the next booking that hasn't started yet
    next_booking_at: UtcDatetime | None = None
    created_at: UtcDatetime
    updated_at: UtcDatetime


class DevicePage(BaseModel):
    items: list[DeviceOut]
    page: int
    page_size: int
    total: int
