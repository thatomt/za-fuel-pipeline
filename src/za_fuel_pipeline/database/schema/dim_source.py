from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    Identity,
    SmallInteger,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
)

from za_fuel_pipeline.database.schema.metadata import metadata

dim_source = Table(
    "dim_source",
    metadata,
    Column(
        "source_key",
        BigInteger,
        Identity(always=True),
        primary_key=True,
    ),
    Column("dataset_id", String(150), nullable=False),
    Column("source_group", String(50), nullable=False),
    Column("provider", String(200), nullable=False),
    Column("provider_abbreviation", String(30), nullable=False),
    Column("country", String(100), nullable=False),
    Column("frequency", String(20), nullable=False),
    Column("dataset_year", SmallInteger, nullable=False),
    Column("source_file", String(255), nullable=False),
    Column("source_url", Text, nullable=False),
    Column("source_format", String(10), nullable=False),
    Column("source_sha256", String(64), nullable=False),
    Column(
        "created_at",
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    ),
    UniqueConstraint(
        "dataset_id",
        "source_sha256",
    ),
    CheckConstraint(
        "length(trim(dataset_id)) > 0",
        name="nonempty_dataset_id",
    ),
    CheckConstraint(
        "source_group IN ('fuel_prices', 'inflation')",
        name="valid_source_group",
    ),
    CheckConstraint(
        "length(trim(provider)) > 0",
        name="nonempty_provider",
    ),
    CheckConstraint(
        "length(trim(provider_abbreviation)) > 0",
        name="nonempty_provider_abbreviation",
    ),
    CheckConstraint(
        "country = 'South Africa'",
        name="valid_country",
    ),
    CheckConstraint(
        "frequency = 'monthly'",
        name="valid_frequency",
    ),
    CheckConstraint(
        "dataset_year BETWEEN 1900 AND 2100",
        name="valid_dataset_year",
    ),
    CheckConstraint(
        "length(trim(source_file)) > 0",
        name="nonempty_source_file",
    ),
    CheckConstraint(
        "source_url LIKE 'https://%' AND length(source_url) > 8",
        name="valid_source_url",
    ),
    CheckConstraint(
        "source_format IN ('pdf', 'zip', 'xlsx', 'csv')",
        name="valid_source_format",
    ),
    CheckConstraint(
        "source_sha256 ~ '^[0-9a-f]{64}$'",
        name="valid_source_sha256",
    ),
    CheckConstraint(
        "lower(right(source_file, length(source_format) + 1)) = '.' || source_format",
        name="consistent_source_format",
    ),
    comment=(
        "Versioned source dataset dimension preserving "
        "original file provenance and SHA-256 checksums."
    ),
)
