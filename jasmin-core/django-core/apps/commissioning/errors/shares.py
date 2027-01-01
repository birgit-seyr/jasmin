"""Errors of shares, forecasts, documentation, purchases, exports and the weekly
share-demand imports."""

from __future__ import annotations

from core.errors import (
    BadRequestError,
    ConflictError,
    NotFoundError,
)

# --------------------------------------------------------------------------- #
# Shares / forecasts                                                          #
# --------------------------------------------------------------------------- #


class ShareArticleNotFound(NotFoundError):
    code = "share_article.not_found"


class ShareArticleNetPriceInUse(ConflictError):
    """A currently valid ``ShareArticleNetPrice`` cannot be deleted while its
    article is in use (offers, member shares, reseller orders, deliveries,
    stock, forecasts) — the same rule its serializer's ``can_be_deleted``
    reports. Future and past prices stay deletable."""

    code = "share_article.net_price_in_use"


class ShareArticleNetPriceEnded(ConflictError):
    """A price whose period has ended can't change once its article is in use:
    the rows of those weeks without a price of their own read it."""

    code = "share_article.net_price_ended"


class ShareArticleFieldLocked(ConflictError):
    """A share article's name, movement unit, bought-in flag and organic status
    can't change once other rows use it: they read these from the article, so
    the documents already made with it would change too."""

    code = "share_article.field_locked"


class ShareArticleAlreadyExists(ConflictError):
    """Another active share article has the same name, ignoring upper and lower
    case, movement unit and bought-in flag. The lists tell articles apart by
    these, so the second one would show as the same article."""

    code = "share_article.already_exists"


class ShareTypeVariationNotFound(NotFoundError):
    code = "share_type_variation.not_found"


class ShareTypeVariationGrossPriceInUse(ConflictError):
    """A ``ShareTypeVariationGrossPrice`` cannot be deleted once any member has
    subscribed to its variation: the price is part of that variation's
    billable history — the same rule its serializer's ``can_be_deleted``
    reports."""

    code = "share_type_variation.gross_price_in_use"


class VirtualComponentNotPhysical(BadRequestError):
    """A variation referenced as a virtual component is itself virtual, not
    physical — only physical variations may be components."""

    code = "virtual_component.not_physical"


class VirtualComponentComposed(ConflictError):
    """A size can't be part of a composed size while a row of its share type
    and size is composed itself in weeks the composed size runs: its part would
    be planned nowhere in those weeks."""

    code = "virtual_component.composed"

    def __init__(self, *, component: str) -> None:
        super().__init__(
            f"Size '{component}' is composed itself in weeks the composed size "
            "runs, so it can't be part of it.",
            details={"component": component},
        )


class ShareTypeVariationPartOfComposedSize(ConflictError):
    """A size that is part of a composed size running at the same time can't
    be composed itself: planning follows a composed size one level deep, so
    its part would be planned nowhere. Take it out of the composed size
    first."""

    code = "share_type_variation.part_of_composed_size"

    def __init__(self, *, composed_sizes: str) -> None:
        super().__init__(
            f"This size is part of {composed_sizes}, so it can't be composed itself.",
            details={"composed_sizes": composed_sizes},
        )


class ShareContentError(BadRequestError):
    code = "share_content.invalid"


class ShareContentAlreadyPlanned(ConflictError):
    """A planning slot asked to be created already has a row for one of its
    shares and stations, or, in the long-term planning, a row in any week of
    the year — planned meanwhile in another tab or by someone else, after the
    page was loaded."""

    code = "share_content.already_planned"


class DefaultShareContentNoRunningWeek(BadRequestError):
    """A long-term plan gives amounts only to sizes that run in none of its
    weeks. A size gets plan rows only for the weeks it runs, so nothing would
    be saved."""

    code = "default_share_content.no_running_week"


class ShareContentNotFound(NotFoundError):
    """No ShareContent rows exist for the requested
    (year, week, share_article, unit, size) planning slot."""

    code = "share_content.not_found"


class WashingAndCleaningMutuallyExclusive(BadRequestError):
    """A planning slot was asked to carry both ``washing`` and ``cleaning``.
    ``ShareContent`` holds at most one of the two
    (``sharecontent_washing_cleaning_mutually_exclusive``), so the pair is
    refused here, naming both fields, rather than by the INSERT."""

    code = "share_content.washing_cleaning_mutually_exclusive"


