"""HTTP adapter for the Review service (US-19 .. US-22).

Ownership is checked against a LOCAL projection built from `order.game_purchased`,
never by calling the Order service -- the loose-coupling decision from Phase 1 §3.2.
"""

import os
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from pymongo import DESCENDING, MongoClient

from shared_kernel.auth import CurrentUser, get_current_user, optional_user

from app.domain.rules import (
    apply_reaction,
    count_reactions,
    remove_reaction,
    user_reaction,
    validate_review_content,
)

router = APIRouter(prefix="/api/v1/review", tags=["Reviews"])

MONGO_URL = os.getenv("MONGO_URL", "mongodb://mongo:27017/")
client = MongoClient(MONGO_URL)
db = client[os.getenv("MONGO_DB", "review")]


def _now() -> datetime:
    return datetime.now(timezone.utc)


class ReviewCreate(BaseModel):
    verdict: str = Field(description="LIKE or DISLIKE — mandatory (US-19)")
    text: str = Field(description="Explanatory text — mandatory (US-19)")


class ReactionCreate(BaseModel):
    emoji: str = Field(min_length=1, max_length=8)


def _serialize(doc: dict, viewer_id: str | None = None) -> dict:
    return {
        "reviewId": doc["_id"],
        "gameId": doc["gameId"],
        "authorId": doc["authorId"],
        "authorUsername": doc.get("authorUsername"),
        "verdict": doc["verdict"],
        "text": doc["text"],
        "reactions": {e: len(u) for e, u in (doc.get("reactions") or {}).items()},
        "reactionCount": count_reactions(doc.get("reactions")),
        "myReaction": user_reaction(doc.get("reactions"), viewer_id),
        "createdAt": doc["createdAt"].isoformat() if doc.get("createdAt") else None,
        "updatedAt": doc["updatedAt"].isoformat() if doc.get("updatedAt") else None,
    }


def _owns(user_id: str, game_id: str) -> bool:
    return db.ownership.find_one({"_id": f"{user_id}:{game_id}"}) is not None


# --- US-19 / US-20: writing a review --------------------------------------------

