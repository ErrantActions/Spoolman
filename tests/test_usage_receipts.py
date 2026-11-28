"""Automatic consumption is atomic, retry-safe, and bound to a physical spool identity."""

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from spoolman.database import models, spool, usage
from spoolman.math import weight_from_length


async def inventory(path: Path) -> tuple[AsyncEngine, async_sessionmaker[AsyncSession], models.Spool, usage.UsageEvent]:
    engine = create_async_engine("sqlite+aiosqlite:///" + str(path))
    async with engine.begin() as connection:
        await connection.run_sync(models.Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as db:
        filament = models.Filament(
            registered=datetime.now(timezone.utc).replace(tzinfo=None),
            name="PLA",
            diameter=1.75,
            density=1.24,
        )
        item = models.Spool(
            registered=datetime.now(timezone.utc).replace(tzinfo=None),
            filament=filament,
            initial_weight=1000,
            used_weight=0,
            archived=False,
        )
        db.add(item)
        await db.commit()
        event = usage.UsageEvent(str(uuid4()), str(uuid4()), str(uuid4()), item.id, item.usage_uuid, 50_000)
    return engine, sessions, item, event


@pytest.mark.asyncio
async def test_concurrent_retries_consume_exactly_once(tmp_path: Path) -> None:
    """Lost acknowledgements and concurrent retries cannot consume the spool twice."""
    engine, sessions, item, event = await inventory(tmp_path / "usage.db")
    try:

        async def send() -> str:
            async with sessions() as db:
                result = await usage.apply(db, event)
                return result.state

        assert await asyncio.gather(send(), send()) == ["applied", "applied"]
        async with sessions() as db:
            saved = await db.get(models.Spool, item.id)
            assert saved.used_weight == pytest.approx(weight_from_length(length=50, diameter=1.75, density=1.24))
            assert await db.scalar(select(func.count()).select_from(models.UsageReceipt)) == 1
            assert saved.first_used is not None
            assert saved.last_used is not None
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_receipt_and_usage_rollback_together(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed commit leaves neither a receipt nor a partially committed stock deduction."""
    engine, sessions, item, event = await inventory(tmp_path / "usage.db")
    try:
        async with sessions() as db:

            async def fail() -> None:
                raise RuntimeError("Simulated interruption before commit.")

            monkeypatch.setattr(db, "commit", fail)
            with pytest.raises(RuntimeError, match="Simulated interruption"):
                await usage.apply(db, event)
        async with sessions() as db:
            assert (await db.get(models.Spool, item.id)).used_weight == 0
            assert await db.get(models.UsageReceipt, event.event_id) is None
            assert (await usage.apply(db, event)).state == "applied"
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_existing_length_consumption_still_commits_without_automatic_receipts(tmp_path: Path) -> None:
    """The original Moonraker/Spoolman use-length path keeps its existing behavior."""
    engine, sessions, item, _event = await inventory(tmp_path / "usage.db")
    try:
        async with sessions() as db:
            await spool.use_length(db, item.id, 25)
        async with sessions() as db:
            saved = await db.get(models.Spool, item.id)
            assert saved.used_weight == pytest.approx(weight_from_length(length=25, diameter=1.75, density=1.24))
            assert await db.scalar(select(func.count()).select_from(models.UsageReceipt)) == 0
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_deleted_spool_id_reuse_does_not_charge_a_different_spool(tmp_path: Path) -> None:
    """A new inventory row reusing an integer ID is not the physical spool originally assigned."""
    engine, sessions, item, event = await inventory(tmp_path / "usage.db")
    try:
        async with sessions() as db:
            await usage.apply(db, event)
            await db.execute(delete(models.Spool).where(models.Spool.id == item.id))
            await db.commit()
            replacement = models.Spool(
                id=item.id,
                registered=datetime.now(timezone.utc).replace(tzinfo=None),
                filament_id=item.filament_id,
                initial_weight=1000,
                used_weight=0,
                archived=False,
            )
            db.add(replacement)
            await db.commit()
            assert replacement.usage_uuid != event.spool_uuid
        async with sessions() as db:
            assert (await usage.apply(db, event)).state == "applied"
            late = usage.UsageEvent(
                str(uuid4()), event.installation_id, event.binding_id, event.spool_id, event.spool_uuid, 20_000
            )
            blocked = await usage.apply(db, late)
            assert blocked.state == "blocked"
            assert "replaced" in blocked.error
            assert (await db.get(models.Spool, item.id)).used_weight == 0
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_reused_event_with_changed_payload_is_rejected(tmp_path: Path) -> None:
    """An event ID cannot acknowledge a different observation."""
    engine, sessions, _item, event = await inventory(tmp_path / "usage.db")
    try:
        async with sessions() as db:
            await usage.apply(db, event)
            changed = usage.UsageEvent(
                event.event_id,
                event.installation_id,
                event.binding_id,
                event.spool_id,
                event.spool_uuid,
                event.length_um + 1,
            )
            with pytest.raises(ValueError, match="different observation"):
                await usage.apply(db, changed)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_invalid_material_data_keeps_an_explicit_blocked_receipt(tmp_path: Path) -> None:
    """No default density or guessed spool is substituted when metadata is unusable."""
    engine, sessions, item, event = await inventory(tmp_path / "usage.db")
    try:
        async with sessions() as db:
            filament = await db.get(models.Filament, item.filament_id)
            filament.density = 0
            await db.commit()
            result = await usage.apply(db, event)
            assert result.state == "blocked"
            assert result.error
            assert (await db.get(models.Spool, item.id)).used_weight == 0
            assert (await usage.apply(db, event)).state == "blocked"
    finally:
        await engine.dispose()
