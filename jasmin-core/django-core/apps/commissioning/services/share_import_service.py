"""Weekly external-demand import pipeline.

Pipeline stages:

1. ``ingest_upload``  — persist the file + checksum, create a ``ShareImportBatch``.
2. ``parse_and_validate`` — read the CSV, resolve external codes via
   :class:`ExternalCodeMapping`, run per-row validation, fill
   ``validation_report`` with coded :class:`RowError` entries.
   Status -> ``validated`` or ``failed``.
3. ``build_preview`` — diff incoming rows vs. currently applied
   ``ExternalShareDemand`` for the same ``(year, delivery_week)``, each row
   labelled with its variation and station day. Status -> ``preview_ready``.
4. ``apply`` — atomic transaction:
     * mark older applied batches for the same ``(year, week)`` as superseded,
     * upsert the matching ``Share`` rows so the rest of the app finds them,
     * replace ``ExternalShareDemand`` rows for that week,
     * recompute ShareContent theoreticals + movements for every Share
       in the affected week (``recompute_shares``). A re-import that
       changes demand numbers therefore propagates downstream
       automatically — the office never has to remember to click
       "Recompute" after an import.
     * forward-seed the NEXT ISO week with a copy of the applied amounts,
       flagged ``ExternalShareDemand.is_estimate=True``, so a workflow
       running ahead of next week's real upload already has a number to
       plan against. The seed is skipped once an import of next week is
       applied, an empty one included, and is itself replaced when next
       week's file is later applied. Only rows whose variation and station
       day still run next week, and whose share type's delivery cycle
       delivers in it, are copied. "Next week" steps the ISO calendar
       forward 7 days, so the year / 53-week rollover is handled.
   Status -> ``applied``.

A file with only the header row is valid: nothing is delivered that week.

The pipeline is **idempotent**: the file in force for a week is refused at
ingest. Another file, also one replaced earlier, fully replaces the week's
demand inside one transaction.

CSV columns (header row required, case-insensitive; comma- or
semicolon-separated)::

    year, delivery_week, delivery_station_code, delivery_day_code,
    variation_code, quantity, [external_ref], [note]
"""

from __future__ import annotations

import csv
import hashlib
import io
import itertools
import logging
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any, TypedDict

from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone
from isoweek import Week

from apps.shared.iso_week_filters import iso_week_bound
from core.db_locks import acquire_advisory_xact_lock

from ..errors import (
    CommissioningError,
    ShareImportBatchInTerminalStatus,
    ShareImportFileAlreadyUsed,
)
from ..models import (
    DeliveryStationDay,
    ExternalCodeMapping,
    ExternalShareDemand,
    Share,
    ShareImportBatch,
    ShareTypeVariation,
)
from ..models.managers import active_on_date_q
from ..models.mixin import TimeBoundMixin
from ..utils.iso_week_utils import next_iso_week
from ..utils.read_only_week import first_writable_week
from .delivery_cycle import filter_weeks_by_delivery_cycle

logger = logging.getLogger(__name__)

REQUIRED_COLUMNS = {
    "year",
    "delivery_week",
    "delivery_station_code",
    "delivery_day_code",
    "variation_code",
    "quantity",
}

# Where ``csv.DictReader`` parks the cells of a row that is longer than the
# header. Its default would file them under the key ``None``, which is not a
# column name and blows up the row normalisation in ``parse_and_validate``.
_EXTRA_CELLS_KEY = "__extra_cells__"

# How many rows' errors a batch keeps. A file that is wrong in every row would
# store an entry per row; the first ones show what is wrong with it, and
# ``error_count`` still counts them all.
_MAX_STORED_ROW_ERRORS = 500


def _delimiter_of(header_line: str) -> str:
    """The delimiter of a file whose header row is ``header_line``: a
    semicolon when it splits out more of the required columns than a comma
    does — a spreadsheet saved as CSV in German uses ``;`` — else a comma."""

    def required_columns_split_by(delimiter: str) -> int:
        cells = {
            cell.strip().strip('"').strip().lower()
            for cell in header_line.split(delimiter)
        }
        return len(REQUIRED_COLUMNS & cells)

    return (
        ";" if required_columns_split_by(";") > required_columns_split_by(",") else ","
    )


# --- DTOs -------------------------------------------------------------------


