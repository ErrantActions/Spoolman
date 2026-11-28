"""Persistence for printers and saved, independently editable filament presets."""

import json
from datetime import datetime, timezone

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from spoolman.database import models
from spoolman.exceptions import ItemNotFoundError
from spoolman.orca import serialize_config


async def get_printer(db: AsyncSession, printer_id: int) -> models.Printer:
    """Load a printer, reporting missing references explicitly."""
    item = await db.get(models.Printer, printer_id)
    if item is None:
        raise ItemNotFoundError(f"No printer with ID {printer_id} found.")
    return item


async def list_printers(db: AsyncSession) -> list[models.Printer]:
    """List named printers in stable order."""
    return list((await db.scalars(select(models.Printer).order_by(models.Printer.name, models.Printer.id))).all())


async def save_printer(
    db: AsyncSession,
    *,
    name: str,
    nozzle_diameters: list[float],
    comment: str | None,
    printer_id: int | None = None,
) -> models.Printer:
    """Create or replace informational printer metadata."""
    item = models.Printer() if printer_id is None else await get_printer(db, printer_id)
    item.name = name
    item.nozzle_diameters = json.dumps(nozzle_diameters)
    item.comment = comment
    db.add(item)
    await db.commit()
    return item


async def delete_printer(db: AsyncSession, printer_id: int) -> None:
    """Keep saved presets when their informational printer is removed."""
    item = await get_printer(db, printer_id)
    # SQLite deployments need explicit cleanup as foreign keys may not be enabled.
    await db.execute(
        update(models.PrintProfile).where(models.PrintProfile.printer_id == printer_id).values(printer_id=None)
    )
    await db.delete(item)
    await db.commit()


async def get_profile(db: AsyncSession, profile_id: int) -> models.PrintProfile:
    """Load a profile without loading any related inventory."""
    item = await db.get(models.PrintProfile, profile_id)
    if item is None:
        raise ItemNotFoundError(f"No print profile with ID {profile_id} found.")
    return item


async def list_profiles(
    db: AsyncSession,
    *,
    filament_id: int | None = None,
    spool_id: int | None = None,
) -> list[models.PrintProfile]:
    """Return shared filament profiles, optionally alongside a spool's own versions."""
    if spool_id is not None:
        spool = await db.get(models.Spool, spool_id)
        if spool is None:
            raise ItemNotFoundError(f"No spool with ID {spool_id} found.")
        condition = or_(models.PrintProfile.spool_id == spool_id, models.PrintProfile.filament_id == spool.filament_id)
    else:
        if await db.get(models.Filament, filament_id) is None:
            raise ItemNotFoundError(f"No filament with ID {filament_id} found.")
        condition = models.PrintProfile.filament_id == filament_id
    stmt = select(models.PrintProfile).where(condition).order_by(models.PrintProfile.name, models.PrintProfile.id)
    return list((await db.scalars(stmt)).all())


async def save_profile(
    db: AsyncSession,
    *,
    data: dict,
    profile_id: int | None = None,
) -> models.PrintProfile:
    """Store a full preset snapshot, preserving all fields, including inherited settings."""
    if data["printer_id"] is not None:
        await get_printer(db, data["printer_id"])
    if profile_id is None:
        owner_id = data["spool_id"] if data["spool_id"] is not None else data["filament_id"]
        owner_type = models.Spool if data["spool_id"] is not None else models.Filament
        if await db.get(owner_type, owner_id) is None:
            raise ItemNotFoundError(f"No {owner_type.__tablename__} with ID {owner_id} found.")
        item = models.PrintProfile(
            filament_id=data["filament_id"],
            spool_id=data["spool_id"],
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
    else:
        item = await get_profile(db, profile_id)
    item.name = data["name"]
    item.printer_id = data["printer_id"]
    item.nozzle_diameter = data["nozzle_diameter"]
    item.notes = data["notes"]
    item.config = serialize_config(data["config"])
    item.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.add(item)
    await db.commit()
    return item


async def delete_profile(db: AsyncSession, profile_id: int) -> None:
    """Delete only the selected snapshot, never its shared or spool-specific siblings."""
    await db.delete(await get_profile(db, profile_id))
    await db.commit()
