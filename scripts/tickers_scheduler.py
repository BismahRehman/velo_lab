"""
Daily tickers fetch on the FastAPI / uvicorn asyncio event loop.

Uses AsyncIOScheduler with America/New_York so 17:00 follows EST/EDT.
Blocking work runs in a thread pool via asyncio.to_thread.
"""

from __future__ import annotations

import asyncio
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from scripts.get_tickers_data import fetch_and_update_tickers_data
from Velo.app.main_tool.utils.logger import logger

_tickers_scheduler: AsyncIOScheduler | None = None


async def _fetch_and_update_tickers_data_job() -> None:
    await asyncio.to_thread(fetch_and_update_tickers_data)


def start_tickers_scheduler() -> AsyncIOScheduler:
    """Attach the cron job to the running asyncio loop (call from FastAPI lifespan startup)."""
    global _tickers_scheduler
    if _tickers_scheduler is not None and _tickers_scheduler.running:
        logger.info("Tickers AsyncIOScheduler already running, skipping start")
        return _tickers_scheduler

    et = ZoneInfo("America/New_York")
    scheduler = AsyncIOScheduler(timezone=et)
    scheduler.add_job(
        _fetch_and_update_tickers_data_job,
        trigger="cron",
        hour=17,
        minute=0,
        id="daily_tickers_data",
        replace_existing=True,
    )
    scheduler.start()
    _tickers_scheduler = scheduler
    logger.info(
        "Tickers data job scheduled daily at 5:00 PM Eastern (AsyncIOScheduler on app event loop)"
    )
    return scheduler


def shutdown_tickers_scheduler() -> None:
    """Stop the tickers scheduler (call from FastAPI lifespan shutdown)."""
    global _tickers_scheduler
    if _tickers_scheduler is not None:
        _tickers_scheduler.shutdown(wait=False)
        _tickers_scheduler = None
        logger.info("Tickers AsyncIOScheduler shut down")
