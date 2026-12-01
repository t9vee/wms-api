import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.utils import timezone
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed

from .models import AuthToken


def hash_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode()).hexdigest()


def issue_token(user):
    """Create a new session token. Returns (raw_key, AuthToken); the raw key is never stored."""
    AuthToken.objects.filter(user=user, expires_at__lte=timezone.now()).delete()
    raw_key = secrets.token_urlsafe(32)
    token = AuthToken.objects.create(
        user=user,
        key_hash=hash_key(raw_key),
        expires_at=timezone.now() + timedelta(hours=settings.TOKEN_TTL_HOURS),
    )
    return raw_key, token


def revoke_tokens(user):
    AuthToken.objects.filter(user=user).delete()


class BearerTokenAuthentication(BaseAuthentication):
    """`Authorization: Bearer <token>`; rejects expired tokens and inactive users."""

    keyword = "Bearer"

    def authenticate(self, request):
        parts = get_authorization_header(request).split()
        if not parts or parts[0].lower() != self.keyword.lower().encode():
            return None
        if len(parts) != 2:
            raise AuthenticationFailed("Invalid Authorization header.")
        try:
            raw_key = parts[1].decode()
        except UnicodeError:
            raise AuthenticationFailed("Invalid token.")

        token = AuthToken.objects.select_related("user").filter(key_hash=hash_key(raw_key)).first()
        if token is None:
            raise AuthenticationFailed("Invalid or expired token.")
        if token.expires_at <= timezone.now():
            token.delete()
            raise AuthenticationFailed("Invalid or expired token.")
        if not token.user.is_active:
            raise AuthenticationFailed("This account has been deactivated.")
        return token.user, token

    def authenticate_header(self, request):
        return self.keyword
