"""Explicit protected response shapes; never expose an adapter row."""
from uuid import UUID
from pydantic import BaseModel


class PersonalResponse(BaseModel):
    person_id: UUID
    display_name: str
    home_id: UUID
    home_label: str


class PersonalPage(BaseModel):
    items: list[PersonalResponse]
    total: int
    limit: int
    offset: int


class SensitiveResponse(BaseModel):
    person_id: UUID
    accommodation_note: str
