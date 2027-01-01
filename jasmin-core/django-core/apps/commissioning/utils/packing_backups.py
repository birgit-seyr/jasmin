"""The backup articles planned beside the articles of a packing list."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Hashable, Mapping
from decimal import Decimal
from typing import Any, NamedTuple

from .sort_order import create_share_article_sorter

# What a ``ShareContent.values()`` needs for its backup, besides ``unit``.
BACKUP_COLUMNS = (
    "backup_share_article_id",
    "backup_share_article__name",
    "backup_unit",
    "backup_size",
    "backup_amount",
)

# variation_id -> the amount of each content row that plans the backup
_AmountsByVariation = dict[str, list[Decimal]]

_article_order = create_share_article_sorter()


class BackupArticle(NamedTuple):
    """``_asdict()`` gives the fields of the response."""

    share_article_name: str
    unit: str
    size: str
    share_article_id: str


def backup_order(backup: BackupArticle) -> tuple[Any, ...]:
    """The backup's place among the backups of its row: where its article
    stands on the other lists, two articles of one name by id."""
    return (_article_order(backup._asdict()), backup.share_article_id)


def backup_article(content: Mapping[str, Any]) -> BackupArticle | None:
    """The backup a content row plans.

    None without an amount, too: the planning writes the backup article on
    every size of its row, and an amount of zero means this size gets none.
    """
    if not content["backup_share_article_id"] or not content["backup_amount"]:
        return None
    return BackupArticle(
        share_article_name=content["backup_share_article__name"],
        # A backup without a unit of its own is planned in the article's.
        unit=content["backup_unit"] or content["unit"] or "",
        size=content["backup_size"] or "",
        share_article_id=content["backup_share_article_id"],
    )


class PackingBackups:
    """The backups of a packing matrix, collected from its content rows."""

    def __init__(self) -> None:
        self._contents: Counter[tuple[Hashable, str]] = Counter()
        self._amounts: dict[Hashable, dict[BackupArticle, _AmountsByVariation]] = {}

    def add(
        self, row_key: Hashable, variation_id: str, content: Mapping[str, Any]
    ) -> None:
        if not content["amount"]:
            return
        self._contents[(row_key, variation_id)] += 1
        backup = backup_article(content)
        if backup is None:
            return
        by_variation = self._amounts.setdefault(row_key, {}).setdefault(
            backup, defaultdict(list)
        )
        by_variation[variation_id].append(content["backup_amount"])

    def for_row(
        self, row_key: Hashable, columns: list[tuple[str, list[str]]]
    ) -> list[dict[str, Any]]:
        """The row's backups with their amount per column. A column is given as
        its key and the variations packed into it."""
        backups = self._amounts.get(row_key, {})
        rows = []
        for backup in sorted(backups, key=backup_order):
            by_variation = backups[backup]
            amounts = {
                column_key: self._column_amount(row_key, by_variation, variation_ids)
                for column_key, variation_ids in columns
                if any(variation_id in by_variation for variation_id in variation_ids)
            }
            if amounts:
                rows.append({**backup._asdict(), "amounts": amounts})
        return rows

    def _column_amount(
        self,
        row_key: Hashable,
        by_variation: _AmountsByVariation,
        variation_ids: list[str],
    ) -> float | None:
        """None where the stations of a variation don't all plan the same."""
        total = Decimal("0")
        for variation_id in variation_ids:
            amounts = by_variation.get(variation_id)
            if amounts is None:
                continue
            if (
                len(amounts) < self._contents[(row_key, variation_id)]
                or len(set(amounts)) > 1
            ):
                return None
            total += amounts[0]
        return float(total)
