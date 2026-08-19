"""Put the service root on sys.path so `import app...` resolves.

Needed because pytest inserts the *test* directory (not the service root) into
sys.path when tests/ has no __init__.py. Without this, `pytest -q` works only when
the caller sets PYTHONPATH=. by hand -- and `docker compose exec <svc> pytest -q`
(the documented command in the Makefile) fails outright.
"""
import sys
from pathlib import Path

SERVICE_ROOT = Path(__file__).resolve().parent.parent
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))
