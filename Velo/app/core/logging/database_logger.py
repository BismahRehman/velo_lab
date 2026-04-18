"""
Comprehensive database logging service for FastAPI application.
Provides structured logging for user activities, recipe executions, errors, and system events.
"""

import traceback
import uuid
from datetime import datetime
import json
import traceback
from typing import Optional, Dict, Any, List, Union
from contextlib import asynccontextmanager
from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, and_, or_
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import selectinload

from ...database.models import (
    UserActivityLog,
    RecipeExecutionLog,
    ErrorLog,
    SystemLog,
    ActivityType,
    LogLevel,
    User,
    Recipe,
)
from ...main_tool.utils.logger import logger


def get_client_info(request):
    """
    Extract client IP address and browser info from request headers.
    Returns a tuple: (ip_address, browser)
    """
    # --- Get IP address ---
    x_forwarded_for = request.headers.get("X-Forwarded-For")
    x_real_ip = request.headers.get("X-Real-IP")

    if x_forwarded_for:
        ip_address = x_forwarded_for.split(",")[0].strip()
    elif x_real_ip:
        ip_address = x_real_ip.strip()
    else:
        ip_address = request.client.host if request.client else None

    # --- Get user-agent info ---
    user_agent = request.headers.get("user-agent", "")
    if "Chrome" in user_agent and "Edg" not in user_agent:
        browser = "Google Chrome"
    elif "Edg" in user_agent:
        browser = "Microsoft Edge"
    elif "Firefox" in user_agent:
        browser = "Mozilla Firefox"
    elif "Safari" in user_agent and "Chrome" not in user_agent:
        browser = "Apple Safari"
    elif "Trident" in user_agent or "MSIE" in user_agent:
        browser = "Internet Explorer"
    elif 'Postman' in user_agent:
        browser = "Postman"
    else:
        browser = "Unknown"

    return ip_address, browser


