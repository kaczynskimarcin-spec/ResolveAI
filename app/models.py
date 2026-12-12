from sqlalchemy import CheckConstraint, Identity, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class TicketRecord(Base):
    __tablename__ = "tickets"
    __table_args__ = (
        CheckConstraint("char_length(title) > 0", name="ck_tickets_title_not_empty"),
        CheckConstraint("char_length(description) > 0", name="ck_tickets_description_not_empty"),
        CheckConstraint("status IN ('new', 'in_progress', 'resolved')", name="ck_tickets_status"),
        CheckConstraint("priority IN ('low', 'medium', 'high')", name="ck_tickets_priority"),
    )

    id: Mapped[int] = mapped_column(Integer, Identity(always=True), primary_key=True)
    title: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), server_default="new")
    priority: Mapped[str] = mapped_column(String(10), server_default="medium")
