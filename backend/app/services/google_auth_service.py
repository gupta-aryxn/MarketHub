"""Google Identity Services ID Token verification service."""

import logging
from typing import Any, Optional

from google.auth.exceptions import GoogleAuthError
from google.auth.transport import requests
from google.oauth2 import id_token

from app.core.config import GOOGLE_CLIENT_ID

logger = logging.getLogger(__name__)

# Reusable HTTP request adapter for Google public keys fetching
_request_adapter = requests.Request()


class GoogleAuthVerificationError(Exception):
    """Raised when Google ID token verification fails."""

    def __init__(self, message: str, status_code: int = 401):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def verify_google_id_token(
    token: str,
    client_id: Optional[str] = None,
    request_adapter: Optional[requests.Request] = None,
) -> dict[str, Any]:
    """Verify Google OpenID Connect ID token and extract user claims.

    Args:
        token: Raw ID token JWT string sent from Google Identity Services.
        client_id: Optional client ID override. Defaults to GOOGLE_CLIENT_ID from config.
        request_adapter: Optional requests.Request adapter for testing.

    Returns:
        Dict containing normalized claims:
        - sub: Google unique subject identifier
        - email: Lowercase email address
        - name: User's display name or email prefix
        - picture: Profile picture URL (or None)
        - email_verified: Boolean indicating if email is verified by Google

    Raises:
        GoogleAuthVerificationError: If token is invalid, expired, issuer/audience mismatch,
                                     or email is not verified.
    """
    if not token or not isinstance(token, str) or not token.strip():
        raise GoogleAuthVerificationError("ID token is required", status_code=400)

    expected_client_id = (client_id if client_id is not None else GOOGLE_CLIENT_ID) or ""
    expected_client_id = expected_client_id.strip()
    if not expected_client_id:
        raise GoogleAuthVerificationError(
            "Google authentication is not configured on this server.",
            status_code=503,
        )
    adapter = request_adapter or _request_adapter

    try:
        id_info = id_token.verify_oauth2_token(
            token.strip(),
            adapter,
            audience=expected_client_id,
        )
    except ValueError as exc:
        logger.warning("Google ID token validation failed: %s", exc)
        raise GoogleAuthVerificationError(f"Invalid Google token: {exc}", status_code=401) from exc
    except GoogleAuthError as exc:
        logger.warning("Google authentication error during token verification: %s", exc)
        raise GoogleAuthVerificationError(f"Google token verification error: {exc}", status_code=401) from exc
    except Exception as exc:
        logger.error("Unexpected error verifying Google ID token: %s", exc)
        raise GoogleAuthVerificationError("Failed to verify Google token", status_code=401) from exc

    # Verify Issuer
    issuer = id_info.get("iss")
    if issuer not in ("accounts.google.com", "https://accounts.google.com"):
        logger.warning("Invalid Google token issuer: %s", issuer)
        raise GoogleAuthVerificationError("Invalid token issuer", status_code=401)

    # Verify Email is verified
    email_verified = id_info.get("email_verified")
    # In some Google token payloads email_verified can be boolean or string 'true'
    is_verified = email_verified is True or str(email_verified).lower() == "true"
    if not is_verified:
        logger.warning("Google token email is not verified")
        raise GoogleAuthVerificationError(
            "Google account email is not verified. Please verify your email with Google.",
            status_code=400,
        )

    # Validate Email presence
    raw_email = id_info.get("email")
    if not raw_email or not str(raw_email).strip():
        logger.warning("Google token has no email claim")
        raise GoogleAuthVerificationError("Google token does not contain an email", status_code=400)

    # Validate Subject presence
    sub = id_info.get("sub")
    if not sub:
        raise GoogleAuthVerificationError("Google token does not contain a valid subject ID", status_code=401)

    email = str(raw_email).strip().lower()
    name = str(id_info.get("name", "")).strip() or email.split("@")[0]
    picture = id_info.get("picture")

    return {
        "sub": str(sub),
        "email": email,
        "name": name,
        "picture": str(picture) if picture else None,
        "email_verified": is_verified,
    }
