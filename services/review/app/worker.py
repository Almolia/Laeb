"""Background process: RabbitMQ consumers + outbox publisher + schedulers."""
import logging
import os
import time
from datetime import datetime, timezone
from pymongo import MongoClient

from shared_kernel.config import settings
from shared_kernel.logging import setup_logging
from shared_kernel.events import consume, EventEnvelope

setup_logging("review-worker", settings.log_level)
log = logging.getLogger(__name__)

# Connect to MongoDB using environment settings
MONGO_URL = os.getenv("MONGO_URL", "mongodb://mongodb:27017/")
client = MongoClient(MONGO_URL)
db = client["review"]

def handle_game_purchased(event: EventEnvelope):
    event_id = event.eventId
    if db.processed_events.find_one({"_id": event_id}):
        return

    payload = event.payload
    user_id = payload["recipientId"]
    game_id = payload["gameId"]

    db.ownership.update_one(
        {"_id": f"{user_id}:{game_id}"},
        {"$set": {
            "userId": user_id,
            "gameId": game_id,
            "grantedAt": datetime.now(timezone.utc)
        }},
        upsert=True
    )
    db.processed_events.insert_one({
        "_id": event_id,
        "processedAt": datetime.now(timezone.utc)
    })
    log.info("Processed ownership grant for user=%s game=%s", user_id, game_id)

def handle_refund_issued(event: EventEnvelope):
    event_id = event.eventId
    if db.processed_events.find_one({"_id": event_id}):
        return

    payload = event.payload
    user_id = payload["userId"]
    game_id = payload["gameId"]

    db.ownership.delete_one({"_id": f"{user_id}:{game_id}"})
    db.processed_events.insert_one({
        "_id": event_id,
        "processedAt": datetime.now(timezone.utc)
    })
    log.info("Revoked ownership for refunded user=%s game=%s", user_id, game_id)

if __name__ == "__main__":
    log.info("worker started")

    # Define the event router mapping routing keys/names to handlers
    def router(event: EventEnvelope):
        if event.eventName == "order.game_purchased":
            handle_game_purchased(event)
        elif event.eventName == "order.refund_issued":
            handle_refund_issued(event)

    try:
        # Start the blocking consumer loop for the review service queue
        consume("q.review", ["order.game_purchased", "order.refund_issued"], router)
    except Exception:
        log.exception("Worker crashed unexpectedly, falling back to sleep loop")
        while True:
            time.sleep(5)