class InvalidAmount(BadRequestError):
    """A submitted amount could not be parsed as a number. ``field`` names the
    offending key (e.g. a ``day_{day}_variation_{var}`` planning cell or an
    ``amount_{variation}`` default-content cell)."""

    code = "amount.invalid"


class NotEnoughStock(ConflictError):
    code = "stock.insufficient"


class InventoryEntryFinalized(ConflictError):
    """A finalized inventory entry cannot be recounted, edited or deleted.

    The counted amount is what the stock ledger builds on, so changing it under
    a finalized count rewrites history silently. Unfinalize the entry first."""

    code = "stock.inventory_finalized"


class InventoryAlreadyCounted(ConflictError):
    """A bulk count leaves an inventory entry that already carries a physical
    count unchanged; the count has to be cleared first to overwrite it."""

    code = "stock.inventory_already_counted"


class InventoryAlreadyFinalized(ConflictError):
    """A bulk finalize leaves an inventory entry that is already finalized
    unchanged, rather than re-deriving its correction."""

    code = "stock.inventory_already_finalized"


class ForecastNotFound(NotFoundError):
    code = "forecast.not_found"


class ForecastAlreadyPlanned(ConflictError):
    """A forecast copied to the next week is left out when that week already
    has one for the same article, unit and size."""

    code = "forecast.already_planned"


class PlotAlreadyExists(ConflictError):
    """Another active plot has the same name, ignoring upper and lower case:
    forecasts and the harvest lists tell plots apart by name."""

    code = "plot.already_exists"


# --------------------------------------------------------------------------- #
# Documentation / exports                                                     #
# --------------------------------------------------------------------------- #


class InvalidExportDates(BadRequestError):
    code = "export.invalid_dates"


class WasteAlreadyDocumented(BadRequestError):
    """A waste of this article in this unit and size is already documented for
    the day and storage — ``Waste`` holds one row per (year, week, day,
    article, unit, size, storage); the office corrects that row's amount."""

    code = "waste.already_documented"


class HarvestAlreadyDocumented(BadRequestError):
    """A harvest of this article in this unit and size is already documented
    for the day and storage — ``Harvest`` holds one row per (year, week, day,
    article, unit, size, storage); the office corrects that row's amount."""

    code = "harvest.already_documented"


class PurchaseAlreadyDocumented(BadRequestError):
    """A purchase of this article in this unit and size from this seller is
    already documented for the week and storage — ``Purchase`` holds one row
    per (year, week, day, article, unit, size, seller, storage) when it has a
    seller and a day."""

    code = "purchase.already_documented"


class PurchaseWithoutSellerAlreadyDocumented(BadRequestError):
    """A purchase of this article in this unit and size without a seller is
    already documented for the week, day and storage — a missing day counts as
    the same day here."""

    code = "purchase.already_documented_without_seller"


class PurchaseOfArticleNotPurchased(BadRequestError):
    """Only an article marked as purchased (``ShareArticle.is_purchased``) can
    be documented as a purchase."""

    code = "purchase.article_not_purchased"


class DocumentedAmountDiffers(ConflictError):
    """A harvest or purchase asked to be set as expected already has another
    amount, entered by someone else after the page was loaded."""

    code = "documentation.amount_differs"

    def __init__(self, *, article: str) -> None:
        super().__init__(
            f"Another amount is already entered for '{article}'; nothing was "
            "set as expected.",
            details={"article": article},
        )


class DataImportInvalid(BadRequestError):
    """The uploaded CSV cannot be imported as a whole (unknown model,
    undecodable file, wrong extension, missing data row). Per-row failures
    are reported in the import result instead — they don't raise."""

    code = "data_import.invalid"


# The natural keys a data-list import row names its related rows by. Each one
# is raised for one row and comes back as that row's error, with ``field``
# naming the column and ``details`` the value it could not resolve.


class MemberNumberUnknown(BadRequestError):
    """No member carries the row's ``member_number``."""

    code = "member.number_unknown"


class PaymentCycleUnknown(BadRequestError):
    """No payment cycle carries the row's ``payment_cycle`` choice."""

    code = "payment_cycle.unknown"


