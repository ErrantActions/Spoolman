"""Idempotent consumption and its receipt commit in the same inventory transaction."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from spoolman.api.v1.models import EventType
from spoolman.database import models, spool
from spoolman.math import weight_from_length

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

MAX_EVENT_UM = 1_000_000_000


@dataclass(frozen=True)
class UsageEvent:
    """One immutable printer observation, in integer micrometers."""

    event_id: str
    installation_id: str
    binding_id: str
    spool_id: int
    spool_uuid: str
    length_um: int


def _check_replay(receipt: models.UsageReceipt, event: UsageEvent) -> None:
    values = ("installation_id", "binding_id", "spool_id", "spool_uuid", "length_um")
    if any(getattr(receipt, name) != getattr(event, name) for name in values):
        raise ValueError("Usage event identity was already used for a different observation.")


def _valid_material(diameter: float, density: float, length: float = 1) -> bool:
    if not all(math.isfinite(value) and value > 0 for value in (diameter, density)):
        return False
    try:
        weight = weight_from_length(length=length, diameter=diameter, density=density)
        return math.isfinite(weight) and weight > 0
    except OverflowError:
        return False


async def spool_identity(db: AsyncSession, spool_id: int) -> dict:
    """Describe whether a physical spool can accept automatic length consumption."""
    item = await spool.get_by_id(db, spool_id)
    diameter, density = item.filament.diameter, item.filament.density
    ready = not item.archived and _valid_material(diameter, density)
    return {
        "spool_id": item.id,
        "spool_uuid": item.usage_uuid,
        "name": item.filament.name or f"Spool {item.id}",
        "ready": ready,
        "error": None if ready else "Spool must be active with a positive filament diameter and density.",
    }


async def apply(db: AsyncSession, event: UsageEvent) -> models.UsageReceipt:
    """Apply at most once, retaining blocked observations instead of guessing another spool."""
    if type(event.length_um) is not int or not 0 < event.length_um <= MAX_EVENT_UM:
        raise ValueError("Usage length must be a positive, bounded integer number of micrometers.")
    previous = await db.get(models.UsageReceipt, event.event_id)
    if previous is not None:
        _check_replay(previous, event)
        return previous
    receipt = models.UsageReceipt(
        event_id=event.event_id,
        installation_id=event.installation_id,
        binding_id=event.binding_id,
        spool_id=event.spool_id,
        spool_uuid=event.spool_uuid,
        length_um=event.length_um,
        state="pending",
        error=None,
        received_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )
    db.add(receipt)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        previous = await db.get(models.UsageReceipt, event.event_id)
        if previous is None:
            raise
        _check_replay(previous, event)
        return previous
    row = (
        await db.execute(
            select(models.Spool.usage_uuid, models.Spool.archived, models.Filament.diameter, models.Filament.density)
            .join(models.Filament, models.Filament.id == models.Spool.filament_id)
            .where(models.Spool.id == event.spool_id)
            .with_for_update()
        )
    ).one_or_none()
    changed = None
    if row is None or row[0] != event.spool_uuid:
        receipt.state = "blocked"
        receipt.error = "Assigned spool was deleted or replaced. No inventory was changed."
    elif row[1] or not _valid_material(row[2], row[3], event.length_um / 1000):
        receipt.state = "blocked"
        receipt.error = "Assigned spool is archived or has invalid filament diameter/density. No inventory was changed."
    else:
        changed = await spool.use_length_in_transaction(db, event.spool_id, event.length_um / 1000)
        receipt.state = "applied"
    await db.commit()
    if changed is not None:
        await spool.spool_changed(changed, EventType.UPDATED)
    return receipt
