"""The app's log file per UTC day (``core/day_log_file.py``).

In production backend and huey write it beside their stdout, and the backup
container copies each finished day off-host.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

import pytest
from django.utils.log import AdminEmailHandler

from apps.shared.tests.test_same_origin import _production_settings
from core.day_log_file import DAY_FILE_FULL, DayFileHandler

# 00:30 on the 7th in Europe/Berlin.
LATE_ON_THE_6TH = datetime(2026, 4, 6, 22, 30, tzinfo=UTC)
EARLY_ON_THE_7TH = datetime(2026, 4, 7, 0, 5, tzinfo=UTC)


def _record(message: str, created: datetime) -> logging.LogRecord:
    record = logging.LogRecord(
        "authentication", logging.INFO, __file__, 0, message, None, None
    )
    record.created = created.timestamp()
    return record


@pytest.fixture
def handler(tmp_path: Path):
    handler = DayFileHandler(str(tmp_path))
    yield handler
    handler.close()


class TestDayFileHandler:
    def test_a_record_goes_to_the_file_of_its_utc_day(self, handler, tmp_path):
        handler.handle(_record("login.success user=1", LATE_ON_THE_6TH))

        assert [path.name for path in tmp_path.iterdir()] == ["app_20260406.log"]
        assert (tmp_path / "app_20260406.log").read_text() == "login.success user=1\n"

    def test_the_first_record_of_the_next_day_opens_the_next_file(
        self, handler, tmp_path
    ):
        handler.handle(_record("before midnight", LATE_ON_THE_6TH))
        handler.handle(_record("after midnight", EARLY_ON_THE_7TH))

        assert (tmp_path / "app_20260406.log").read_text() == "before midnight\n"
        assert (tmp_path / "app_20260407.log").read_text() == "after midnight\n"

    def test_a_removed_day_file_is_not_needed_for_the_next_day(self, handler, tmp_path):
        handler.handle(_record("before midnight", LATE_ON_THE_6TH))
        (tmp_path / "app_20260406.log").unlink()

        handler.handle(_record("after midnight", EARLY_ON_THE_7TH))

        assert [path.name for path in tmp_path.iterdir()] == ["app_20260407.log"]

    def test_two_handlers_on_one_directory_share_the_file(self, handler, tmp_path):
        other = DayFileHandler(str(tmp_path))
        try:
            for number in range(50):
                writer = handler if number % 2 else other
                writer.handle(_record(f"line {number}", LATE_ON_THE_6TH))
        finally:
            other.close()

        lines = (tmp_path / "app_20260406.log").read_text().splitlines()
        assert lines == [f"line {number}" for number in range(50)]

    def test_a_full_file_ends_with_the_mark_and_takes_nothing_more(self, tmp_path):
        handler = DayFileHandler(str(tmp_path), max_bytes=100)
        try:
            for _ in range(20):
                handler.handle(_record("x" * 30, LATE_ON_THE_6TH))
            full = (tmp_path / "app_20260406.log").read_text()
            handler.handle(_record("one more", LATE_ON_THE_6TH))
        finally:
            handler.close()

        day_file = tmp_path / "app_20260406.log"
        assert day_file.read_text() == full
        assert full.splitlines()[-1] == DAY_FILE_FULL
        assert full.count(DAY_FILE_FULL) == 1
        # The line that crossed the limit is still written, with the mark.
        assert len(full) < 100 + 31 + len(DAY_FILE_FULL) + 1

    def test_processes_that_reach_the_limit_together_leave_one_mark(self, tmp_path):
        """Both read the size before either writes, and neither line alone
        reaches the limit."""
        first = DayFileHandler(str(tmp_path), max_bytes=50)
        second = DayFileHandler(str(tmp_path), max_bytes=50)
        try:
            with mock.patch("core.day_log_file.os.fstat") as fstat:
                fstat.return_value.st_size = 0
                first.handle(_record("x" * 30, LATE_ON_THE_6TH))
                second.handle(_record("y" * 30, LATE_ON_THE_6TH))
            first.handle(_record("dropped", LATE_ON_THE_6TH))
        finally:
            first.close()
            second.close()

        lines = (tmp_path / "app_20260406.log").read_text().splitlines()
        assert lines == ["x" * 30, "y" * 30, DAY_FILE_FULL]

    def test_a_malformed_log_call_does_not_use_up_the_days_report(
        self, tmp_path, capsys
    ):
        handler = DayFileHandler(str(tmp_path))
        malformed = _record("%s %s", LATE_ON_THE_6TH)
        malformed.args = ("one value",)
        try:
            handler.handle(malformed)
            assert capsys.readouterr().err.count("--- Logging error ---") == 1

            with mock.patch("core.day_log_file.os.write", side_effect=OSError("full")):
                handler.handle(_record("first", LATE_ON_THE_6TH))
                handler.handle(_record("second", LATE_ON_THE_6TH))
            assert capsys.readouterr().err.count("--- Logging error ---") == 1
        finally:
            handler.close()

    def test_a_line_the_disk_cut_short_is_reported(self, handler, capsys):
        with mock.patch("core.day_log_file.os.write", return_value=3):
            handler.handle(_record("login.success user=1", LATE_ON_THE_6TH))

        assert "only 3 of 21 bytes written" in capsys.readouterr().err

    def test_the_next_day_starts_a_new_file_after_a_full_one(self, tmp_path):
        handler = DayFileHandler(str(tmp_path), max_bytes=10)
        try:
            handler.handle(_record("x" * 30, LATE_ON_THE_6TH))
            handler.handle(_record("dropped", LATE_ON_THE_6TH))
            handler.handle(_record("kept", EARLY_ON_THE_7TH))
        finally:
            handler.close()

        assert "dropped" not in (tmp_path / "app_20260406.log").read_text()
        assert (tmp_path / "app_20260407.log").read_text().startswith("kept\n")

    def test_a_directory_it_cannot_write_fails_no_caller_and_is_reported_once_a_day(
        self, tmp_path, capsys
    ):
        handler = DayFileHandler(str(tmp_path / "missing"))
        try:
            handler.handle(_record("first", LATE_ON_THE_6TH))
            handler.handle(_record("second", LATE_ON_THE_6TH))
            assert capsys.readouterr().err.count("--- Logging error ---") == 1

            handler.handle(_record("third", EARLY_ON_THE_7TH))
            assert capsys.readouterr().err.count("--- Logging error ---") == 1
        finally:
            handler.close()


class TestContainerLogging:
    """Which handlers ``config/settings.py`` gives the loggers in a container."""

    def test_production_adds_the_day_file_to_every_logger(self, monkeypatch):
        settings = _production_settings(monkeypatch)

        logging_config = settings["LOGGING"]
        assert logging_config["handlers"]["day_file"]["class"] == (
            "core.day_log_file.DayFileHandler"
        )
        assert (
            logging_config["handlers"]["day_file"]["directory"] == settings["LOG_DIR"]
        )
        assert set(logging_config["handlers"]) == {"console", "day_file"}
        # The worker reports a crashed task on huey's own logger.
        assert "huey" in logging_config["loggers"]
        # Django reports a failed hook after a commit on its own logger.
        assert logging_config["loggers"]["django"]["propagate"] is False
        for name, logger in logging_config["loggers"].items():
            assert logger["handlers"] == ["console", "day_file"], name

    def test_djangos_own_errors_are_not_mailed(self):
        """Django's error mail lists the settings, passwords in URLs included."""
        logger = logging.getLogger("django")

        assert logger.propagate is False
        assert logger.handlers
        assert not any(isinstance(h, AdminEmailHandler) for h in logger.handlers)

    def test_a_dev_container_keeps_stdout_only(self, monkeypatch):
        settings = _production_settings(monkeypatch, DEBUG="True")

        logging_config = settings["LOGGING"]
        assert set(logging_config["handlers"]) == {"console"}
        for name, logger in logging_config["loggers"].items():
            assert logger["handlers"] == ["console"], name
