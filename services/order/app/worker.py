"""Order worker: transactional-outbox publisher.

Without this the Order service writes order.game_purchased / order.gift_sent /
order.refund_issued into its outbox table and they are never sent -- so Profile,
Review, Notification and Achievements never learn that anything was bought. The
service looked healthy while silently dropping every domain event it produced.
"""

import logging

from shared_kernel.config import settings
from shared_kernel.db import init_schema
from shared_kernel.logging import setup_logging
from shared_kernel.outbox import run_publisher

from app.infrastructure import models  # noqa: F401  (registers tables on Base)

setup_logging("order-worker", settings.log_level)
log = logging.getLogger(__name__)

if __name__ == "__main__":
    init_schema()
    log.info("order worker started: outbox publisher running")
    run_publisher()
