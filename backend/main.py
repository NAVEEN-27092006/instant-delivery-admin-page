from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from backend.category_images import ensure_category_svg_assets
from backend.config import get_cors_origins
from backend.database import Base, get_engine, get_session_local
from backend.routes.admin import router as admin_router
from backend.routes.customer import router as customer_router
from backend.seed_admins import seed_initial_admins_and_settings


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_category_svg_assets()
    engine = get_engine()
    Base.metadata.create_all(bind=engine)
    SessionLocal = get_session_local()
    db = SessionLocal()
    try:
        seed_initial_admins_and_settings(db)
    finally:
        db.close()
    yield


app = FastAPI(title="QuickDash Instant Delivery API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

static_dir = Path(__file__).resolve().parent / "static"
static_dir.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

app.include_router(customer_router)
app.include_router(admin_router)


@app.get("/health")
def health():
    return {"status": "ok", "service": "QuickDash API"}
