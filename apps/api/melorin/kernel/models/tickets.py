import datetime as dt
import uuid

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, String, Text, Uuid, event
from sqlalchemy.orm import Mapped, attributes, mapped_column

from melorin.domain import ticket_state
from melorin.kernel.base import Base, CreatedMixin, IdMixin, TimestampMixin

TICKET_STATUSES = ticket_state.STATUSES
TICKET_PRIORITIES = ("low", "normal", "high", "urgent")


class Ticket(IdMixin, TimestampMixin, Base):
    __tablename__ = "tickets"
    __table_args__ = (CheckConstraint("status IN ('open', 'answered', 'closed')", name="status_valid"),)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id"), index=True)
    store_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("stores.id"), index=True)
    number: Mapped[str] = mapped_column(String(6), unique=True, index=True)
    subject: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)  # open|answered|closed
    priority: Mapped[str] = mapped_column(String(10), default="normal", server_default="normal", index=True)  # low|normal|high|urgent
    department: Mapped[str | None] = mapped_column(String(50))  # free-form category (billing, technical, ...)


class TicketMessage(IdMixin, CreatedMixin, Base):
    __tablename__ = "ticket_messages"
    ticket_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tickets.id"), index=True)
    author_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id"))
    is_staff: Mapped[bool] = mapped_column(Boolean, default=False)
    author_kind: Mapped[str | None] = mapped_column(String(10))  # customer|reseller|platform; NULL on rows older than 0012
    is_internal: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )  # staff-only note, never shown to the customer
    body: Mapped[str] = mapped_column(Text)
    edited_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    attachment_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("file_objects.id"))


@event.listens_for(Ticket, "before_update")
def _closed_is_final(mapper, connection, target):  # noqa: ARG001
    """Backstop for "a closed ticket never re-opens": whichever code path flushes the row, ``closed`` -> anything else is refused.

    The service layer (``tickets.service.set_status``) answers a normal request with 409 first. The same rule is also a database
    trigger (migration 0003), which catches a write that bypasses the ORM or works from a stale copy of the row.
    """
    old = attributes.get_history(target, "status").deleted
    if old and ticket_state.is_closed(old[0]) and not ticket_state.is_closed(target.status):  # an unknown status is the CHECK's business
        raise ticket_state.ClosedTicketError(f"ticket {target.id} is closed and cannot become {target.status!r}")
