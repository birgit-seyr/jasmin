"""Masking helpers for sensitive PII (IBAN, account-holder name).

The display helpers are used by office/admin serializers that must show
*enough* of a value for a human to recognize it (the last 4 of an IBAN)
without echoing the full decrypted secret on every bulk read. Column
encryption-at-rest protects the database; these helpers stop the API boundary
from undoing that for casual reads. Full values are accepted only on WRITE
(``write_only`` fields) or revealed through a dedicated, step-up-gated surface.

``mask_for_audit_log`` is the opposite case: audit-log diffs are kept
indefinitely and nobody needs to recognize a value there, so it keeps nothing.

These are standalone, domain-free utilities — safe to import from any app
(including ``apps/commissioning``).
"""

from __future__ import annotations

# • — never appears in a real IBAN or a name, so the masked output is also
# unambiguously NOT a value anyone should try to write back.
_BULLET = "•"

# What a masked value is stored as in the audit log: a constant, so neither the
# value nor its length is recorded.
AUDIT_LOG_MASK = "********"


def mask_for_audit_log(value: str) -> str:
    """django-auditlog's mask callable, set in ``AUDITLOG_MASK_CALLABLE`` and on
    the commissioning registrations, which a host application loads without that
    setting.

    auditlog hands over the string form of the old and the new value, so an
    empty field arrives as ``"None"`` or ``""``. That stays as it is: an empty
    field reveals nothing. Every other value is replaced whole.
    """
    if value in ("", "None"):
        return value
    return AUDIT_LOG_MASK


def mask_iban(value: str | None) -> str:
    """Return a recognizable-but-masked IBAN: country code + last 4.

    ``"DE89370400440532013000"`` -> ``"DE •••• 3000"``. Empty / ``None``
    yields ``""`` (the absence is itself the signal). Whitespace in the
    stored value is ignored.
    """
    if not value:
        return ""
    compact = value.replace(" ", "")
    if len(compact) <= 4:
        return _BULLET * len(compact)
    return f"{compact[:2]} {_BULLET * 4} {compact[-4:]}"


def mask_account_holder(value: str | None) -> str:
    """Mask a person/company name, keeping the first letter of each token.

    ``"Ada Lovelace"`` -> ``"A•• L•••••••"``. Empty / ``None`` yields ``""``.
    """
    if not value:
        return ""
    masked_tokens = [
        token if len(token) <= 1 else token[0] + _BULLET * (len(token) - 1)
        for token in value.split()
    ]
    return " ".join(masked_tokens)


# Shared getters for a serializer's masked SEPA display fields.
#
# The consuming serializer declares its own output fields, because the
# declaration site fixes each field's position in the payload; this mixin
# supplies only the method implementations, so the masking contract cannot drift
# between apps::
#
#     class FooSerializer(MaskedIBANFieldMixin, serializers.ModelSerializer):
#         iban_masked = serializers.SerializerMethodField()
#         account_holder_masked = serializers.SerializerMethodField()
#
# No DRF import needed here — the mixin is plain methods, so this module stays
# framework-light.
#
# Deliberately NOT a docstring: drf-spectacular resolves a serializer's schema
# description by walking the MRO for the first non-DRF class docstring, so a
# docstring here would leak into the description of any consuming serializer
# that lacks its own (e.g. BillingProfileSerializer).
class MaskedIBANFieldMixin:
    def get_iban_masked(self, obj) -> str:
        return mask_iban(obj.iban)

    def get_account_holder_masked(self, obj) -> str:
        return mask_account_holder(obj.account_holder)

    # Boolean "is a value stored" companion for the self-service surfaces that
    # never echo the secret at all (not even masked) but still need to tell the
    # form whether a value exists to type-over.
    def get_iban_stored(self, obj) -> bool:
        return bool(obj.iban)
