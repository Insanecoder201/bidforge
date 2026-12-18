from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import settings
from app.routers.bids import router as bids_router
from app.routers.chat import router as chat_router
from app.routers.documents import router as documents_router
from app.routers.metrics import router as metrics_router
from app.routers.responses import router as responses_router
from app.routers.workflow import router as workflow_router
from app.services.metrics_tracker import CostBudgetExceededError

app = FastAPI(
    title="BidForge API",
    version="0.1.0",
    description="AI-Driven RFP Analyzer, Risk Detector & Calibrated Bid Estimator",
)

cors_origins = [
    origin.strip()
    for origin in settings.cors_origins.split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(bids_router, prefix="/api/v1")
app.include_router(documents_router, prefix="/api/v1")
app.include_router(chat_router, prefix="/api/v1")
app.include_router(responses_router, prefix="/api/v1")
app.include_router(workflow_router, prefix="/api/v1")
app.include_router(metrics_router, prefix="/api/v1")


@app.exception_handler(CostBudgetExceededError)
async def _cost_budget_handler(_request, exc: CostBudgetExceededError):
    return JSONResponse(status_code=402, content={"detail": str(exc)})


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "bidforge"}
