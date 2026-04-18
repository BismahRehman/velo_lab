# app/scheduler.py
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from .database.backup import backup_database_to_s3
from .main_tool.utils.logger import logger

scheduler = None

def start_scheduler():
    global scheduler
    if scheduler and scheduler.running:
        logger.info("🟡 Scheduler already running, skipping re-start")
        return

    scheduler = BackgroundScheduler()

    # Run every week on wednesday at 14:00
    scheduler.add_job(
        backup_database_to_s3,
        trigger=CronTrigger(day_of_week="wed", hour=16, minute=00),
        id="weekly_db_backup",
        replace_existing=True
    )

    scheduler.start()
    logger.info("🟢 APScheduler started — backup job scheduled every week")
