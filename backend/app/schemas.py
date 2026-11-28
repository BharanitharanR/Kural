from enum import StrEnum
from typing import Any
from pydantic import BaseModel, Field, ConfigDict


class ActionName(StrEnum):
    CAPTURE_PHOTO = "capture_photo"
    SEND_PHOTO = "send_photo"
    CREATE_REMINDER = "create_reminder"
    OPEN_APP = "open_app"
    NAVIGATE = "navigate"
    SHARE_TEXT = "share_text"


class PlanRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=4000)
    language: str | None = Field(default=None, max_length=32)
    relationships: dict[str, str] = Field(default_factory=dict)
    available_tools: list[ActionName] | None = None
    locale: str = Field(default="en-IN", max_length=24)


class PlannedAction(BaseModel):
    name: ActionName
    arguments: dict[str, Any] = Field(default_factory=dict)
    requires_confirmation: bool = False


class PlanResponse(BaseModel):
    request_id: str
    provider: str
    spoken_response: str
    actions: list[PlannedAction] = Field(default_factory=list)
    needs_clarification: bool = False
    clarification_question: str | None = None
    safety_notes: list[str] = Field(default_factory=list)


class LiveTokenResponse(BaseModel):
    token: str
    model: str
    expires_at: str
