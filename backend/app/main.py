import asyncio
import logging
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from .capability_registry import get_capability_registry
from .config import get_settings
from .guardian import guardian_service
from .human_api import HumanAPIMissionRuntime
from .help_rescue import HelpRescueRuntime, demo_provider_phone
from .exotel_voice import build_exotel_adapter
from .live_token import mint_live_token
from .mission_store import MissionStore
from .vehicle_mission import VehicleMissionRuntime
from .scenario_pipeline import ScenarioPipelineRuntime
from .memory import mask_phones, memory
from .simulated_calls import SimulatedCalls, simulate_calls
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
    HumanAPIApprovalRequest,
    HumanAPIMissionRequest,
    HumanAPICallRequest,
    HumanAPIMissionResponse,
    LiveTokenResponse,
    VehicleMissionCreateRequest,
    VehicleMissionMessageRequest,
    VehicleMissionResponse,
    ScenarioPipelineRequest,
    ScenarioPipelineResponse,
    HelpMissionRequest,
    MemoryFact,
    MemoryRecall,
    MemoryTurn,
    PrescriptionRead,
    HelpChoiceRequest,
    HelpMissionResponse,
    HelpMissionDetailResponse,
    CallPersonRequest,
    CallPersonResponse,
    MemberResponse,
    PlanRequest,
    PlanResponse,
    RegisterDeviceRequest,
)

settings = get_settings()
mission_store = MissionStore()
import os as _os
from .negotiation import gemini_search
# MemBannk is the dialogue engine's memory; web research (Google Search via Gemini) needs a Gemini key.
help_rescue_runtime = HelpRescueRuntime(
    store=mission_store,
    memory=memory if _os.getenv("KURAL_MEMORY", "1") != "0" else None,
    search_fn=gemini_search if (_os.getenv("GEMINI_API_KEY") and _os.getenv("KURAL_RESEARCH", "1") != "0") else None,
)
human_api_runtime = HumanAPIMissionRuntime(store=mission_store)
vehicle_mission_runtime = VehicleMissionRuntime(store=mission_store)
scenario_pipeline_runtime = ScenarioPipelineRuntime()
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)
if simulate_calls():
    logger.warning("SIMULATED CALLS: help missions use a pretend phone line (set HELP_SIMULATE_CALLS=0 and Exotel keys for real calls)")
elif demo_provider_phone():
    logger.warning("HELP DEMO MODE: every provider call/WhatsApp goes to HELP_DEMO_PROVIDER_PHONE (…%s), not real businesses",
                   demo_provider_phone()[-2:])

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
    conversation_id = payload.session_id or "default"
    await memory.append_turn(conversation_id, "user", payload.text)
    try:
        # Recover active mission context before invoking the generic planner.
        if payload.session_id:
            mission = human_api_runtime.find_active(payload.session_id) or help_rescue_runtime.find_active(payload.session_id)
            if mission:
                text = payload.text.lower()
                if any(term in text for term in ("when", "coming", "eta", "what time", "how much", "charge", "said", "say")):
                    if hasattr(mission, "result") and mission.result:
                        result = mission.result
                        if any(term in text for term in ("when", "coming", "eta", "what time")) and result.get("availability"):
                            response = PlanResponse(
                                request_id=request_id,
                                provider="mission-context",
                                spoken_response=f"{mission.provider.name} said they can come at {result['availability']}.",
                            )
                            await memory.append_turn(conversation_id, "assistant", response.spoken_response)
                            return response
                        if any(term in text for term in ("how much", "charge")) and result.get("visit_charge_inr") is not None:
                            response = PlanResponse(
                                request_id=request_id,
                                provider="mission-context",
                                spoken_response=f"The visit charge is ₹{result['visit_charge_inr']}.",
                            )
                            await memory.append_turn(conversation_id, "assistant", response.spoken_response)
                            return response
                    if getattr(mission, "result_summary", None):
                        response = PlanResponse(
                            request_id=request_id,
                            provider="mission-context",
                            spoken_response=mission.result_summary,
                        )
                        await memory.append_turn(conversation_id, "assistant", response.spoken_response)
                        return response

        planner = build_planner(settings)
        memory_hits = await memory.recall(conversation_id, payload.text, limit=4)
        planner_payload = payload
        if memory_hits:
            memory_context = "\n".join(f"- {hit}" for hit in memory_hits)
            planner_payload = payload.model_copy(
                update={
                    "text": f"[Relevant Kural memory]\n{memory_context}\n\n[Current user request]\n{payload.text}"
                }
            )
        logger.info(
            "Planning request_id=%s provider=%s client=%s session=%s",
            request_id,
            planner.name,
            request.client.host if request.client else "unknown",
            payload.session_id,
        )
        response = await planner.plan(planner_payload, request_id)
        await memory.append_turn(conversation_id, "assistant", response.spoken_response)
        return response
    except ValueError as exc:
        logger.warning("Planning rejected request_id=%s: %s", request_id, exc)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Planner failure request_id=%s", request_id)
        raise HTTPException(status_code=502, detail="Unable to create an action plan right now") from exc


