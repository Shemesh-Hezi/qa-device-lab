from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, DateTime, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.clock import utcnow
from app.database import Base


class DeviceStatus(StrEnum):
    AVAILABLE = "available"
    CHECKED_OUT = "checked_out"
    BROKEN = "broken"
    RETIRED = "retired"


class Device(Base):
    __tablename__ = "devices"
    __table_args__ = (
        CheckConstraint("platform IN ('iOS','Android')", name="ck_device_platform"),
        CheckConstraint("status IN ('available','checked_out','broken','retired')", name="ck_device_status"),
        Index("ix_devices_status", "status"),
        Index("ix_devices_platform_os", "platform", "os_version"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    model: Mapped[str] = mapped_column(String(100))
    platform: Mapped[str] = mapped_column(String(10))
    os_version: Mapped[str] = mapped_column(String(20))
    serial_number: Mapped[str] = mapped_column(String(50), unique=True)    # BR-8
    location: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(15), default=DeviceStatus.AVAILABLE)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    checkouts = relationship("Checkout", back_populates="device", order_by="Checkout.checked_out_at.desc()")
    bookings = relationship("Booking", back_populates="device", order_by="Booking.start_at")
