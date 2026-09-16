"""Declarative base and reusable mixins for all Wi data-access models."""
import uuid
from datetime import datetime
from typing import Optional
from sqlalchemy import DateTime, func, UUID as SA_UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, declared_attr
from sqlalchemy.dialects.postgresql import JSONB


class Base(DeclarativeBase):
    type_annotation_map = {
        dict: JSONB,
        list: JSONB,
    }

    @declared_attr.directive
    def __tablename__(cls) -> str:
        return cls.__name__.lower()


class UUIDMixin:
    id: Mapped[uuid.UUID] = mapped_column(
        SA_UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class SoftDeleteMixin:
    is_deleted: Mapped[bool] = mapped_column(default=False, nullable=False)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )


class BaseModel(Base, UUIDMixin, TimestampMixin):
    __abstract__ = True


class SoftDeleteModel(Base, UUIDMixin, TimestampMixin, SoftDeleteMixin):
    __abstract__ = True
