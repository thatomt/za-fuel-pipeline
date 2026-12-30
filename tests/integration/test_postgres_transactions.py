from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import QueuePool

from za_fuel_pipeline.database.connection import (
    database_connection,
    database_transaction,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.postgres,
    pytest.mark.usefixtures("postgres_available"),
]


@pytest.fixture
def transaction_table(
    postgres_engine: Engine,
) -> str:
    """Create a session-specific temporary transaction table."""

    with database_transaction(postgres_engine) as connection:
        connection.execute(
            text(
                """
                CREATE TEMP TABLE transaction_test (
                    id INTEGER PRIMARY KEY,
                    description TEXT NOT NULL
                )
                ON COMMIT PRESERVE ROWS
                """
            )
        )

    return "transaction_test"


@pytest.fixture
def fuel_table(
    postgres_engine: Engine,
) -> str:
    """Create a temporary table representing fuel observations."""

    with database_transaction(postgres_engine) as connection:
        connection.execute(
            text(
                """
                CREATE TEMP TABLE fuel_test (
                    id INTEGER PRIMARY KEY,
                    price_date DATE NOT NULL,
                    series_id TEXT NOT NULL,
                    price_zar NUMERIC(12, 5),
                    is_missing BOOLEAN NOT NULL DEFAULT FALSE,

                    CONSTRAINT uq_fuel_observation
                        UNIQUE (price_date, series_id),

                    CONSTRAINT ck_fuel_positive_price
                        CHECK (price_zar > 0),

                    CONSTRAINT ck_fuel_missing_consistency
                        CHECK (
                            (is_missing AND price_zar IS NULL)
                            OR
                            (NOT is_missing AND price_zar IS NOT NULL)
                        )
                )
                ON COMMIT PRESERVE ROWS
                """
            )
        )

    return "fuel_test"


def insert_transaction_record(
    engine: Engine,
    record_id: int,
    description: str,
) -> None:
    """Insert a transaction test record."""

    with database_transaction(engine) as connection:
        connection.execute(
            text(
                """
                INSERT INTO transaction_test (
                    id,
                    description
                )
                VALUES (
                    :id,
                    :description
                )
                """
            ),
            {
                "id": record_id,
                "description": description,
            },
        )


def get_transaction_ids(
    engine: Engine,
) -> list[int]:
    """Retrieve committed transaction record identifiers."""

    with database_connection(engine) as connection:
        result = connection.execute(
            text(
                """
                SELECT id
                FROM transaction_test
                ORDER BY id
                """
            )
        )

        return list(result.scalars().all())


def insert_fuel_record(
    engine: Engine,
    record_id: int = 1,
    price_date: date = date(2025, 1, 1),
    series_id: str = "petrol_95_inland",
    price_zar: Decimal | None = Decimal("21.45000"),
    is_missing: bool = False,
) -> None:
    """Insert a synthetic fuel price observation."""

    with database_transaction(engine) as connection:
        connection.execute(
            text(
                """
                INSERT INTO fuel_test (
                    id,
                    price_date,
                    series_id,
                    price_zar,
                    is_missing
                )
                VALUES (
                    :id,
                    :price_date,
                    :series_id,
                    :price_zar,
                    :is_missing
                )
                """
            ),
            {
                "id": record_id,
                "price_date": price_date,
                "series_id": series_id,
                "price_zar": price_zar,
                "is_missing": is_missing,
            },
        )


def get_fuel_count(
    engine: Engine,
) -> int:
    """Count committed fuel observations."""

    with database_connection(engine) as connection:
        result = connection.execute(text("SELECT COUNT(*) FROM fuel_test")).scalar_one()

        return int(result)


# Transaction commits


def test_transaction_commit(
    postgres_engine: Engine,
    transaction_table: str,
) -> None:
    insert_transaction_record(
        postgres_engine,
        1,
        "Committed record",
    )

    assert get_transaction_ids(postgres_engine) == [1]


def test_multiple_transaction_commits(
    postgres_engine: Engine,
    transaction_table: str,
) -> None:
    for record_id in range(1, 6):
        insert_transaction_record(
            postgres_engine,
            record_id,
            f"Record {record_id}",
        )

    assert get_transaction_ids(postgres_engine) == [1, 2, 3, 4, 5]


def test_multiple_inserts_in_single_transaction(
    postgres_engine: Engine,
    transaction_table: str,
) -> None:
    with database_transaction(postgres_engine) as connection:
        connection.execute(
            text(
                """
                INSERT INTO transaction_test
                VALUES (:id, :description)
                """
            ),
            [
                {"id": 1, "description": "First"},
                {"id": 2, "description": "Second"},
                {"id": 3, "description": "Third"},
            ],
        )

    assert get_transaction_ids(postgres_engine) == [1, 2, 3]


