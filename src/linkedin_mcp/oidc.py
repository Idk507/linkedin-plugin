"""Validate LinkedIn's OpenID Connect ID token and return its subject.

The subject identifies which account signed in. It is never treated as a
Posts API Person URN. LinkedIn does not document a `nonce`, so none is sent
or required.
"""

import httpx
import jwt

JWKS_URL = "https://www.linkedin.com/oauth/openid/jwks"
# The discovery document and the documentation table disagree; both are LinkedIn's.
ISSUERS = ("https://www.linkedin.com/oauth", "https://www.linkedin.com")
CLOCK_LEEWAY_SECONDS = 60


class IdentityError(ValueError):
    """The signed-in identity could not be established. Carries no token data."""


def verify_id_token(id_token: object, client_id: str, client: httpx.Client) -> str:
    """Check signature, issuer, audience and expiry, then return `sub`."""
    if not isinstance(id_token, str) or not id_token:
        raise IdentityError("LinkedIn returned no ID token; the openid scope is required")
    try:
        header = jwt.get_unverified_header(id_token)
        response = client.get(JWKS_URL)
        response.raise_for_status()
        matching = [
            key for key in response.json()["keys"] if key.get("kid") == header.get("kid")
        ]
        if len(matching) != 1:
            raise IdentityError("The ID token signing key is unknown")
        claims = jwt.decode(
            id_token,
            jwt.PyJWK(matching[0], algorithm="RS256").key,
            algorithms=["RS256"],
            audience=client_id,
            leeway=CLOCK_LEEWAY_SECONDS,
            options={"require": ["iss", "aud", "exp", "iat", "sub"]},
        )
    except IdentityError:
        raise
    except (jwt.PyJWTError, httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        raise IdentityError("The ID token could not be validated") from None
    subject = claims.get("sub")
    if claims.get("iss") not in ISSUERS or not isinstance(subject, str) or not subject:
        raise IdentityError("The ID token issuer or subject is not accepted")
    return subject
