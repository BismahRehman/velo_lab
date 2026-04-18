"""
Comprehensive logging endpoint for viewing user logs with filtering capabilities.
Allows users to view their own logs from all 4 logging models with time-based filtering.
"""

from datetime import datetime, timedelta
from enum import Enum
from typing import Optional, Dict, Any, List, Union, TypeVar, Type
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, or_, desc, func, asc
from pydantic import BaseModel, Field
# import pytz  # Will use built-in datetime handling instead

from ...database.db import get_session
from ...database.models import (
    User, 
    UserActivityLog, 
    RecipeExecutionLog, 
    ErrorLog, 
    SystemLog,
    ActivityType,
    LogLevel
)
from ...core.auth.authentication import get_current_active_user
from ...core.logging.dependencies import get_db_logger
from ...core.logging.database_logger import DatabaseLogger
from ...core.logging.error_codes import ErrorCode

router = APIRouter()


def convert_to_naive_utc(dt: Optional[datetime]) -> Optional[datetime]:
    """
    Convert timezone-aware datetime to timezone-naive UTC datetime.
    This ensures compatibility with the database which stores naive UTC timestamps.
    """
    if dt is None:
        return None
    
    # If datetime is timezone-aware, convert to UTC and make it naive
    if dt.tzinfo is not None:
        # Convert to UTC and remove timezone info
        return dt.astimezone().replace(tzinfo=None)
    
    # If datetime is already naive, assume it's UTC
    return dt


class SortOrder(str, Enum):    
    ASC = "asc"
    DESC = "desc"


class ErrorLogSortField(str, Enum):
    CREATED_AT = "created_at"
    ERROR_TYPE = "error_type"
    ERROR_CODE = "description"
    ENDPOINT = "endpoint"
    METHOD = "method"
    STATUS = "status"
    EMAIL = "email"


class ActivityLogSortField(str, Enum):
    CREATED_AT = "created_at"
    ACTIVITY_TYPE = "activity_type"
    DESCRIPTION = "description"
    ENDPOINT = "endpoint"
    METHOD = "method"
    STATUS = "status"
    EMAIL = "email"


class RecipeExecutionLogSortField(str, Enum):
    CREATED_AT = "created_at"
    EXECUTION_TYPE = "execution_type"
    DESCRIPTION = "description"
    ENDPOINT = "endpoint"
    METHOD = "method"
    STATUS = "status"
    EMAIL = "email"

# Create a type variable that can be any of our sort field enums
SortField = TypeVar('SortField', ErrorLogSortField, ActivityLogSortField, RecipeExecutionLogSortField)

class LogFilterRequest(BaseModel):
    """Request model for log filtering"""
    log_type: str = Field(..., description="Type of log to retrieve: 'user_activity', 'recipe_execution', 'error', or 'system'")
    user_id: Optional[str] = Field(None, description="ID of the user to retrieve logs for (admin only)")
    start_date: Optional[datetime] = Field(None, description="Start date for filtering (ISO format)")
    end_date: Optional[datetime] = Field(None, description="End date for filtering (ISO format)")
    limit: int = Field(50, ge=1, le=1000, description="Maximum number of logs to return")
    offset: int = Field(0, ge=0, description="Number of logs to skip for pagination")
    sort_by: Optional[Union[ErrorLogSortField, ActivityLogSortField, RecipeExecutionLogSortField]] = Field(
        None,
        description="Field to sort logs by. "
                  "For error logs: 'created_at', 'error_type', 'description', 'endpoint', 'method', 'status', 'email'. "
                  "For activity logs: 'created_at', 'activity_type', 'description', 'endpoint', 'method', 'status', 'email'. "
                  "For recipe execution logs: 'created_at', 'execution_type', 'description', 'endpoint', 'method', 'status', 'email'"
    )
    sort_order: SortOrder = Field(
        SortOrder.DESC, 
        description="Sort order: 'asc' for ascending, 'desc' for descending"
    )
    
    # Additional filters for specific log types
    activity_type: Optional[ActivityType] = Field(None, description="Filter by specific activity type")
    execution_status: Optional[str] = Field(None, description="Filter by execution status: 'started', 'completed', 'failed', 'cancelled'")
    error_severity: Optional[LogLevel] = Field(None, description="Filter by error severity level")
    system_component: Optional[str] = Field(None, description="Filter by system component")


