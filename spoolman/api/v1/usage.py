"""Durable automatic consumption endpoints."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from spoolman.database import models, usage
from spoolman.database.database import get_db_session

router = APIRouter(prefix="/usage", tags=["automatic usage"])


class Observation(BaseModel):
    """An immutable, replayable usage observation."""

    model_config = ConfigDict(extra="forbid")
    event_id: UUID
    installation_id: UUID
    binding_id: UUID
    spool_id: int = Field(gt=0)
    spool_uuid: UUID
    length_um: int = Field(gt=0, le=usage.MAX_EVENT_UM, strict=True)


def receipt_data(receipt: models.UsageReceipt) -> dict:
    """Return no success until the receipt is durable."""
    return {
        "event_id": receipt.event_id,
        "binding_id": receipt.binding_id,
        "spool_id": receipt.spool_id,
        "length_um": receipt.length_um,
        "state": receipt.state,
        "error": receipt.error,
        "received_at": receipt.received_at.isoformat() + "Z",
    }


@router.get("/spools/{spool_id}")
async def identity(spool_id: int, db: Annotated[AsyncSession, Depends(get_db_session)]) -> dict:
    """Read the stable spool identity used to reject deleted/reused inventory IDs."""
    return await usage.spool_identity(db, spool_id)


@router.post("/apply", response_model=None)
async def apply(body: Observation, db: Annotated[AsyncSession, Depends(get_db_session)]) -> dict | JSONResponse:
    """Commit a usage delta and its deduplication receipt atomically."""
    event = usage.UsageEvent(
        event_id=str(body.event_id),
        installation_id=str(body.installation_id),
        binding_id=str(body.binding_id),
        spool_id=body.spool_id,
        spool_uuid=str(body.spool_uuid),
        length_um=body.length_um,
    )
    try:
        receipt = await usage.apply(db, event)
    except ValueError as exc:
        return JSONResponse({"message": str(exc)}, status_code=409)
    return receipt_data(receipt)


@router.get("/receipts")
async def receipts(
    db: Annotated[AsyncSession, Depends(get_db_session)],
    installation_id: UUID,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[dict]:
    """Read this inventory's recent observations for one installation."""
    rows = (
        await db.scalars(
            select(models.UsageReceipt)
            .where(models.UsageReceipt.installation_id == str(installation_id))
            .order_by(models.UsageReceipt.received_at.desc(), models.UsageReceipt.event_id.desc())
            .limit(limit)
        )
    ).all()
    return [receipt_data(row) for row in rows]