@app.post(
    f"{settings.api_prefix}/missions/vehicle",
    response_model=VehicleMissionResponse,
)
async def create_vehicle_mission(payload: VehicleMissionCreateRequest) -> VehicleMissionResponse:
    session_id = payload.session_id or new_request_id()
    mission = vehicle_mission_runtime.create(session_id)
    mission.next_question = "What is wrong with your vehicle?"
    vehicle_mission_runtime._persist(mission)
    return VehicleMissionResponse(**mission.__dict__)


@app.post(
    f"{settings.api_prefix}/missions/vehicle/{{mission_id}}/message",
    response_model=VehicleMissionResponse,
)
async def vehicle_mission_message(
    mission_id: str,
    payload: VehicleMissionMessageRequest,
) -> VehicleMissionResponse:
    try:
        mission = await vehicle_mission_runtime.process(
            mission_id,
            payload.text,
            payload.image_data_url,
        )
        return VehicleMissionResponse(**mission.__dict__)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Vehicle mission processing failed")
        raise HTTPException(status_code=502, detail="Vehicle mission processing failed") from exc


@app.post(
    f"{settings.api_prefix}/missions/vehicle/{{mission_id}}/contact",
    response_model=VehicleMissionResponse,
)
async def vehicle_mission_contact(mission_id: str) -> VehicleMissionResponse:
    try:
        mission = await vehicle_mission_runtime.contact_mechanic(mission_id)
        return VehicleMissionResponse(**mission.__dict__)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post(
    f"{settings.api_prefix}/pipelines/design",
    response_model=ScenarioPipelineResponse,
)
async def design_scenario_pipeline(payload: ScenarioPipelineRequest) -> ScenarioPipelineResponse:
    try:
        pipeline = await scenario_pipeline_runtime.design(payload.text, payload.session_id)
        return ScenarioPipelineResponse(**pipeline.as_dict())
    except Exception as exc:
        logger.exception("Scenario pipeline design failed")
        raise HTTPException(status_code=502, detail="Unable to design scenario pipeline") from exc


@app.get(
    f"{settings.api_prefix}/pipelines/{{pipeline_id}}",
    response_model=ScenarioPipelineResponse,
)
async def get_scenario_pipeline(pipeline_id: str) -> ScenarioPipelineResponse:
    try:
        return ScenarioPipelineResponse(**scenario_pipeline_runtime.get(pipeline_id).as_dict())
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post(f"{settings.api_prefix}/live-token", response_model=LiveTokenResponse)
async def create_live_token(request: Request) -> LiveTokenResponse:
    if _public(request) and not _share_key():
        raise HTTPException(status_code=403, detail="Use your own Gemini key on this page.")
    _limit(request, "live-token", int(_os.getenv("KURAL_PUBLIC_TOKENS_PER_HOUR", "40")),
           int(_os.getenv("KURAL_PUBLIC_TOKENS_TOTAL_PER_HOUR", "400")))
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


def _mission_response(mission) -> HumanAPIMissionResponse:
    return HumanAPIMissionResponse(
        mission_id=mission.mission_id,
        status=mission.status,
        goal=mission.goal,
        provider_name=mission.provider.name,
        provider_phone=mission.provider.phone,
        provider_language=mission.provider.language,
        result=mission.result,
        transcript=mission.transcript,
        approval_required=mission.approval_required,
        approved=mission.approved,
    )


