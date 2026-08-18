import httpx
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

TIMEOUT = httpx.Timeout(3.0, connect=1.0)
# In-network port is 8000 for every service; 8003/8005 are only the
# host-published ports in docker-compose. Using them here meant Order could
# not reach Catalog or Wallet at all, and every purchase failed as though the
# game did not exist.
CATALOG_BASE_URL = "http://catalog:8000/api/v1/catalog"
WALLET_BASE_URL = "http://wallet:8000/api/v1/wallet"

@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=0.2, max=2), retry=retry_if_exception_type(httpx.TransportError), reraise=True)
def get_effective_price(game_id: str, correlation_id: str) -> dict:
    with httpx.Client(timeout=TIMEOUT) as client:
        r = client.get(f"{CATALOG_BASE_URL}/games/{game_id}/effective-price", headers={"X-Correlation-Id": correlation_id})
        r.raise_for_status()
        return r.json()

@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=0.2, max=2), retry=retry_if_exception_type(httpx.TransportError), reraise=True)
def get_game_summary(game_id: str, correlation_id: str) -> dict:
    """Ownership lookup: the effective-price payload carries price only.

    Uses the PUBLIC game-detail endpoint rather than /games/internal/{id}/summary,
    which requires a bearer token that this server-to-server call does not carry.
    The public endpoint already exposes developerId, so nothing extra is disclosed.
    """
    with httpx.Client(timeout=TIMEOUT) as client:
        r = client.get(f"{CATALOG_BASE_URL}/games/{game_id}", headers={"X-Correlation-Id": correlation_id})
        r.raise_for_status()
        return r.json()

@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=0.2, max=2), retry=retry_if_exception_type(httpx.TransportError), reraise=True)
def purchase_split(payload: dict, correlation_id: str, idempotency_key: str) -> dict:
    # Safe to retry on timeout because idempotency_key is tied to the unique order ID.
    with httpx.Client(timeout=TIMEOUT) as client:
        r = client.post(f"{WALLET_BASE_URL}/internal/purchase-split", json=payload, headers={"X-Correlation-Id": correlation_id, "Idempotency-Key": idempotency_key})
        r.raise_for_status()
        return r.json()

@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=0.2, max=2), retry=retry_if_exception_type(httpx.TransportError), reraise=True)
def reverse_transaction(tx_group_id: str, reason: str, correlation_id: str, idempotency_key: str) -> dict:
    with httpx.Client(timeout=TIMEOUT) as client:
        r = client.post(f"{WALLET_BASE_URL}/internal/reverse", json={"txGroupId": str(tx_group_id), "reason": reason}, headers={"X-Correlation-Id": correlation_id, "Idempotency-Key": idempotency_key})
        r.raise_for_status()
        return r.json()

@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=0.2, max=2), retry=retry_if_exception_type(httpx.TransportError), reraise=True)
def debit(payload: dict, correlation_id: str, idempotency_key: str) -> dict:
    """Safe to retry: the idempotency key is derived from the order id."""
    with httpx.Client(timeout=TIMEOUT) as client:
        r = client.post(f"{WALLET_BASE_URL}/internal/debit", json=payload,
                        headers={"X-Correlation-Id": correlation_id, "Idempotency-Key": idempotency_key})
        r.raise_for_status()
        return r.json()
