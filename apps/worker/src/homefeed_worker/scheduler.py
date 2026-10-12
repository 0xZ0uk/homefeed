import logging
import signal
from collections.abc import Callable
from datetime import UTC, datetime
from types import FrameType

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.interval import IntervalTrigger

from homefeed_core import poller
from homefeed_core.config import get_settings
from homefeed_core.db import get_session_factory

logger = logging.getLogger(__name__)

# How often the worker looks for subscribed channels whose RSS feed is due. Each
# channel has its own schedule and backoff (see homefeed_core.poller); this only bounds
# how late a due channel is picked up.
POLL_CHECK_MINUTES = 10


def poll_subscriptions() -> None:
    """Fetch due subscription feeds and record new uploads as candidates."""
    new = poller.poll_due_channels()
    logger.info("Subscription poll found %d new candidates", len(new))


def build_scheduler(poll: Callable[[], None] = poll_subscriptions) -> BlockingScheduler:
    """Create the scheduler with all worker jobs registered."""
    scheduler = BlockingScheduler(timezone=UTC)
    scheduler.add_job(
        poll,
        IntervalTrigger(minutes=POLL_CHECK_MINUTES, timezone=UTC),
        id="poll_subscriptions",
        name="Poll subscriptions",
        next_run_time=datetime.now(UTC),  # also poll right away on startup
        max_instances=1,
        coalesce=True,
        misfire_grace_time=None,
    )
    return scheduler


def run() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    get_session_factory()  # create and migrate the database before scheduling jobs
    scheduler = build_scheduler()

    def stop(signum: int, _frame: FrameType | None) -> None:
        logger.info("Received %s, shutting down", signal.Signals(signum).name)
        scheduler.shutdown()

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    logger.info("Worker starting (database: %s)", settings.database_path)
    scheduler.start()
    logger.info("Worker stopped")
