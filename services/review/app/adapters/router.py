import os
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException, Depends, Request
from pydantic import BaseModel
from pymongo import MongoClient

from app.domain.rules import validate_review_content
from shared_kernel.auth import get_current_user, CurrentUser

router = APIRouter(prefix="/api/v1/review", tags=["Reviews"])

# Setup MongoDB Connection for the router
MONGO_URL = os.getenv("MONGO_URL", "mongodb://mongodb:27017/")
client = MongoClient(MONGO_URL)
db = client["review"]


class ReviewCreate(BaseModel):
    verdict: str
    text: str


class ReactionCreate(BaseModel):
    emoji: str


@router.post("/games/{game_id}/reviews")
def create_review(game_id: str, payload: ReviewCreate, request: Request):
    user: CurrentUser = get_current_user(request)

    # Check Ownership via Local Projection (never calls Order service directly)
    owns = db.ownership.find_one({"_id": f"{user.user_id}:{game_id}"})
    if not owns:
        raise HTTPException(status_code=403, detail="NOT_GAME_OWNER")

    try:
        validate_review_content(payload.verdict, payload.text)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    doc = {
        "gameId": game_id,
        "authorId": user.user_id,
        "authorUsername": user.username,
        "verdict": payload.verdict,
        "text": payload.text,
        "reactions": {},
        "createdAt": datetime.now(timezone.utc),
        "updatedAt": datetime.now(timezone.utc)
    }

    try:
        # Prevent multiple reviews from the same user on the same game
        # Ensure you create this unique index in your DB setup:
        # db.reviews.create_index([("gameId", 1), ("authorId", 1)], unique=True)
        db.reviews.insert_one(doc)
    except Exception:
        raise HTTPException(status_code=409, detail="REVIEW_ALREADY_EXISTS")

    return {"status": "created"}


@router.post("/reviews/{review_id}/reactions")
def react_to_review(review_id: str, payload: ReactionCreate, request: Request):
    user: CurrentUser = get_current_user(request)

    # 1. Remove user from any existing reactions first
    db.reviews.update_one(
        {"_id": review_id},
        {"$pull": {f"reactions.{k}": user.user_id for k in ["👍", "🔥", "👎"]}}
    )

    # 2. Add to new reaction collection
    db.reviews.update_one(
        {"_id": review_id},
        {"$addToSet": {f"reactions.{payload.emoji}": user.user_id}}
    )
    return {"status": "reacted"}