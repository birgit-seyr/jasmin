from __future__ import annotations

from rest_framework import serializers

from .members_serializer import MemberSerializer


class MemberCreateResponseSerializer(MemberSerializer):
    """Schema-only response of ``MemberViewSet.create``."""

    email_has_login_of_other_member = serializers.BooleanField(
        read_only=True,
        help_text=(
            "True when the member was saved without a login because the one with "
            "its address belongs to another member."
        ),
    )