@router.post("/games/{game_id}/reviews", status_code=201)
def create_review(game_id: str, payload: ReviewCreate, request: Request):
    """US-19. US-20: only users who own the game may review it."""
    user: CurrentUser = get_current_user(request)

    if not _owns(user.user_id, game_id):
        raise HTTPException(status_code=403, detail="NOT_GAME_OWNER")

    try:
        validate_review_content(payload.verdict, payload.text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    doc = {
        # Explicit string id. The previous version let Mongo assign an ObjectId while
        # the reaction endpoint queried by string, so reactions could never match.
        "_id": str(uuid.uuid4()),
        "gameId": game_id,
        "authorId": user.user_id,
        "authorUsername": user.username,
        "verdict": payload.verdict,
        "text": payload.text.strip(),
        "reactions": {},
        "createdAt": _now(),
        "updatedAt": _now(),
    }

    try:
        db.reviews.insert_one(doc)
    except Exception:
        raise HTTPException(status_code=409, detail="REVIEW_ALREADY_EXISTS")

    return _serialize(doc, user.user_id)


@router.put("/reviews/{review_id}")
def update_review(review_id: str, payload: ReviewCreate, request: Request):
    """Authors may revise their own review rather than being stuck with it."""
    user: CurrentUser = get_current_user(request)
    existing = db.reviews.find_one({"_id": review_id})
    if existing is None:
        raise HTTPException(status_code=404, detail="REVIEW_NOT_FOUND")
    if existing["authorId"] != user.user_id and "ADMIN" not in user.roles:
        raise HTTPException(status_code=403, detail="NOT_REVIEW_AUTHOR")

    try:
        validate_review_content(payload.verdict, payload.text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    db.reviews.update_one({"_id": review_id}, {"$set": {
        "verdict": payload.verdict, "text": payload.text.strip(), "updatedAt": _now()}})
    return _serialize(db.reviews.find_one({"_id": review_id}), user.user_id)


@router.delete("/reviews/{review_id}", status_code=204)
def delete_review(review_id: str, request: Request):
    user: CurrentUser = get_current_user(request)
    existing = db.reviews.find_one({"_id": review_id})
    if existing is None:
        raise HTTPException(status_code=404, detail="REVIEW_NOT_FOUND")
    if existing["authorId"] != user.user_id and "ADMIN" not in user.roles:
        raise HTTPException(status_code=403, detail="NOT_REVIEW_AUTHOR")
    db.reviews.delete_one({"_id": review_id})
    return Response(status_code=204)


# --- US-21: reading reviews -----------------------------------------------------

@router.get("/games/{game_id}/reviews")
def list_reviews(
    game_id: str,
    request: Request,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    """US-21. Public: anyone may read reviews to make an informed purchase.

    This endpoint did not exist before -- US-21 was entirely unimplemented.
    """
    viewer = optional_user(request)
    viewer_id = viewer.user_id if viewer else None
    cursor = (
        db.reviews.find({"gameId": game_id})
        .sort("createdAt", DESCENDING)
        .skip(offset)
        .limit(limit)
    )
    return {
        "items": [_serialize(d, viewer_id) for d in cursor],
        "total": db.reviews.count_documents({"gameId": game_id}),
        "limit": limit,
        "offset": offset,
    }


@router.get("/games/{game_id}/reviews/summary")
def review_summary(game_id: str):
    """Aggregate verdicts so the store page can show a score at a glance."""
    likes = db.reviews.count_documents({"gameId": game_id, "verdict": "LIKE"})
    dislikes = db.reviews.count_documents({"gameId": game_id, "verdict": "DISLIKE"})
    total = likes + dislikes
    return {
        "gameId": game_id,
        "likes": likes,
        "dislikes": dislikes,
        "total": total,
        "positivePercent": round(likes * 100 / total) if total else None,
    }


@router.get("/games/{game_id}/reviews/mine")
def my_review(game_id: str, request: Request):
    """Lets a client show "you reviewed this" without scanning every page."""
    user: CurrentUser = get_current_user(request)
    doc = db.reviews.find_one({"gameId": game_id, "authorId": user.user_id})
    if doc is None:
        raise HTTPException(status_code=404, detail="REVIEW_NOT_FOUND")
    return _serialize(doc, user.user_id)


@router.get("/games/{game_id}/can-review")
def can_review(game_id: str, request: Request):
    """US-20 made useful to a UI: tells the client whether to offer the review form
    at all, instead of letting the user write one and then be rejected."""
    user: CurrentUser = get_current_user(request)
    owns = _owns(user.user_id, game_id)
    already = db.reviews.find_one({"gameId": game_id, "authorId": user.user_id}) is not None
    return {"owns": owns, "alreadyReviewed": already, "canReview": owns and not already}


# --- US-22: emoji reactions -----------------------------------------------------

@router.post("/reviews/{review_id}/reactions")
def react_to_review(review_id: str, payload: ReactionCreate, request: Request):
    """US-22. One reaction per user: reacting again replaces the previous emoji."""
    user: CurrentUser = get_current_user(request)
    doc = db.reviews.find_one({"_id": review_id})
    if doc is None:
        raise HTTPException(status_code=404, detail="REVIEW_NOT_FOUND")

    try:
        updated = apply_reaction(doc.get("reactions"), user.user_id, payload.emoji)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    db.reviews.update_one({"_id": review_id},
                          {"$set": {"reactions": updated, "updatedAt": _now()}})
    return _serialize(db.reviews.find_one({"_id": review_id}), user.user_id)


@router.delete("/reviews/{review_id}/reactions")
def unreact_to_review(review_id: str, request: Request):
    user: CurrentUser = get_current_user(request)
    doc = db.reviews.find_one({"_id": review_id})
    if doc is None:
        raise HTTPException(status_code=404, detail="REVIEW_NOT_FOUND")
    updated = remove_reaction(doc.get("reactions"), user.user_id)
    db.reviews.update_one({"_id": review_id},
                          {"$set": {"reactions": updated, "updatedAt": _now()}})
    return _serialize(db.reviews.find_one({"_id": review_id}), user.user_id)
