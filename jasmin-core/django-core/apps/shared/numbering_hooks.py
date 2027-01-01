"""Cross-app view of the numbered documents (commissioning extraction seam).

Whether orders, delivery notes and invoices start their numbers anew each year
are tenant settings (``apps.shared.tenants``), and each is locked once a
document of its kind exists. The documents belong to commissioning, which the
shared layer must not import, so commissioning registers one check per setting
in its ``AppConfig.ready()``. Without commissioning no setting is locked.

Registering a setting again replaces its entry, so it is harmless.
"""

from __future__ import annotations

from collections.abc import Callable

_numbered_documents: dict[str, tuple[str, Callable[[], bool]]] = {}


def register_numbered_documents(
    setting: str, label: str, exist: Callable[[], bool]
) -> None:
    """Lock ``setting`` while ``exist()`` is true. ``label`` names the documents
    in the refusal. Called once per setting from
    ``apps.commissioning.apps.CommissioningConfig.ready()``."""
    _numbered_documents[setting] = (label, exist)


def numbered_documents() -> dict[str, tuple[str, Callable[[], bool]]]:
    """``{setting: (label, exist)}`` of every registered kind of document."""
    return _numbered_documents
