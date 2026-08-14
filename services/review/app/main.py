import os
from fastapi import APIRouter
from pymongo import MongoClient

from shared_kernel.app import create_app
from app.adapters.router import router as review_router

app = create_app("review")
router = APIRouter(prefix="/api/v1/review")

@router.get("/health")
def api_health():
    return {"status": "ok"}

@router.get("/ping")
def ping():
    return {"pong": True}

app.include_router(router)


app.include_router(review_router)


@app.on_event("startup")
def startup_db_client():
    """Runs automatically when the Review container starts."""
    mongo_url = os.getenv("MONGO_URL", "mongodb://mongodb:27017/")
    app.state.mongo_client = MongoClient(mongo_url)
    app.state.mongo_db = app.state.mongo_client["review"]

    # Enforce the "one review per user per game" rule
    app.state.mongo_db.reviews.create_index(
        [("gameId", 1), ("authorId", 1)],
        unique=True
    )


@app.on_event("shutdown")
def shutdown_db_client():
    """Cleans up the database connection when the container stops."""
    app.state.mongo_client.close()