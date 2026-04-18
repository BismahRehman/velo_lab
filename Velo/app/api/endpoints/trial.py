from datetime import datetime, timedelta
from fastapi import APIRouter, Depends, HTTPException, status
from typing import Dict, Any
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from ...database.db import get_session
from ...database.models import User, UserRole
from ...core.auth.authentication import get_current_active_user
import logging

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/trial", tags=["trial"])

@router.post("/start/{user_id}")
async def start_trial(
    user_id: str,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_session)
):
    try:
        """
        Admin endpoint to start a 14-day trial for a user.
        Only accessible by admin users.
        """
        # Check if current user is admin
        if current_user.role != UserRole.ADMIN:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only admin users can start trials for other users"
            )
        
        # Get the target user
        result = await db.execute(select(User).filter(User.id == user_id))
        target_user = result.scalars().first()
        
        if not target_user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found"
            )
        
        # Check if user is already on a trial or has a higher role
        if target_user.role in [UserRole.PREMIUM, UserRole.ADMIN]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot start trial for premium users or admins"
            )
        
        # If already on trial, return current trial end date
        if target_user.role == UserRole.TRIAL and target_user.trial_ends_at:
            if target_user.trial_ends_at > datetime.utcnow():
                return {
                    "status": "success",
                    "message": "User is already on trial",
                    "trial_ends_at": target_user.trial_ends_at.isoformat(),
                    "days_remaining": (target_user.trial_ends_at - datetime.utcnow()).days
                }
        
        # Start new trial
        trial_end = datetime.utcnow() + timedelta(days=14)
        target_user.role = UserRole.TRIAL
        target_user.trial_ends_at = trial_end
        
        try:
            await db.commit()
            await db.refresh(target_user)
            
            return {
                "status": "success",
                "message": "Trial started successfully",
                "trial_ends_at": trial_end.isoformat(),
                "days_remaining": 14
            }
        except Exception as e:
            await db.rollback()
            logger.error(f"Error starting trial: {str(e)}")
            return {"status":"error", "message" : f"Failed to start trial: {str(e)}"}
    except Exception as e:
        logger.error(f"Unexpected error starting trial: {str(e)}")
        return {"status":"error", "message" : f"Failed to start trial: {str(e)}"}

async def check_expired_trials(db: AsyncSession) -> int:
    """
    Check for and handle expired trials.
    Returns the number of expired trials processed.
    """
    try:
        # Find all expired trials
        result = await db.execute(
            select(User).where(
                User.role == UserRole.TRIAL,
                User.trial_ends_at <= datetime.utcnow()
            )
        )
        expired_users = result.scalars().all()
        
        # Update expired trials
        for user in expired_users:
            user.role = UserRole.NON_SUBSCRIBED
            user.trial_ends_at = None
            logger.info(f"Trial expired for user {user.id}, role set to {user.role}")
        
        if expired_users:
            await db.commit()
            logger.info(f"Processed {len(expired_users)} expired trials")
        
        return len(expired_users)
        
    except Exception as e:
        logger.error(f"Error in trial expiration check: {str(e)}", exc_info=True)
        await db.rollback()
        raise

@router.get("/status")
async def get_trial_status(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_session)
) -> Dict[str, Any]:
    """
    Get the current user's trial status
    """
    is_trial = current_user.role == UserRole.TRIAL
    trial_ends_at = current_user.trial_ends_at.isoformat() if current_user.trial_ends_at else None
    
    return {
        "is_trial": is_trial,
        "trial_ends_at": trial_ends_at,
        "trial_active": is_trial and current_user.trial_ends_at and current_user.trial_ends_at > datetime.utcnow()
    }


