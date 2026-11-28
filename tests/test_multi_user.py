"""One service routes every account's inventory, settings and events without shared state."""

import asyncio
import hashlib
import hmac
import json
import secrets
import sqlite3
import time
from collections.abc import AsyncIterator
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import NoReturn

import httpx
import pytest
import pytest_asyncio
from alembic.config import Config
from starlette.types import Message, Receive, Scope, Send
from starlette.websockets import WebSocketState

from spoolman import filecache, tenant
from spoolman.api.v1.models import Event, EventType
from spoolman.api.v1.router import app as api
from spoolman.database import database
from spoolman.extra_field_registry import extra_field_cache
from spoolman.prometheus.metrics import account_metrics
from spoolman.tenant import TenantMiddleware
from spoolman.ws import WebsocketManager

SECRET = secrets.token_urlsafe(32)
pytestmark = pytest.mark.asyncio


def headers(account: int) -> dict[str, str]:
    prefix = f"v1.{account}.{int(time.time()) + 60}"
    signature = hmac.new(SECRET.encode(), prefix.encode(), hashlib.sha256).hexdigest()
    return {"X-Errant3D-Inventory-Token": prefix + "." + signature}


@pytest_asyncio.fixture
async def service(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[tuple[httpx.AsyncClient, Path]]:
    monkeypatch.setenv("SPOOLMAN_MULTIUSER", "TRUE")
    monkeypatch.setenv("SPOOLMAN_DIR_DATA", str(tmp_path))
    monkeypatch.setenv("SPOOLMAN_DB_TYPE", "sqlite")
    monkeypatch.delenv("SPOOLMAN_DB_DATABASE", raising=False)
    extra_field_cache.clear()
    app = TenantMiddleware(api, SECRET)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://inventory.test"
        ) as client:
            yield client, tmp_path
    finally:
        await database.close_databases()
        extra_field_cache.clear()


async def create_vendor(client: httpx.AsyncClient, account: int, name: str) -> dict:
    response = await client.post("/vendor", headers=headers(account), json={"name": name})
    assert response.status_code == 200, response.text
    return response.json()


async def test_http_queries_updates_exports_and_settings_stay_account_scoped(
    service: tuple[httpx.AsyncClient, Path],
) -> None:
    client, root = service
    a = await create_vendor(client, 1, "Account one private vendor")
    b = await create_vendor(client, 2, "Account two private vendor")
    assert a["id"] == b["id"] == 1
    for account, expected in ((1, a["name"]), (2, b["name"])):
        result = await client.get("/vendor", headers=headers(account))
        assert [row["name"] for row in result.json()] == [expected]
        exported = await client.get("/export/vendors?fmt=json", headers=headers(account))
        assert expected in exported.text
        assert (b["name"] if account == 1 else a["name"]) not in exported.text
    response = await client.post("/setting/currency", headers=headers(1), json=json.dumps("USD"))
    assert response.status_code == 200, response.text
    assert (await client.get("/setting/currency", headers=headers(1))).json()["value"] == '"USD"'
    assert (await client.get("/setting/currency", headers=headers(2))).json()["value"] == '"EUR"'
    assert tenant.current_account() is None
    assert (root / "users" / "1" / "spoolman.db").is_file()
    assert (root / "users" / "2" / "spoolman.db").is_file()
    assert not (root / "spoolman.db").exists()


async def test_concurrent_requests_do_not_switch_database_context(service: tuple[httpx.AsyncClient, Path]) -> None:
    client, _root = service
    await create_vendor(client, 11, "First")
    await create_vendor(client, 22, "Second")

    async def read(account: int, expected: str) -> None:
        response = await client.get("/vendor/1", headers=headers(account))
        assert response.status_code == 200
        assert response.json()["name"] == expected

    await asyncio.gather(*(read(account, name) for _ in range(10) for account, name in ((11, "First"), (22, "Second"))))


