from fastapi import Depends, HTTPException, status, Request
from fastapi import APIRouter, Depends, BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from datetime import datetime
from typing import Optional, List
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, validator
from ....main_tool.new_utils.exceptions import create_error_response

from ...schemas.users import UserResponse

# Define valid roles as a constant
VALID_ROLES = ["admin", "premium", "non_subscribed", "trial"]
from ....core.auth.authentication import get_current_active_user
from ....core.logging.dependencies import get_db_logger
from ....core.logging.database_logger import DatabaseLogger
from ....core.logging.error_codes import ErrorCode
from ....main_tool.utils.logger import logger
from ....database.db import get_session
from ....database.models import User, ActivityType
from ..trial import start_trial as start_trial_endpoint
from datetime import datetime, timedelta
from pydantic import BaseModel

router = APIRouter(prefix="/auth",tags=["auth"])

class UserUpdate(BaseModel):
    username: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    is_active: Optional[bool] = None
    is_verified: Optional[bool] = None
    role: Optional[str] = Field(
        None,
        description=f"User role. Must be one of: {', '.join(VALID_ROLES)}",
        example="premium"
    )
    trial_ends_at: Optional[datetime] = None

    @validator('role', pre=True)
    def validate_role(cls, v):
        if v is None:
            return v
            
        if not isinstance(v, str):
            raise ValueError("Role must be a string")
            
        v = v.lower().strip()
        if v not in VALID_ROLES:
            raise ValueError(f"Role must be one of: {', '.join(VALID_ROLES)}")
            
        return v


@router.put("/users/{user_id}", response_model=UserResponse)
async def update_user(
    user_id: str,
    user_update: UserUpdate,
    request: Request,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
    db_logger: DatabaseLogger = Depends(get_db_logger),
):
    # Check if the user exists
    result = await db.execute(select(User).where(User.id == user_id))
    user_to_update = result.scalar_one_or_none()

    current_user_id = str(current_user.id)
    current_user_role = current_user.role
    
    if not user_to_update:
        error_msg = f"User with ID {user_id} not found"
        logger.warning(error_msg, extra={"user_id": current_user_id, "target_user_id": user_id})
        return create_error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            message=error_msg
        )
    # For the 403 Forbidden - Not authorized to update user
    if not (current_user_role == "admin" or current_user_id == user_id):
        error_msg = f"User {current_user_id} not authorized to update user {user_id}"
        await db_logger.log_error(
            error_code=ErrorCode.AUTH_INSUFFICIENT_PERMISSIONS.value,
            error_type="AuthorizationError",
            error_message=error_msg,
            user_id=current_user_id,
            request=request,
            context={
                "target_user_id": user_id,
                "endpoint": f"/auth/users/{user_id}",
                "operation": "update_user",
                "user_role": current_user_role
            }
        )
        logger.warning(error_msg, extra={"user_id": current_user_id, "target_user_id": user_id})
        return create_error_response(
            status_code=status.HTTP_403_FORBIDDEN,
            message="Not authorized to update this user"
        )

    # For restricted fields check
    if (user_update.role is not None or user_update.is_verified is not None) and current_user_role != "admin":
        error_msg = f"User {current_user_id} attempted to update restricted fields without admin privileges"
        await db_logger.log_error(
            error_code=ErrorCode.AUTH_INSUFFICIENT_PERMISSIONS.value,
            error_type="AuthorizationError",
            error_message=error_msg,
            user_id=current_user_id,
            request=request,
            context={
                "target_user_id": user_id,
                "endpoint": f"/auth/users/{user_id}",
                "operation": "update_user",
                "attempted_updates": user_update.model_dump(exclude_unset=True),
                "user_role": current_user_role
            }
        )
        logger.warning(error_msg, extra={
            "user_id": current_user_id,
            "attempted_updates": user_update.model_dump(exclude_unset=True)
        })
        return create_error_response(
            status_code=status.HTTP_403_FORBIDDEN,
            message="Only admins can update user roles and verification status"
        )

    try:
        # Store old values for logging
        old_values = {field: getattr(user_to_update, field) 
                     for field in user_update.dict(exclude_unset=True).keys()}
        
        # Check for duplicate username if username is being updated
        if 'username' in user_update.dict(exclude_unset=True):
            existing_user = await db.execute(
                select(User).where(
                    User.username == user_update.username,
                    User.id != user_id
                )
            )
            if existing_user.scalar_one_or_none() is not None:
                error_msg = f"Username '{user_update.username}' is already taken"
                logger.warning(error_msg, extra={"user_id": current_user_id, "attempted_username": user_update.username})
                return create_error_response(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    message=error_msg
                )

        # Handle role change from trial to non-trial
        if user_to_update.role == "trial" and user_update.role and user_update.role != "trial":
            user_to_update.trial_ends_at = None
            
        # Handle role change to trial
        if user_update.role == "trial" or (hasattr(user_update, 'role') and user_update.role == "trial"):
            # Call the trial start endpoint
            trial_response = await start_trial_endpoint(
                user_id=user_id,
                current_user=current_user,
                db=db
            )
            
            # If there was an error starting the trial, return it
            if trial_response["status"] == "error":
                return trial_response
            
            # Continue with the rest of the update
            user_update.role = "trial"  # Ensure role is set to trial
            user_update.trial_ends_at = datetime.utcnow() + timedelta(days=14)
        # Update user fields
        
        update_data = user_update.dict(exclude_unset=True)
        for field, value in update_data.items():
            setattr(user_to_update, field, value)

        # Update the timestamp
        user_to_update.updated_at = datetime.utcnow()

        await db.commit()
        await db.refresh(user_to_update)
        
        # Prepare log metadata with proper serialization
        log_metadata = {
            "updated_fields": list(update_data.keys()),
            "old_values": old_values,
            "new_values": update_data,
            "updated_by": current_user_id
        }
        
        # Convert any datetime objects to ISO format strings
        def serialize_datetime(obj):
            if isinstance(obj, dict):
                return {k: serialize_datetime(v) for k, v in obj.items()}
            elif isinstance(obj, (list, tuple)):
                return [serialize_datetime(item) for item in obj]
            elif hasattr(obj, 'isoformat'):  # Handles date, datetime, time
                return obj.isoformat()
            return obj
            
        serialized_metadata = serialize_datetime(log_metadata)
        
        # Log successful update
        await db_logger.log_user_activity(
            user_id=current_user_id,
            activity_type=ActivityType.USER_UPDATE,
            description=f"Updated user {user_id}",
            request=request,
            status_code=201,
            log_metadata=serialized_metadata
        )
        
        return user_to_update

    except Exception as e:
        await db.rollback()
        error_msg = f"Error updating user {user_id}: {str(e)}"
        logger.error(error_msg, exc_info=True)
        await db_logger.log_error(
            error_code=ErrorCode.INTERNAL_SERVER_ERROR.value,
            error_type="InternalError",
            error_message=error_msg,
            user_id=current_user_id,
            request=request,
            context={
                "target_user_id": user_id,
                "endpoint": f"/auth/users/{user_id}",
                "operation": "update_user",
                "user_role": current_user_role
            }
        )
        return create_error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            message="An error occurred while updating the user"
        )