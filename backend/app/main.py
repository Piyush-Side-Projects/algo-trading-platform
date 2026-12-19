from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.desk_routes import router as desk_router
from app.api.routes import router
from app.config import settings

app = FastAPI(title=settings.app_name)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins,
                   allow_methods=["*"], allow_headers=["*"])
app.include_router(router)
app.include_router(desk_router)
