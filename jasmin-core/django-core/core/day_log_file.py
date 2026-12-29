"""One log file per UTC day that several processes append to."""

import logging
import os
import time

# backups/backup.sh looks for this line in every finished day.
DAY_FILE_FULL = "day file full: the later lines of this day are in the journal only"


class DayFileHandler(logging.Handler):
    """Appends every record to ``app_<YYYYMMDD>.log`` in ``directory``.

    Each record is one ``write`` on a descriptor opened with ``O_APPEND``, and
    no file is ever renamed or truncated, so the gunicorn workers and huey share
    the day's file. The day in the name is UTC, the clock of the backup
    container that collects the finished days (backups/backup.sh); the
    timestamps inside stay in ``TIME_ZONE``.

    A day's file stops growing at ``max_bytes`` and gets ``DAY_FILE_FULL`` as a
    line of its own: a request nobody signed in for writes lines too, and the
    volume shares its disk with the database. The size is read and the line
    written in two steps, so another process may add lines after the mark.
    """

    def __init__(self, directory: str, max_bytes: int = 200 * 1024 * 1024) -> None:
        super().__init__()
        self.directory = directory
        self.max_bytes = max_bytes
        self._day = ""
        self._descriptor: int | None = None
        self._reported_day = ""

    def emit(self, record: logging.LogRecord) -> None:
        day = time.strftime("%Y%m%d", time.gmtime(record.created))
        try:
            descriptor = self._descriptor_for(day)
            if os.fstat(descriptor).st_size >= self.max_bytes:
                return
            line = f"{self.format(record)}\n".encode("utf-8", "backslashreplace")
            written = os.write(descriptor, line)
            if written < len(line):
                raise OSError(f"only {written} of {len(line)} bytes written")
            # Judged by where this line landed: of processes that reach the
            # limit together, each going by the size it read before, none might
            # see itself crossing it. Exactly one line does.
            end = os.lseek(descriptor, 0, os.SEEK_CUR)
            if end - written < self.max_bytes <= end:
                os.write(descriptor, f"{DAY_FILE_FULL}\n".encode())
        except OSError:
            # Once a day: on an unwritable volume or a full disk every record
            # fails, and a traceback for each would flood the journal.
            if day != self._reported_day:
                self._reported_day = day
                self.handleError(record)
        except Exception:  # noqa: BLE001 - a malformed log call must not fail the request
            self.handleError(record)

    def close(self) -> None:
        self.acquire()
        try:
            self._close_descriptor()
        finally:
            self.release()
        super().close()

    def _descriptor_for(self, day: str) -> int:
        if self._descriptor is None or day != self._day:
            self._close_descriptor()
            self._descriptor = os.open(
                os.path.join(self.directory, f"app_{day}.log"),
                os.O_WRONLY | os.O_APPEND | os.O_CREAT,
                0o640,
            )
            self._day = day
        return self._descriptor

    def _close_descriptor(self) -> None:
        if self._descriptor is not None:
            os.close(self._descriptor)
            self._descriptor = None
