from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.cloud_routes import router as cloud_router
from app.api.execution_routes import router as execution_router
from app.api.kite_routes import router as kite_router
from app.api.notify_routes import router as notify_router
from app.api.risk_routes import router as risk_router
from app.api.routes import router
from app.cloud.auth import AccessAuthMiddleware
from app.config import settings

app = FastAPI(title=settings.app_name)
# Order: the Access check runs first (outermost), so nothing below it answers an unauthenticated request.
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins,
                   allow_methods=["*"], allow_headers=["*"])
app.add_middleware(AccessAuthMiddleware, settings=settings)
app.include_router(router)
app.include_router(risk_router)
app.include_router(execution_router)
app.include_router(cloud_router)
app.include_router(kite_router)
app.include_router(notify_router)
