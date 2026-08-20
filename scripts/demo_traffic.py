#!/usr/bin/env python3
"""Generate visible traffic for the monitoring demo.

Drives real endpoints so the Grafana panels move while you talk. Nothing here is
synthetic — every request goes through the gateway to a real service.

    make traffic              # 60s of normal browsing
    make traffic ARGS="--errors"   # also generate 4xx, to move the error panel
    make traffic ARGS="--seconds 180 --rps 12"
"""
from __future__ import annotations

import argparse
import random
import sys
import threading
import time
import uuid

try:
    import httpx
except ModuleNotFoundError:  # pragma: no cover
    raise SystemExit(
        "This script needs a few packages that are not in your system Python.\n"
        "Run it through make, which sets up a local virtualenv for you:\n"
        "    make traffic\n"
        "or install them yourself:  pip install httpx pyjwt pika"
    )

BASE = "http://localhost:8000/api/v1"
STOP = threading.Event()
COUNT = {"ok": 0, "err": 0}
LOCK = threading.Lock()


def bump(key: str) -> None:
    with LOCK:
        COUNT[key] += 1


def browse(games: list[dict], token: str | None, errors: bool) -> None:
    """One round of realistic reads, spread across services."""
    c = httpx.Client(timeout=10)
    h = {"Authorization": f"Bearer {token}"} if token else {}
    while not STOP.is_set():
        try:
            g = random.choice(games)
            gid = g["gameId"]
            random.choice([
                lambda: c.get(f"{BASE}/catalog/games", params={"state": "Published", "size": 20}),
                lambda: c.get(f"{BASE}/catalog/games/{gid}"),
                lambda: c.get(f"{BASE}/catalog/games/{gid}/effective-price"),
                lambda: c.get(f"{BASE}/review/games/{gid}/reviews"),
                lambda: c.get(f"{BASE}/review/games/{gid}/reviews/summary"),
                lambda: c.get(f"{BASE}/forum/boards/{gid}"),
                lambda: c.get(f"{BASE}/forum/boards/{gid}/posts", params={"limit": 10}),
                lambda: c.get(f"{BASE}/forum/boards/{gid}/posts", params={"q": "salvage"}),
                lambda: c.get(f"{BASE}/festival/festivals"),
                lambda: c.get(f"{BASE}/achievements/definitions"),
                lambda: c.get(f"{BASE}/wallet/wallets/me", headers=h),
                lambda: c.get(f"{BASE}/order/library/me", headers=h),
                lambda: c.get(f"{BASE}/notification/notifications/me", headers=h),
            ])()
            bump("ok")

            if errors and random.random() < 0.25:
                # Real, meaningful failures: an unknown profile (404) and a missing
                # token (401). Both exercise the shared error envelope.
                random.choice([
                    lambda: c.get(f"{BASE}/profile/profiles/{uuid.uuid4()}"),
                    lambda: c.post(f"{BASE}/profile/presence/heartbeat"),
                ])()
                bump("err")
        except Exception:
            bump("err")
        time.sleep(random.uniform(0.05, 0.25))
    c.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=int, default=60)
    ap.add_argument("--rps", type=int, default=8, help="approximate concurrency")
    ap.add_argument("--errors", action="store_true", help="also generate 4xx traffic")
    a = ap.parse_args()

    c = httpx.Client(timeout=15)
    try:
        games = c.get(f"{BASE}/catalog/games",
                      params={"state": "Published", "size": 20}).json()["items"]
    except Exception as exc:
        print(f"Cannot reach the platform at {BASE} ({type(exc).__name__}).")
        print("Is it running?  make up")
        return 2
    if not games:
        print("No published games — run 'make seed' first.")
        return 2

    token = None
    try:
        token = c.post(f"{BASE}/identity/auth/login",
                       json={"username": "admin", "password": "admin123"}).json()["accessToken"]
    except Exception:
        pass

    print(f"\nGenerating traffic for {a.seconds}s across {a.rps} workers"
          f"{' (including errors)' if a.errors else ''}.")
    print("Watch:  http://localhost:3000/d/laeb-overview\n")

    threads = [threading.Thread(target=browse, args=(games, token, a.errors), daemon=True)
               for _ in range(a.rps)]
    for t in threads:
        t.start()

    start = time.time()
    try:
        while time.time() - start < a.seconds:
            time.sleep(2)
            el = time.time() - start
            with LOCK:
                ok, err = COUNT["ok"], COUNT["err"]
            print(f"\r  {el:5.0f}s   {ok:6d} requests   {err:5d} errors   "
                  f"{ok/max(el,1):5.1f} req/s", end="", flush=True)
    except KeyboardInterrupt:
        pass
    STOP.set()
    print("\n\ndone.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