# Transaction rollbacks


def test_transaction_rollback_after_exception(
    postgres_engine: Engine,
    transaction_table: str,
) -> None:
    with pytest.raises(
        RuntimeError,
        match="Intentional failure",
    ):
        with database_transaction(postgres_engine) as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO transaction_test
                    VALUES (1, 'Uncommitted record')
                    """
                )
            )

            raise RuntimeError("Intentional failure")

    assert get_transaction_ids(postgres_engine) == []


def test_rollback_preserves_previous_commits(
    postgres_engine: Engine,
    transaction_table: str,
) -> None:
    insert_transaction_record(
        postgres_engine,
        1,
        "Committed record",
    )

    with pytest.raises(RuntimeError):
        with database_transaction(postgres_engine) as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO transaction_test
                    VALUES (2, 'Uncommitted record')
                    """
                )
            )

            raise RuntimeError("Rollback required")

    assert get_transaction_ids(postgres_engine) == [1]


def test_rollback_multiple_inserts(
    postgres_engine: Engine,
    transaction_table: str,
) -> None:
    with pytest.raises(RuntimeError):
        with database_transaction(postgres_engine) as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO transaction_test
                    VALUES
                        (1, 'First'),
                        (2, 'Second'),
                        (3, 'Third')
                    """
                )
            )

            raise RuntimeError("Rollback all records")

    assert get_transaction_ids(postgres_engine) == []


def test_uncommitted_connection_changes_are_rolled_back(
    postgres_engine: Engine,
    transaction_table: str,
) -> None:
    with database_connection(postgres_engine) as connection:
        connection.execute(
            text(
                """
                INSERT INTO transaction_test
                VALUES (1, 'Not explicitly committed')
                """
            )
        )

    assert get_transaction_ids(postgres_engine) == []


def test_transaction_atomicity_after_constraint_failure(
    postgres_engine: Engine,
    transaction_table: str,
) -> None:
    with pytest.raises(IntegrityError):
        with database_transaction(postgres_engine) as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO transaction_test
                    VALUES (1, 'First record')
                    """
                )
            )

            connection.execute(
                text(
                    """
                    INSERT INTO transaction_test
                    VALUES (1, 'Duplicate record')
                    """
                )
            )

    assert get_transaction_ids(postgres_engine) == []


# Database constraints


def test_primary_key_constraint(
    postgres_engine: Engine,
    transaction_table: str,
) -> None:
    insert_transaction_record(
        postgres_engine,
        1,
        "Original record",
    )

    with pytest.raises(IntegrityError):
        insert_transaction_record(
            postgres_engine,
            1,
            "Duplicate record",
        )

    assert get_transaction_ids(postgres_engine) == [1]


