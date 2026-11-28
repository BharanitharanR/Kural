import logging
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware

from .config import get_settings
from .planner import build_planner, new_request_id
from .schemas import PlanRequest, PlanResponse

settings = get_settings()
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="Voice-first action planning API for Kural Android client.",
)

# Android app is expected to call this API over the local network during development.
# Narrow this to deployed app origins if a browser-based client is introduced.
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


@app.post(f"{settings.api_prefix}/plan", response_model=PlanResponse)
async def create_plan(payload: PlanRequest, request: Request) -> PlanResponse:
    if len(payload.text) > settings.max_input_chars:
        raise HTTPException(status_code=413, detail="Request text is too long")

    request_id = new_request_id()
    try:
        planner = build_planner(settings)
        logger.info("Planning request_id=%s provider=%s client=%s", request_id, planner.name, request.client.host if request.client else "unknown")
        return await planner.plan(payload, request_id)
    except ValueError as exc:
        logger.warning("Planning rejected request_id=%s: %s", request_id, exc)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Planner failure request_id=%s", request_id)
        raise HTTPException(status_code=502, detail="Unable to create an action plan right now") from exc
