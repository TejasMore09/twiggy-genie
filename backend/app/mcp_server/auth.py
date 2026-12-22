"""Bearer token check for /mcp."""

import hmac

from mcp.server.auth.provider import AccessToken, TokenVerifier
from pydantic import SecretStr

SKELETON_USER_ID = "skeleton-user"


class SkeletonTokenVerifier(TokenVerifier):
    """Accepts one configured token. Replaced by database tokens in the commerce step."""

    def __init__(self, expected: SecretStr | None) -> None:
        self._expected = expected

    async def verify_token(self, token: str) -> AccessToken | None:
        if self._expected is None:
            return None
        # Compare as bytes: compare_digest rejects non-ASCII text.
        if not hmac.compare_digest(token.encode(), self._expected.get_secret_value().encode()):
            return None
        return AccessToken(token=token, client_id="mcp", scopes=[], subject=SKELETON_USER_ID)