class DatabaseLogger:
    """
    Comprehensive database logging service with async operations and dependency injection.
    Provides methods for logging user activities, recipe executions, errors, and system events.
    """

    def __init__(self, db_session: AsyncSession):
        self.db = db_session

    async def log_user_activity(
        self,
        user_id: Optional[str],
        activity_type: ActivityType,
        description: str,
        request: Optional[Request] = None,
        status_code: Optional[int] = None,
        execution_time: Optional[float] = None,
        log_metadata: Optional[Dict[str, Any]] = None,
    ) -> str:
        """
        Log user activity to the database.

        Args:
            user_id: ID of the user performing the activity
            activity_type: Type of activity being performed
            description: Human-readable description of the activity
            request: FastAPI request object (optional)
            status_code: HTTP status code (optional)
            execution_time: Time taken to complete the activity (optional)
            log_metadata: Additional metadata (optional)

        Returns:
            str: ID of the created log entry
        """
        try:

            # Initialize variables
            ip_address = None
            user_agent = None
            endpoint = None
            method = None


            if request:
                method = request.method
                if method == "GET":
                    return ""  # Do not log GET requests

                # Get the client's real IP address from headers (handles proxy/load balancer)
                ip_address, user_agent = get_client_info(request)
                # Get the endpoint path
                endpoint = str(request.url.path)

            # Get user details if user_id is provided
            if user_id:
                try:
                    result = await self.db.execute(
                        select(User).where(User.id == user_id)
                    )
                    user = result.scalars().first()
                    if user:
                        username = user.username
                        email = user.email
                except Exception as e:
                    logger.error(f"Failed to fetch user details: {str(e)}")

            activity_log = UserActivityLog(
                user_id=user_id,
                activity_type=activity_type,
                description=description,
                ip_address=ip_address,
                user_agent=user_agent,
                endpoint=endpoint,
                method=method,
                status_code=status_code,
                execution_time=execution_time,
                log_metadata=log_metadata or {},
            )

            self.db.add(activity_log)
            await self.db.commit()
            await self.db.refresh(activity_log)

            # Also log to file logger for immediate visibility
            logger.info(
                f"User activity logged: {activity_type.value}",
                extra={
                    "user_id": user_id,
                    "activity_type": activity_type.value,
                    "description": description,
                    "log_id": activity_log.id,
                },
            )

            return activity_log.id

        except SQLAlchemyError as e:
            await self.db.rollback()
            logger.error(
                f"Failed to log user activity: {str(e)}",
                exc_info=True,
                extra={
                    "user_id": user_id,
                    "activity_type": activity_type.value,
                    "error": str(e),
                },
            )
            raise

    async def start_recipe_execution(
        self,
        recipe_id: str,
        user_id: str,
        execution_type: str,
        input_parameters: Optional[Dict[str, Any]] = None,
        request: Optional[Request] = None,
    ) -> str:
        """
        Start logging a recipe execution.

        Args:
            recipe_id: ID of the recipe being executed
            user_id: ID of the user executing the recipe
            execution_type: Type of execution ('training', 'backtest', 'prediction')
            input_parameters: Parameters used for execution (optional)
            request: FastAPI request object (optional)

        Returns:
            str: ID of the execution log entry
        """
        try:
            execution_log = RecipeExecutionLog(
                recipe_id=recipe_id,
                user_id=user_id,
                execution_type=execution_type,
                status="started",
                input_parameters=input_parameters or {},
            )

            self.db.add(execution_log)
            await self.db.commit()
            await self.db.refresh(execution_log)

            logger.info(
                f"Recipe execution started: {execution_type}",
                extra={
                    "recipe_id": recipe_id,
                    "user_id": user_id,
                    "execution_type": execution_type,
                    "execution_log_id": execution_log.id,
                },
            )

            return execution_log.id

        except SQLAlchemyError as e:
            await self.db.rollback()
            logger.error(
                f"Failed to start recipe execution logging: {str(e)}",
                exc_info=True,
                extra={
                    "recipe_id": recipe_id,
                    "user_id": user_id,
                    "execution_type": execution_type,
                    "error": str(e),
                },
            )
            raise

    async def complete_recipe_execution(
        self,
        execution_log_id: str,
        status: str = "completed",
        output_summary: Optional[Dict[str, Any]] = None,
        resource_usage: Optional[Dict[str, Any]] = None,
    ) -> None:
        """
        Complete a recipe execution log.

        Args:
            execution_log_id: ID of the execution log to update
            status: Final status ('completed', 'failed', 'cancelled')
            output_summary: Summary of execution results (optional)
            resource_usage: Resource usage metrics (optional)
        """
        try:
            # Get the execution log
            result = await self.db.execute(
                select(RecipeExecutionLog).where(
                    RecipeExecutionLog.id == execution_log_id
                )
            )
            execution_log = result.scalar_one_or_none()

            if not execution_log:
                logger.warning(f"Execution log not found: {execution_log_id}")
                return

            # Calculate total runtime
            total_runtime = None
            if execution_log.started_at:
                total_runtime = (
                    datetime.utcnow() - execution_log.started_at
                ).total_seconds()

            # Update the execution log
            execution_log.status = status
            execution_log.completed_at = datetime.utcnow()
            execution_log.total_runtime = total_runtime
            execution_log.output_summary = output_summary or {}
            execution_log.resource_usage = resource_usage or {}

            await self.db.commit()

            logger.info(
                f"Recipe execution completed: {status}",
                extra={
                    "execution_log_id": execution_log_id,
                    "recipe_id": execution_log.recipe_id,
                    "user_id": execution_log.user_id,
                    "status": status,
                    "total_runtime": total_runtime,
                },
            )

        except SQLAlchemyError as e:
            await self.db.rollback()
            logger.error(
                f"Failed to complete recipe execution logging: {str(e)}",
                exc_info=True,
                extra={
                    "execution_log_id": execution_log_id,
                    "status": status,
                    "error": str(e),
                },
            )
            raise

    async def log_error(
        self,
        error_code: str,
        error_type: str,
        error_message: str,
        user_id: Optional[str] = None,
        recipe_id: Optional[str] = None,
        execution_log_id: Optional[str] = None,
        severity: LogLevel = LogLevel.ERROR,
        context: Optional[Dict[str, Any]] = None,
        request: Optional[Request] = None,
        exception: Optional[Exception] = None,
    ) -> str:
        """
        Log an error to the database.

        Args:
            error_code: Standardized error code
            error_type: Type/class of the error
            error_message: Human-readable error message
            user_id: ID of the user who encountered the error (optional)
            recipe_id: ID of the recipe related to the error (optional)
            execution_log_id: ID of the execution log related to the error (optional)
            severity: Severity level of the error
            context: Additional context information (optional)
            request: FastAPI request object (optional)
            exception: Exception object for stack trace (optional)

        Returns:
            str: ID of the created error log entry
        """
        try:
            # Initialize request-related variables
            ip_address = None
            user_agent = None
            endpoint = None
            method = None
            request_details = None
            if request:
                ip_address, user_agent = get_client_info(request)
                print("ip_address", ip_address)
                print("user_agent", user_agent)
                endpoint = str(request.url.path)
                method = request.method
                url = str(request.url)
                headers = []


                for header, value in request.headers.items():
                    # Skip headers that are not needed
                    if header.lower() not in ['host', 'content-length', 'accept-encoding', 'connection']:
                        headers.append(f"-H '{header}: {value}'")


                body_str = ''
                if method in ('POST', 'PUT', 'PATCH'):
                    try:
                        body = await request.body()
                        if body:
                            try:
                                json_body = await request.json()
                                body_str = json.dumps(json_body).replace("'", "'\\''")
                            except:
                                body_str = body.decode().replace("'", "'\\''")
                                body_str = f"--data '{body_str}'"
                    except Exception:
                        pass


                request_details = f"curl -X {method} '{url}' {' '.join(headers)} {body_str}".strip()

                print("\n=== CURL COMMAND ===\n", request_details)
            # Get stack trace if exception is provided
            stack_trace = None
            if exception:
                stack_trace = traceback.format_exc()

            error_log = ErrorLog(
                user_id=user_id,
                recipe_id=recipe_id,
                execution_log_id=execution_log_id,
                error_code=error_code,
                error_type=error_type,
                error_message=error_message,
                stack_trace=stack_trace,
                severity=severity,
                context=context or {},
                endpoint=endpoint,
                method=method,
                ip_address=ip_address,
                user_agent=user_agent,
                request_details=request_details,
            )

            self.db.add(error_log)
            await self.db.commit()
            await self.db.refresh(error_log)

            # Also log to file logger for immediate visibility
            logger.error(
                f"Error logged: {error_code}",
                exc_info=exception,
                extra={
                    "user_id": user_id,
                    "recipe_id": recipe_id,
                    "execution_log_id": execution_log_id,
                    "error_code": error_code,
                    "error_type": error_type,
                    "severity": severity.value,
                    "error_log_id": error_log.id,
                },
            )

            return error_log.id

        except SQLAlchemyError as e:
            await self.db.rollback()
            logger.error(
                f"Failed to log error: {str(e)}",
                exc_info=True,
                extra={
                    "error_code": error_code,
                    "error_type": error_type,
                    "error": str(e),
                },
            )
            raise

    async def log_system_event(
        self,
        component: str,
        message: str,
        log_level: LogLevel = LogLevel.INFO,
        details: Optional[Dict[str, Any]] = None,
        metrics: Optional[Dict[str, Any]] = None,
    ) -> str:
        """
        Log a system-level event.

        Args:
            component: System component generating the log
            message: Log message
            log_level: Log level
            details: Additional details (optional)
            metrics: Performance metrics (optional)

        Returns:
            str: ID of the created system log entry
        """
        try:
            system_log = SystemLog(
                log_level=log_level,
                component=component,
                message=message,
                details=details or {},
                metrics=metrics or {},
            )

            self.db.add(system_log)
            await self.db.commit()
            await self.db.refresh(system_log)

            # Also log to file logger for immediate visibility
            logger.info(
                f"System event logged: {component}",
                extra={
                    "component": component,
                    "log_level": log_level.value,
                    "system_log_id": system_log.id,
                },
            )

            return system_log.id

        except SQLAlchemyError as e:
            await self.db.rollback()
            logger.error(
                f"Failed to log system event: {str(e)}",
                exc_info=True,
                extra={
                    "component": component,
                    "log_level": log_level.value,
                    "error": str(e),
                },
            )
            raise

    async def get_user_activity_logs(
        self,
        user_id: Optional[str] = None,
        activity_type: Optional[ActivityType] = None,
        limit: int = 100,
        offset: int = 0,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
    ) -> List[UserActivityLog]:
        """
        Retrieve user activity logs with filtering options.

        Args:
            user_id: Filter by user ID (optional)
            activity_type: Filter by activity type (optional)
            limit: Maximum number of records to return
            offset: Number of records to skip
            start_date: Filter logs after this date (optional)
            end_date: Filter logs before this date (optional)

        Returns:
            List[UserActivityLog]: List of activity log records
        """
        try:
            query = select(UserActivityLog)

            # Apply filters
            conditions = []
            if user_id:
                conditions.append(UserActivityLog.user_id == user_id)
            if activity_type:
                conditions.append(UserActivityLog.activity_type == activity_type)
            if start_date:
                conditions.append(UserActivityLog.created_at >= start_date)
            if end_date:
                conditions.append(UserActivityLog.created_at <= end_date)

            if conditions:
                query = query.where(and_(*conditions))

            # Apply ordering, limit, and offset
            query = (
                query.order_by(UserActivityLog.created_at.desc())
                .offset(offset)
                .limit(limit)
            )

            result = await self.db.execute(query)
            return result.scalars().all()

        except SQLAlchemyError as e:
            logger.error(
                f"Failed to retrieve user activity logs: {str(e)}",
                exc_info=True,
                extra={
                    "user_id": user_id,
                    "activity_type": activity_type.value if activity_type else None,
                    "error": str(e),
                },
            )
            raise

    async def get_recipe_execution_logs(
        self,
        recipe_id: Optional[str] = None,
        user_id: Optional[str] = None,
        status: Optional[str] = None,
        execution_type: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[RecipeExecutionLog]:
        """
        Retrieve recipe execution logs with filtering options.

        Args:
            recipe_id: Filter by recipe ID (optional)
            user_id: Filter by user ID (optional)
            status: Filter by status (optional)
            execution_type: Filter by execution type (optional)
            limit: Maximum number of records to return
            offset: Number of records to skip

        Returns:
            List[RecipeExecutionLog]: List of execution log records
        """
        try:
            query = select(RecipeExecutionLog)

            # Apply filters
            conditions = []
            if recipe_id:
                conditions.append(RecipeExecutionLog.recipe_id == recipe_id)
            if user_id:
                conditions.append(RecipeExecutionLog.user_id == user_id)
            if status:
                conditions.append(RecipeExecutionLog.status == status)
            if execution_type:
                conditions.append(RecipeExecutionLog.execution_type == execution_type)

            if conditions:
                query = query.where(and_(*conditions))

            # Apply ordering, limit, and offset
            query = (
                query.order_by(RecipeExecutionLog.started_at.desc())
                .offset(offset)
                .limit(limit)
            )

            result = await self.db.execute(query)
            return result.scalars().all()

        except SQLAlchemyError as e:
            logger.error(
                f"Failed to retrieve recipe execution logs: {str(e)}",
                exc_info=True,
                extra={
                    "recipe_id": recipe_id,
                    "user_id": user_id,
                    "status": status,
                    "execution_type": execution_type,
                    "error": str(e),
                },
            )
            raise

    async def get_error_logs(
        self,
        user_id: Optional[str] = None,
        recipe_id: Optional[str] = None,
        severity: Optional[LogLevel] = None,
        resolved: Optional[bool] = None,
        limit: int = 100,
        offset: int = 0,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
    ) -> List[ErrorLog]:
        """
        Retrieve error logs with filtering options.

        Args:
            user_id: Filter by user ID (optional)
            recipe_id: Filter by recipe ID (optional)
            severity: Filter by severity level (optional)
            resolved: Filter by resolution status (optional)
            limit: Maximum number of records to return
            offset: Number of records to skip
            start_date: Filter logs after this date (optional)
            end_date: Filter logs before this date (optional)

        Returns:
            List[ErrorLog]: List of error log records
        """
        try:
            query = select(ErrorLog)

            # Apply filters
            conditions = []
            if user_id:
                conditions.append(ErrorLog.user_id == user_id)
            if recipe_id:
                conditions.append(ErrorLog.recipe_id == recipe_id)
            if severity:
                conditions.append(ErrorLog.severity == severity)
            if resolved is not None:
                conditions.append(ErrorLog.resolved == resolved)
            if start_date:
                conditions.append(ErrorLog.created_at >= start_date)
            if end_date:
                conditions.append(ErrorLog.created_at <= end_date)

            if conditions:
                query = query.where(and_(*conditions))

            # Apply ordering, limit, and offset
            query = (
                query.order_by(ErrorLog.created_at.desc()).offset(offset).limit(limit)
            )

            result = await self.db.execute(query)
            return result.scalars().all()

        except SQLAlchemyError as e:
            logger.error(
                f"Failed to retrieve error logs: {str(e)}",
                exc_info=True,
                extra={
                    "user_id": user_id,
                    "recipe_id": recipe_id,
                    "severity": severity.value if severity else None,
                    "resolved": resolved,
                    "error": str(e),
                },
            )
            raise

    async def resolve_error(
        self,
        error_log_id: str,
        resolved_by: str,
        resolution_notes: Optional[str] = None,
    ) -> None:
        """
        Mark an error as resolved.

        Args:
            error_log_id: ID of the error log to resolve
            resolved_by: ID of the user resolving the error
            resolution_notes: Notes about the resolution (optional)
        """
        try:
            result = await self.db.execute(
                select(ErrorLog).where(ErrorLog.id == error_log_id)
            )
            error_log = result.scalar_one_or_none()

            if not error_log:
                logger.warning(f"Error log not found: {error_log_id}")
                return

            error_log.resolved = True
            error_log.resolved_at = datetime.utcnow()
            error_log.resolved_by = resolved_by
            error_log.resolution_notes = resolution_notes

            await self.db.commit()

            logger.info(
                f"Error resolved: {error_log_id}",
                extra={
                    "error_log_id": error_log_id,
                    "resolved_by": resolved_by,
                    "error_code": error_log.error_code,
                },
            )

        except SQLAlchemyError as e:
            await self.db.rollback()
            logger.error(
                f"Failed to resolve error: {str(e)}",
                exc_info=True,
                extra={
                    "error_log_id": error_log_id,
                    "resolved_by": resolved_by,
                    "error": str(e),
                },
            )
            raise


@asynccontextmanager
async def get_database_logger(db_session: AsyncSession):
    """
    Context manager for database logger with automatic session management.

    Args:
        db_session: Database session

    Yields:
        DatabaseLogger: Configured database logger instance
    """
    logger_instance = DatabaseLogger(db_session)
    try:
        yield logger_instance
    except Exception as e:
        await db_session.rollback()
        logger.error(f"Database logger context error: {str(e)}", exc_info=True)
        raise
    finally:
        # Session cleanup is handled by the dependency injection system
        pass