def _help_call_adapter(simulate: bool = False):
    """Real phone calls through Exotel, or the pretend line when calls are simulated (asked for by the request, as the
    web studio always does; the docker-compose default; or no Exotel account)."""
    if simulate or simulate_calls():
        return SimulatedCalls(help_rescue_runtime)
    try:
        return build_exotel_adapter(
            api_key=settings.exotel_api_key,
            api_token=settings.exotel_api_token,
            account_sid=settings.exotel_account_sid,
            exophone=settings.exotel_number,
            public_base_url=settings.kural_public_url,
            gemini_api_key=settings.gemini_api_key,
            gemini_live_model=settings.gemini_live_model,
        )
    except ValueError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def _help_response(mission) -> HelpMissionResponse:
    return HelpMissionResponse(
        mission_id=mission.mission_id,
        status=mission.status,
        steps=mission.steps,
        result_summary=mission.result_summary,
        spoken_update=mission.spoken_update,
        options=getattr(mission, "options", []),
        transcript=[{"speaker": t.get("speaker"), "text": t.get("text", "")} for t in getattr(mission, "transcript", [])][-40:],
    )


def _help_detail_response(mission) -> HelpMissionDetailResponse:
    return HelpMissionDetailResponse(
        **_help_response(mission).model_dump(),
        problem=mission.problem,
        category=mission.category,
        location=mission.location,
        providers=[
            {
                "provider_id": p.provider_id,
                "name": p.name,
                "phone": p.phone,
                "category": p.category,
                "lat": p.lat,
                "lng": p.lng,
                "address": p.address,
                "source": p.source,
            }
            for p in mission.providers
        ],
    )


def _call_person_response(mission) -> CallPersonResponse:
    return CallPersonResponse(
        mission_id=mission.mission_id,
        status=mission.status,
        steps=mission.steps,
        result_summary=mission.result_summary,
        spoken_update=mission.spoken_update,
        relationship=mission.relationship,
        name=mission.name,
        location=mission.location,
    )


def _public(request: Request) -> bool:
    """True for requests that came in through the public share link (nginx sets X-Kural-Edge: public). Strangers get
    simulated calls only and no access to this family's MemBannk memory."""
    return request.headers.get("x-kural-edge", "").lower() == "public"


def _public_real_calls() -> bool:
    return _os.getenv("KURAL_PUBLIC_REAL_CALLS", "0") == "1"


def _share_key() -> bool:
    """Visitors without their own Gemini key may use the server's (through one-use Live tokens; never the key)."""
    return bool(settings.gemini_api_key) and _os.getenv("KURAL_SHARE_KEY", "1") != "0"


import time as _time
from collections import defaultdict as _defaultdict, deque as _deque
_hits: dict[str, _deque] = _defaultdict(_deque)


def _limit(request: Request, bucket: str, per_hour: int, total_per_hour: int | None = None) -> None:
    """Simple in-memory limits for public visitors, so a shared link cannot burn the owner's Gemini quota."""
    if not _public(request):
        return
    ip = (request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (request.client.host if request.client else "?"))
    now = _time.monotonic()
    for key, cap in ((f"{bucket}:{ip}", per_hour), (f"{bucket}:*", total_per_hour)):
        if not cap:
            continue
        q = _hits[key]
        while q and now - q[0] > 3600:
            q.popleft()
        if len(q) >= cap:
            raise HTTPException(status_code=429, detail="This demo is busy. Please try again in a while.")
    for key, cap in ((f"{bucket}:{ip}", per_hour), (f"{bucket}:*", total_per_hour)):
        if cap:
            _hits[key].append(now)


@app.post(f"{settings.api_prefix}/prescription/read")
async def read_prescription(payload: PrescriptionRead, request: Request) -> dict:
    """Read the medicines from a prescription photo/PDF with the server's Gemini key (for visitors without a key)."""
    if not _share_key():
        raise HTTPException(status_code=503, detail="No server Gemini key")
    _limit(request, "prescription", 10, 100)
    import base64, json as _json
    from google import genai
    from google.genai import types
    try:
        raw = base64.b64decode(payload.data, validate=True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="data must be base64") from exc
    ask = ('Read this prescription. Reply with ONLY JSON: {"patient": "...", "doctor": "...", "date": "...", "medicines": '
           '[{"name": "...", "strength": "...", "dose": "e.g. 1-0-1", "per_day": number, "days": number or null, '
           '"quantity": number or null}], "notes": "..."}. Use only what is written; "" if unreadable.')
    client = genai.Client(api_key=settings.gemini_api_key)
    from .help_rescue import cool_down, text_models
    last = None
    for model in text_models()[:4]:
        try:
            r = await asyncio.wait_for(client.aio.models.generate_content(
                model=model, contents=[types.Part.from_bytes(data=raw, mime_type=payload.mime_type), ask],
                config=types.GenerateContentConfig(response_mime_type="application/json")), timeout=30)
            return _json.loads(r.text)
        except Exception as exc:
            last = exc
            cool_down(model, exc)
    raise HTTPException(status_code=502, detail=f"Could not read the prescription ({type(last).__name__})")