class LogResponse(BaseModel):
    """Response model for log entries"""
    id: str
    log_type: str
    created_at: datetime
    data: Dict[str, Any]


class LogsResponse(BaseModel):
    """Response model for logs endpoint"""
    status: str
    message: str
    data: List[LogResponse]
    pagination: Dict[str, Any]
    filters_applied: Dict[str, Any]


@router.post("/api/v1/logs", response_model=LogsResponse)
async def get_user_logs(
    request: LogFilterRequest,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_session),
    db_logger: DatabaseLogger = Depends(get_db_logger),
):
    """
    Get user's own logs with filtering capabilities.
    
    Supports filtering by:
    - Log type (user_activity, recipe_execution, error, system)
    - Time range (start_date, end_date)
    - Specific filters for each log type
    - Pagination (limit, offset)
    
    By default, returns the latest logs for the selected type.
    """
    try:
        # Determine the target user ID
        target_user_id: Optional[str] = current_user.id
        if current_user.role == "admin":
            # Admins can view logs for a specific user, or all users if user_id is not provided
            target_user_id = request.user_id
        elif request.user_id and str(request.user_id) != str(current_user.id):
            raise HTTPException(
                status_code=403,
                detail="Only admin users can view logs for other users."
            )
        
        # Validate log type
        valid_log_types = ['user_activity', 'recipe_execution', 'error', 'system']
        if request.log_type not in valid_log_types:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid log_type. Must be one of: {', '.join(valid_log_types)}"
            )
        
        # Set default time range if not provided (last 30 days)
        if not request.start_date:
            request.start_date = datetime.utcnow() - timedelta(days=30)
        if not request.end_date:
            request.end_date = datetime.utcnow()
        
        # Convert timezone-aware datetimes to naive UTC for database compatibility
        start_date = convert_to_naive_utc(request.start_date)
        end_date = convert_to_naive_utc(request.end_date)
        
        logs = []
        total_count = 0
        
        if request.log_type == 'user_activity':
            logs, total_count = await _get_user_activity_logs(
                db, target_user_id, request, start_date, end_date
            )
        elif request.log_type == 'recipe_execution':
            logs, total_count = await _get_recipe_execution_logs(
                db, target_user_id, request, start_date, end_date
            )
        elif request.log_type == 'error':
            logs, total_count = await _get_error_logs(
                db, target_user_id, request, start_date, end_date
            )
        elif request.log_type == 'system':
            # System logs are not user-specific, but admins should be the ones to see them.
            if current_user.role != "admin":
                 raise HTTPException(
                    status_code=403,
                    detail="Only admin users can view system logs."
                )
            logs, total_count = await _get_system_logs(
                db, request, start_date, end_date
            )
        
        # Format response
        log_responses = []
        for log in logs:
            log_data = _format_log_data(log, request.log_type)
            log_responses.append(LogResponse(
                id=log_data['id'],
                log_type=request.log_type,
                created_at=log_data['created_at'],
                data=log_data
            ))
        
        # Log this activity
        # await db_logger.log_user_activity(
        #     user_id=str(current_user.id),
        #     activity_type=ActivityType.API_ACCESS,
        #     description=f"Retrieved {request.log_type} logs with filters",
        #     request=None,  # We don't have access to the actual request object here
        #     log_metadata={
        #         "log_type": request.log_type,
        #         "filters": {
        #             "log_type": request.log_type,
        #             "start_date": request.start_date.isoformat() if request.start_date else None,
        #             "end_date": request.end_date.isoformat() if request.end_date else None,
        #             "limit": request.limit,
        #             "offset": request.offset,
        #             "activity_type": request.activity_type.value if request.activity_type else None,
        #             "execution_status": request.execution_status,
        #             "error_severity": request.error_severity.value if request.error_severity else None,
        #             "system_component": request.system_component,
        #         },
        #         "results_count": len(log_responses),
        #         "total_count": total_count,
        #     },
        # )
        
        return LogsResponse(
            status="success",
            message=f"Retrieved {len(log_responses)} {request.log_type} logs",
            data=log_responses,
            pagination={
                "total": total_count,
                "limit": request.limit,
                "offset": request.offset,
                "has_more": (request.offset + request.limit) < total_count,
            },
            filters_applied={
                "log_type": request.log_type,
                "start_date": request.start_date.isoformat() if request.start_date else None,
                "end_date": request.end_date.isoformat() if request.end_date else None,
                "additional_filters": {
                    "activity_type": request.activity_type.value if request.activity_type else None,
                    "execution_status": request.execution_status,
                    "error_severity": request.error_severity.value if request.error_severity else None,
                    "system_component": request.system_component,
                }
            }
        )
        
    except HTTPException:
        raise
    except Exception as e:
        # Log the error
        await db_logger.log_error(
            error_code=ErrorCode.API_ENDPOINT_ERROR.value,
            error_type=type(e).__name__,
            error_message=str(e),
            user_id=str(current_user.id),
            request=None,  # We don't have access to the actual request object here
            exception=e,
            context={
                "endpoint": "/api/v1/logs",
                "operation": "get_user_logs",
                "filters": {
                    "log_type": request.log_type if 'request' in locals() else None,
                    "start_date": request.start_date.isoformat() if 'request' in locals() and request.start_date else None,
                    "end_date": request.end_date.isoformat() if 'request' in locals() and request.end_date else None,
                } if 'request' in locals() else {},
            },
        )
        
        raise HTTPException(
            status_code=500,
            detail=f"Failed to retrieve logs: {str(e)}"
        )

