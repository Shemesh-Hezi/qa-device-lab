from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.clock import utcnow
from app.database import Base


class Checkout(Base):
    """One row per loan. An open loan has returned_at = NULL."""
    __tablename__ = "checkouts"
    __table_args__ = (
        CheckConstraint("due_at > checked_out_at", name="ck_checkout_due_after_start"),
        # BR-1 safety net: the DB itself allows only ONE open checkout per device
        Index("uq_open_checkout_per_device", "device_id", unique=True,
              sqlite_where=text("returned_at IS NULL")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    checked_out_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    due_at: Mapped[datetime] = mapped_column(DateTime)
    returned_at: Mapped[datetime | None] = mapped_column(DateTime)
    return_condition: Mapped[str | None] = mapped_column(String(10))   # 'ok' / 'broken'
    return_note: Mapped[str | None] = mapped_column(Text)

    device = relationship("Device", back_populates="checkouts")
    user = relationship("User")

    def is_overdue(self, now: datetime) -> bool:   # BR-7
        return self.returned_at is None and self.due_at < now
