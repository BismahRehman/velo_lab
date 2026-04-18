"""
Dependency injection for database logging services.
Provides FastAPI dependencies for accessing database logging functionality.
"""

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from ...database.db import get_session
from .database_logger import DatabaseLogger, get_database_logger


async def get_db_logger(db: AsyncSession = Depends(get_session)) -> DatabaseLogger:
    """
    FastAPI dependency for getting a database logger instance.

    Args:
        db: Database session dependency

    Returns:
        DatabaseLogger: Configured database logger instance
    """
    return DatabaseLogger(db)


async def get_db_logger_with_context(db: AsyncSession = Depends(get_session)):
    """
    FastAPI dependency for getting a database logger with context management.

    Args:
        db: Database session dependency

    Yields:
        DatabaseLogger: Configured database logger instance with context management
    """
    async with get_database_logger(db) as logger_instance:
        yield logger_instance


def extract_request_info(request: Request) -> dict:
    """
    Extract relevant information from a FastAPI request for logging.

    Args:
        request: FastAPI request object

    Returns:
        dict: Extracted request information
    """
    return {
        "ip_address": request.client.host if request.client else None,
        "user_agent": request.headers.get("user-agent"),
        "request_id": getattr(request.state, "request_id", None),
        "endpoint": str(request.url.path),
        "method": request.method,
        "query_params": dict(request.query_params),
    }
