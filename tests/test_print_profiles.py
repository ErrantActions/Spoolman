"""Behavioral coverage for saved Orca presets, their scopes, and printer metadata."""

import json
import sqlite3
from collections.abc import AsyncIterator
from copy import deepcopy
from pathlib import Path

import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from spoolman.api.v1.print_profile import router
from spoolman.database import filament, models, spool
from spoolman.database.database import get_db_session
from spoolman.exceptions import ItemDeleteError, ItemNotFoundError

PRESET = {
    "type": "filament",
    "name": "PETG tuned",
    "inherits": "Generic PETG",
    "nozzle_temperature": ["235", "240"],
    "filament_flow_ratio": ["0.97"],
    "compatible_printers": [],
    "unknown_future_setting": {"enabled": True, "values": [1, None, "keep me"]},
}


@pytest_asyncio.fixture
async def client(tmp_path: Path) -> AsyncIterator[AsyncClient]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'profiles.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(models.Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def session() -> AsyncIterator[AsyncSession]:
        async with sessions() as db:
            yield db

    async with sessions() as db:
        first = await filament.create(db=db, name="PETG", density=1.27, diameter=1.75)
        second = await filament.create(db=db, name="PLA", density=1.24, diameter=1.75)
        await spool.create(db=db, filament_id=first.id)
        await spool.create(db=db, filament_id=first.id)
        await spool.create(db=db, filament_id=second.id)

    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[get_db_session] = session

    @app.exception_handler(ItemNotFoundError)
    async def not_found(_request: Request, exc: ItemNotFoundError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"message": str(exc)})

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test/api/v1/") as http:
        yield http
    await engine.dispose()


async def create_profile(client: AsyncClient, **overrides: object) -> dict:
    body = {"name": "PETG everyday", "filament_id": 1, "config": deepcopy(PRESET), **overrides}
    response = await client.post("print-profile", json=body)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.asyncio
async def test_round_trip_edit_and_download_preserve_unknown_settings(client: AsyncClient):
    profile = await create_profile(client)
    assert profile["config"] == PRESET
    assert profile["created_at"].endswith("Z")

    config = deepcopy(PRESET)
    config["nozzle_temperature"] = ["230", "240"]
    response = await client.put(
        f"print-profile/{profile['id']}",
        json={"name": "Cooler PETG", "notes": "Less stringing", "config": config},
    )
    assert response.status_code == 200
    saved = (await client.get(f"print-profile/{profile['id']}")).json()
    assert saved["config"] == config
    assert saved["notes"] == "Less stringing"
    assert saved["filament_id"] == 1
    download = await client.get(f"print-profile/{profile['id']}/download")
    assert download.json() == config
    assert download.headers["content-disposition"].startswith("attachment;")


@pytest.mark.asyncio
async def test_spool_copies_are_independent_and_scoped_with_shared_defaults(client: AsyncClient):
    shared = await create_profile(client)
    config = deepcopy(PRESET)
    config["filament_flow_ratio"] = ["0.94"]
    override = await create_profile(client, filament_id=None, spool_id=1, config=config)
    await create_profile(client, filament_id=2, name="Unrelated")
    first = (await client.get("print-profile", params={"spool_id": 1})).json()
    sibling = (await client.get("print-profile", params={"spool_id": 2})).json()
    assert {row["id"] for row in first} == {shared["id"], override["id"]}
    assert [row["id"] for row in sibling] == [shared["id"]]
    assert sibling[0]["config"] == PRESET
    assert len((await client.get("print-profile", params={"filament_id": 1})).json()) == 1


@pytest.mark.asyncio
async def test_printers_are_informational_and_deleting_one_keeps_presets(client: AsyncClient):
    response = await client.post("printer", json={"name": "Workshop", "nozzle_diameters": [0.4, 0.6]})
    assert response.status_code == 200
    printer_id = response.json()["id"]
    first = await create_profile(client, printer_id=printer_id, nozzle_diameter=0.8)
    second = await create_profile(client, printer_id=None, name="Any printer")
    profiles = (await client.get("print-profile", params={"spool_id": 1})).json()
    assert {row["id"] for row in profiles} == {first["id"], second["id"]}
    tuned = next(row for row in profiles if row["id"] == first["id"])
    assert tuned["config"]["compatible_printers"] == []
    assert tuned["nozzle_diameter"] == 0.8
    assert (await client.delete(f"printer/{printer_id}")).status_code == 200
    assert (await client.get(f"print-profile/{first['id']}")).json()["printer_id"] is None
    assert (await client.get("printer")).json() == []


@pytest.mark.asyncio
async def test_profiles_for_different_printers_coexist_and_printer_metadata_is_editable(client: AsyncClient):
    first = (await client.post("printer", json={"name": "Printer A"})).json()
    second = (await client.post("printer", json={"name": "Printer B"})).json()
    a = await create_profile(client, filament_id=None, spool_id=1, printer_id=first["id"])
    b = await create_profile(client, filament_id=None, spool_id=1, printer_id=second["id"])
    result = await client.put(
        f"printer/{first['id']}",
        json={"name": "Renamed", "nozzle_diameters": [0.25], "comment": "Fine detail"},
    )
    assert result.status_code == 200
    assert result.json()["nozzle_diameters"] == [0.25]
    assert len((await client.get("printer")).json()) == 2
    assert (await client.delete(f"print-profile/{a['id']}")).status_code == 200
    assert (await client.get(f"print-profile/{a['id']}")).status_code == 404
    assert (await client.get(f"print-profile/{b['id']}")).status_code == 200


