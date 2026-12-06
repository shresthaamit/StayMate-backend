
from django.contrib.auth import get_user_model

from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.authentication import get_authorization_header

from .voice_sessions import (
    verify_voice_session_token,
    VoiceSessionTokenError,
)


class VoiceSessionAuthentication(BaseAuthentication):

    def authenticate(self, request):
        auth = get_authorization_header(request).split()

        if not auth:
            return None

        if auth[0].lower() != b"bearer":
            raise AuthenticationFailed(
                "Bearer token authentication is required."
            )

        if len(auth) != 2:
            raise AuthenticationFailed(
                "Invalid Authorization header."
            )

        try:
            token = auth[1].decode("utf-8")
            payload = verify_voice_session_token(token)

        except (UnicodeDecodeError, VoiceSessionTokenError):
            raise AuthenticationFailed(
                "Invalid or expired voice-session token."
            )

        User = get_user_model()

        try:
            user = User.objects.get(
                pk=payload["user_id"],
                is_active=True,
            )
        except User.DoesNotExist:
            raise AuthenticationFailed(
                "Voice-session user is unavailable."
            )

        return user, payload

    def authenticate_header(self, request):
        return "Bearer"
