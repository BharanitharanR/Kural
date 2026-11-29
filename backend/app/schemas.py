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
    # Optional device context, e.g. {"now": "2026-11-29T07:00:00+05:30"} so relative times can be resolved.
    context: dict[str, Any] | None = None
    # Stable per-device id so the backend can recover the user's last mission ("when are they coming?").
    session_id: str | None = Field(default=None, max_length=128)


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


class CapabilityResponse(BaseModel):
    id: str
    name: str
    description: str
    version: str
    type: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    permissions: list[str]
    requires_confirmation: bool
    supports_verification: bool


class CapabilityListResponse(BaseModel):
    capabilities: list[CapabilityResponse]


class VehicleMissionCreateRequest(BaseModel):
    session_id: str | None = Field(default=None, max_length=128)


class VehicleMissionMessageRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    image_data_url: str | None = Field(default=None, max_length=15_000_000)


class VehicleMissionResponse(BaseModel):
    mission_id: str
    status: str
    vehicle: dict[str, Any] = Field(default_factory=dict)
    problem: dict[str, Any] = Field(default_factory=dict)
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    ai_assessment: dict[str, Any] = Field(default_factory=dict)
    next_question: str | None = None
    transcript: list[dict[str, Any]] = Field(default_factory=list)
    result: dict[str, Any] = Field(default_factory=dict)


class ScenarioPipelineRequest(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    session_id: str | None = Field(default=None, max_length=128)


class ScenarioPipelineResponse(BaseModel):
    pipeline_id: str
    session_id: str
    persona: str
    title: str
    goal: str
    context: dict[str, Any] = Field(default_factory=dict)
    steps: list[dict[str, Any]] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list)
    success_criteria: list[str] = Field(default_factory=list)
    pending_questions: list[str] = Field(default_factory=list)
    raw_request: str


class HumanAPIMissionRequest(BaseModel):
    goal: str = Field(min_length=1, max_length=2000)
    # Stable per-device id so the backend can recover the user's last mission ("when are they coming?").
    session_id: str | None = Field(default=None, max_length=128)


class HumanAPICallRequest(BaseModel):
    goal: str = Field(min_length=1, max_length=2000)
    phone_number: str = Field(min_length=8, max_length=32)
    # Stable per-device id so the backend can recover the user's last mission ("when are they coming?").
    session_id: str | None = Field(default=None, max_length=128)


class HumanAPIApprovalRequest(BaseModel):
    approved: bool


class HumanAPIMissionResponse(BaseModel):
    mission_id: str
    status: str
    goal: str
    provider_name: str
    provider_phone: str
    provider_language: str
    result: dict[str, Any] = Field(default_factory=dict)
    transcript: list[dict[str, str]] = Field(default_factory=list)
    approval_required: bool = True
    approved: bool = False


class MemberRole(StrEnum):
    PARENT = "parent"
    SON = "son"
    DAUGHTER = "daughter"
    TRUSTED_CONTACT = "trusted_contact"


class Platform(StrEnum):
    ANDROID = "android"
    IOS = "ios"


class GuardianSeverity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class CreateFamilyRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    owner_user_id: str = Field(min_length=1, max_length=128)


class CreateFamilyResponse(BaseModel):
    family_id: str


class AddMemberRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    role: MemberRole
    platform: Platform
    preferred_language: str = Field(default="en-IN", max_length=24)


class MemberResponse(BaseModel):
    member_id: str
    family_id: str
    name: str
    role: MemberRole
    platform: Platform
    preferred_language: str


class RegisterDeviceRequest(BaseModel):
    member_id: str
    push_token: str = Field(min_length=1, max_length=4096)


class FamilyMessageRequest(BaseModel):
    sender_member_id: str
    recipient_member_id: str
    text: str = Field(min_length=1, max_length=4000)


class FamilyMessageResponse(BaseModel):
    message_id: str
    status: str
    created_at: str


class GuardianEventRequest(BaseModel):
    family_id: str
    parent_member_id: str
    severity: GuardianSeverity
    category: str = Field(min_length=1, max_length=64)
    summary: str = Field(min_length=1, max_length=1000)
    recommended_action: str = Field(min_length=1, max_length=1000)
    source_type: str = Field(default="message", max_length=32)