async def _get_user_activity_logs(
    db: AsyncSession, 
    user_id: Optional[str], 
    request: LogFilterRequest, 
    start_date: datetime,
    end_date: datetime
) -> tuple[List[UserActivityLog], int]:
    """Get user activity logs with filtering and sorting"""
    conditions = [
        UserActivityLog.created_at >= start_date,
        UserActivityLog.created_at <= end_date,
    ]
    if user_id:
        conditions.append(UserActivityLog.user_id == user_id)
    if request.activity_type:
        conditions.append(UserActivityLog.activity_type == request.activity_type)
        
    # Determine sort order function
    sort_func = desc if request.sort_order == SortOrder.DESC else asc
    
    # Create base query with join to User table
    query = (
        select(UserActivityLog, User.username, User.email)
        .outerjoin(User, UserActivityLog.user_id == User.id)
        .where(and_(*conditions))
    )
    
    # Apply sorting based on sort_by field
    if hasattr(request, 'sort_by') and request.sort_by:
        if request.sort_by == ActivityLogSortField.EMAIL:
            query = query.order_by(sort_func(User.email))
        elif request.sort_by == ActivityLogSortField.ACTIVITY_TYPE:
            query = query.order_by(sort_func(UserActivityLog.activity_type))
        elif request.sort_by == ActivityLogSortField.DESCRIPTION:
            query = query.order_by(sort_func(UserActivityLog.description))
        elif request.sort_by == ActivityLogSortField.ENDPOINT:
            query = query.order_by(sort_func(UserActivityLog.endpoint))
        elif request.sort_by == ActivityLogSortField.METHOD:
            query = query.order_by(sort_func(UserActivityLog.method))
        elif request.sort_by == ActivityLogSortField.STATUS:
            query = query.order_by(sort_func(UserActivityLog.status_code))
        else:  # Default to created_at
            query = query.order_by(sort_func(UserActivityLog.created_at))
    else:
        # Default sorting if sort_by is not specified
        query = query.order_by(desc(UserActivityLog.created_at))

    # Get total count
    count_query = select(func.count(UserActivityLog.id)).where(and_(*conditions))
    total_count_result = await db.execute(count_query)
    total_count = total_count_result.scalar()
    
    # Apply pagination
    query = query.offset(request.offset).limit(request.limit)
    
    # Execute the query
    result = await db.execute(query)
    
    # Combine UserActivityLog with user details
    logs = []
    for log, username, email in result.all():
        log.username = username
        log.email = email
        logs.append(log)
    
    return logs, total_count

