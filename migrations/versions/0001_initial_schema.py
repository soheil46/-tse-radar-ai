"""Create the data-ingestion foundation schema.

Revision ID: 0001_initial_schema
Revises:
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

json_document = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "data_sources",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(length=32), nullable=False, unique=True),
        sa.Column("label", sa.String(length=100), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_table(
        "instruments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("isin", sa.String(length=32), unique=True),
        sa.Column("symbol", sa.String(length=100), nullable=False),
        sa.Column("name", sa.String(length=255)),
        sa.Column("exchange_code", sa.String(length=64)),
        sa.Column("industry_code", sa.String(length=64)),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("valid_to", sa.Date()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(
            "valid_to IS NULL OR valid_to >= valid_from", name="ck_instruments_valid_dates"
        ),
    )
    op.create_index("ix_instruments_symbol_exchange", "instruments", ["symbol", "exchange_code"])
    op.create_index("ix_instruments_industry_active", "instruments", ["industry_code", "active"])
    op.create_table(
        "ingestion_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_id", sa.Integer(), sa.ForeignKey("data_sources.id"), nullable=False),
        sa.Column("dataset", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="running"),
        sa.Column(
            "started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("records_seen", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("records_accepted", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_code", sa.String(length=64)),
        sa.Column("error_message", sa.Text()),
        sa.CheckConstraint(
            "status IN ('running', 'succeeded', 'partial', 'failed')",
            name="ck_ingestion_runs_status_values",
        ),
        sa.CheckConstraint(
            "records_seen >= 0 AND records_accepted >= 0",
            name="ck_ingestion_runs_nonnegative_counts",
        ),
    )
    op.create_table(
        "source_records",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_id", sa.Integer(), sa.ForeignKey("data_sources.id"), nullable=False),
        sa.Column("ingestion_run_id", sa.Integer(), sa.ForeignKey("ingestion_runs.id")),
        sa.Column("dataset", sa.String(length=64), nullable=False),
        sa.Column("external_key", sa.String(length=255)),
        sa.Column(
            "fetched_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("observed_at", sa.DateTime(timezone=True)),
        sa.Column("payload", json_document, nullable=False),
        sa.Column("payload_sha256", sa.String(length=64), nullable=False),
        sa.Column(
            "validation_status", sa.String(length=16), nullable=False, server_default="quarantined"
        ),
        sa.Column(
            "validation_errors", json_document, nullable=False, server_default=sa.text("'[]'")
        ),
        sa.CheckConstraint(
            "validation_status IN ('accepted', 'rejected', 'quarantined')",
            name="ck_source_records_validation_status_values",
        ),
        sa.UniqueConstraint(
            "source_id", "dataset", "payload_sha256", name="uq_source_payload_hash"
        ),
    )
    op.create_index(
        "ix_source_records_source_dataset_fetched",
        "source_records",
        ["source_id", "dataset", "fetched_at"],
    )
    op.create_table(
        "instrument_history",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("instrument_id", sa.Integer(), sa.ForeignKey("instruments.id"), nullable=False),
        sa.Column("source_record_id", sa.Integer(), sa.ForeignKey("source_records.id")),
        sa.Column("symbol", sa.String(length=100), nullable=False),
        sa.Column("name", sa.String(length=255)),
        sa.Column("exchange_code", sa.String(length=64)),
        sa.Column("industry_code", sa.String(length=64)),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("valid_to", sa.Date()),
        sa.Column("change_reason", sa.Text()),
        sa.CheckConstraint(
            "valid_to IS NULL OR valid_to >= valid_from",
            name="ck_instrument_history_valid_dates",
        ),
        sa.UniqueConstraint("instrument_id", "valid_from", name="uq_instrument_history_start"),
    )
    op.create_index("ix_instrument_history_symbol", "instrument_history", ["symbol"])
    op.create_table(
        "market_prices",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("instrument_id", sa.Integer(), sa.ForeignKey("instruments.id"), nullable=False),
        sa.Column("source_id", sa.Integer(), sa.ForeignKey("data_sources.id"), nullable=False),
        sa.Column(
            "source_record_id",
            sa.Integer(),
            sa.ForeignKey("source_records.id"),
            nullable=False,
            unique=True,
        ),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("open_price", sa.Numeric(20, 4)),
        sa.Column("high_price", sa.Numeric(20, 4)),
        sa.Column("low_price", sa.Numeric(20, 4)),
        sa.Column("close_price", sa.Numeric(20, 4)),
        sa.Column("last_price", sa.Numeric(20, 4)),
        sa.Column("volume", sa.BigInteger()),
        sa.Column("value", sa.Numeric(24, 4)),
        sa.Column(
            "quality_status", sa.String(length=16), nullable=False, server_default="unreliable"
        ),
        sa.Column(
            "fetched_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(
            "quality_status IN ('unknown', 'fresh', 'stale', 'missing', 'unreliable')",
            name="ck_market_prices_quality_status_values",
        ),
        sa.CheckConstraint(
            "volume IS NULL OR volume >= 0", name="ck_market_prices_nonnegative_volume"
        ),
        sa.CheckConstraint(
            "value IS NULL OR value >= 0", name="ck_market_prices_nonnegative_value"
        ),
        sa.UniqueConstraint("instrument_id", "source_id", "trade_date", name="uq_market_price_day"),
    )
    op.create_index(
        "ix_market_prices_instrument_date", "market_prices", ["instrument_id", "trade_date"]
    )
    op.create_table(
        "codal_filings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_id", sa.Integer(), sa.ForeignKey("data_sources.id"), nullable=False),
        sa.Column(
            "source_record_id",
            sa.Integer(),
            sa.ForeignKey("source_records.id"),
            nullable=False,
            unique=True,
        ),
        sa.Column("instrument_id", sa.Integer(), sa.ForeignKey("instruments.id")),
        sa.Column("external_id", sa.String(length=255), nullable=False),
        sa.Column("title", sa.String(length=500)),
        sa.Column("report_type", sa.String(length=100)),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("url", sa.Text()),
        sa.Column(
            "quality_status", sa.String(length=16), nullable=False, server_default="unreliable"
        ),
        sa.CheckConstraint(
            "quality_status IN ('unknown', 'fresh', 'stale', 'missing', 'unreliable')",
            name="ck_codal_filings_quality_status_values",
        ),
        sa.UniqueConstraint("source_id", "external_id", name="uq_codal_filing_external_id"),
    )
    op.create_index(
        "ix_codal_filings_instrument_published",
        "codal_filings",
        ["instrument_id", "published_at"],
    )
    op.create_table(
        "dataset_health",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_id", sa.Integer(), sa.ForeignKey("data_sources.id"), nullable=False),
        sa.Column("dataset", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="unknown"),
        sa.Column(
            "checked_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True)),
        sa.Column("last_success_at", sa.DateTime(timezone=True)),
        sa.Column("latest_data_at", sa.DateTime(timezone=True)),
        sa.Column("reason", sa.Text()),
        sa.CheckConstraint(
            "status IN ('unknown', 'fresh', 'stale', 'missing', 'unreliable')",
            name="ck_dataset_health_status_values",
        ),
        sa.UniqueConstraint("source_id", "dataset", name="uq_dataset_health_source_dataset"),
    )
    op.create_table(
        "data_quality_issues",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "ingestion_run_id", sa.Integer(), sa.ForeignKey("ingestion_runs.id"), nullable=False
        ),
        sa.Column("source_record_id", sa.Integer(), sa.ForeignKey("source_records.id")),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("details", json_document, nullable=False, server_default=sa.text("'{}'")),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(
            "severity IN ('info', 'warning', 'error')",
            name="ck_data_quality_issues_severity_values",
        ),
    )
    op.create_index(
        "ix_data_quality_issues_run_severity",
        "data_quality_issues",
        ["ingestion_run_id", "severity"],
    )
    op.bulk_insert(
        sa.table(
            "data_sources",
            sa.column("code", sa.String()),
            sa.column("label", sa.String()),
            sa.column("enabled", sa.Boolean()),
        ),
        [
            {"code": "tsetmc", "label": "TSETMC", "enabled": True},
            {"code": "codal", "label": "Codal", "enabled": True},
        ],
    )


def downgrade() -> None:
    op.drop_index("ix_data_quality_issues_run_severity", table_name="data_quality_issues")
    op.drop_table("data_quality_issues")
    op.drop_table("dataset_health")
    op.drop_index("ix_codal_filings_instrument_published", table_name="codal_filings")
    op.drop_table("codal_filings")
    op.drop_index("ix_market_prices_instrument_date", table_name="market_prices")
    op.drop_table("market_prices")
    op.drop_index("ix_instrument_history_symbol", table_name="instrument_history")
    op.drop_table("instrument_history")
    op.drop_index("ix_source_records_source_dataset_fetched", table_name="source_records")
    op.drop_table("source_records")
    op.drop_table("ingestion_runs")
    op.drop_index("ix_instruments_industry_active", table_name="instruments")
    op.drop_index("ix_instruments_symbol_exchange", table_name="instruments")
    op.drop_table("instruments")
    op.drop_table("data_sources")