class GuardianEventResponse(BaseModel):
    event_id: str
    family_id: str
    parent_member_id: str
    severity: GuardianSeverity
    category: str
    summary: str
    recommended_action: str
    source_type: str
    created_at: str


class HelpCategory(StrEnum):
    ELECTRICIAN = "electrician"
    PLUMBER = "plumber"
    MECHANIC = "mechanic"
    PHARMACY = "pharmacy"
    OTHER = "other"


class MissionLocation(BaseModel):
    address: str | None = Field(default=None, max_length=500)
    lat: float | None = None
    lng: float | None = None
    radius_m: int = Field(default=5000, ge=500, le=50000)
    # Live location from the device (GPS / browser): how precise, and how old.
    accuracy_m: float | None = None
    captured_at: str | None = Field(default=None, max_length=40)
    source: str | None = Field(default=None, max_length=32)  # "gps" | "browser" | "home"


class HelpMissionRequest(BaseModel):
    problem: str = Field(min_length=1, max_length=2000)
    category: HelpCategory
    location: MissionLocation
    locale: str = Field(default="en-IN", max_length=24)
    # Stable per-device id so the backend can recover the user's last mission ("when are they coming?").
    session_id: str | None = Field(default=None, max_length=128)
    # The web studio never makes real calls: it asks for a simulated phone line whatever the server is set to.
    simulate: bool = False
    # The family's own limits for the negotiation (never overridden by the model).
    ceiling_inr: int | None = Field(default=None, ge=0)
    target_inr: int | None = Field(default=None, ge=0)
    allow: str | None = Field(default=None, max_length=300)  # e.g. "generic substitutes ok, any brand"


class MemoryTurn(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)
    role: str = Field(pattern="^(user|kural)$")
    text: str = Field(min_length=1, max_length=4000)


class MemoryFact(BaseModel):
    kind: str = Field(min_length=1, max_length=64)
    text: str = Field(min_length=1, max_length=4000)
    tags: list[str] = Field(default_factory=list, max_length=12)


class MemoryRecall(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=6, ge=1, le=20)


class CallPersonRequest(BaseModel):
    relationship: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    phone: str = Field(min_length=8, max_length=32)
    goal: str = Field(min_length=1, max_length=2000)
    locale: str = Field(default="en-IN", max_length=24)
    # Stable per-device id so the backend can recover the user's last mission ("when are they coming?").
    session_id: str | None = Field(default=None, max_length=128)
    # check_in: a wellbeing call (e.g. an NRI son asking Kural to check on his mother): talk, then report what
    # they said. Otherwise the rescue flow: find out where they are and send a mechanic if they need one.
    check_in: bool = False
    simulate: bool = False
    # Language to speak ON the call (e.g. Tamil for mom); `locale` is the language of the report back to the user.
    call_locale: str | None = Field(default=None, max_length=24)


class HelpMissionResponse(BaseModel):
    mission_id: str
    status: str
    steps: list[dict[str, Any]] = Field(default_factory=list)
    result_summary: str | None = None
    spoken_update: str | None = None
    # Present while status == "choosing": [{index, name, distance_m, rating, open_now, address}]. No phone numbers.
    options: list[dict[str, Any]] = Field(default_factory=list)
    # What was said on the phone so far ({speaker: kural|person, text}), so the studio can show the call live.
    transcript: list[dict[str, Any]] = Field(default_factory=list)


class HelpChoiceRequest(BaseModel):
    # "1".."3", "auto" (Kural decides), or part of a provider's name.
    choice: str = Field(min_length=1, max_length=120)


class HelpMissionDetailResponse(HelpMissionResponse):
    problem: str
    category: str
    location: dict[str, Any] = Field(default_factory=dict)
    providers: list[dict[str, Any]] = Field(default_factory=list)


class CallPersonResponse(HelpMissionResponse):
    relationship: str
    name: str
    location: dict[str, Any] = Field(default_factory=dict)


class PrescriptionRead(BaseModel):
    """A prescription photo or PDF, base64, read by the server's Gemini key (for visitors without their own)."""
    mime_type: str = Field(pattern=r"^(image/(jpeg|png|webp|heic|heif)|application/pdf)$")
    data: str = Field(min_length=10, max_length=11_000_000)  # ~8 MB file
