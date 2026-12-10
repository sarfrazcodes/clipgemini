from fastapi import APIRouter

from app.api.routes.analysis import router as analysis_router
from app.api.routes.asset_requests import router as asset_requests_router
from app.api.routes.assets import router as assets_router
from app.api.routes.auto_edit import router as auto_edit_router
from app.api.routes.auto_reel import router as auto_reel_router
from app.api.routes.brand_promo import router as brand_promo_router
from app.api.routes.copilot import router as copilot_router
from app.api.routes.creative_brief import router as creative_brief_router
from app.api.routes.creative_director import router as creative_director_router
from app.api.routes.editing_plans import router as editing_plans_router
from app.api.routes.github_repo import router as github_repo_router
from app.api.routes.health import router as health_router
from app.api.routes.music import router as music_router
from app.api.routes.projects import router as projects_router
from app.api.routes.reference_reel import router as reference_reel_router
from app.api.routes.render_jobs import router as render_jobs_router
from app.api.routes.stock_media import router as stock_media_router
from app.api.routes.transcriptions import router as transcriptions_router
from app.api.routes.tts import router as tts_router
from app.api.routes.viral_reel import router as viral_reel_router
from app.core.config import get_settings

settings = get_settings()

api_router = APIRouter()
api_router.include_router(health_router, prefix="/api")
api_router.include_router(projects_router, prefix=settings.API_V1_PREFIX)
api_router.include_router(assets_router, prefix=settings.API_V1_PREFIX)
api_router.include_router(analysis_router, prefix=settings.API_V1_PREFIX)
api_router.include_router(editing_plans_router, prefix=settings.API_V1_PREFIX)
api_router.include_router(render_jobs_router, prefix=settings.API_V1_PREFIX)
api_router.include_router(transcriptions_router, prefix=settings.API_V1_PREFIX)
api_router.include_router(copilot_router, prefix=settings.API_V1_PREFIX)
api_router.include_router(music_router, prefix=settings.API_V1_PREFIX)
api_router.include_router(auto_edit_router, prefix=settings.API_V1_PREFIX)
api_router.include_router(auto_reel_router, prefix=settings.API_V1_PREFIX)
api_router.include_router(brand_promo_router, prefix=settings.API_V1_PREFIX)
api_router.include_router(viral_reel_router, prefix=settings.API_V1_PREFIX)
api_router.include_router(creative_brief_router, prefix=settings.API_V1_PREFIX)
api_router.include_router(asset_requests_router, prefix=settings.API_V1_PREFIX)
api_router.include_router(github_repo_router, prefix=settings.API_V1_PREFIX)
api_router.include_router(tts_router, prefix=settings.API_V1_PREFIX)
api_router.include_router(reference_reel_router, prefix=settings.API_V1_PREFIX)
api_router.include_router(stock_media_router, prefix=settings.API_V1_PREFIX)
api_router.include_router(creative_director_router, prefix=settings.API_V1_PREFIX)
