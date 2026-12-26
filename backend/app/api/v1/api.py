from fastapi import APIRouter
from app.api.v1.endpoints import admin, analytics, auth, campaigns, crm, datasets, decision_support, ml

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(admin.router)
api_router.include_router(crm.router)
api_router.include_router(campaigns.router)
api_router.include_router(datasets.router)
api_router.include_router(analytics.router, prefix="/analytics")
api_router.include_router(ml.router)
api_router.include_router(decision_support.router)
