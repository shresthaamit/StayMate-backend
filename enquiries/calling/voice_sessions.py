
import uuid

from django.core import signing


# Voice-session tokens expire after 5 minutes.
VOICE_SESSION_TOKEN_MAX_AGE = 300

# Separate signing purpose for StayMate voice sessions.
VOICE_SESSION_TOKEN_SALT = "staymate.voice_session.v1"


class VoiceSessionTokenError(Exception):
    """Raised when a voice-session token is invalid or expired."""


def create_voice_session_token(call):
    """
    Create a short-lived token scoped to one HotelCall
    and its owning traveller.
    """

    payload = {
        "purpose": "voice_session",
        "call_id": call.pk,
        "user_id": call.hotel_match.requirement.user_id,
        "jti": uuid.uuid4().hex,
    }

    return signing.dumps(
        payload,
        salt=VOICE_SESSION_TOKEN_SALT,
        compress=True,
    )


def verify_voice_session_token(token):
    """
    Verify the token signature and five-minute expiry.
    """

    try:
        payload = signing.loads(
            token,
            salt=VOICE_SESSION_TOKEN_SALT,
            max_age=VOICE_SESSION_TOKEN_MAX_AGE,
        )

    except signing.BadSignature as exc:
        raise VoiceSessionTokenError(
            "Invalid or expired voice-session token."
        ) from exc

    if not isinstance(payload, dict):
        raise VoiceSessionTokenError(
            "Invalid token payload."
        )

    if payload.get("purpose") != "voice_session":
        raise VoiceSessionTokenError(
            "Invalid token purpose."
        )

    if not payload.get("call_id") or not payload.get("user_id"):
        raise VoiceSessionTokenError(
            "Incomplete token payload."
        )

    return payload
