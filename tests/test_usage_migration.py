"""The usage schema adds identities without changing existing inventory quantities."""

from pathlib import Path
from uuid import UUID

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text


def test_existing_spools_keep_data_and_receive_distinct_stable_identities(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Upgrade real legacy rows, then repeat the upgrade without replacing their identities."""
    monkeypatch.setenv("SPOOLMAN_DIR_DATA", str(tmp_path))
    monkeypatch.setenv("SPOOLMAN_DB_TYPE", "sqlite")
    root = Path(__file__).resolve().parents[1]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "migrations"))
    command.upgrade(config, "c8e41a2b9f70")
    engine = create_engine("sqlite:///" + str(tmp_path / "spoolman.db"))
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO filament (id, registered, name, density, diameter) "
                    "VALUES (1, '2026-11-26', 'PLA', 1.24, 1.75)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO spool (id, registered, filament_id, used_weight, initial_weight, archived) "
                    "VALUES (1, '2026-11-26', 1, 123, 1000, 0), (2, '2026-11-26', 1, 456, 1000, 0)"
                )
            )
        command.upgrade(config, "head")
        with engine.connect() as connection:
            rows = connection.execute(text("SELECT id, used_weight, usage_uuid FROM spool ORDER BY id")).all()
            assert [(row[0], row[1]) for row in rows] == [(1, 123), (2, 456)]
            identities = [row[2] for row in rows]
            assert len(set(identities)) == 2
            for identity in identities:
                UUID(identity)
        command.upgrade(config, "head")
        with engine.connect() as connection:
            assert connection.execute(text("SELECT usage_uuid FROM spool ORDER BY id")).scalars().all() == identities
    finally:
        engine.dispose()