@app.post(f"{settings.api_prefix}/memory/turn")
async def memory_turn(payload: MemoryTurn, request: Request) -> dict:
    if _public(request):
        return {"saved": False}
    """The web studio talks to Gemini from the browser; it saves each turn here so MemBannk sees it too."""
    await memory.append_turn(f"web-{payload.session_id}", payload.role, mask_phones(payload.text))
    return {"saved": True}


@app.post(f"{settings.api_prefix}/memory/fact")
async def memory_fact(payload: MemoryFact, request: Request) -> dict:
    if _public(request):
        return {"saved": False}
    """Something Kural should remember (the family's limits, Mom's medicines, ...), tagged, in MemBannk."""
    await memory.save_fact(payload.kind, payload.text, payload.tags)
    return {"saved": True}


@app.post(f"{settings.api_prefix}/memory/recall")
async def memory_recall(payload: MemoryRecall, request: Request) -> dict:
    if _public(request):
        return {"items": []}
    """What Kural knows that matches the query, as short lines (POST: the query never goes in a URL)."""
    return {"items": await memory.recall_context(payload.query, payload.limit)}


@app.post(
    f"{settings.api_prefix}/missions/help",
    response_model=HelpMissionResponse,
)
async def create_help_mission(payload: HelpMissionRequest, request: Request) -> HelpMissionResponse:
    _limit(request, "mission", 20, 200)
    if _public(request) and not _public_real_calls():
        payload.simulate = True
    mission = help_rescue_runtime.create_help(
        problem=payload.problem,
        category=payload.category.value,
        session_id=payload.session_id,
        location=payload.location.model_dump(exclude_none=True),
        locale=payload.locale,
        limits={"ceiling_inr": payload.ceiling_inr, "target_inr": payload.target_inr, "allow": payload.allow},
    )
    adapter = _help_call_adapter(payload.simulate)

    import asyncio
    asyncio.create_task(help_rescue_runtime.run_help(mission.mission_id, adapter))
    return _help_response(mission)


@app.post(
    f"{settings.api_prefix}/missions/call-person",
    response_model=CallPersonResponse,
)
async def create_call_person_mission(payload: CallPersonRequest, request: Request) -> CallPersonResponse:
    _limit(request, "mission", 20, 200)
    if _public(request) and not _public_real_calls():
        payload.simulate = True
    mission = help_rescue_runtime.create_call_person(
        relationship=payload.relationship,
        name=payload.name,
        phone=payload.phone,
        goal=payload.goal,
        locale=payload.locale,
        session_id=payload.session_id,
        check_in=payload.check_in,
        call_locale=payload.call_locale,
    )
    adapter = _help_call_adapter(payload.simulate)

    import asyncio
    asyncio.create_task(help_rescue_runtime.run_call_person(mission.mission_id, adapter))
    return _call_person_response(mission)


@app.get(
    f"{settings.api_prefix}/missions/{{mission_id}}",
    response_model=HelpMissionResponse,
)
async def get_help_rescue_mission(mission_id: str) -> HelpMissionResponse:
    try:
        return _help_response(help_rescue_runtime.get(mission_id))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post(
    f"{settings.api_prefix}/missions/{{mission_id}}/choice",
    response_model=HelpMissionResponse,
)
async def choose_help_provider(mission_id: str, payload: HelpChoiceRequest) -> HelpMissionResponse:
    try:
        mission = help_rescue_runtime.choose(mission_id, payload.choice)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await asyncio.sleep(0)  # let the mission task move past "choosing" so the reply shows the pick
    return _help_response(mission)