class ShareTypeNameUnknown(BadRequestError):
    """No share type carries the row's ``share_type`` name."""

    code = "share_type.name_unknown"


class ShareTypeNameAmbiguous(BadRequestError):
    """More than one share type carries the row's ``share_type`` name."""

    code = "share_type.name_ambiguous"


class ShareTypeAdditionalFlagLocked(ConflictError):
    """Whether a share type is an additional share can't change once
    subscriptions hold its sizes, nor may such a size move to a share type on
    the other side: base shares would turn into additional ones, or the other
    way round, and leave additional shares without a base."""

    code = "share_type.additional_flag_locked"


class ShareTypeShareOptionLocked(ConflictError):
    """A share type's share option can't change once share contents are
    planned for its sizes: the planning and the articles are filed under the
    option, so the plan would move to another option's page."""

    code = "share_type.share_option_locked"


class ShareTypeVariationOptinLocked(ConflictError):
    """Whether a size is on-off can't change once it has deliveries: a delivery
    nobody confirmed counts on an ordinary size and not on an on-off one, so
    past ones would drop out of the bill or be added to it."""

    code = "share_type_variation.optin_locked"


class ShareTypeVariationSizeUnknown(BadRequestError):
    """The share type has no variation of the row's ``size`` active on the
    row's start date."""

    code = "share_type_variation.size_unknown"


class ShareTypeVariationSizeAmbiguous(BadRequestError):
    """The share type has more than one variation of the row's ``size`` active
    on the row's start date."""

    code = "share_type_variation.size_ambiguous"


class DeliveryDayNumberUnknown(BadRequestError):
    """No delivery day with the row's ``delivery_day`` number is active on the
    row's start date."""

    code = "delivery_day.number_unknown"


class DeliveryStationDayUnknown(BadRequestError):
    """No station named by the row's ``delivery_station`` is served on its
    delivery day on the row's start date."""

    code = "delivery_station_day.unknown"


class DeliveryStationDayAmbiguous(BadRequestError):
    """More than one station named by the row's ``delivery_station`` is served
    on its delivery day on the row's start date (short names are not unique)."""

    code = "delivery_station_day.ambiguous"


# --------------------------------------------------------------------------- #
# Weekly share-demand imports                                                 #
# --------------------------------------------------------------------------- #


class ShareImportBatchInTerminalStatus(BadRequestError):
    """A share-import batch whose stored status already records what it did to
    the week's demand was asked to run another stage: ``applied`` means its rows
    ARE the live demand, ``superseded`` means a later batch replaced them, or
    the week waits for one because a size or station day of theirs ended. Either way
    the week must not be rewritten from that file again — the office uploads a new
    one. ``details`` carries ``batch_id`` and ``status``."""

    code = "share_import.batch_in_terminal_status"


class ExternalCodeMappingTargetMissing(BadRequestError):
    """An external-code mapping names an ``internal_id`` with no object of its
    kind — a station, share type variation or delivery day. ``details``
    carries the ``kind`` and the ``internal_id``."""

    code = "share_import.mapping_target_missing"


class ShareImportFileAlreadyUsed(ConflictError):
    """The uploaded bytes are the file in force for that week: their batch is
    ``applied``. Handing it back would read as a fresh upload while preview and
    apply both refuse it. A superseded batch's file isn't refused, it starts a
    new batch. ``details`` carries ``batch_id`` and ``status``."""

    code = "share_import.file_already_used"


class ShareImportFileTooLarge(BadRequestError):
    """The uploaded file is larger than the import reads. ``details`` carries
    ``max_megabytes``."""

    code = "share_import.file_too_large"


class ShareImportValidationFailed(BadRequestError):
    """Rows in the uploaded file failed validation, so neither the preview nor
    the apply can build the week's demand from it. The error itself only says
    the file as a whole is unusable — WHICH rows failed and why is carried in
    the batch's ``validation_report``, which the import UI renders as a per-row
    table."""

    code = "share_import.validation_failed"


class ShareImportApplyFailed(BadRequestError):
    """Applying a validated import failed on a low-level parsing or number
    error the row validation let through. The exception is logged on the
    server; its text never reaches the client."""

    code = "share_import.apply_failed"
