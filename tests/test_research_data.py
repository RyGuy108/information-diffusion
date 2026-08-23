from pathlib import Path

import pytest

from information_diffusion.research_data import load_control_returns, load_event_returns


def test_load_research_panels(tmp_path: Path) -> None:
    events_path = tmp_path / "events.csv"
    events_path.write_text(
        "event_id,released_at,actual,consensus,unit,instrument,horizon_ms,log_return\n"
        "cpi-1,2020-01-01T14:30:00Z,3.1,3.0,percent_yoy,ES,250,0.001\n",
        encoding="utf-8",
    )
    controls_path = tmp_path / "controls.csv"
    controls_path.write_text(
        "control_id,observed_at,instrument,horizon_ms,log_return\n"
        "control-1,2019-12-01T14:30:00Z,ES,250,0.0001\n",
        encoding="utf-8",
    )

    assert load_event_returns(events_path)[0].event_id == "cpi-1"
    assert load_control_returns(controls_path)[0].control_id == "control-1"


def test_event_panel_rejects_inconsistent_metadata(tmp_path: Path) -> None:
    path = tmp_path / "events.csv"
    path.write_text(
        "event_id,released_at,actual,consensus,unit,instrument,horizon_ms,log_return\n"
        "cpi-1,2020-01-01T14:30:00Z,3.1,3.0,percent_yoy,ES,250,0.001\n"
        "cpi-1,2020-01-01T14:30:00Z,3.2,3.0,percent_yoy,ES,5000,0.002\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="inconsistent metadata"):
        load_event_returns(path)

