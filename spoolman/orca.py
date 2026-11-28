"""Validation and lossless serialization of individual Orca filament presets."""

import json

from pydantic import JsonValue

MAX_CONFIG_BYTES = 65535


def serialize_config(config: dict[str, JsonValue]) -> str:
    """Validate a filament preset while retaining unknown keys and inheritance references."""
    if config.get("type", "filament") != "filament":
        raise ValueError(
            "Only individual Orca filament JSON presets are supported, not printer/process presets or bundles."
        )
    name = config.get("name") or config.get("filament_settings_id")
    if not name or not isinstance(name, (str, list)):
        raise ValueError("The Orca preset must have a name or filament_settings_id.")
    if isinstance(name, list) and not all(isinstance(item, str) and item.strip() for item in name):
        raise ValueError("filament_settings_id must contain non-empty strings.")
    if isinstance(name, str) and not name.strip():
        raise ValueError("The Orca preset name must not be blank.")
    metadata = {"type", "name", "filament_settings_id", "from", "version", "setting_id", "instantiation", "inherits"}
    if not config.get("inherits") and not config.keys() - metadata:
        raise ValueError("The Orca preset must contain settings or inherit a base preset.")
    try:
        encoded = json.dumps(config, allow_nan=False)
    except ValueError as exc:
        raise ValueError("Orca preset values must be finite JSON numbers.") from exc
    if len(encoded.encode("utf-8")) > MAX_CONFIG_BYTES:
        raise ValueError(f"The Orca preset must not exceed {MAX_CONFIG_BYTES} encoded bytes.")
    return encoded
