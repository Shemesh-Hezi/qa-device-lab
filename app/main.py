"""QA Device Lab: check out, book and track shared test devices.

Run:  uvicorn app.main:app --reload
Docs: http://127.0.0.1:8000/docs
"""
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app import models  # noqa: F401  (registers tables)
from app.config import get_settings
from app.database import Base, SessionLocal, engine
from app.errors import register_error_handlers
from app.routers import audit, auth, bookings, devices, ui


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(engine)          # Phase 2: Alembic migrations
    if get_settings().seed_demo_data:
        from scripts.seed import rename_legacy_users, seed_if_empty
        with SessionLocal() as db:
            seed_if_empty(db)
            rename_legacy_users(db)
    yield


app = FastAPI(
    title="QA Device Lab",
    version="0.1.0",
    description="Check out, book and track shared QA test devices. Phase 1: catalog, loans, bookings.",
    lifespan=lifespan,
)
register_error_handlers(app)
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")

app.include_router(auth.router)
app.include_router(devices.router)
app.include_router(audit.router)
app.include_router(bookings.router)
app.include_router(ui.router)


@app.get("/health", tags=["health"])
def health():
    return {"status": "ok"}
