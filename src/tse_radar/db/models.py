from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from tse_radar.db.base import Base

json_document = JSON().with_variant(JSONB, "postgresql")


class DataSource(Base):
    __tablename__ = "data_sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    label: Mapped[str] = mapped_column(String(100), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    ingestion_runs: Mapped[list["IngestionRun"]] = relationship(back_populates="source")
    source_records: Mapped[list["SourceRecord"]] = relationship(back_populates="source")


class Instrument(Base):
    __tablename__ = "instruments"
    __table_args__ = (
        CheckConstraint("valid_to IS NULL OR valid_to >= valid_from", name="valid_dates"),
        Index("ix_instruments_symbol_exchange", "symbol", "exchange_code"),
        Index("ix_instruments_industry_active", "industry_code", "active"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    isin: Mapped[str | None] = mapped_column(String(32), unique=True)
    symbol: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str | None] = mapped_column(String(255))
    exchange_code: Mapped[str | None] = mapped_column(String(64))
    industry_code: Mapped[str | None] = mapped_column(String(64))
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    valid_from: Mapped[date] = mapped_column(Date, nullable=False)
    valid_to: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    history: Mapped[list["InstrumentHistory"]] = relationship(
        back_populates="instrument", cascade="all, delete-orphan"
    )
    market_prices: Mapped[list["MarketPrice"]] = relationship(back_populates="instrument")
    codal_filings: Mapped[list["CodalFiling"]] = relationship(back_populates="instrument")


class IngestionRun(Base):
    __tablename__ = "ingestion_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'succeeded', 'partial', 'failed')", name="status_values"
        ),
        CheckConstraint("records_seen >= 0 AND records_accepted >= 0", name="nonnegative_counts"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("data_sources.id"), nullable=False)
    dataset: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="running", nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    records_seen: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    records_accepted: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text)

    source: Mapped[DataSource] = relationship(back_populates="ingestion_runs")
    source_records: Mapped[list["SourceRecord"]] = relationship(back_populates="ingestion_run")
    quality_issues: Mapped[list["DataQualityIssue"]] = relationship(back_populates="ingestion_run")


