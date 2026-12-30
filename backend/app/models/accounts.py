"""Account ORM model."""

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


class Account(Base):
    __tablename__ = "accounts"

    account_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    tier: Mapped[str] = mapped_column(String(32), nullable=False, index=True)  # Standard | Gold | Enterprise
    region: Mapped[str] = mapped_column(String(64), nullable=False)

    orders: Mapped[list["Order"]] = relationship(back_populates="account")  # noqa: F821
