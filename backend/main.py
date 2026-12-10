"""API SmartDB AI. Lancement : uv run uvicorn backend.main:app --port 8000"""
from fastapi import FastAPI

from backend.routes import router

app = FastAPI(title="SmartDB AI", version="0.1.0")
app.include_router(router)
