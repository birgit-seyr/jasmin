"""Shared infrastructure for the super-admin tenant management API.

The actual endpoints have moved to ``apps.shared.super_admin.viewsets``
(see :class:`TenantManagementViewSet`). This module retains only
:class:`SuperAdminJWTAuthentication` — the JWT auth class that resolves
the ``user_id`` claim against the public-schema ``SuperAdmin`` model.
"""

from __future__ import annotations

from typing import Any

from django.core.exceptions import ObjectDoesNotExist
from django_tenants.utils import schema_context
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.tokens import Token


class SuperAdminJWTAuthentication(JWTAuthentication):
    """JWT auth that fetches super-admin users from the public schema."""

    def get_user(self, validated_token: Token) -> Any:
        # Only a token the super-admin login minted: a tenant token carries a
        # ``tenant_id`` and none of these, and its ``user_id`` names a tenant
        # login, not a super-admin row.
        if (
            validated_token.get("is_super_admin") is not True
            or validated_token.get("schema") != "public"
            or "tenant_id" in validated_token
        ):
            raise AuthenticationFailed("Invalid token or user not found")
        try:
            user_id = validated_token.get("user_id")

            with schema_context("public"):
                from apps.shared.super_admin.models import SuperAdmin

                user = SuperAdmin.objects.get(id=user_id)
        except (ObjectDoesNotExist, ValueError, TypeError) as e:
            # DoesNotExist: missing / None / deleted user_id. ValueError/TypeError:
            # a malformed (but validly-signed) user_id that fails PK coercion.
            # A bare ``except Exception`` here would also swallow programming /
            # infra errors (ImportError, OperationalError, AttributeError) as a
            # 401 — let those surface as 500 instead.
            raise AuthenticationFailed("Invalid token or user not found") from e

        # Mirror the base SimpleJWT ``get_user``, which we fully override:
        # a super-admin deactivated or deleted AFTER login must lose access
        # immediately, not keep full platform reach for the token lifetime.
        if not user.is_active:
            raise AuthenticationFailed("User account is disabled")

        # A password reset from the shell ends every token minted before it,
        # the access and step-up tokens too. ``iat`` is in whole seconds, so a
        # token of the reset's own second counts as earlier: a refresh that
        # rotated just before the stamp must not outlive it.
        revoked_at = user.sessions_revoked_at
        if revoked_at is not None and int(validated_token.get("iat", 0)) <= int(
            revoked_at.timestamp()
        ):
            raise AuthenticationFailed("Session revoked")

        # Derive privilege from the fetched row, not the token claim.
        # ``user`` IS a ``SuperAdmin`` (we loaded it from that table), so the
        # answer is unconditionally True — trusting the claim would let any
        # future non-super-admin token-mint path smuggle the flag in.
        user.is_super_admin = True
        user.user_role = validated_token.get("user_role", None)
        return user
