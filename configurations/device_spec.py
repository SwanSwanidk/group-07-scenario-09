from __future__ import annotations
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal, Mapping
from configurations.command_spec import CommandSpec

@dataclass(frozen=True)
class DeviceSpec:
    """Describe one configured sensor or actuator."""

    kind: Literal["sensor", "actuator"]
    metric: str | None = None
    # An empty command map is a known sensor with no commands, not an unknown ID.
    commands: Mapping[str, CommandSpec] = MappingProxyType({})
