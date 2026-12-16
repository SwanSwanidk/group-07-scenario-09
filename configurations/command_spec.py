from __future__ import annotations
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal, Mapping

@dataclass(frozen=True)
class CommandSpec:
    """Describe the Python type and permitted values for one command."""

    value_type: type
    allowed_values: tuple[object, ...]

    def accepts(self, value: object) -> bool:
        # Check the exact type: Python considers True an int, but JSON true
        # must not be accepted as the number 1 (or the other way around).
        return type(value) is self.value_type and value in self.allowed_values