async def _get_recipe_execution_logs(
    db: AsyncSession, 
    user_id: Optional[str], 
    request: LogFilterRequest, 
    start_date: datetime,
    end_date: datetime
) -> tuple[List[RecipeExecutionLog], int]:
    """Get recipe execution logs with filtering and sorting"""
    conditions = [
        RecipeExecutionLog.created_at >= start_date,
        RecipeExecutionLog.created_at <= end_date,
    ]
    if user_id:
        conditions.append(RecipeExecutionLog.user_id == user_id)
    if request.execution_status:
        conditions.append(RecipeExecutionLog.status == request.execution_status)

    # Determine sort order function
    sort_func = desc if request.sort_order == SortOrder.DESC else asc
    
    # Create base query with join to User table
    query = (
        select(RecipeExecutionLog, User.username, User.email)
        .outerjoin(User, RecipeExecutionLog.user_id == User.id)
        .where(and_(*conditions))
    )
    
    # Apply sorting based on sort_by field
    if hasattr(request, 'sort_by') and request.sort_by:
        if request.sort_by == RecipeExecutionLogSortField.EMAIL:
            query = query.order_by(sort_func(User.email))
        elif request.sort_by == RecipeExecutionLogSortField.EXECUTION_TYPE:
            query = query.order_by(sort_func(RecipeExecutionLog.execution_type))
        elif request.sort_by == RecipeExecutionLogSortField.STATUS:
            query = query.order_by(sort_func(RecipeExecutionLog.status))
        else:  # Default to created_at
            query = query.order_by(sort_func(RecipeExecutionLog.created_at))
    else:
        # Default sorting if sort_by is not specified
        query = query.order_by(desc(RecipeExecutionLog.created_at))
    
    # Get total count
    count_query = select(func.count(RecipeExecutionLog.id)).where(and_(*conditions))
    total_count_result = await db.execute(count_query)
    total_count = total_count_result.scalar()
    
    # Get paginated results
    query = query.offset(request.offset).limit(request.limit)
    result = await db.execute(query)
    
    # Combine RecipeExecutionLog with user details
    logs = []
    for log, username, email in result.all():
        log.username = username
        log.email = email
        logs.append(log)
    
    return logs, total_count


async def _get_error_logs(
    db: AsyncSession, 
    user_id: Optional[str], 
    request: LogFilterRequest, 
    start_date: datetime,
    end_date: datetime
) -> tuple[List[ErrorLog], int]:
    """Get error logs with filtering"""
    conditions = [
        ErrorLog.created_at >= start_date,
        ErrorLog.created_at <= end_date,
    ]
    if user_id:
        conditions.append(ErrorLog.user_id == user_id)
    if request.error_severity:
        conditions.append(ErrorLog.severity == request.error_severity)

    # Determine sort order function
    sort_func = desc if request.sort_order == SortOrder.DESC else asc
    
    # Create base query with join
    query = select(ErrorLog, User.username, User.email)
    query = query.outerjoin(User, ErrorLog.user_id == User.id)
    query = query.where(and_(*conditions))
    
    # Apply sorting based on sort_by field
    if request.sort_by == ErrorLogSortField.EMAIL:
        query = query.order_by(sort_func(User.email))
    elif request.sort_by == ErrorLogSortField.ERROR_TYPE:
        query = query.order_by(sort_func(ErrorLog.error_type))
    elif request.sort_by == ErrorLogSortField.ERROR_CODE:
        query = query.order_by(sort_func(ErrorLog.error_code))
    elif request.sort_by == ErrorLogSortField.ENDPOINT:
        query = query.order_by(sort_func(ErrorLog.endpoint))
    elif request.sort_by == ErrorLogSortField.METHOD:
        query = query.order_by(sort_func(ErrorLog.method))
    elif request.sort_by == ErrorLogSortField.STATUS:
        # Sort by resolved status first, then by created_at for consistent ordering
        query = query.order_by(sort_func(ErrorLog.resolved), sort_func(ErrorLog.created_at))
    else:  # Default to created_at
        query = query.order_by(sort_func(ErrorLog.created_at))
    
    
    # Get total count
    count_query = select(func.count(ErrorLog.id)).where(and_(*conditions))
    total_count_result = await db.execute(count_query)
    total_count = total_count_result.scalar()
    
    # Get paginated results
    query = query.offset(request.offset).limit(request.limit)
    result = await db.execute(query)
    
    # Combine ErrorLog with user details
    logs = []
    for log, username, email in result.all():
        log.username = username
        log.email = email
        logs.append(log)
    
    return logs, total_count