class RowError(TypedDict):
    """One reason a row of the file was refused: ``code`` names it for the
    frontend to word, ``params`` holds the values its text needs and
    ``message`` is the English text. ``code`` is None for a reason stored as
    plain text."""

    code: str | None
    params: dict[str, Any]
    message: str


def _row_error(code: str, message: str, /, **params: Any) -> RowError:
    return {"code": code, "params": params, "message": message}


def stored_row_errors(
    report: dict[str, list[RowError | str]],
) -> dict[str, list[RowError]]:
    """A batch's ``validation_report`` as coded row errors. Older batches hold
    plain English strings in place of coded entries; each comes back with no
    code and the string as its message."""

    def coded(entry: RowError | str) -> RowError:
        if isinstance(entry, str):
            return {"code": None, "params": {}, "message": entry}
        return entry

    return {row: [coded(entry) for entry in entries] for row, entries in report.items()}


@dataclass
class ParsedRow:
    row_number: int  # 1-based, matches spreadsheet line excluding header
    year: int
    delivery_week: int
    variation_id: str
    delivery_station_day_id: str
    quantity: int
    external_ref: str | None = None
    note: str | None = None


@dataclass
class ValidationOutcome:
    rows: list[ParsedRow] = field(default_factory=list)
    errors: dict[str, list[RowError]] = field(default_factory=dict)  # {row_no: [...]}

    @property
    def is_ok(self) -> bool:
        return not self.errors


@dataclass
class DiffReport:
    added: list[dict[str, Any]] = field(default_factory=list)
    updated: list[dict[str, Any]] = field(default_factory=list)
    removed: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "added": self.added,
            "updated": self.updated,
            "removed": self.removed,
            "totals": {
                "added": len(self.added),
                "updated": len(self.updated),
                "removed": len(self.removed),
            },
        }


@dataclass(frozen=True)
class _WeekLookups:
    """What a batch's rows resolve against, loaded once per parse."""

    # {kind: {external_code: internal_id}}
    mappings: dict[str, dict[str, str]]
    # {kind: {internal_id: valid in the batch's week}}, for the ids that exist
    targets: dict[str, dict[str, bool]]
    # {(station_id, day_id): station_day_id}, for the station days valid then
    station_day_by_pair: dict[tuple[str, str], str]
    # the batch's week, for the row errors
    year: int
    week: int

    @property
    def week_label(self) -> str:
        return f"week {self.week} of {self.year}"


# --- service ---------------------------------------------------------------


