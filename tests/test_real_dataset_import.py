# PROMPT:
# Test that the real Purplle POS line-item CSV schema imports as idempotent order-level transactions.
#
# CHANGES MADE:
# Added a compact CSV fixture matching the real dataset columns used by the importer.

from pathlib import Path

import pytest
from sqlalchemy import select

from app.db_models import TransactionRecord
from app.ingestion import import_transactions_csv


def test_purplle_line_item_csv_imports_unique_orders(db_session, tmp_path):
    csv_path = tmp_path / "purplle_transactions.csv"
    csv_path.write_text(
        "\n".join(
            [
                "order_id,order_date,order_time,store_id,total_amount,NMV,GMV",
                "104363838,10-04-2026,16:55:36,ST1008,274.36,274.36,400",
                "104363838,10-04-2026,16:55:36,ST1008,125.64,125.64,200",
                "104377545,10-04-2026,19:21:55,ST1008,99,99,198",
            ]
        ),
        encoding="utf-8",
    )

    first = import_transactions_csv(db_session, csv_path, store_id_override="STORE_BLR_002")
    second = import_transactions_csv(db_session, csv_path, store_id_override="STORE_BLR_002")

    records = list(db_session.scalars(select(TransactionRecord).order_by(TransactionRecord.transaction_id)))
    assert first == {"accepted": 2, "duplicates": 0, "source_rows": 3}
    assert second == {"accepted": 0, "duplicates": 2, "source_rows": 3}
    assert [record.transaction_id for record in records] == ["104363838", "104377545"]
    assert records[0].store_id == "STORE_BLR_002"
    assert records[0].basket_value_inr == 400.0


def test_actual_real_transaction_csv_imports(db_session):
    csv_path = Path("dataset/Transactions/Brigade_Bangalore_10_April_26 (1)bc6219c.csv")
    if not csv_path.exists():
        pytest.skip("real transaction CSV is not present")

    stats = import_transactions_csv(db_session, csv_path, store_id_override="STORE_BLR_002")

    assert stats == {"accepted": 24, "duplicates": 0, "source_rows": 101}
