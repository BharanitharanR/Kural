import logging
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware

from .capability_registry import get_capability_registry
from .config import get_settings
from .guardian import guardian_service
from .live_token import mint_live_token
from .planner import build_planner, new_request_id
from .schemas import (
    AddMemberRequest,
    CapabilityListResponse,
    CapabilityResponse,
    CreateFamilyRequest,
    CreateFamilyResponse,
    FamilyMessageRequest,
    FamilyMessageResponse,
    GuardianEventRequest,
    GuardianEventResponse,
    LiveTokenResponse,
    MemberResponse,
    PlanRequest,
    PlanResponse,
    RegisterDeviceRequest,
)

settings = get_settings()
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="Extensible voice operating system runtime for Kural.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "kural-api", "environment": settings.app_env}


@app.get(f"{settings.api_prefix}/capabilities", response_model=CapabilityListResponse)
async def list_capabilities() -> CapabilityListResponse:
    registry = get_capability_registry()
    return CapabilityListResponse(
        capabilities=[CapabilityResponse(**capability) for capability in registry.describe()]
    )


@app.post(f"{settings.api_prefix}/plan", response_model=PlanResponse)
async def create_plan(payload: PlanRequest, request: Request) -> PlanResponse:
    if len(payload.text) > settings.max_input_chars:
        raise HTTPException(status_code=413, detail="Request text is too long")

    request_id = new_request_id()
    try:
        planner = build_planner(settings)
        logger.info(
            "Planning request_id=%s provider=%s client=%s",
            request_id,
            planner.name,
            request.client.host if request.client else "unknown",
        )
        return await planner.plan(payload, request_id)
    except ValueError as exc:
        logger.warning("Planning rejected request_id=%s: %s", request_id, exc)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Planner failure request_id=%s", request_id)
        raise HTTPException(status_code=502, detail="Unable to create an action plan right now") from exc


@app.post(f"{settings.api_prefix}/live-token", response_model=LiveTokenResponse)
async def create_live_token() -> LiveTokenResponse:
    try:
        token = await mint_live_token(
            api_key=settings.gemini_api_key,
            model=settings.gemini_live_model,
        )
        logger.info("Minted one-use Gemini Live token for model=%s", token["model"])
        return LiveTokenResponse(**token)
    except ValueError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Gemini Live token creation failed")
        raise HTTPException(
            status_code=502,
            detail="Unable to create a Gemini Live token right now",
        ) from exc


@app.post(f"{settings.api_prefix}/families", response_model=CreateFamilyResponse)
async def create_family(payload: CreateFamilyRequest) -> CreateFamilyResponse:
    family = guardian_service.create_family(payload.name)
    logger.info("Created family_id=%s owner=%s", family.family_id, payload.owner_user_id)
    return CreateFamilyResponse(family_id=family.family_id)


@app.post(f"{settings.api_prefix}/families/{family_id}/members", response_model=MemberResponse)
async def add_family_member(family_id: str, payload: AddMemberRequest) -> MemberResponse:
    try:
        member = guardian_service.add_member(
            family_id=family_id,
            name=payload.name,
            role=payload.role,
            platform=payload.platform,
            preferred_language=payload.preferred_language,
        )
        return MemberResponse(
            member_id=member.member_id,
            family_id=member.family_id,
            name=member.name,
            role=member.role,
            platform=member.platform,
            preferred_language=member.preferred_language,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post(f"{settings.api_prefix}/devices/register")
async def register_device(payload: RegisterDeviceRequest) -> dict[str, str]:
    try:
        member = guardian_service.register_device(payload.member_id, payload.push_token)
        return {"member_id": member.member_id, "status": "registered"}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post(f"{settings.api_prefix}/families/{family_id}/messages", response_model=FamilyMessageResponse)
async def send_family_message(family_id: str, payload: FamilyMessageRequest) -> FamilyMessageResponse:
    try:
        message = guardian_service.send_message(
            family_id=family_id,
            sender_member_id=payload.sender_member_id,
            recipient_member_id=payload.recipient_member_id,
            text=payload.text,
        )
        logger.info(
            "Queued family message=%s family=%s sender=%s recipient=%s",
            message.message_id,
            family_id,
            payload.sender_member_id,
            payload.recipient_member_id,
        )
        return FamilyMessageResponse(
            message_id=message.message_id,
            status=message.status,
            created_at=message.created_at,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post(f"{settings.api_prefix}/guardian/events", response_model=GuardianEventResponse)
async def create_guardian_event(payload: GuardianEventRequest) -> GuardianEventResponse:
    try:
        event = guardian_service.create_guardian_event(
            family_id=payload.family_id,
            parent_member_id=payload.parent_member_id,
            severity=payload.severity,
            category=payload.category,
            summary=payload.summary,
            recommended_action=payload.recommended_action,
            source_type=payload.source_type,
        )
        logger.info(
            "Created guardian event=%s family=%s severity=%s category=%s",
            event.event_id,
            event.family_id,
            event.severity,
            event.category,
        )
        return GuardianEventResponse(
            event_id=event.event_id,
            family_id=event.family_id,
            parent_member_id=event.parent_member_id,
            severity=event.severity,
            category=event.category,
            summary=event.summary,
            recommended_action=event.recommended_action,
            source_type=event.source_type,
            created_at=event.created_at,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get(f"{settings.api_prefix}/families/{family_id}/guardian-events", response_model=list[GuardianEventResponse])
async def list_guardian_events(family_id: str) -> list[GuardianEventResponse]:
    try:
        events = guardian_service.list_events(family_id)
        return [
            GuardianEventResponse(
                event_id=event.event_id,
                family_id=event.family_id,
                parent_member_id=event.parent_member_id,
                severity=event.severity,
                category=event.category,
                summary=event.summary,
                recommended_action=event.recommended_action,
                source_type=event.source_type,
                created_at=event.created_at,
            )
            for event in events
        ]
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