class ShareImportService:
    """Stateless façade. Each method advances one batch by one stage."""

    # A batch in one of these statuses has already had its effect on the week:
    # an ``applied`` batch's rows ARE the live demand, a ``superseded`` one's
    # were replaced by a later batch, or count until the week's next import
    # because a size or station day of theirs ended. Running another stage on
    # either would rewrite the week from a file the office has moved past.
    TERMINAL_STATUSES = frozenset(
        {ShareImportBatch.STATUS_APPLIED, ShareImportBatch.STATUS_SUPERSEDED}
    )

    @staticmethod
    def _lock_week_and_reread_status(batch: ShareImportBatch) -> None:
        """Let one stage at a time work on the batch's week, and see the status
        the stage before it stored: a preview that started before an apply
        committed would otherwise write its own status over ``applied``."""
        acquire_advisory_xact_lock(f"share_import:{batch.year}:{batch.delivery_week}")
        batch.refresh_from_db(fields=["status"])

    @classmethod
    def _lock_undecided_batch(cls, batch: ShareImportBatch) -> None:
        cls._lock_week_and_reread_status(batch)
        cls.assert_batch_not_terminal(batch)

    @classmethod
    def assert_batch_not_terminal(cls, batch: ShareImportBatch) -> None:
        """Refuse a stage that would re-decide an already-decided batch."""
        if batch.status in cls.TERMINAL_STATUSES:
            raise ShareImportBatchInTerminalStatus(
                f"Import batch {batch.id} is {batch.status} and cannot be "
                "validated, previewed or applied again. Upload a new file "
                "to change this week's demand.",
                details={"batch_id": batch.id, "status": batch.status},
            )

    @classmethod
    def assert_file_not_already_used(cls, batch: ShareImportBatch) -> None:
        """Refuse an upload of the file in force for its week."""
        if batch.status in cls.TERMINAL_STATUSES:
            raise ShareImportFileAlreadyUsed(
                f"This file was already imported for {batch.year} week "
                f"{batch.delivery_week} and is {batch.status}. Upload a changed "
                "or newly exported file to correct the week.",
                details={"batch_id": batch.id, "status": batch.status},
            )

    # ---- 1. ingest --------------------------------------------------------

    @classmethod
    def ingest_upload(
        cls,
        *,
        file_bytes: bytes,
        original_filename: str,
        year: int,
        delivery_week: int,
        uploaded_by,
    ) -> ShareImportBatch:
        with transaction.atomic():
            # First, so that the second of two uploads of one file finds the
            # first one's batch, and before the recompute's locks, as in ``apply``.
            acquire_advisory_xact_lock(f"share_import:{year}:{delivery_week}")
            # Here rather than in ``apply``: a host application uploads each
            # week's file on every sync, and an unchanged one is refused below
            # without reaching ``apply``.
            cls._drop_estimates_of_imported_weeks()

            checksum = hashlib.sha256(file_bytes).hexdigest()

            # A replaced file may come back, as when a change is undone: it
            # becomes a batch of its own, and the superseded one stays as history.
            existing = (
                ShareImportBatch.objects.filter(
                    year=year, delivery_week=delivery_week, file_checksum=checksum
                )
                .exclude(status=ShareImportBatch.STATUS_SUPERSEDED)
                .first()
            )
            if existing is None:
                batch = ShareImportBatch(
                    year=year,
                    delivery_week=delivery_week,
                    file_checksum=checksum,
                    original_filename=original_filename,
                    created_by=uploaded_by,
                    status=ShareImportBatch.STATUS_UPLOADED,
                )
                batch.file.save(original_filename, ContentFile(file_bytes), save=False)
                batch.save()
                return batch

        # Idempotent: the same bytes for the same week are the same batch. Once
        # that batch is applied, though, handing it back reads as a fresh upload
        # while every later stage refuses it — a green toast in front of a dead
        # Apply button. Say so instead, and outside the block: raised in it, the
        # refusal would bring the dropped estimates back.
        cls.assert_file_not_already_used(existing)
        return existing

    # ---- 2. parse + validate ---------------------------------------------

    @classmethod
    @transaction.atomic
    def parse_and_validate(cls, batch: ShareImportBatch) -> ValidationOutcome:
        # The stored status decides, before anything re-reads the file: this
        # method overwrites ``status`` with validated/failed, so a terminal batch
        # allowed through here would come out re-appliable and the later
        # ``apply`` guard would see the fresh status instead of the stored one.
        cls._lock_undecided_batch(batch)

        outcome = ValidationOutcome()

        # Malformed file → single top-level error. Catch the realistic
        # file/parse exception families and surface as a single "file"
        # error. Anything outside this set (programmer bug, OOM, etc.)
        # propagates so it's visible.
        try:
            header, raw_rows = cls._read_file(batch)
        except (
            csv.Error,
            UnicodeDecodeError,
            OSError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            IndexError,
        ) as exc:
            outcome.errors["file"] = [
                _row_error(
                    "unreadable_file", f"Could not parse file: {exc}", reason=str(exc)
                )
            ]
            cls._persist_validation(batch, outcome, ok=False)
            return outcome

        # Checked on the header itself, not row by row: a wrong file without
        # rows would otherwise pass as a week without deliveries.
        missing = REQUIRED_COLUMNS - {column.strip().lower() for column in header}
        if missing:
            outcome.errors["file"] = [
                _row_error(
                    "missing_columns",
                    f"Missing columns: {sorted(missing)}",
                    columns=", ".join(sorted(missing)),
                )
            ]
            cls._persist_validation(batch, outcome, ok=False)
            return outcome

        lookups = cls._week_lookups(batch)

        for line_no, raw in enumerate(raw_rows, start=1):
            extra_cells = raw.pop(_EXTRA_CELLS_KEY, None)
            # A data line that merely ends in a separator parks one BLANK cell
            # here while the named columns all parsed — that is padding, not a
            # ragged row, and rejecting it would fail a whole file line by line.
            surplus = [cell for cell in (extra_cells or []) if (cell or "").strip()]
            if surplus:
                # More cells than the header has columns: the surplus has no
                # field name, so the row cannot be read. Report it and move on.
                outcome.errors[str(line_no)] = [
                    _row_error(
                        "extra_cells",
                        f"row has more cells than the header ({len(surplus)} "
                        "extra) — check for a stray or unquoted separator",
                        count=len(surplus),
                    )
                ]
                continue

            row_errors: list[RowError] = []
            data = {k.strip().lower(): (v or "").strip() for k, v in raw.items()}

            # Numeric fields.
            try:
                year_val = int(data["year"])
                week_val = int(data["delivery_week"])
                qty = int(data["quantity"])
            except ValueError:
                row_errors.append(
                    _row_error(
                        "not_whole_numbers",
                        "year/delivery_week/quantity must be integers",
                    )
                )
                outcome.errors[str(line_no)] = row_errors
                continue

            if qty < 0:
                row_errors.append(
                    _row_error(
                        "negative_quantity", "quantity must be >= 0", quantity=qty
                    )
                )
            if year_val != batch.year or week_val != batch.delivery_week:
                row_errors.append(
                    _row_error(
                        "week_mismatch",
                        f"row year/week ({year_val}/{week_val}) does not match "
                        f"batch ({batch.year}/{batch.delivery_week})",
                        row_year=year_val,
                        row_week=week_val,
                        year=batch.year,
                        week=batch.delivery_week,
                    )
                )

            resolved: dict[str, str | None] = {}
            for kind, column in (
                ("variation", "variation_code"),
                ("station", "delivery_station_code"),
                ("day", "delivery_day_code"),
            ):
                resolved[kind], error = cls._resolve_code(
                    kind, column, data[column], lookups
                )
                if error:
                    row_errors.append(error)
            variation_id = resolved["variation"]
            station_id = resolved["station"]
            day_id = resolved["day"]

            station_day_id: str | None = None
            if station_id and day_id:
                station_day_id = lookups.station_day_by_pair.get((station_id, day_id))
                if station_day_id is None:
                    row_errors.append(
                        _row_error(
                            "no_station_day",
                            "no DeliveryStationDay links the given station and day "
                            f"in {lookups.week_label}",
                            station_code=data["delivery_station_code"],
                            day_code=data["delivery_day_code"],
                            year=lookups.year,
                            week=lookups.week,
                        )
                    )

            if row_errors:
                outcome.errors[str(line_no)] = row_errors
                continue

            outcome.rows.append(
                ParsedRow(
                    row_number=line_no,
                    year=year_val,
                    delivery_week=week_val,
                    variation_id=variation_id,
                    delivery_station_day_id=station_day_id,
                    quantity=qty,
                    external_ref=data.get("external_ref") or None,
                    note=data.get("note") or None,
                )
            )

        # Catch duplicates *within* the file (same key listed twice).
        seen: dict[tuple[str, str], int] = {}
        for row in outcome.rows:
            key = (row.variation_id, row.delivery_station_day_id)
            if key in seen:
                outcome.errors.setdefault(str(row.row_number), []).append(
                    _row_error(
                        "duplicate_row",
                        f"duplicate of row {seen[key]} "
                        "(same variation + station-day in this file)",
                        row=seen[key],
                    )
                )
            else:
                seen[key] = row.row_number

        cls._persist_validation(batch, outcome, ok=outcome.is_ok)
        return outcome

    # ---- 3. preview / diff ----------------------------------------------

    @classmethod
    @transaction.atomic
    def build_preview(
        cls, batch: ShareImportBatch, parsed_rows: Iterable[ParsedRow]
    ) -> DiffReport:
        cls._lock_undecided_batch(batch)
        incoming = {(r.variation_id, r.delivery_station_day_id): r for r in parsed_rows}

        existing = {
            (e.share_type_variation_id, e.delivery_station_day_id): e
            for e in ExternalShareDemand.objects.filter(
                year=batch.year, delivery_week=batch.delivery_week
            )
        }

        diff = DiffReport()
        for key, row in incoming.items():
            if key not in existing:
                diff.added.append(
                    {
                        "variation_id": row.variation_id,
                        "delivery_station_day_id": row.delivery_station_day_id,
                        "quantity": row.quantity,
                    }
                )
            elif existing[key].quantity != row.quantity:
                diff.updated.append(
                    {
                        "variation_id": row.variation_id,
                        "delivery_station_day_id": row.delivery_station_day_id,
                        "old_quantity": existing[key].quantity,
                        "new_quantity": row.quantity,
                    }
                )

        for key, ext in existing.items():
            if key not in incoming:
                diff.removed.append(
                    {
                        "variation_id": ext.share_type_variation_id,
                        "delivery_station_day_id": ext.delivery_station_day_id,
                        "quantity": ext.quantity,
                    }
                )

        cls._label_diff_rows([*diff.added, *diff.updated, *diff.removed])
        batch.diff_report = diff.as_dict()
        batch.status = ShareImportBatch.STATUS_PREVIEW_READY
        batch.save(update_fields=["diff_report", "status"])
        return diff

    @staticmethod
    def _label_diff_rows(rows: list[dict[str, Any]]) -> None:
        """Name each diff row's variation as the rest of the app does —
        "<share type> <size>" — and give it its station day's station name and
        weekday number, which the page turns into "<day> - <station>" in the
        reader's language. One query per kind for the whole diff."""
        variations = ShareTypeVariation.objects.filter(
            pk__in={row["variation_id"] for row in rows}
        ).select_related("share_type")
        variation_labels = {
            variation.pk: f"{variation.share_type.name} {variation.size_label}"
            for variation in variations
        }
        station_days = DeliveryStationDay.objects.filter(
            pk__in={row["delivery_station_day_id"] for row in rows}
        ).select_related("delivery_station__contact", "delivery_day")
        station_day_parts = {
            station_day.pk: (
                station_day.delivery_station.short_name
                or str(station_day.delivery_station),
                station_day.delivery_day.day_number,
            )
            for station_day in station_days
        }
        for row in rows:
            row["variation_label"] = variation_labels.get(
                row["variation_id"], row["variation_id"]
            )
            parts = station_day_parts.get(row["delivery_station_day_id"])
            if parts is not None:
                row["station_name"], row["delivery_day_number"] = parts

    # ---- 4. apply --------------------------------------------------------

    @classmethod
    @transaction.atomic
    def apply(
        cls,
        batch: ShareImportBatch,
        parsed_rows: Iterable[ParsedRow],
        *,
        applied_by,
    ) -> ShareImportBatch:
        cls._lock_week_and_reread_status(batch)
        # The seed below replaces the next week's demand, so that week is locked
        # too: after the own one, the order in which every apply takes the two.
        next_year, next_week = next_iso_week(batch.year, batch.delivery_week)
        acquire_advisory_xact_lock(f"share_import:{next_year}:{next_week}")
        if batch.status not in {
            ShareImportBatch.STATUS_PREVIEW_READY,
            ShareImportBatch.STATUS_VALIDATED,
        }:
            raise CommissioningError(
                f"Batch {batch.id} is in status {batch.status}, "
                "cannot apply (need preview_ready or validated).",
                code="share_import.invalid_status",
                details={"batch_id": batch.id, "status": batch.status},
            )

        rows = list(parsed_rows)

        # Mark all previously applied batches for the same week as superseded.
        ShareImportBatch.objects.filter(
            year=batch.year,
            delivery_week=batch.delivery_week,
            status=ShareImportBatch.STATUS_APPLIED,
        ).exclude(pk=batch.pk).update(status=ShareImportBatch.STATUS_SUPERSEDED)

        # The selected week is the real, confirmed upload.
        cls._replace_week_demand(
            batch=batch,
            year=batch.year,
            week=batch.delivery_week,
            rows=rows,
            is_estimate=False,
        )

        batch.status = ShareImportBatch.STATUS_APPLIED
        batch.applied_at = timezone.now()
        batch.applied_by = applied_by
        batch.save(update_fields=["status", "applied_at", "applied_by"])

        # Forward-seed the NEXT week with a copy of these amounts as an estimate,
        # so a workflow that runs ahead of next week's real upload already has a
        # number to plan against. The real upload, when it lands, replaces the
        # estimate (apply() is a full-week delete-then-insert). Same atomic block.
        weeks = [(batch.year, batch.delivery_week)]
        if cls._seed_next_week_estimate(batch=batch, rows=rows):
            weeks.append((next_year, next_week))
        cls._recompute_weeks(weeks, batch=batch)
        return batch

    # ---- helpers ---------------------------------------------------------

    @classmethod
    def _replace_week_demand(
        cls,
        *,
        batch: ShareImportBatch,
        year: int,
        week: int,
        rows: list[ParsedRow],
        is_estimate: bool,
    ) -> None:
        """Atomically replace the entire demand for one ``(year, week)``.

        Full delete-then-insert (no per-row merge): any station-day /
        variation absent from ``rows`` is dropped. ``rows`` carry their own
        ``year`` / ``delivery_week``; pass ones already stamped to the
        target week. ``batch`` owns the created rows (the FK is non-null).
        """
        # Ensure a Share row exists for every (week, day, variation) pair
        # touched — downstream services (forecast/packing/recompute) need it.
        cls._ensure_shares(year=year, week=week, rows=rows)

        ExternalShareDemand.objects.filter(year=year, delivery_week=week).delete()
        ExternalShareDemand.objects.bulk_create(
            [
                ExternalShareDemand(
                    batch=batch,
                    year=r.year,
                    delivery_week=r.delivery_week,
                    delivery_station_day_id=r.delivery_station_day_id,
                    share_type_variation_id=r.variation_id,
                    quantity=r.quantity,
                    external_ref=r.external_ref,
                    note=r.note,
                    is_estimate=is_estimate,
                )
                for r in rows
            ]
        )

    @staticmethod
    def _recompute_weeks(
        weeks: list[tuple[int, int]], *, batch: ShareImportBatch | None = None
    ) -> None:
        """Propagate the new demand of the ``(year, week)`` pairs into every
        downstream ShareContent / theoretical / movement.

        Without this, a re-import that corrected wrong quantities would
        silently leave the planning view at the OLD numbers.
        ``recompute_shares`` is idempotent and short-circuits on an empty id
        set, so weeks with no live Shares cost nothing. One call for all the
        weeks, so it takes its locks in a single sorted pass. Called inside the
        caller's ``@transaction.atomic`` so a recompute failure rolls the whole
        change back rather than leaving demand changed but planning not.
        """
        from .recompute import recompute_shares

        if not weeks:
            return
        in_weeks = Q()
        for year, week in weeks:
            in_weeks |= Q(year=year, delivery_week=week)
        share_ids = list(Share.objects.filter(in_weeks).values_list("id", flat=True))
        logger.info(
            "share_import.apply.recompute batch=%s weeks=%s shares=%s",
            batch.pk if batch else None,
            weeks,
            len(share_ids),
        )
        recompute_shares(share_ids)

    @classmethod
    def _seed_next_week_estimate(
        cls, *, batch: ShareImportBatch, rows: list[ParsedRow]
    ) -> bool:
        """Seed the next ISO week with an estimate copy of ``rows``.

        Skips entirely when an import of next week is applied — a correction
        of this week must never clobber what that import says, also when it has
        no rows because nothing is delivered then. Otherwise a prior estimate
        is replaced with the fresh copy; ``True`` then, for the caller's recompute.
        """
        next_year, next_week = next_iso_week(batch.year, batch.delivery_week)

        if ShareImportBatch.objects.filter(
            year=next_year,
            delivery_week=next_week,
            status=ShareImportBatch.STATUS_APPLIED,
        ).exists():
            logger.info(
                "share_import.seed.skip batch=%s next_year=%s next_week=%s "
                "reason=next_week_imported",
                batch.pk,
                next_year,
                next_week,
            )
            return False

        # Only the versions still running next week: copying a variation or
        # station-day replaced from next week on would put the estimate on the
        # closed version. Next week's real upload brings those rows on the new.
        # And only the share types delivered next week: a share every other
        # week has no share in the week after its delivery.
        next_monday = Week(next_year, next_week).monday()
        running_variations = {
            variation_id
            for variation_id, delivery_cycle in ShareTypeVariation.objects.filter(
                active_on_date_q(next_monday),
                pk__in={row.variation_id for row in rows},
            ).values_list("pk", "share_type__delivery_cycle")
            if filter_weeks_by_delivery_cycle([(next_year, next_week)], delivery_cycle)
        }
        running_station_days = set(
            DeliveryStationDay.objects.filter(
                active_on_date_q(next_monday),
                pk__in={row.delivery_station_day_id for row in rows},
            ).values_list("pk", flat=True)
        )
        next_rows = [
            replace(row, year=next_year, delivery_week=next_week)
            for row in rows
            if row.variation_id in running_variations
            and row.delivery_station_day_id in running_station_days
        ]
        if len(next_rows) < len(rows):
            logger.info(
                "share_import.seed.left_out batch=%s next_year=%s next_week=%s "
                "rows=%s reason=version_ends_or_not_delivered",
                batch.pk,
                next_year,
                next_week,
                len(rows) - len(next_rows),
            )
        cls._replace_week_demand(
            batch=batch,
            year=next_year,
            week=next_week,
            rows=next_rows,
            is_estimate=True,
        )
        logger.info(
            "share_import.seed.applied batch=%s next_year=%s next_week=%s rows=%s",
            batch.pk,
            next_year,
            next_week,
            len(next_rows),
        )
        return True

    @classmethod
    @transaction.atomic
    def _drop_estimates_of_imported_weeks(cls) -> None:
        """An estimate stands in for a week until that week's own import is
        applied. One lying in an imported week is demand nobody delivers: it
        goes, and the week's shares are recomputed. A read-only week keeps its
        figures."""
        first_week = first_writable_week()
        outdated = ExternalShareDemand.objects.filter(
            iso_week_bound((first_week.year, first_week.week), "gte"),
            Exists(
                ShareImportBatch.objects.filter(
                    year=OuterRef("year"),
                    delivery_week=OuterRef("delivery_week"),
                    status=ShareImportBatch.STATUS_APPLIED,
                )
            ),
            is_estimate=True,
        )
        weeks = list(outdated.values_list("year", "delivery_week").distinct())
        for year, week in weeks:
            outdated.filter(year=year, delivery_week=week).delete()
            logger.info("share_import.estimate.dropped year=%s week=%s", year, week)
        cls._recompute_weeks(weeks)

    @staticmethod
    def _read_file(batch: ShareImportBatch) -> tuple[list[str], list[dict[str, str]]]:
        """The uploaded file's header and its rows as dicts. CSV only for now;
        extend with openpyxl for .xlsx as needed. The columns may be
        separated by commas or semicolons; the header row tells which."""
        with batch.file.open("rb") as fh:
            text = io.TextIOWrapper(fh, encoding="utf-8-sig", newline="")
            header = text.readline()
            reader = csv.DictReader(
                itertools.chain([header], text),
                delimiter=_delimiter_of(header),
                restkey=_EXTRA_CELLS_KEY,
            )
            return list(reader.fieldnames or []), list(reader)

    @classmethod
    def _week_lookups(cls, batch: ShareImportBatch) -> _WeekLookups:
        """The mappings and station days, as they stand in the batch's week.

        The week is read by its Monday: validity windows are whole ISO weeks,
        so a variation, day or station day valid on the Monday is the version
        that runs all week. A mapping whose object is gone (or whose id was
        mistyped before the mapping API checked it), or still points at a
        variation or day replaced before this week, fails its rows naming the
        mapping, not as a missing station-day link. The station days come in
        one query rather than one per CSV line — parse runs at upload, preview
        AND apply — and a week has at most one per station and day, as
        Postgres keeps their periods from overlapping."""
        week_monday = Week(batch.year, batch.delivery_week).monday()
        mappings = cls._load_mappings()
        station_days = DeliveryStationDay.objects.filter(
            active_on_date_q(week_monday)
        ).values_list("id", "delivery_station_id", "delivery_day_id")
        return _WeekLookups(
            mappings=mappings,
            targets=cls._mapping_targets(mappings, week_monday),
            station_day_by_pair={
                (station_id, day_id): station_day_id
                for station_day_id, station_id, day_id in station_days
            },
            year=batch.year,
            week=batch.delivery_week,
        )

    @staticmethod
    def _mapping_targets(
        mappings: dict[str, dict[str, str]], on_date: date
    ) -> dict[str, dict[str, bool]]:
        """Of the ids the mappings point at, those that exist — per kind —
        each with whether it is valid on ``on_date``. A kind without validity
        dates (stations) is valid whenever it exists."""
        targets: dict[str, dict[str, bool]] = {}
        for kind, internal_ids in mappings.items():
            model = ExternalCodeMapping.target_model(kind)
            pointed_at = model._default_manager.filter(
                pk__in=set(internal_ids.values())
            )
            existing = {str(pk) for pk in pointed_at.values_list("pk", flat=True)}
            valid = (
                {
                    str(pk)
                    for pk in pointed_at.filter(active_on_date_q(on_date)).values_list(
                        "pk", flat=True
                    )
                }
                if issubclass(model, TimeBoundMixin)
                else existing
            )
            targets[kind] = {pk: pk in valid for pk in existing}
        return targets

    @staticmethod
    def _resolve_code(
        kind: str, column: str, code: str, lookups: _WeekLookups
    ) -> tuple[str | None, RowError | None]:
        """``(internal_id, None)`` for a code the ``kind`` mappings resolve to
        an object valid in the batch's week, else ``(None, why)``."""
        internal_id = lookups.mappings[kind].get(code)
        if internal_id is None:
            return None, _row_error(
                "unknown_code",
                f"unknown {column}: {code!r}",
                column=column,
                code=code,
            )
        valid = lookups.targets[kind].get(internal_id)
        if valid is None:
            return None, _row_error(
                "mapping_target_missing",
                f"{column} {code!r} is mapped to {internal_id!r}, but no "
                f"{kind} has that id — correct the mapping",
                column=column,
                code=code,
                internal_id=internal_id,
            )
        if not valid:
            return None, _row_error(
                "mapping_target_not_running",
                f"{column} {code!r} is mapped to {internal_id!r}, which isn't "
                f"valid in {lookups.week_label} — point the mapping at the "
                f"{kind} valid then",
                column=column,
                code=code,
                internal_id=internal_id,
                year=lookups.year,
                week=lookups.week,
            )
        return internal_id, None

    @staticmethod
    def _load_mappings() -> dict[str, dict[str, str]]:
        out: dict[str, dict[str, str]] = {
            "variation": {},
            "station": {},
            "day": {},
        }
        for m in ExternalCodeMapping.objects.all():
            out[m.kind][m.external_code] = m.internal_id
        return out

    @staticmethod
    def _persist_validation(
        batch: ShareImportBatch, outcome: ValidationOutcome, *, ok: bool
    ) -> None:
        batch.row_count = len(outcome.rows) + len(outcome.errors)
        batch.error_count = len(outcome.errors)
        batch.validation_report = dict(
            itertools.islice(outcome.errors.items(), _MAX_STORED_ROW_ERRORS)
        )
        batch.status = (
            ShareImportBatch.STATUS_VALIDATED if ok else ShareImportBatch.STATUS_FAILED
        )
        batch.save(
            update_fields=[
                "row_count",
                "error_count",
                "validation_report",
                "status",
            ]
        )

    @staticmethod
    def _ensure_shares(*, year: int, week: int, rows: list[ParsedRow]) -> None:
        """``Share`` is the per-week, per-day, per-variation anchor used by
        forecasting/packing/etc. Make sure one exists for each touched
        combination in ``(year, week)``.

        ``Share.delivery_day`` is a ``SharesDeliveryDay`` and we resolve it
        from the ``DeliveryStationDay``'s ``delivery_day``.
        """
        # Map station_day -> shares_delivery_day in one query.
        share_delivery_to_day: dict[str, str] = dict(
            DeliveryStationDay.objects.filter(
                id__in={r.delivery_station_day_id for r in rows}
            ).values_list("id", "delivery_day_id")
        )

        wanted = {
            (share_delivery_to_day[r.delivery_station_day_id], r.variation_id)
            for r in rows
        }

        existing = set(
            Share.objects.filter(
                year=year,
                delivery_week=week,
            ).values_list("delivery_day_id", "share_type_variation_id")
        )

        to_create = [
            Share(
                year=year,
                delivery_week=week,
                delivery_day_id=day_id,
                share_type_variation_id=var_id,
            )
            for (day_id, var_id) in wanted - existing
        ]
        # Use save() (not bulk_create) so the ``delivery_day`` defaults in
        # ``Share.save`` populate harvest/pack/wash/clean days.
        for share in to_create:
            share.save()