@app.get(
    f"{settings.api_prefix}/missions/{{mission_id}}/detail",
    response_model=HelpMissionDetailResponse,
)
async def get_help_rescue_mission_detail(mission_id: str) -> HelpMissionDetailResponse:
    try:
        mission = help_rescue_runtime.get(mission_id)
        if not hasattr(mission, "problem"):
            raise ValueError("Not a help mission")
        return _help_detail_response(mission)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post(
    f"{settings.api_prefix}/missions/human-api/mock",
    response_model=HumanAPIMissionResponse,
)
async def create_mock_human_api_mission(
    payload: HumanAPIMissionRequest,
) -> HumanAPIMissionResponse:
    mission = human_api_runtime.create(payload.goal, session_id=payload.session_id)
    logger.info("Created Human API mission=%s", mission.mission_id)
    mission = await human_api_runtime.run_mock_call(mission.mission_id)
    logger.info(
        "Mock Human API mission=%s status=%s provider=%s",
        mission.mission_id,
        mission.status,
        mission.provider.name,
    )
    return _mission_response(mission)


@app.post(
    f"{settings.api_prefix}/missions/human-api/call",
    response_model=HumanAPIMissionResponse,
)
async def create_real_human_api_call(
    payload: HumanAPICallRequest,
) -> HumanAPIMissionResponse:
    try:
        adapter = build_exotel_adapter(
            api_key=settings.exotel_api_key,
            api_token=settings.exotel_api_token,
            account_sid=settings.exotel_account_sid,
            exophone=settings.exotel_number,
            public_base_url=settings.kural_public_url,
            gemini_api_key=settings.gemini_api_key,
            gemini_live_model=settings.gemini_live_model,
        )
        mission = human_api_runtime.create(payload.goal, session_id=payload.session_id)
        mission.provider.phone = payload.phone_number
        mission.status = "CONTACTING_PROVIDER"
        call = await adapter.start_call(mission.mission_id, payload.phone_number)
        mission.result = {"call_sid": call["call_sid"], "call_status": call["status"]}
        human_api_runtime._persist(mission)
        logger.info(
            "Started real Human API call mission=%s call_sid=%s target=%s",
            mission.mission_id,
            call["call_sid"],
            payload.phone_number,
        )
        return _mission_response(mission)
    except ValueError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Unable to start Human API call")
        raise HTTPException(status_code=502, detail="Unable to start the phone call") from exc


@app.websocket(f"{settings.api_prefix}/missions/human-api/telephony/stream")
async def human_api_telephony_stream(websocket: WebSocket) -> None:
    # Exotel strips query parameters from StreamUrl, so mission_id is usually absent here;
    # the adapter then matches the call by Exotel's call_sid from the "start" event.
    mission_id = websocket.query_params.get("mission_id")

    def resolve_mission(call_sid: str | None, params: dict) -> str | None:
        if call_sid:
            return (
                human_api_runtime.find_by_call_sid(call_sid)
                or help_rescue_runtime.find_by_call_sid(call_sid)
            )
        return None

    def resolve_transcript(resolved_mission_id: str, speaker: str, language: str, text: str) -> None:
        try:
            help_rescue_runtime.attach_transcript(resolved_mission_id, speaker, language, text)
        except ValueError:
            try:
                mission = human_api_runtime.get(resolved_mission_id)
                mission.transcript.append({"speaker": speaker, "language": language, "text": text})
                human_api_runtime._persist(mission)
            except ValueError:
                pass

    def resolve_prompt(resolved_mission_id: str) -> str:
        try:
            return help_rescue_runtime.get_voice_prompt(resolved_mission_id)
        except ValueError:
            return (
                "You are Kural, an AI voice operating system, calling on behalf of the user. "
                "Start by greeting the person and explain that you are Kural, an AI voice operating system. "
                "Reply in the language the other person is speaking. Keep responses short and conversational."
            )

    try:
        adapter = build_exotel_adapter(
            api_key=settings.exotel_api_key,
            api_token=settings.exotel_api_token,
            account_sid=settings.exotel_account_sid,
            exophone=settings.exotel_number,
            public_base_url=settings.kural_public_url,
            gemini_api_key=settings.gemini_api_key,
            gemini_live_model=settings.gemini_live_model,
        )
        if mission_id:
            try:
                help_rescue_runtime.get(mission_id)
            except ValueError:
                human_api_runtime.get(mission_id)  # reject unknown ids
        bridged = await adapter.bridge(
            websocket,
            mission_id,
            resolve_mission,
            prompt_resolver=resolve_prompt,
            options_resolver=help_rescue_runtime.call_options,
            transcript_sink=resolve_transcript,
        )
        if bridged:
            try:
                completed = human_api_runtime.update_result_from_transcript(bridged)
                completed.status = "CALL_COMPLETED"
                human_api_runtime._persist(completed)
            except ValueError:
                pass
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.exception("Human API telephony bridge failed")
        if websocket.client_state.value != "DISCONNECTED":
            await websocket.close(code=1011, reason="telephony bridge failed")


