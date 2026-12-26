"""SQLAlchemy 2.0 ORM Models for Domain B5: Marketing Intelligence & ML Model Registry."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Optional

import sqlalchemy as sa
from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Index, Integer, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

JSONBType = JSONB().with_variant(sa.JSON(), "sqlite")


class DatasetImport(Base):
    __tablename__ = "dataset_imports"
    __table_args__ = (
        Index(
            "uq_dataset_imports_one_active",
            "is_active",
            unique=True,
            postgresql_where=sa.text("is_active = TRUE"),
            sqlite_where=sa.text("is_active = 1"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dataset_version: Mapped[str] = mapped_column(String(40), unique=True, index=True, nullable=False)
    dataset_name: Mapped[str] = mapped_column(String(120), nullable=False)
    source_file_path: Mapped[str] = mapped_column(String(255), nullable=False)
    source_sha256: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    campaign_count: Mapped[int] = mapped_column(Integer, nullable=False)
    weekly_row_count: Mapped[int] = mapped_column(Integer, nullable=False)
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=sa.true(), nullable=False
    )
    imported_by_user_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True
    )
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )

    campaigns: Mapped[list["Campaign"]] = relationship(
        "Campaign", back_populates="dataset_import", cascade="all, delete-orphan"
    )
    model_runs: Mapped[list["ModelRun"]] = relationship(
        "ModelRun", back_populates="dataset_import"
    )


class Campaign(Base):
    __tablename__ = "campaigns"
    __table_args__ = (
        UniqueConstraint(
            "dataset_import_id",
            "campaign_id",
            name="uq_campaigns_dataset_import_campaign_id",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dataset_import_id: Mapped[int] = mapped_column(
        ForeignKey("dataset_imports.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )
    campaign_id: Mapped[str] = mapped_column(String(50), index=True, nullable=False)
    funnel: Mapped[str] = mapped_column(String(20), nullable=False)
    retargeting: Mapped[str] = mapped_column(String(30), nullable=False)
    audience: Mapped[str] = mapped_column(String(50), nullable=False)
    creative: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )

    dataset_import: Mapped["DatasetImport"] = relationship(
        "DatasetImport", back_populates="campaigns"
    )
    weekly_metrics: Mapped[list["CampaignWeeklyMetric"]] = relationship(
        "CampaignWeeklyMetric",
        back_populates="campaign",
        cascade="all, delete-orphan",
    )


class ModelRun(Base):
    __tablename__ = "model_runs"
    __table_args__ = (
        Index(
            "uq_model_runs_one_active_runtime",
            "is_active_runtime",
            unique=True,
            postgresql_where=sa.text("is_active_runtime = TRUE"),
            sqlite_where=sa.text("is_active_runtime = 1"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    model_version: Mapped[str] = mapped_column(String(40), unique=True, index=True, nullable=False)
    dataset_import_id: Mapped[int] = mapped_column(
        ForeignKey("dataset_imports.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )
    artifact_filename: Mapped[str] = mapped_column(String(120), nullable=False)
    artifact_sha256: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    metadata_filename: Mapped[str] = mapped_column(String(120), nullable=False)
    metadata_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    training_data_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    validation_protocol_json: Mapped[dict[str, Any]] = mapped_column(
        JSONBType, default=dict, nullable=False
    )
    feature_schema_json: Mapped[dict[str, Any]] = mapped_column(
        JSONBType, default=dict, nullable=False
    )
    limitations_json: Mapped[list[str]] = mapped_column(
        JSONBType, default=list, nullable=False
    )
    status: Mapped[str] = mapped_column(String(40), nullable=False)
    is_active_runtime: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=sa.false(), nullable=False
    )
    trained_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    registered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )

    dataset_import: Mapped["DatasetImport"] = relationship(
        "DatasetImport", back_populates="model_runs"
    )
    evaluations: Mapped[list["ModelEvaluation"]] = relationship(
        "ModelEvaluation",
        back_populates="model_run",
        cascade="all, delete-orphan",
    )


class ModelEvaluation(Base):
    __tablename__ = "model_evaluations"
    __table_args__ = (
        UniqueConstraint(
            "model_run_id",
            "task_key",
            "algorithm_name",
            "evaluation_split",
            name="uq_model_evaluations_run_task_algo_split",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    model_run_id: Mapped[int] = mapped_column(
        ForeignKey("model_runs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    task_key: Mapped[str] = mapped_column(String(60), index=True, nullable=False)
    algorithm_name: Mapped[str] = mapped_column(String(60), nullable=False)
    evaluation_split: Mapped[str] = mapped_column(String(40), nullable=False)
    mae: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    rmse: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    r2: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    wape_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    is_selected_winner: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=sa.false(), nullable=False
    )
    beats_baseline: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=sa.false(), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.current_timestamp(), nullable=False
    )

    model_run: Mapped["ModelRun"] = relationship(
        "ModelRun", back_populates="evaluations"
    )
