"""Authenticated account context for one multi-user Spoolman service."""

import hashlib
import hmac
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

HEADER = b"x-errant3d-inventory-token"
MAX_CONTEXT_LENGTH = 200
CONTEXT_PARTS = 4
MIN_SECRET_LENGTH = 32
_account: ContextVar[int | None] = ContextVar("spoolman_account", default=None)


def enabled() -> bool:
    """Return whether account authentication/routing is required."""
    value = os.getenv("SPOOLMAN_MULTIUSER", "FALSE").upper()
    if value in ("TRUE", "1"):
        return True
    if value in ("FALSE", "0"):
        return False
    raise ValueError("SPOOLMAN_MULTIUSER must be TRUE or FALSE.")


def current_account() -> int | None:
    """Return the active account, without inventing a default in managed mode."""
    return _account.get()


def require_account() -> int:
    """Require an authenticated or explicitly scoped internal account."""
    account = current_account()
    if account is None:
        raise RuntimeError("A multi-user inventory operation requires an account context.")
    return account


def inventory_root() -> Path:
    """Return the managed store root without selecting or creating an account."""
    value = os.getenv("SPOOLMAN_DIR_DATA")
    if not value:
        raise RuntimeError("Multi-user inventory requires an explicit data root.")
    return Path(value)


@contextmanager
def account_scope(account: int) -> Iterator[None]:
    """Scope trusted internal work, restoring the previous context on exit."""
    if type(account) is not int or account < 1:
        raise ValueError("Inventory account IDs must be positive integers.")
    token = _account.set(account)
    try:
        yield
    finally:
        _account.reset(token)


def account_directory(root: Path, account: int) -> Path:
    """Keep each account's existing data/IDs in its own database directory."""
    if type(account) is not int or account < 1:
        raise ValueError("Inventory account IDs must be positive integers.")
    users = root / "users"
    directory = users / str(account)
    if users.is_symlink() or directory.is_symlink():
        raise RuntimeError("Inventory account directories must not be symlinks.")
    if not directory.resolve().is_relative_to(root.resolve()):
        raise RuntimeError("Inventory account directory escaped its configured root.")
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    return directory


def verify_context(value: str, secret: str) -> int:
    """Validate the narrow signed context supplied by the authenticated gateway."""
    if len(value) > MAX_CONTEXT_LENGTH:
        raise ValueError("Inventory context exceeds its size limit.")
    parts = value.split(".")
    if len(parts) != CONTEXT_PARTS or parts[0] != "v1":
        raise ValueError("Invalid inventory context.")
    account, expires = int(parts[1]), int(parts[2])
    if account < 1 or str(account) != parts[1] or str(expires) != parts[2]:
        raise ValueError("Invalid inventory context.")
    now = int(time.time())
    if expires <= now or expires > now + 120:
        raise ValueError("Inventory context expired or has an invalid lifetime.")
    message = ".".join(parts[:3]).encode("ascii")
    expected = hmac.new(secret.encode("ascii"), message, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(parts[3], expected):
        raise ValueError("Invalid inventory context signature.")
    return account


class TenantMiddleware:
    """Authenticate HTTP/WebSocket account context before any inventory access."""

    def __init__(self, app: ASGIApp, secret: str | None = None) -> None:
        """Require a configured multi-user mode and private gateway key."""
        self.app = app
        if not enabled():
            raise RuntimeError("Tenant middleware requires SPOOLMAN_MULTIUSER mode.")
        self.secret = secret or os.getenv("SPOOLMAN_MULTIUSER_SECRET", "")
        if len(self.secret) < MIN_SECRET_LENGTH or not self.secret.isascii():
            raise RuntimeError("Multi-user inventory requires a private gateway secret.")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Bind a validated account for the complete request or socket lifetime."""
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        supplied = next((value for key, value in scope.get("headers", []) if key == HEADER), b"")
        try:
            account = verify_context(supplied.decode("ascii"), self.secret)
        except (ValueError, UnicodeError):
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            else:
                await JSONResponse({"detail": "Authenticated inventory account required."}, status_code=403)(
                    scope,
                    receive,
                    send,
                )
            return
        with account_scope(account):
            await self.app(scope, receive, send)
