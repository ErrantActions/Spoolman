"""Manage saved Orca filament presets and informational printer metadata."""

import json
from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from spoolman.api.v1.models import Message, SpoolmanDateTime
from spoolman.database import models
from spoolman.database import print_profile as storage
from spoolman.database.database import get_db_session
from spoolman.orca import serialize_config


class ProfileRoute(APIRoute):
    """Keep invalid JSON numbers out of validation responses as well as storage."""

    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        """Report validation errors without echoing arbitrary preset content."""
        original = super().get_route_handler()

        async def handler(request: Request) -> Response:
            try:
                return await original(request)
            except RequestValidationError as exc:
                errors = [{key: error[key] for key in ("loc", "msg", "type")} for error in exc.errors()]
                return JSONResponse(
                    status_code=422,
                    content={"message": "; ".join(error["msg"] for error in errors), "detail": errors},
                )

        return handler


router = APIRouter(tags=["print profiles"], route_class=ProfileRoute)
Session = Annotated[AsyncSession, Depends(get_db_session)]
Diameter = Annotated[float, Field(gt=0, le=10, allow_inf_nan=False, strict=True)]
Name = Annotated[str, Field(min_length=1, max_length=128)]


class PrinterParameters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name
    nozzle_diameters: list[Diameter] = Field(default_factory=list, max_length=32)
    comment: str | None = Field(default=None, max_length=1024)

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str) -> str:
        """Do not save invisible names."""
        if not value.strip():
            raise ValueError("Name must not be blank.")
        return value.strip()


class Printer(PrinterParameters):
    id: int

    @classmethod
    def from_db(cls, item: models.Printer) -> "Printer":
        """Decode stored nozzle metadata."""
        return cls(id=item.id, name=item.name, nozzle_diameters=json.loads(item.nozzle_diameters), comment=item.comment)


class ProfileParameters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name
    printer_id: int | None = None
    nozzle_diameter: Diameter | None = None
    notes: str | None = Field(default=None, max_length=4096)
    config: dict[str, JsonValue]

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str) -> str:
        """Do not save invisible names."""
        return PrinterParameters.trim_name(value)

    @field_validator("config")
    @classmethod
    def validate_config(cls, value: dict[str, JsonValue]) -> dict[str, JsonValue]:
        """Validate without dropping unrecognized Orca settings."""
        serialize_config(value)
        return value


class ProfileCreate(ProfileParameters):
    filament_id: int | None = None
    spool_id: int | None = None

    @model_validator(mode="after")
    def exactly_one_owner(self) -> "ProfileCreate":
        """Each snapshot belongs to a product or a spool, never both."""
        if (self.filament_id is None) == (self.spool_id is None):
            raise ValueError("Specify exactly one of filament_id or spool_id.")
        return self


class PrintProfile(ProfileCreate):
    id: int
    created_at: SpoolmanDateTime
    updated_at: SpoolmanDateTime

    @classmethod
    def from_db(cls, item: models.PrintProfile) -> "PrintProfile":
        """Decode the intact saved preset."""
        return cls(
            id=item.id,
            name=item.name,
            filament_id=item.filament_id,
            spool_id=item.spool_id,
            printer_id=item.printer_id,
            nozzle_diameter=item.nozzle_diameter,
            notes=item.notes,
            config=json.loads(item.config),
            created_at=item.created_at,
            updated_at=item.updated_at,
        )


@router.get("/printer")
async def list_printers(db: Session) -> list[Printer]:
    """List printers; these never restrict a profile's applicability."""
    return [Printer.from_db(item) for item in await storage.list_printers(db)]


@router.post("/printer")
async def create_printer(db: Session, body: PrinterParameters) -> Printer:
    """Register a printer and the nozzle sizes it normally uses."""
    return Printer.from_db(await storage.save_printer(db, **body.model_dump()))


@router.put("/printer/{printer_id}")
async def update_printer(db: Session, printer_id: int, body: PrinterParameters) -> Printer:
    """Replace printer metadata."""
    return Printer.from_db(await storage.save_printer(db, printer_id=printer_id, **body.model_dump()))


@router.delete("/printer/{printer_id}")
async def delete_printer(db: Session, printer_id: int) -> Message:
    """Remove a printer without removing its profiles."""
    await storage.delete_printer(db, printer_id)
    return Message(message="Printer removed. Saved profiles have been kept.")


@router.get("/print-profile")
async def list_profiles(
    db: Session,
    filament_id: int | None = None,
    spool_id: int | None = None,
) -> list[PrintProfile]:
    """List shared defaults or the shared and spool-specific snapshots for one spool."""
    if (filament_id is None) == (spool_id is None):
        raise HTTPException(status_code=400, detail="Specify exactly one of filament_id or spool_id.")
    return [
        PrintProfile.from_db(item)
        for item in await storage.list_profiles(db, filament_id=filament_id, spool_id=spool_id)
    ]


@router.post("/print-profile")
async def create_profile(db: Session, body: ProfileCreate) -> PrintProfile:
    """Save an uploaded or edited individual Orca filament preset."""
    return PrintProfile.from_db(await storage.save_profile(db, data=body.model_dump()))


@router.get("/print-profile/{profile_id}")
async def get_profile(db: Session, profile_id: int) -> PrintProfile:
    """Read the saved settings and tuning metadata."""
    return PrintProfile.from_db(await storage.get_profile(db, profile_id))


@router.put("/print-profile/{profile_id}")
async def update_profile(db: Session, profile_id: int, body: ProfileParameters) -> PrintProfile:
    """Replace a snapshot without changing which filament or spool owns it."""
    return PrintProfile.from_db(await storage.save_profile(db, data=body.model_dump(), profile_id=profile_id))


@router.delete("/print-profile/{profile_id}")
async def delete_profile(db: Session, profile_id: int) -> Message:
    """Remove a saved profile."""
    await storage.delete_profile(db, profile_id)
    return Message(message="Profile removed.")


@router.get("/print-profile/{profile_id}/download")
async def download_profile(db: Session, profile_id: int) -> Response:
    """Export the preset without adding compatibility restrictions or resolving inheritance."""
    item = await storage.get_profile(db, profile_id)
    return Response(
        content=item.config,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="orca-filament-{item.id}.json"'},
    )
