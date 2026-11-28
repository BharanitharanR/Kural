import logging
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware

from .config import get_settings
from .live_token import mint_live_token
from .planner import build_planner, new_request_id
from .schemas import LiveTokenResponse, PlanRequest, PlanResponse

settings = get_settings()
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="Voice-first action planning API for Kural Android client.",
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