async def test_interrupted_migration_rolls_back_schema_and_can_retry(
    service: tuple[httpx.AsyncClient, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, root = service

    def interrupted(config: Config, _revision: str) -> NoReturn:
        config.attributes["connection"].exec_driver_sql("CREATE TABLE interrupted_migration (id INTEGER)")
        raise RuntimeError("Simulated migration interruption")

    with monkeypatch.context() as patch:
        patch.setattr(database.command, "upgrade", interrupted)
        with tenant.account_scope(1), pytest.raises(RuntimeError, match="Simulated migration interruption"):
            await database.current_database()
    with sqlite3.connect(root / "users" / "1" / "spoolman.db") as connection:
        assert (
            connection.execute("SELECT name FROM sqlite_master WHERE name='interrupted_migration'").fetchone() is None
        )
    vendor = await create_vendor(client, 1, "Retry after interrupted migration")
    assert vendor["id"] == 1


async def test_missing_forged_and_expired_context_cannot_use_a_default_database(
    service: tuple[httpx.AsyncClient, Path],
) -> None:
    client, _root = service
    assert (await client.get("/vendor")).status_code == 403
    value = headers(1)["X-Errant3D-Inventory-Token"]
    assert (await client.get("/vendor", headers={"X-Errant3D-Inventory-Token": value[:-1] + "z"})).status_code == 403
    assert (await client.get("/vendor", headers={"X-Errant3D-Inventory-Token": "v1.1.0.invalid"})).status_code == 403
    with pytest.raises(RuntimeError, match="account context"):
        await database.current_database()


async def test_extra_field_cache_and_backups_cannot_cross_accounts(service: tuple[httpx.AsyncClient, Path]) -> None:
    client, root = service
    await create_vendor(client, 1, "One")
    await create_vendor(client, 2, "Two")
    field = [
        {
            "key": "private_note",
            "name": "Account one secret label",
            "field_type": "text",
            "entity_type": "vendor",
            "order": 0,
        }
    ]
    response = await client.post("/setting/extra_fields_vendor", headers=headers(1), json=json.dumps(field))
    assert response.status_code == 200, response.text
    assert "Account one secret label" in (await client.get("/field/vendor", headers=headers(1))).text
    assert "Account one secret label" not in (await client.get("/field/vendor", headers=headers(2))).text
    for account, expected in ((1, "One"), (2, "Two")):
        result = await client.post("/backup", headers=headers(account))
        assert result.status_code == 200, result.text
        backup = Path(result.json()["path"])
        assert backup.is_relative_to(root / "users" / str(account) / "backups")
        with sqlite3.connect(backup) as connection:
            assert connection.execute("SELECT name FROM vendor").fetchall() == [(expected,)]


async def test_restart_reuses_private_files_and_ids(service: tuple[httpx.AsyncClient, Path]) -> None:
    client, _root = service
    item = await create_vendor(client, 7, "Persistent private vendor")
    await database.close_databases()
    response = await client.get("/vendor/1", headers=headers(7))
    assert response.status_code == 200, response.text
    assert response.json()["id"] == item["id"]
    assert response.json()["name"] == item["name"]


async def test_metrics_and_relationships_use_only_the_active_account(service: tuple[httpx.AsyncClient, Path]) -> None:
    client, _root = service
    for account, name in ((1, "Private one"), (2, "Private two")):
        vendor = await create_vendor(client, account, name)
        response = await client.post(
            "/filament",
            headers=headers(account),
            json={"vendor_id": vendor["id"], "name": name, "density": 1.24, "diameter": 1.75},
        )
        assert response.status_code == 200, response.text
        spool = await client.post("/spool", headers=headers(account), json={"filament_id": response.json()["id"]})
        assert spool.status_code == 200, spool.text
    for account, own, other in ((1, "Private one", "Private two"), (2, "Private two", "Private one")):
        with tenant.account_scope(account):
            async for session in database.get_db_session():
                metrics = (await account_metrics(session)).decode()
                assert own in metrics
                assert other not in metrics


async def test_public_catalog_cache_is_shared_not_another_accounts_inventory(
    service: tuple[httpx.AsyncClient, Path],
) -> None:
    client, _root = service
    catalog = [
        {
            "id": "public-pla",
            "manufacturer": "Public vendor",
            "name": "PLA",
            "material": "PLA",
            "density": 1.24,
            "diameter": 1.75,
            "weight": 1000,
        }
    ]
    filecache.update_file("filaments.json", json.dumps(catalog).encode())
    for account in (1, 2):
        response = await client.get("/external/filament", headers=headers(account))
        assert response.status_code == 200
        assert response.json() == catalog
        assert (await client.get("/vendor", headers=headers(account))).json() == []


async def test_websocket_authentication_binds_and_restores_account(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SPOOLMAN_MULTIUSER", "TRUE")
    observed = []
    messages = []

    async def socket_app(_scope: Scope, _receive: Receive, send: Send) -> None:
        observed.append(tenant.require_account())
        await send({"type": "websocket.accept"})
        await send({"type": "websocket.close", "code": 1000})

    async def receive() -> Message:
        return {"type": "websocket.connect"}

    async def send(message: Message) -> None:
        messages.append(message)

    app = TenantMiddleware(socket_app, SECRET)
    await app({"type": "websocket", "headers": []}, receive, send)
    assert messages[-1] == {"type": "websocket.close", "code": 1008}
    value = headers(22)["X-Errant3D-Inventory-Token"].encode()
    await app({"type": "websocket", "headers": [(b"x-errant3d-inventory-token", value)]}, receive, send)
    assert observed == [22]
    assert tenant.current_account() is None


async def test_event_broadcasts_are_scoped_to_the_subscribers_account(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SPOOLMAN_MULTIUSER", "TRUE")
    manager = WebsocketManager()
    received = {1: [], 2: []}

    class Socket:
        client_state = WebSocketState.CONNECTED
        application_state = WebSocketState.CONNECTED
        client = SimpleNamespace(host="test")

        def __init__(self, account: int) -> None:
            self.account = account

        async def send_text(self, value: str) -> None:
            received[self.account].append(value)

    sockets = {1: Socket(1), 2: Socket(2)}
    for account, socket in sockets.items():
        with tenant.account_scope(account):
            manager.connect((), socket)
    event = Event(type=EventType.UPDATED, resource="vendor", date=datetime.utcnow(), payload={"id": 1})
    with tenant.account_scope(1):
        await manager.send(("vendor", "1"), event)
    assert len(received[1]) == 1
    assert received[2] == []
    with tenant.account_scope(2):
        await manager.send(("vendor", "1"), event)
    assert len(received[2]) == 1
    assert tenant.current_account() is None
