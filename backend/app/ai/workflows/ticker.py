"""Background task of the application: continues workflows whose time has come (FR-AI-11, AD-31).

One small asyncio task in the same process, started and stopped by the lifespan of the application. The work runs
in a worker thread with its own database session, so requests are not blocked. The state is in the database: when
the application was off, the first round after the start catches up.
"""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator

from app.ai.workflows import engine, intake
from app.config import Settings
from app.database import Database

log = logging.getLogger(__name__)


def tick(database: Database, settings: Settings) -> None:
    """One round; a problem is logged and the next round tries again."""
    try:
        with database.session_factory() as db:
            engine.run_due(db)
        with database.session_factory() as db:
            intake.delete_old_files(db, settings)
    except Exception:
        log.exception("The workflow ticker failed in this round")


@contextlib.asynccontextmanager
async def running(database: Database, settings: Settings) -> AsyncIterator[None]:
    """Tick every ``ai.workflows.tick_seconds`` while the application runs; 0 switches it off (tests)."""
    seconds = settings.ai.workflows.tick_seconds
    if not seconds:
        yield
        return

    stopping = asyncio.Event()

    async def loop() -> None:
        while not stopping.is_set():
            await asyncio.to_thread(tick, database, settings)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stopping.wait(), seconds)

    task = asyncio.create_task(loop())
    try:
        yield
    finally:
        stopping.set()  # a round that has started is finished, not cut off
        await task
