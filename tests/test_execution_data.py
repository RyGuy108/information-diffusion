from pathlib import Path

import pytest

from information_diffusion.execution_data import load_execution_quotes, load_predictions


def test_load_execution_inputs(tmp_path: Path) -> None:
    predictions = tmp_path / "predictions.csv"
    predictions.write_text(
        "event_id,released_at,split,instrument,signal_available_at,"
        "predicted_late_log_return\n"
        "event-1,2025-01-15T14:30:00Z,validation,ES,"
        "2025-01-15T14:30:00.250Z,0.001\n",
        encoding="utf-8",
    )
    quotes = tmp_path / "quotes.csv"
    quotes.write_text(
        "event_id,instrument,exchange_timestamp,receive_timestamp,sequence,"
        "bid_ticks,ask_ticks,bid_size,ask_size\n"
        "event-1,ES,2025-01-15T14:30:00.250Z,2025-01-15T14:30:00.251Z,"
        "1,99,101,10,10\n",
        encoding="utf-8",
    )

    assert load_predictions(predictions)[0].event_id == "event-1"
    assert load_execution_quotes(quotes)[0].quote.receive_timestamp is not None


def test_execution_quotes_require_increasing_stream(tmp_path: Path) -> None:
    path = tmp_path / "quotes.csv"
    path.write_text(
        "event_id,instrument,exchange_timestamp,receive_timestamp,sequence,"
        "bid_ticks,ask_ticks,bid_size,ask_size\n"
        "event-1,ES,2025-01-15T14:30:00.300Z,2025-01-15T14:30:00.301Z,"
        "2,99,101,10,10\n"
        "event-1,ES,2025-01-15T14:30:00.200Z,2025-01-15T14:30:00.201Z,"
        "3,99,101,10,10\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="non-increasing execution quote stream"):
        load_execution_quotes(path)

