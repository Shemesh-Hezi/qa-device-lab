from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.clock import utcnow
from app.database import Base


class AuditEvent(Base):
    """FR-5: one row per change. Append-only: never updated or deleted."""
    __tablename__ = "audit_events"
    __table_args__ = (
        Index("ix_audit_created_at", "created_at"),
        Index("ix_audit_user_created", "user_id", "created_at"),     # BR-12: a tester's own events
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    username: Mapped[str] = mapped_column(String(50))          # as it was when the event happened
    action: Mapped[str] = mapped_column(String(30))            # device.created, booking.created, ...
    device_id: Mapped[int | None] = mapped_column(Integer)     # no FK: the device may be deleted later
    item: Mapped[str] = mapped_column(String(150))             # "Pixel 8 (PX8-0001)" at the time
    changes: Mapped[list] = mapped_column(JSON, default=list)  # [{"field", "before", "after"}, ...]
