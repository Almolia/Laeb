"""Media worker.

The Media service has no asynchronous work today: it publishes no domain events and
consumes none. Uploads are synchronous presigned-URL handshakes and the bytes go
straight from client to object storage.

The container is kept because compose defines it uniformly for every service, and
because the two obvious extensions -- asynchronous virus scanning
(domain.scan_for_malware) and thumbnail generation, both named in the Phase 1 service
catalogue -- belong here when they are built.
"""

import logging
import time

from shared_kernel.config import settings
from shared_kernel.logging import setup_logging

setup_logging("media-worker", settings.log_level)
log = logging.getLogger(__name__)

if __name__ == "__main__":
    log.info("media worker started: no async work registered (idle by design)")
    while True:
        time.sleep(30)
