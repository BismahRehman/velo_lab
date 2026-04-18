"""
Recipe History API endpoints for managing recipe state transitions.
Allows users to move between different versions of recipe history.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List, Dict, Any, Optional
import logging

from ...database.db import get_session
from ...services.recipe_history_service import RecipeHistoryService
from ...core.auth.authentication import get_current_user
from ...database.models import User
from ...main_tool.utils.logger import logger
from ...main_tool.new_utils.exceptions import create_error_response

router = APIRouter(prefix="/recipe-history", tags=["recipe-history"])
logger = logging.getLogger(__name__)

# Pydantic models for request/response
from pydantic import BaseModel
from datetime import datetime

# Removed CreateHistorySnapshotRequest - no longer needed

class HistoryVersionResponse(BaseModel):
    id: str
    version_number: int
    change_type: str
    change_description: Optional[str]
    created_at: datetime
    created_by: str

class RecipeSnapshotResponse(BaseModel):
    name: str
    description: Optional[str]
    status: str
    stock_list: List[str]
    normalization: str
    created_at: datetime
    last_edited_at: datetime

class TimeConfigSnapshotResponse(BaseModel):
    start_date: datetime
    end_date: datetime
    prediction_horizon: int
    validation_type: str
    train_days: int
    test_days: int

class FeatureConfigSnapshotResponse(BaseModel):
    selected_features: Dict[str, Any]
    created_at: datetime

class ModelConfigSnapshotResponse(BaseModel):
    model_id: str
    model_name: str
    parameters: Dict[str, Any]
    pca_enabled: bool
    pca_varience_threshold: Optional[float]
    pca_method: Optional[str]
    created_at: datetime

class BacktestSnapshotResponse(BaseModel):
    run_at: datetime
    metrics: Optional[Dict[str, Any]]
    activity: Optional[Dict[str, Any]]
    summary: Optional[Dict[str, Any]]
    feature_importance: Optional[Dict[str, Any]]
    trading_parameters: Optional[Dict[str, Any]]
    initial_investment: Optional[int]
    trading_fee: Optional[float]
    annual_risk_free_rate: Optional[float]
    backtest_type: Optional[str]
    strategy_type: Optional[str]
    latest_predictions: Optional[Dict[str, Any]]
    latest_probabilities: Optional[Dict[str, Any]]
    latest_date: Optional[datetime]
    total_runtime: Optional[float]

class RecipeVersionDetailsResponse(BaseModel):
    history_id: str
    version_number: int
    change_type: str
    change_description: Optional[str]
    created_at: datetime
    created_by: str
    recipe_snapshot: Optional[RecipeSnapshotResponse]
    time_config_snapshot: Optional[TimeConfigSnapshotResponse]
    feature_config_snapshots: List[FeatureConfigSnapshotResponse]
    model_config_snapshots: List[ModelConfigSnapshotResponse]
    backtest_snapshots: List[BacktestSnapshotResponse]

# Removed separate snapshot creation API - history tracking is now integrated into main APIs

@router.get("/{recipe_id}/versions")
async def get_recipe_history(
    recipe_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session)
):
    """
    Get all history versions for a recipe.
    Returns a list of all snapshots with basic information.
    """
    try:
        history_service = RecipeHistoryService(db)
        
        history_versions = await history_service.get_recipe_history(recipe_id)
        
        return {
            "recipe_id": recipe_id,
            "versions": [
                HistoryVersionResponse(**version) for version in history_versions
            ]
        }
        
    except Exception as e:
        logger.error(f"Failed to get recipe history for {recipe_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve recipe history"
        )

@router.get("/{recipe_id}/versions/{history_id}")
async def get_recipe_version_details(
    recipe_id: str,
    history_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session)
):
    """
    Get detailed information about a specific recipe version.
    Returns complete snapshot data for the specified version.
    """
    try:
        history_service = RecipeHistoryService(db)
        
        version_details = await history_service.get_recipe_version_details(
            recipe_id, history_id
        )
        
        if not version_details:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Version {history_id} not found for recipe {recipe_id}"
            )
        
        return RecipeVersionDetailsResponse(**version_details)
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get recipe version details for {recipe_id}, {history_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve recipe version details"
        )


@router.get("/{recipe_id}/current")
async def get_current_recipe_state(
    recipe_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session)
):
    """
    Get the current state of a recipe.
    This is a convenience endpoint to get the latest version information.
    """
    try:
        history_service = RecipeHistoryService(db)
        
        # Get the latest version
        history_versions = await history_service.get_recipe_history(recipe_id)
        
        if not history_versions:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No history found for recipe {recipe_id}"
            )
        
        latest_version = history_versions[0]  # First item is the latest
        
        # Get detailed information for the latest version
        version_details = await history_service.get_recipe_version_details(
            recipe_id, latest_version['id']
        )
        
        return {
            "recipe_id": recipe_id,
            "current_version": RecipeVersionDetailsResponse(**version_details)
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get current recipe state for {recipe_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve current recipe state"
        )

@router.delete("/{recipe_id}/versions/{history_id}")
async def delete_history_version(
    recipe_id: str,
    history_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session)
):
    """
    Delete a specific history version.
    Note: This will also delete associated S3 files.
    """
    try:
        # TODO: Implement deletion logic
        # This would involve:
        # 1. Getting the history record with all snapshots
        # 2. Deleting associated S3 files
        # 3. Deleting the history record and all related snapshots
        
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="Delete functionality not yet implemented"
        )
        
    except Exception as e:
        logger.error(f"Failed to delete history version {history_id} for recipe {recipe_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete history version"
        )


@router.post("/{recipe_id}/restore/{history_id}")
async def restore_recipe_to_version(
    recipe_id: str,
    history_id: str,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user)
):
    """
    Restore a recipe to a specific historical version.
    
    This endpoint handles all edge cases for model configurations:
    - Previous state had more models than current state
    - Previous state had fewer models than current state  
    - Previous state had different models than current state
    - Model parameters changed between states
    - S3 data restoration for large data fields
    
    Args:
        recipe_id: ID of the recipe to restore
        history_id: ID of the historical version to restore to
        
    Returns:
        Dict containing restoration details and success status
    """
    user_id = str(current_user.id)
    try:
        logger.info(
            f"Starting recipe restoration",
            extra={
                "recipe_id": recipe_id,
                "history_id": history_id,
                "user_id": user_id
            }
        )
        
        # Initialize history service
        history_service = RecipeHistoryService(db)
        
        # Perform restoration
        success = await history_service.restore_recipe_to_version(
            recipe_id=recipe_id,
            history_id=history_id
        )
        
        if success:
            logger.info(
                f"Recipe restoration completed successfully",
                extra={
                    "recipe_id": recipe_id,
                    "history_id": history_id,
                    "user_id": user_id
                }
            )
            
            return {
                "status": "success",
                "message": f"Recipe {recipe_id} successfully restored to version {history_id}",
                "data": {
                    "recipe_id": recipe_id,
                    "history_id": history_id,
                    "restored_by": user_id
                }
            }
        else:
            logger.error(
                f"Recipe restoration failed",
                extra={
                    "recipe_id": recipe_id,
                    "history_id": history_id,
                    "user_id": user_id
                }
            )
            
            return create_error_response(
                status_code=500,
                message="Failed to restore recipe to specified version"
            )
            
    except Exception as e:
        logger.error(
            f"Unexpected error during recipe restoration",
            exc_info=True,
            extra={
                "recipe_id": recipe_id,
                "history_id": history_id,
                "user_id": user_id,
                "error": str(e)
            }
        )
        
        return create_error_response(
            status_code=500,
            message=f"An unexpected error occurred during restoration: {str(e)}"
        )
