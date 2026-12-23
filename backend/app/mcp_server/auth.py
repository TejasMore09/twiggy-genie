"""Bearer token check for /mcp."""

from mcp.server.auth.provider import AccessToken, TokenVerifier

from app.db.engine import Database
from app.services import tokens


class ApiTokenVerifier(TokenVerifier):
    def __init__(self, database: Database) -> None:
        self._database = database

    async def verify_token(self, token: str) -> AccessToken | None:
        verified = await tokens.verify_token(self._database, token)
        if verified is None:
            return None
        return AccessToken(
            token=token,
            client_id="mcp",
            scopes=[],
            expires_at=int(verified.expires_at.timestamp()),
            subject=str(verified.user_id),
        )