@pytest.mark.parametrize(
    "overrides",
    [
        {"filament_id": None},
        {"spool_id": 1},
        {"config": []},
        {"config": {"type": "printer", "name": "Wrong", "inherits": "Base"}},
        {"config": {"name": "Empty"}},
        {"config": {"name": "   ", "nozzle_temperature": ["200"]}},
        {"config": {"name": "Huge", "notes": "x" * 65536}},
        {"nozzle_diameter": 0},
        {"nozzle_diameter": True},
        {"name": " "},
    ],
)
@pytest.mark.asyncio
async def test_invalid_profiles_are_rejected_without_writing(client: AsyncClient, overrides: dict):
    response = await client.post(
        "print-profile", json={"name": "Test", "filament_id": 1, "config": PRESET, **overrides}
    )
    assert response.status_code == 422
    assert (await client.get("print-profile", params={"filament_id": 1})).json() == []


@pytest.mark.asyncio
async def test_nonfinite_json_is_rejected(client: AsyncClient):
    body = json.dumps({"name": "Bad", "filament_id": 1, "config": {**PRESET, "temperature": float("inf")}})
    response = await client.post("print-profile", content=body, headers={"content-type": "application/json"})
    assert response.status_code == 422


@pytest.mark.parametrize(
    "overrides", [{"filament_id": 999}, {"filament_id": None, "spool_id": 999}, {"printer_id": 999}]
)
@pytest.mark.asyncio
async def test_missing_references_are_rejected(client: AsyncClient, overrides: dict):
    response = await client.post(
        "print-profile", json={"name": "Test", "filament_id": 1, "config": PRESET, **overrides}
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_profile_ownership_cannot_be_changed_during_edit(client: AsyncClient):
    row = await create_profile(client)
    response = await client.put(
        f"print-profile/{row['id']}",
        json={"name": "Move", "filament_id": 2, "config": PRESET},
    )
    assert response.status_code == 422
    assert (await client.get(f"print-profile/{row['id']}")).json()["filament_id"] == 1
    assert (await client.get("print-profile")).status_code == 400
    assert (await client.get("print-profile", params={"filament_id": 1, "spool_id": 1})).status_code == 400


@pytest.mark.asyncio
async def test_owner_deletion_removes_only_its_profiles(tmp_path: Path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'cleanup.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(models.Base.metadata.create_all)
    from spoolman.database import print_profile  # noqa: PLC0415

    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        product = await filament.create(db=db, density=1.24, diameter=1.75)
        physical = await spool.create(db=db, filament_id=product.id)
        body = {"name": "Test", "printer_id": None, "nozzle_diameter": None, "notes": None, "config": PRESET}
        shared = await print_profile.save_profile(db, data={**body, "filament_id": product.id, "spool_id": None})
        own = await print_profile.save_profile(db, data={**body, "filament_id": None, "spool_id": physical.id})
        product_id, physical_id, shared_id, own_id = product.id, physical.id, shared.id, own.id
        with pytest.raises(ItemDeleteError):
            await filament.delete(db, product_id)
        assert await db.get(models.PrintProfile, shared_id) is not None
        await spool.delete(db, physical_id)
        assert await db.get(models.PrintProfile, own_id) is None
        assert await db.get(models.PrintProfile, shared_id) is not None
        await filament.delete(db, product_id)
        assert await db.get(models.PrintProfile, shared_id) is None
    await engine.dispose()


def test_migration_preserves_existing_inventory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SPOOLMAN_DIR_DATA", str(tmp_path))
    monkeypatch.setenv("SPOOLMAN_DB_TYPE", "sqlite")
    config = Config("alembic.ini")
    command.upgrade(config, "fe4970567bb3")
    with sqlite3.connect(tmp_path / "spoolman.db") as db:
        db.execute(
            "INSERT INTO filament (id, registered, name, density, diameter) VALUES "
            "(1, '2026-11-26 12:00:00', 'Existing', 1.24, 1.75)",
        )
    # Exercise this reversible profile migration, not later irreversible usage receipts.
    command.upgrade(config, "c8e41a2b9f70")
    with sqlite3.connect(tmp_path / "spoolman.db") as db:
        assert db.execute("SELECT name FROM filament WHERE id=1").fetchone() == ("Existing",)
        assert db.execute("SELECT count(*) FROM print_profile").fetchone() == (0,)
        assert db.execute("SELECT count(*) FROM printer").fetchone() == (0,)
    command.downgrade(config, "fe4970567bb3")
    with sqlite3.connect(tmp_path / "spoolman.db") as db:
        assert db.execute("SELECT name FROM filament WHERE id=1").fetchone() == ("Existing",)