async def _get_system_logs(
    db: AsyncSession, 
    request: LogFilterRequest, 
    start_date: datetime,
    end_date: datetime
) -> tuple[List[SystemLog], int]:
    """Get system logs with filtering (available to all users)"""
    query = select(SystemLog).where(
        and_(
            SystemLog.created_at >= start_date,
            SystemLog.created_at <= end_date,
            *([SystemLog.component == request.system_component] if request.system_component else [])
        )
    ).order_by(desc(SystemLog.created_at))
    
    # Get total count
    count_query = select(func.count(SystemLog.id)).where(
        and_(
            SystemLog.created_at >= start_date,
            SystemLog.created_at <= end_date,
            *([SystemLog.component == request.system_component] if request.system_component else [])
        )
    )
    
    total_count_result = await db.execute(count_query)
    total_count = total_count_result.scalar()
    
    # Get paginated results
    query = query.offset(request.offset).limit(request.limit)
    result = await db.execute(query)
    logs = result.scalars().all()
    
    return logs, total_count


def _format_log_data(log: Union[UserActivityLog, RecipeExecutionLog, ErrorLog, SystemLog], log_type: str) -> Dict[str, Any]:
    """Format log data for response"""
    if log_type == 'user_activity':
        return {
            'id': log.id,
            'user_id': log.user_id,
            'username': getattr(log, 'username', None),
            'email': getattr(log, 'email', None),
            'activity_type': log.activity_type.value,
            'description': log.description,
            'ip_address': log.ip_address,
            'user_agent': log.user_agent,
            'endpoint': log.endpoint,
            'method': log.method,
            'status_code': log.status_code,
            'execution_time': log.execution_time,
            'log_metadata': log.log_metadata,
            'created_at': log.created_at,
        }
    elif log_type == 'recipe_execution':
        return {
            'id': log.id,
            'recipe_id': log.recipe_id,
            'user_id': log.user_id,
            'username': getattr(log, 'username', None),
            'email': getattr(log, 'email', None),
            'execution_type': log.execution_type,
            'status': log.status,
            'started_at': log.started_at,
            'completed_at': log.completed_at,
            'total_runtime': log.total_runtime,
            'input_parameters': log.input_parameters,
            'output_summary': log.output_summary,
            'error_details': log.error_details,
            'resource_usage': log.resource_usage,
            'created_at': log.created_at,
        }
    elif log_type == 'error':
        return {
            'id': log.id,
            'user_id': log.user_id,
            'username': getattr(log, 'username', None),
            'email': getattr(log, 'email', None),
            'recipe_id': log.recipe_id,
            'execution_log_id': log.execution_log_id,
            'error_code': log.error_code,
            'error_type': log.error_type,
            'error_message': log.error_message,
            'stack_trace': log.stack_trace,
            'severity': log.severity.value,
            'context': log.context,
            'endpoint': log.endpoint,
            'method': log.method,
            'ip_address': log.ip_address,
            'user_agent': log.user_agent,
            'resolved': log.resolved,
            'resolved_at': log.resolved_at,
            'resolved_by': log.resolved_by,
            'resolution_notes': log.resolution_notes,
            'request_details': log.request_details,
            'created_at': log.created_at,
        }
    elif log_type == 'system':
        return {
            'id': log.id,
            'log_level': log.log_level.value,
            'component': log.component,
            'message': log.message,
            'details': log.details,
            'metrics': log.metrics,
            'created_at': log.created_at,
        }
    
    return {}


