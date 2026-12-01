"""
ACS - Academic Course Scheduling Decision-Support System
Main FastAPI application entry point.
"""
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.responses import HTMLResponse, RedirectResponse
import os

from app.core.config import settings
from app.core.database import init_db
from app.api import auth, datasets, records, analysis, recommendations, scenarios, audit, student, neon


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Ensure database tables exist before handling the first request
    init_db()
    yield


app = FastAPI(
    title="ACS - Academic Course Scheduling Decision-Support System",
    description="Decision-support system for academic course offering decisions.",
    version=settings.APP_VERSION,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)


# Rewrite legacy /api/v1/ paths to /api/ so older clients keep working without duplicating routes
@app.middleware("http")
async def api_v1_compatibility_middleware(request: Request, call_next):
    if request.url.path.startswith("/api/v1/"):
        request.scope["path"] = request.url.path.replace("/api/v1/", "/api/", 1)
    return await call_next(request)

# Resolve asset paths relative to this file so uvicorn works from any working directory
static_dir = os.path.join(os.path.dirname(__file__), "static")
templates_dir = os.path.join(os.path.dirname(__file__), "templates")
app.mount("/static", StaticFiles(directory=static_dir), name="static")
templates = Jinja2Templates(directory=templates_dir)

app.include_router(auth.router)
app.include_router(datasets.router)
app.include_router(records.router)
app.include_router(analysis.router)
app.include_router(recommendations.router)
app.include_router(scenarios.router)
app.include_router(audit.router)
app.include_router(student.router)
app.include_router(neon.router)


def _page(request: Request, name: str, **ctx):
    return templates.TemplateResponse(request=request, name=f"{name}.html", context={"request": request, **ctx})


# --- HTML views ---

@app.get("/", response_class=HTMLResponse)
def root():
    return RedirectResponse(url="/dashboard")

@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return _page(request, "login")

@app.get("/student/schedule", response_class=HTMLResponse)
def student_schedule_page(request: Request):
    return _page(request, "student_schedule")

@app.get("/student/add-classes", response_class=HTMLResponse)
def student_add_classes_page(request: Request):
    return _page(request, "student_add_classes")

@app.get("/dashboard", response_class=HTMLResponse)
def dashboard_page(request: Request):
    return _page(request, "dashboard")

@app.get("/imports", response_class=HTMLResponse)
def imports_page(request: Request):
    return _page(request, "imports")

@app.get("/explorer", response_class=HTMLResponse)
def explorer_page(request: Request):
    return _page(request, "explorer")

# Alias to /dashboard so direct navigation to /analysis still works
@app.get("/analysis", response_class=HTMLResponse)
def analysis_page(request: Request):
    return _page(request, "dashboard")

@app.get("/recommendations", response_class=HTMLResponse)
def recommendations_page(request: Request):
    return _page(request, "recommendations")

@app.get("/scenarios", response_class=HTMLResponse)
def scenarios_page(request: Request):
    return _page(request, "scenarios")

# Alias to /audit for activity history links
@app.get("/history", response_class=HTMLResponse)
def history_page(request: Request):
    return _page(request, "audit")

@app.get("/audit", response_class=HTMLResponse)
def audit_page(request: Request):
    return _page(request, "audit")

@app.get("/health")
def health():
    return {"status": "healthy", "version": settings.APP_VERSION}
