"""End-to-end tests of run(): extract is faked, everything after it is real."""
from datetime import datetime, timezone
import pytest

from weatherflow.load import count_rows
from weatherflow.pipeline import run

NOW = datetime(2026, 11, 23, 10, 30, tzinfo=timezone.utc)   # a fixed clock, so results never depend on today's date

@pytest.fixture
def fake_extract(monkeypatch, test_config, payload_factory):
    """Replace extract() in the pipeline. Call it with how many hours each city returns."""
    def use(hours=48, failed=()):
        names = [city["name"] for city in test_config["cities"]]
        raw = [(name, payload_factory(hours)) for name in names if name not in failed]
        monkeypatch.setattr("weatherflow.pipeline.extract", lambda config, run_time, window: (raw, list(failed)))
    return use


def test_good_run_loads_every_city_and_returns_0(fake_extract, test_config):
    fake_extract(hours=48)
    assert run(test_config, NOW, source="open_meteo") == 0
    assert count_rows(test_config["paths"]["database"]) == 240
    assert len(list(test_config["paths"]["dq_report_dir"].glob("*.md"))) == 1


def test_running_twice_still_gives_240_rows(fake_extract, test_config):
    fake_extract(hours=48)
    assert run(test_config, NOW, source="open_meteo") == 0
    assert run(test_config, NOW, source="open_meteo") == 0
    assert count_rows(test_config["paths"]["database"]) == 240


def test_missing_hours_stop_the_load_and_return_1(fake_extract, test_config):
    fake_extract(hours=6)                     # like the 6-hour fixture: far short of 48
    assert run(test_config, NOW, source="open_meteo") == 1
    assert not test_config["paths"]["database"].exists()
    assert len(list(test_config["paths"]["dq_report_dir"].glob("*.md"))) == 1   # report still written


def test_failed_city_returns_1_and_loads_nothing(fake_extract, test_config):
    fake_extract(hours=48, failed=["Manchester"])
    assert run(test_config, NOW, source="open_meteo") == 1
    assert not test_config["paths"]["database"].exists()


def test_no_city_extracted_returns_1(fake_extract, test_config):
    fake_extract(failed=[city["name"] for city in test_config["cities"]])
    assert run(test_config, NOW, source="open_meteo") == 1
    assert not test_config["paths"]["database"].exists()


def test_all_sources_load_and_write_cross_source_dq_reports(monkeypatch, test_config, payload_factory,
                                                            weatherapi_payload_factory):
    cities = [city["name"] for city in test_config["cities"]]
    monkeypatch.setattr("weatherflow.pipeline.extract", lambda config, run_time, window: (
        [(name, payload_factory(48)) for name in cities], []
    ))
    monkeypatch.setattr("weatherflow.pipeline.extract_weatherapi", lambda config, key, run_time: (
        [(name, weatherapi_payload_factory()) for name in cities], []
    ))

    assert run(test_config, NOW, source="all", weatherapi_key="test-key") == 0
    assert count_rows(test_config["paths"]["database"]) == 360
    reports = list(test_config["paths"]["dq_report_dir"].glob("*.md"))
    assert len(reports) == 2
    assert all("cross_source_temperature_agreement" in report.read_text(encoding="utf-8")
               for report in reports)