# @router.get("/api/v1/logs/summary", response_model=Dict[str, Any])
# async def get_logs_summary(
#     user_id: Optional[str] = Query(None, description="ID of the user to retrieve a summary for (admin only)"),
#     current_user: User = Depends(get_current_active_user),
#     db: AsyncSession = Depends(get_session),
#     db_logger: DatabaseLogger = Depends(get_db_logger),
# ):
#     """
#     Get a summary of user's logs across all types.
#     Provides counts and recent activity overview.
#     Admins can specify a user_id to get a summary for that user. If no user_id is provided, admins get a summary for all users.
#     """
#     try:
#         target_user_id: Optional[str] = current_user.id
#         if current_user.role == "admin":
#             # Admins can view logs for a specific user, or all users if user_id is not provided
#             target_user_id = user_id
#         elif user_id and str(user_id) != str(current_user.id):
#             raise HTTPException(
#                 status_code=403,
#                 detail="Only admin users can view log summaries for other users."
#             )

#         # Base queries
#         user_activity_base_query = select(func.count(UserActivityLog.id))
#         recipe_execution_base_query = select(func.count(RecipeExecutionLog.id))
#         error_base_query = select(func.count(ErrorLog.id))

#         # Apply user filter if a target_user_id is set
#         if target_user_id:
#             user_activity_base_query = user_activity_base_query.where(UserActivityLog.user_id == target_user_id)
#             recipe_execution_base_query = recipe_execution_base_query.where(RecipeExecutionLog.user_id == target_user_id)
#             error_base_query = error_base_query.where(ErrorLog.user_id == target_user_id)

#         # Get total counts
#         user_activity_count = (await db.execute(user_activity_base_query)).scalar()
#         recipe_execution_count = (await db.execute(recipe_execution_base_query)).scalar()
#         error_count = (await db.execute(error_base_query)).scalar()

#         # Get recent activity (last 7 days)
#         seven_days_ago = datetime.utcnow() - timedelta(days=7)

#         recent_activity_count = (await db.execute(
#             user_activity_base_query.where(UserActivityLog.created_at >= seven_days_ago)
#         )).scalar()
        
#         recent_execution_count = (await db.execute(
#             recipe_execution_base_query.where(RecipeExecutionLog.created_at >= seven_days_ago)
#         )).scalar()
        
#         recent_error_count = (await db.execute(
#             error_base_query.where(ErrorLog.created_at >= seven_days_ago)
#         )).scalar()

#         # Get unresolved errors
#         unresolved_error_query = error_base_query.where(ErrorLog.resolved.is_(False))
#         unresolved_error_count = (await db.execute(unresolved_error_query)).scalar()
        
#         return {
#             "status": "success",
#             "message": "Log summary retrieved successfully",
#             "data": {
#                 "total_counts": {
#                     "user_activity": user_activity_count,
#                     "recipe_execution": recipe_execution_count,
#                     "errors": error_count,
#                 },
#                 "recent_activity": {
#                     "last_7_days": {
#                         "user_activity": recent_activity_count,
#                         "recipe_execution": recent_execution_count,
#                         "errors": recent_error_count,
#                     }
#                 },
#                 "error_summary": {
#                     "total_errors": error_count,
#                     "unresolved_errors": unresolved_error_count,
#                     "resolved_errors": error_count - unresolved_error_count,
#                 }
#             }
#         }
        
#     except Exception as e:
#         await db_logger.log_error(
#             error_code=ErrorCode.API_ENDPOINT_ERROR.value,
#             error_type=type(e).__name__,
#             error_message=str(e),
#             user_id=str(current_user.id),
#             request=None,  # We don't have access to the actual request object here
#             exception=e,
#             context={
#                 "endpoint": "/api/v1/logs/summary",
#                 "operation": "get_logs_summary",
#             },
#         )
        
#         raise HTTPException(
#             status_code=500,
#             detail=f"Failed to retrieve log summary: {str(e)}"
#         )