def test_not_null_constraint(
    postgres_engine: Engine,
    transaction_table: str,
) -> None:
    with pytest.raises(IntegrityError):
        with database_transaction(postgres_engine) as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO transaction_test
                    VALUES (1, NULL)
                    """
                )
            )

    assert get_transaction_ids(postgres_engine) == []


def test_unique_fuel_observation_constraint(
    postgres_engine: Engine,
    fuel_table: str,
) -> None:
    insert_fuel_record(
        postgres_engine,
        record_id=1,
    )

    with pytest.raises(IntegrityError):
        insert_fuel_record(
            postgres_engine,
            record_id=2,
        )

    assert get_fuel_count(postgres_engine) == 1


def test_different_series_for_same_month(
    postgres_engine: Engine,
    fuel_table: str,
) -> None:
    insert_fuel_record(
        postgres_engine,
        record_id=1,
        series_id="petrol_95_inland",
    )

    insert_fuel_record(
        postgres_engine,
        record_id=2,
        series_id="petrol_95_coastal",
    )

    assert get_fuel_count(postgres_engine) == 2


def test_same_series_for_different_months(
    postgres_engine: Engine,
    fuel_table: str,
) -> None:
    insert_fuel_record(
        postgres_engine,
        record_id=1,
        price_date=date(2025, 1, 1),
    )

    insert_fuel_record(
        postgres_engine,
        record_id=2,
        price_date=date(2025, 2, 1),
    )

    assert get_fuel_count(postgres_engine) == 2


@pytest.mark.parametrize(
    "invalid_price",
    [
        Decimal("0.00000"),
        Decimal("-1.00000"),
        Decimal("-21.45000"),
    ],
)
def test_positive_price_constraint(
    postgres_engine: Engine,
    fuel_table: str,
    invalid_price: Decimal,
) -> None:
    with pytest.raises(IntegrityError):
        insert_fuel_record(
            postgres_engine,
            price_zar=invalid_price,
        )

    assert get_fuel_count(postgres_engine) == 0


@pytest.mark.parametrize(
    ("price_zar", "is_missing"),
    [
        (None, False),
        (Decimal("21.45000"), True),
    ],
)
def test_missing_value_consistency_constraint(
    postgres_engine: Engine,
    fuel_table: str,
    price_zar: Decimal | None,
    is_missing: bool,
) -> None:
    with pytest.raises(IntegrityError):
        insert_fuel_record(
            postgres_engine,
            price_zar=price_zar,
            is_missing=is_missing,
        )

    assert get_fuel_count(postgres_engine) == 0


# Data type preservation


@pytest.mark.parametrize(
    "expected_price",
    [
        Decimal("21.45000"),
        Decimal("15.12345"),
        Decimal("0.00001"),
        Decimal("104.93700"),
    ],
)
def test_decimal_precision_preservation(
    postgres_engine: Engine,
    fuel_table: str,
    expected_price: Decimal,
) -> None:
    insert_fuel_record(
        postgres_engine,
        price_zar=expected_price,
    )

    with database_connection(postgres_engine) as connection:
        result = connection.execute(
            text("SELECT price_zar FROM fuel_test")
        ).scalar_one()

    assert isinstance(result, Decimal)
    assert result == expected_price


def test_date_preservation(
    postgres_engine: Engine,
    fuel_table: str,
) -> None:
    expected_date = date(2025, 11, 1)

    insert_fuel_record(
        postgres_engine,
        price_date=expected_date,
    )

    with database_connection(postgres_engine) as connection:
        result = connection.execute(
            text("SELECT price_date FROM fuel_test")
        ).scalar_one()

    assert isinstance(result, date)
    assert result == expected_date


def test_boolean_false_preservation(
    postgres_engine: Engine,
    fuel_table: str,
) -> None:
    insert_fuel_record(
        postgres_engine,
        is_missing=False,
    )

    with database_connection(postgres_engine) as connection:
        result = connection.execute(
            text("SELECT is_missing FROM fuel_test")
        ).scalar_one()

    assert result is False


def test_boolean_true_and_null_preservation(
    postgres_engine: Engine,
    fuel_table: str,
) -> None:
    insert_fuel_record(
        postgres_engine,
        price_zar=None,
        is_missing=True,
    )

    with database_connection(postgres_engine) as connection:
        result = (
            connection.execute(
                text(
                    """
                SELECT price_zar, is_missing
                FROM fuel_test
                """
                )
            )
            .mappings()
            .one()
        )

    assert result["price_zar"] is None
    assert result["is_missing"] is True


def test_unicode_text_preservation(
    postgres_engine: Engine,
    transaction_table: str,
) -> None:
    description = "South Africa — fuel prices in Rands"

    insert_transaction_record(
        postgres_engine,
        1,
        description,
    )

    with database_connection(postgres_engine) as connection:
        result = connection.execute(
            text("SELECT description FROM transaction_test")
        ).scalar_one()

    assert result == description


# Connection recovery after failed transactions


def test_connection_usable_after_rollback(
    postgres_engine: Engine,
    transaction_table: str,
) -> None:
    with pytest.raises(RuntimeError):
        with database_transaction(postgres_engine) as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO transaction_test
                    VALUES (1, 'Failed transaction')
                    """
                )
            )

            raise RuntimeError("Intentional failure")

    insert_transaction_record(
        postgres_engine,
        2,
        "Successful recovery",
    )

    assert get_transaction_ids(postgres_engine) == [2]


def test_connection_usable_after_integrity_error(
    postgres_engine: Engine,
    transaction_table: str,
) -> None:
    insert_transaction_record(
        postgres_engine,
        1,
        "Original record",
    )

    with pytest.raises(IntegrityError):
        insert_transaction_record(
            postgres_engine,
            1,
            "Duplicate record",
        )

    insert_transaction_record(
        postgres_engine,
        2,
        "Recovered transaction",
    )

    assert get_transaction_ids(postgres_engine) == [1, 2]


def test_no_connection_leak_after_failed_transaction(
    postgres_engine: Engine,
    transaction_table: str,
) -> None:
    pool = postgres_engine.pool

    assert isinstance(pool, QueuePool)

    with pytest.raises(IntegrityError):
        with database_transaction(postgres_engine) as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO transaction_test
                    VALUES (1, NULL)
                    """
                )
            )

    assert pool.checkedout() == 0
    assert pool.checkedin() == 1

    with database_connection(postgres_engine) as connection:
        result = connection.execute(text("SELECT 1")).scalar_one()

    assert result == 1
    assert pool.checkedout() == 0
