"""``get_or_404`` for the commissioning app; it lives in ``core.lookup``, so
the shared layer and the other apps use the same helper."""

from core.lookup import get_or_404

__all__ = ["get_or_404"]