@app.get(
    f"{settings.api_prefix}/missions/human-api/{{mission_id}}",
    response_model=HumanAPIMissionResponse,
)
async def get_human_api_mission(mission_id: str) -> HumanAPIMissionResponse:
    try:
        return _mission_response(human_api_runtime.get(mission_id))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post(
    f"{settings.api_prefix}/missions/human-api/{{mission_id}}/approval",
    response_model=HumanAPIMissionResponse,
)
async def approve_human_api_mission(
    mission_id: str,
    payload: HumanAPIApprovalRequest,
) -> HumanAPIMissionResponse:
    try:
        mission = human_api_runtime.get(mission_id)
        if not payload.approved:
            mission.status = "CANCELLED"
            human_api_runtime._persist(mission)
            return _mission_response(mission)
        mission = await human_api_runtime.approve(mission_id)
        logger.info("Human API mission=%s approved and committed", mission_id)
        return _mission_response(mission)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post(f"{settings.api_prefix}/families", response_model=CreateFamilyResponse)
async def create_family(payload: CreateFamilyRequest) -> CreateFamilyResponse:
    family = guardian_service.create_family(payload.name)
    logger.info("Created family_id=%s owner=%s", family.family_id, payload.owner_user_id)
    return CreateFamilyResponse(family_id=family.family_id)


@app.post(f"{settings.api_prefix}/families/{{family_id}}/members", response_model=MemberResponse)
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


@app.post(f"{settings.api_prefix}/families/{{family_id}}/messages", response_model=FamilyMessageResponse)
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


@app.get(f"{settings.api_prefix}/families/{{family_id}}/guardian-events", response_model=list[GuardianEventResponse])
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


@app.get(f"{settings.api_prefix}/web-config")
async def web_config(request: Request) -> dict:
    """What the browser version needs to know. No secrets: the user's own Gemini key stays in their browser."""
    public = _public(request)
    return {
        "live_model": settings.gemini_live_model,
        "simulated_calls": simulate_calls() or (public and not _public_real_calls()),
        "public": public,
        "server_key": _share_key(),
    }


# Web Kural (browser version of the tablet app). Mounted last so every API route above wins.
from fastapi.staticfiles import StaticFiles

# Kural OS site with the Scenario Studio (docs/index.html), at /studio. In docker compose the repo's docs/ folder is
# mounted at /app/docs; STUDIO_DIR overrides. Mounted before "/" so it wins.
_STUDIO_DIR = __import__("pathlib").Path(__import__("os").getenv("STUDIO_DIR", "/app/docs"))
if not _STUDIO_DIR.is_dir():
    _STUDIO_DIR = __import__("pathlib").Path(__file__).resolve().parents[2] / "docs"
if _STUDIO_DIR.is_dir():
    from fastapi.responses import RedirectResponse

    @app.get("/studio", include_in_schema=False)
    async def studio_without_slash() -> RedirectResponse:
        """/studio and /studio/ both open the studio (the mount only matches /studio/...)."""
        return RedirectResponse("/studio/")

    app.mount("/studio", StaticFiles(directory=_STUDIO_DIR, html=True), name="studio")

@app.middleware("http")
async def no_cache_for_web_pages(request: Request, call_next):
    """Web Kural and the studio change often: make browsers re-check them instead of showing a stale copy
    (files still come from the browser cache when unchanged, via ETag / Last-Modified)."""
    response = await call_next(request)
    if request.method == "GET" and not request.url.path.startswith(settings.api_prefix):
        response.headers.setdefault("Cache-Control", "no-cache")
    return response


_WEB_DIR = __import__("pathlib").Path(__file__).resolve().parent.parent / "web"
if _WEB_DIR.is_dir():
    app.mount("/", StaticFiles(directory=_WEB_DIR, html=True), name="web")
