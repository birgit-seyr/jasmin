# A host's user model imports this module while the apps are still loading, so it
# must not import a model.
from django.db import models


class ThemeChoices(models.TextChoices):
    # Follow the device's light or dark setting — the default, until the user
    # picks one of the other two.
    SYSTEM = "system", "System"
    LIGHT = "light", "Light"
    DARK = "dark", "Dark"


class AccountStatus(models.TextChoices):
    """Whether a login may sign in. ``JasminUser.save()`` derives ``is_active``
    from it, so that flag is never set by hand."""

    ACTIVE = "active", "Active"
    # No flow sets it; a stored row in this status stays blocked until the
    # office confirms the linked member.
    PENDING_APPROVAL = "pending_approval", "Pending Admin Approval"
    # Provisioned by an invitation, the office's or the public registration's:
    # blocked until the person accepts it and sets a password.
    PENDING_INVITATION = "pending_invitation", "Pending Invitation"
    # Blocked; reached only by an admin's action.
    INACTIVE = "inactive", "Inactive"


class MembershipStatus(models.TextChoices):
    """Where the office's confirmation of a login's member stands — what the
    member's own pages check after sign-in, apart from the login's status."""

    CONFIRMED = "confirmed", "Confirmed"
    PENDING = "pending", "Pending"
    REJECTED = "rejected", "Rejected"


class EditModeChoices(models.TextChoices):
    INLINE = "inline", "Inline Editing"
    MODAL = "modal", "Modal Editing"
