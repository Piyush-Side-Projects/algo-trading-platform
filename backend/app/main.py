from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.backtest_routes import router as backtest_router
from app.api.cloud_routes import router as cloud_router
from app.api.desk_routes import router as desk_router
from app.api.growth_routes import router as growth_router
from app.api.kite_routes import router as kite_router
from app.api.market_routes import router as market_router
from app.api.notify_routes import router as notify_router
from app.api.settings_routes import router as settings_router
from app.api.routes import router
from app.cloud.auth import AccessAuthMiddleware
from app.config import settings

app = FastAPI(title=settings.app_name)
# Order: the Access check runs first (outermost), so nothing below it answers an unauthenticated request.
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins,
                   allow_methods=["*"], allow_headers=["*"])
app.add_middleware(AccessAuthMiddleware, settings=settings)
app.include_router(router)
app.include_router(desk_router)
app.include_router(cloud_router)
app.include_router(growth_router)
app.include_router(kite_router)
app.include_router(notify_router)
app.include_router(settings_router)
app.include_router(backtest_router)
app.include_router(market_router)
