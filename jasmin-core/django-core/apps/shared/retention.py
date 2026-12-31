"""How long the platform keeps each kind of record.

The windows are independent of each other. Two that happen to be equal
today are a coincidence, not a shared policy, so changing one does not
imply changing the others — the one deliberate coupling is stated where
it applies.
"""

import datetime

from django.utils import timezone

# Commercial, tax or cooperative law — ten years from the legal exit date is
# the statutory floor. We treat that floor as both the soonest a member
# CAN be anonymised and the SLA: once 10 years elapse, the platform
# erases unless an explicit retention block still applies (open
# CoopShare, open invoice, etc. — those are picked up by
# ``GDPRService.check_retention_blocks``).
EX_MEMBER_RETENTION_YEARS = 10

# Rejected applicants, and trial members who never joined, once their trial is
# over: long enough for a question about the decision. Whoever was charged for
# something keeps the ten years above.
APPLICANT_RETENTION_MONTHS = 6

# HGB §257 (1, 4) / AO §147 (1, 3) — invoices and the records behind them:
# ten years from the end of the calendar year of a reseller's last order,
# delivery note or invoice, or of the farm's last purchase from it. After that
# the reseller's personal data goes.
RESELLER_RETENTION_YEARS = 10

# The files of accounting documents, which hold names, addresses and IBANs in
# clear text: a billing run's SEPA file, and the PDF and XML of a reseller's
# invoices and delivery notes. From the end of the calendar year; the rows stay.
ACCOUNTING_FILE_RETENTION_YEARS = 10

# Abandoned share-import batches, i.e. the FAILED / PREVIEW_READY rows an
# upload-and-preview cycle leaves behind. APPLIED rows are never swept:
# they are the audit trail of which membership changes actually happened.
IMPORT_BATCH_RETENTION_DAYS = 90

# HGB §257 (4) / AO §147 (3) — commercial letters sent, here the PDFs of the
# offer emails: six years from the end of the calendar year they went out in.
OFFER_PDF_RETENTION_YEARS = 6

# An offer PDF uploaded for an email that then didn't go out. Every attempt
# uploads a new one, so it is of no use after the week it was made in.
UNSENT_OFFER_PDF_RETENTION_DAYS = 7

# ``EmailLog`` and terminal ``BackgroundJob`` rows share one window on
# purpose. A bulk send leaves a BackgroundJob whose ``result`` JSON holds
# the same per-recipient names and outcomes as the EmailLog rows it sent,
# so letting the jobs outlive the log would keep that data past its
# window. 90 days is long enough to answer "did this member get the
# invoice?", short enough not to bloat either per-tenant table.
NOTIFICATION_LOG_RETENTION_DAYS = 90

# A pending or failed ``EmailLog`` row outlives that window, as someone may
# still be looking into it, but nothing ever marks one resolved: after a year
# its recipient and subject go too.
UNRESOLVED_NOTIFICATION_LOG_RETENTION_DAYS = 365

# Resolved and closed support tickets, half a year after the last activity:
# their free text can name members, and an erasure doesn't reach it.
SUPPORT_TICKET_RETENTION_DAYS = 180

# A ticket nobody closed goes too, a year after the last activity.
UNRESOLVED_SUPPORT_TICKET_RETENTION_DAYS = 365

# A failed sign-in's row (address, client IP, browser) counts toward a lockout
# for an hour. A week leaves the operator time to look at the rows behind a
# burst alert; the security log keeps the event itself.
SIGN_IN_FAILURE_RETENTION_DAYS = 7

# Art. 17 requests that ended without an erasure (rejected, cancelled or never
# confirmed): as long as someone may still complain about the decision. The
# executed ones stay, as the proof of the erasure.
DELETION_REQUEST_RETENTION_YEARS = 3

# The IP addresses on those requests: long enough to look into an abuse of the
# deletion endpoints.
DELETION_REQUEST_IP_RETENTION_DAYS = 90


def end_of_year_cutoff(years: int) -> datetime.date:
    """The latest day whose retention of ``years`` years, counted from the end
    of its calendar year, is over."""
    return datetime.date(timezone.localdate().year - years - 1, 12, 31)
