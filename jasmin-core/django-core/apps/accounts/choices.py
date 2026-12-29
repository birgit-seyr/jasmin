# A host's user model imports this module while the apps are still loading, so it
# must not import a model.
from django.db import models


class ThemeChoices(models.TextChoices):
    # Follow the device's light or dark setting — the default, until the user
    # picks one of the other two.
    SYSTEM = "system", "System"
    LIGHT = "light", "Light"
    DARK = "dark", "Dark"


class MembershipStatus(models.TextChoices):
    """Where the office's confirmation of a login's member stands — what the
    member's own pages check after sign-in, apart from the login's status."""

    CONFIRMED = "confirmed", "Confirmed"
    PENDING = "pending", "Pending"
    REJECTED = "rejected", "Rejected"


class EditModeChoices(models.TextChoices):
    INLINE = "inline", "Inline Editing"
    MODAL = "modal", "Modal Editing"