class SourceRecord(Base):
    __tablename__ = "source_records"
    __table_args__ = (
        CheckConstraint(
            "validation_status IN ('accepted', 'rejected', 'quarantined')",
            name="validation_status_values",
        ),
        UniqueConstraint("source_id", "dataset", "payload_sha256", name="uq_source_payload_hash"),
        Index("ix_source_records_source_dataset_fetched", "source_id", "dataset", "fetched_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("data_sources.id"), nullable=False)
    ingestion_run_id: Mapped[int | None] = mapped_column(ForeignKey("ingestion_runs.id"))
    dataset: Mapped[str] = mapped_column(String(64), nullable=False)
    external_key: Mapped[str | None] = mapped_column(String(255))
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    payload: Mapped[dict[str, Any]] = mapped_column(json_document, nullable=False)
    payload_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    validation_status: Mapped[str] = mapped_column(
        String(16), default="quarantined", nullable=False
    )
    validation_errors: Mapped[list[dict[str, Any]]] = mapped_column(
        json_document, default=list, nullable=False
    )

    source: Mapped[DataSource] = relationship(back_populates="source_records")
    ingestion_run: Mapped[IngestionRun | None] = relationship(back_populates="source_records")
    market_price: Mapped["MarketPrice | None"] = relationship(back_populates="source_record")
    codal_filing: Mapped["CodalFiling | None"] = relationship(back_populates="source_record")
    quality_issues: Mapped[list["DataQualityIssue"]] = relationship(back_populates="source_record")


class InstrumentHistory(Base):
    __tablename__ = "instrument_history"
    __table_args__ = (
        UniqueConstraint("instrument_id", "valid_from", name="uq_instrument_history_start"),
        CheckConstraint("valid_to IS NULL OR valid_to >= valid_from", name="valid_dates"),
        Index("ix_instrument_history_symbol", "symbol"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id"), nullable=False)
    source_record_id: Mapped[int | None] = mapped_column(ForeignKey("source_records.id"))
    symbol: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str | None] = mapped_column(String(255))
    exchange_code: Mapped[str | None] = mapped_column(String(64))
    industry_code: Mapped[str | None] = mapped_column(String(64))
    active: Mapped[bool] = mapped_column(Boolean, nullable=False)
    valid_from: Mapped[date] = mapped_column(Date, nullable=False)
    valid_to: Mapped[date | None] = mapped_column(Date)
    change_reason: Mapped[str | None] = mapped_column(Text)

    instrument: Mapped[Instrument] = relationship(back_populates="history")


class MarketPrice(Base):
    __tablename__ = "market_prices"
    __table_args__ = (
        UniqueConstraint("instrument_id", "source_id", "trade_date", name="uq_market_price_day"),
        CheckConstraint(
            "quality_status IN ('unknown', 'fresh', 'stale', 'missing', 'unreliable')",
            name="quality_status_values",
        ),
        CheckConstraint("volume IS NULL OR volume >= 0", name="nonnegative_volume"),
        CheckConstraint("value IS NULL OR value >= 0", name="nonnegative_value"),
        Index("ix_market_prices_instrument_date", "instrument_id", "trade_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id"), nullable=False)
    source_id: Mapped[int] = mapped_column(ForeignKey("data_sources.id"), nullable=False)
    source_record_id: Mapped[int] = mapped_column(
        ForeignKey("source_records.id"), unique=True, nullable=False
    )
    trade_date: Mapped[date] = mapped_column(Date, nullable=False)
    open_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 4))
    high_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 4))
    low_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 4))
    close_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 4))
    last_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 4))
    volume: Mapped[int | None] = mapped_column(BigInteger)
    value: Mapped[Decimal | None] = mapped_column(Numeric(24, 4))
    quality_status: Mapped[str] = mapped_column(String(16), default="unreliable", nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    instrument: Mapped[Instrument] = relationship(back_populates="market_prices")
    source_record: Mapped[SourceRecord] = relationship(back_populates="market_price")


class CodalFiling(Base):
    __tablename__ = "codal_filings"
    __table_args__ = (
        UniqueConstraint("source_id", "external_id", name="uq_codal_filing_external_id"),
        CheckConstraint(
            "quality_status IN ('unknown', 'fresh', 'stale', 'missing', 'unreliable')",
            name="quality_status_values",
        ),
        Index("ix_codal_filings_instrument_published", "instrument_id", "published_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("data_sources.id"), nullable=False)
    source_record_id: Mapped[int] = mapped_column(
        ForeignKey("source_records.id"), unique=True, nullable=False
    )
    instrument_id: Mapped[int | None] = mapped_column(ForeignKey("instruments.id"))
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    title: Mapped[str | None] = mapped_column(String(500))
    report_type: Mapped[str | None] = mapped_column(String(100))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    url: Mapped[str | None] = mapped_column(Text)
    quality_status: Mapped[str] = mapped_column(String(16), default="unreliable", nullable=False)

    instrument: Mapped[Instrument | None] = relationship(back_populates="codal_filings")
    source_record: Mapped[SourceRecord] = relationship(back_populates="codal_filing")


class DatasetHealth(Base):
    __tablename__ = "dataset_health"
    __table_args__ = (
        CheckConstraint(
            "status IN ('unknown', 'fresh', 'stale', 'missing', 'unreliable')",
            name="status_values",
        ),
        UniqueConstraint("source_id", "dataset", name="uq_dataset_health_source_dataset"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("data_sources.id"), nullable=False)
    dataset: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="unknown", nullable=False)
    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    latest_data_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(Text)


class DataQualityIssue(Base):
    __tablename__ = "data_quality_issues"
    __table_args__ = (
        CheckConstraint("severity IN ('info', 'warning', 'error')", name="severity_values"),
        Index("ix_data_quality_issues_run_severity", "ingestion_run_id", "severity"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ingestion_run_id: Mapped[int] = mapped_column(ForeignKey("ingestion_runs.id"), nullable=False)
    source_record_id: Mapped[int | None] = mapped_column(ForeignKey("source_records.id"))
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(json_document, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    ingestion_run: Mapped[IngestionRun] = relationship(back_populates="quality_issues")
    source_record: Mapped[SourceRecord | None] = relationship(back_populates="quality_issues")
