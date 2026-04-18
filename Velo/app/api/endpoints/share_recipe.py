"""
Recipe Sharing API Endpoints

This module provides endpoints for sharing recipes securely with other users.

Features:
- Create shareable links with expiration
- Access shared recipes (read-only)
- Duplicate shared recipes to user's own account
- Revoke share links (creator only)
- Automatic token validation and expiration
- Comprehensive security logging

All endpoints require authentication and include detailed audit logging.
"""

from fastapi import APIRouter, Depends, HTTPException, status, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from datetime import datetime, timedelta
from typing import Optional
import secrets
import re

from ...database.db import get_session
from ...database.models import (
    Recipe,
    RecipeShare,
    RecipeFeatureConfig,
    RecipeModelConfig,
    TimeConfiguration,
    BacktestResult,
    User,
    ActivityType,
    RecipeHistory,
    RecipeSnapshot,
    TimeConfigSnapshot,
    FeatureConfigSnapshot,
    ModelConfigSnapshot,
    BacktestSnapshot,
)
from ...core.auth.authentication import get_current_active_user
from ...core.logging.dependencies import get_db_logger
from ...core.logging.database_logger import DatabaseLogger
from .get_backtest_results import get_backtest_result
from pydantic import BaseModel, Field
from ...services.s3_service import s3_service
from ...main_tool.utils.recipe_history_service import RecipeHistoryService
from ...services.posthog_service import posthog_service
from ...main_tool.new_utils.check_premium_recipe import (
    check_recipe_is_premium,
    is_recipe_premium,
    get_premium_status_details,
)


# ==================== REQUEST/RESPONSE SCHEMAS ====================


class CreateShareLinkRequest(BaseModel):
    """
    Request schema for creating a share link.

    Attributes:
        expires_in_days: Number of days until expiration (1-365, default 7)
    """

    history_id: str = Field(
        ...,
        description="The history ID (version) of the recipe to share"
    )
    expires_in_days: int = Field(
        default=1000000,
        ge=1,
        le=10000000000,
        description="Number of days until the share link expires",
    )

    class Config:
        json_schema_extra = {
            "example": {
                "history_id": "abc123-def456-ghi789",
                "expires_in_days": 10000000000
            }
        }


class ShareLinkResponse(BaseModel):
    """
    Response schema for share link creation.

    Attributes:
        share_token: The unique token for accessing the shared recipe
        share_url: The URL path to access the shared recipe
        expires_at: When the share link expires (UTC)
        is_active: Whether the link is currently active
        access_count: Number of times the link has been accessed
        created_at: When the share link was created (UTC)
    """

    share_token: str
    share_url: str
    expires_at: datetime
    is_active: bool
    access_count: int
    created_at: datetime
    history_id: str

    class Config:
        json_schema_extra = {
            "example": {
                "share_token": "AbCdEfGh1234567890",
                "share_url": "/api/v2/shared/AbCdEfGh1234567890",
                "expires_at": "2025-11-04T12:00:00Z",
                "is_active": True,
                "access_count": 0,
                "created_at": "2025-10-28T12:00:00Z",
            }
        }


class SharedRecipeResponse(BaseModel):
    """
    Response schema for accessing a shared recipe (read-only).

    Contains full recipe details including configurations and backtest results.
    User information is excluded to protect privacy.

    Attributes:
        recipe_id: Unique identifier of the recipe
        recipe_name: Name of the recipe
        description: Optional description
        status: Current status of the recipe
        created_at: When the recipe was created
        last_edited_at: When the recipe was last modified
        stock_list: List of stock symbols used
        normalization: Normalization method applied
        time_config: Time-related configuration settings
        feature_configs: Feature selection and parameters
        model_configs: Model configurations and hyperparameters
        backtest_results: Historical backtest results and metrics
        is_wf_pred_bt: Walk-forward prediction backtest flags
        os_wf_pred_bt: Out-of-sample walk-forward backtest flags
        shared_at: When the share link was created
        access_count: Number of times accessed
    """

    # Recipe metadata (public info only)
    recipe_id: str
    recipe_name: str
    description: Optional[str]
    status: str
    created_at: datetime
    last_edited_at: datetime

    # Stock and normalization configuration
    stock_list: Optional[list] = None
    normalization: Optional[str] = None

    # Time Configuration
    time_config: Optional[dict] = None

    # Feature Configuration
    feature_configs: Optional[list] = None

    # Model Configuration
    model_configs: Optional[list] = None

    # Backtest Results (metrics, logs, artifact URLs)
    backtest_results: Optional[list] = None

    # Additional flags
    is_wf_pred_bt: Optional[dict] = None
    os_wf_pred_bt: Optional[dict] = None

    # Share metadata
    shared_at: datetime
    access_count: int

    # Note: Excludes user info (email, password), other recipes, and private data fields


class RevokeShareResponse(BaseModel):
    """
    Response schema for revoking a share link.

    Attributes:
        message: Confirmation message
        recipe_id: ID of the recipe whose share was revoked
        revoked_count: Number of share links that were revoked
    """

    message: str
    recipe_id: str
    revoked_count: int

    class Config:
        json_schema_extra = {
            "example": {
                "message": "Share link revoked successfully",
                "recipe_id": "abc123-def456-ghi789",
                "revoked_count": 1,
            }
        }


class CleanupTokensResponse(BaseModel):
    """
    Response schema for token cleanup operation.

    Attributes:
        message: Status message
        invalidated_count: Number of tokens that were invalidated
    """

    message: str
    invalidated_count: int

    class Config:
        json_schema_extra = {
            "example": {
                "message": "Successfully invalidated 5 expired share token(s)",
                "invalidated_count": 5,
            }
        }


# ==================== DUPLICATE SHARED RECIPE RESPONSE ====================
class DuplicateSharedRecipeResponse(BaseModel):
    """
    Response schema for duplicating a shared recipe.

    Attributes:
        message: Success message
        original_recipe_id: ID of the original shared recipe
        new_recipe_id: ID of the newly created duplicated recipe
        new_recipe_name: Name of the duplicated recipe
    """

    message: str
    original_recipe_id: str
    new_recipe_id: str
    new_recipe_name: str

    class Config:
        json_schema_extra = {
            "example": {
                "message": "Recipe duplicated successfully",
                "original_recipe_id": "abc123-def456-ghi789",
                "new_recipe_id": "xyz789-abc123-def456",
                "new_recipe_name": "Original Recipe Name (Copy 1)",
            }
        }


# ==================== ROUTER SETUP ====================

router = APIRouter(prefix="/api/v2/recipes", tags=["Recipe Share"])


# ==================== HELPER FUNCTIONS ====================


def generate_share_token() -> str:
    """
    Generate a secure random token for sharing.

    Uses secrets.token_urlsafe for cryptographically strong random generation.
    Generates a 32-byte token encoded as URL-safe base64 string.

    Returns:
        str: A secure random token string (approximately 43 characters)
    """
    return secrets.token_urlsafe(32)


async def get_recipe_by_id(
    recipe_id: str, session: AsyncSession, user_id: Optional[str] = None
) -> Recipe:
    """
    Get recipe by ID and optionally verify ownership.

    Args:
        recipe_id: The unique identifier of the recipe
        session: Database session
        user_id: Optional user ID to verify ownership

    Returns:
        Recipe: The requested recipe object

    Raises:
        HTTPException: 404 if recipe not found
        HTTPException: 403 if user_id provided and doesn't match owner
    """
    query = select(Recipe).where(Recipe.id == recipe_id)
    result = await session.execute(query)
    recipe = result.scalar_one_or_none()

    if not recipe:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Recipe not found"
        )

    # Optional ownership verification
    if user_id and recipe.created_by != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You don't have permission to access this recipe",
        )

    return recipe


async def get_active_share_link(
    recipe_id: str, session: AsyncSession
) -> Optional[RecipeShare]:
    """
    Get active, non-expired share link for a recipe.

    Args:
        recipe_id: The unique identifier of the recipe
        session: Database session

    Returns:
        Optional[RecipeShare]: The active share link if found, None otherwise
    """
    query = select(RecipeShare).where(
        RecipeShare.recipe_id == recipe_id,
        RecipeShare.is_active,
        RecipeShare.expires_at > datetime.utcnow(),
    )
    result = await session.execute(query)
    return result.scalar_one_or_none()


async def validate_and_get_share_link(
    share_token: str,
    session: AsyncSession,
    db_logger: Optional[DatabaseLogger] = None,
    user_id: Optional[str] = None,
) -> RecipeShare:
    """
    SECURITY: Comprehensive token validation with automatic invalidation.

    Validates share token with three-layer security checks:
    1. Token exists in database
    2. Token has not expired (auto-invalidates if expired)
    3. Token is active (not manually revoked)

    All validation failures are logged for security auditing.

    Args:
        share_token: The share token to validate
        session: Database session
        db_logger: Optional logger for security events
        user_id: Optional user ID for logging purposes

    Returns:
        RecipeShare: The validated share link object

    Raises:
        HTTPException: 404 if token not found
        HTTPException: 410 if token expired (auto-invalidated)
        HTTPException: 403 if token revoked/inactive
    """
    # SECURITY CHECK 1: Validate token exists
    query = select(RecipeShare).where(RecipeShare.share_token == share_token)
    result = await session.execute(query)
    share_link = result.scalar_one_or_none()

    if not share_link:
        # Log failed access attempt
        if db_logger:
            await db_logger.log_error(
                error_code="INVALID_SHARE_TOKEN",
                error_type="AuthenticationError",
                error_message="Attempt to access non-existent share token",
                user_id=user_id,
                context={
                    "share_token": share_token[:10] + "..."
                },  # Log partial token for security
            )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Share link not found"
        )

    # SECURITY CHECK 2: Automatically invalidate expired tokens
    if share_link.expires_at < datetime.utcnow():
        if share_link.is_active:
            share_link.is_active = False
            await session.commit()
            # Log auto-invalidation
            if db_logger:
                await db_logger.log_user_activity(
                    user_id=user_id,
                    activity_type=ActivityType.API_ACCESS,
                    description="Auto-invalidated expired share token",
                    log_metadata={
                        "share_token_id": share_link.id,
                        "recipe_id": share_link.recipe_id,
                        "expired_at": share_link.expires_at.isoformat(),
                    },
                )
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This share link has expired and has been automatically invalidated",
        )

    # SECURITY CHECK 3: Validate link is active (not revoked)
    if not share_link.is_active:
        # Log attempt to use revoked token
        if db_logger:
            await db_logger.log_error(
                error_code="REVOKED_SHARE_TOKEN",
                error_type="AuthorizationError",
                error_message="Attempt to access revoked share token",
                user_id=user_id,
                context={
                    "share_token_id": share_link.id,
                    "recipe_id": share_link.recipe_id,
                },
            )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This share link has been revoked",
        )

    return share_link


# ==================== ENDPOINTS ====================


@router.post(
    "/{recipe_id}/share",
    response_model=ShareLinkResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a share link for a recipe",
)
async def create_share_link(
    recipe_id: str,
    request: CreateShareLinkRequest,
    req: Request,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
    db_logger: DatabaseLogger = Depends(get_db_logger),
):
    """
    Create a shareable link for a specific version of a recipe.

    SECURITY:
    - Only recipe owner can create share links
    - Validates recipe ownership before link creation
    - Validates that the history_id belongs to the recipe
    - All share link creations are logged with timestamp and user_id

    BEHAVIOR:
    - If an active share link exists, it will be deactivated
    - New link created with specified expiration (default 7 days)
    - Link is frozen to the specific recipe version (history_id) provided
    - Returns secure token and URL for sharing

    Args:
        recipe_id: The unique identifier of the recipe to share
        request: Request body containing history_id and expiration settings
        session: Database session (injected)
        current_user: Authenticated user (injected)
        db_logger: Database logger (injected)

    Returns:
        ShareLinkResponse: Share token, URL, and metadata

    Raises:
        HTTPException: 404 if recipe or history version not found
        HTTPException: 403 if user is not the recipe owner
        HTTPException: 500 if share link creation fails
    """
    try:
        # Store user info early to avoid lazy-loading issues after potential session rollback
        user_id = current_user.id
        username = current_user.username
        
        # Step 1: Validate recipe ownership
        # SECURITY: Verify recipe exists and belongs to current user
        recipe = await get_recipe_by_id(recipe_id, session, user_id)

        # SECURITY: Double-check ownership validation
        if recipe.created_by != user_id:
            # Log unauthorized attempt
            await db_logger.log_error(
                error_code="UNAUTHORIZED_SHARE_CREATION",
                error_type="AuthorizationError",
                error_message="Attempt to create share link for recipe not owned by user",
                user_id=user_id,
                context={"recipe_id": recipe_id, "recipe_owner": recipe.created_by},
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You don't have permission to share this recipe. Only the recipe owner can create share links.",
            )

        # Step 2: Validate the history_id provided in the request
        # This ensures the shared recipe is frozen at the specific version the user wants to share
        history_query = (
            select(RecipeHistory)
            .where(
                RecipeHistory.id == request.history_id,
                RecipeHistory.recipe_id == recipe_id
            )
        )
        history_result = await session.execute(history_query)
        history_version = history_result.scalars().first()

        if not history_version:
            await db_logger.log_error(
                error_code="INVALID_HISTORY_ID",
                error_type="NotFoundError",
                error_message="Cannot create share link: Invalid or mismatched history_id",
                user_id=user_id,
                context={
                    "recipe_id": recipe_id,
                    "history_id": request.history_id
                },
            )
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Cannot share recipe: The specified version does not exist or does not belong to this recipe.",
            )

        # # Step 3: Check for existing active share links
        # # Check if an active share link already exists
        # existing_share = await get_active_share_link(recipe_id, session)

        # if existing_share:
        #     # Deactivate existing share link before creating new one
        #     existing_share.is_active = False
        #     await session.flush()

        # Step 4: Generate secure token and create new share link
        # Generate new secure share token using secrets.token_urlsafe(32)
        share_token = generate_share_token()

        # Calculate expiration date (default 7 days)
        expires_at = datetime.utcnow() + timedelta(days=request.expires_in_days)

        # Create new share link entry in database with history_id
        new_share = RecipeShare(
            recipe_id=recipe_id,
            created_by=user_id,
            history_id=history_version.id,
            share_token=share_token,
            is_active=True,
            expires_at=expires_at,
            access_count=0,
        )

        # Step 4: Persist to database
        session.add(new_share)
        await session.commit()
        await session.refresh(new_share)

        # SECURITY LOG: Record share link creation with full audit trail
        await db_logger.log_user_activity(
            user_id=user_id,
            activity_type=ActivityType.RECIPE_CREATE,
            description=f"Created share link for recipe: {recipe.name}",
            log_metadata={
                "action": "share_link_created",
                "recipe_id": recipe_id,
                "recipe_name": recipe.name,
                "history_id": history_version.id,
                "history_version": history_version.version_number,
                "share_token_id": new_share.id,
                "share_token": share_token[:10] + "...",  # Partial token for security
                "expires_at": expires_at.isoformat(),
                "expires_in_days": request.expires_in_days,
                "timestamp": datetime.utcnow().isoformat(),
                "user_id": user_id,
                "username": username,
            },
        )

        # Step 5: Construct response with share URL
        # Construct share URL with full path (align with router prefix)
        base_url = str(req.base_url).rstrip("/")
        share_url = f"{base_url}/api/v2/recipes/shared/{share_token}"
        
        # Track recipe sharing in PostHog
        await posthog_service.track_recipe_shared(
            email=str(current_user.email),
            recipe_id=recipe_id,
            share_method="url",
            user_id=str(user_id),
            endpoint=req.url.path,
            current_url=str(req.url)
        )
        
        # Return JSON response with share URL and expiration info
        return ShareLinkResponse(
            share_token=share_token,
            share_url=share_url,
            expires_at=new_share.expires_at,
            is_active=new_share.is_active,
            access_count=new_share.access_count,
            created_at=new_share.created_at,
            history_id=new_share.history_id,
        )

    except HTTPException:
        raise
    except Exception as e:
        await session.rollback()
        
        # Track error in PostHog
        await posthog_service.track_error_occurred(
            user_id=str(user_id) if 'user_id' in locals() else None,
            error_code="SHARE_CREATE_ERROR",
            error_message=str(e),
            error_type=type(e).__name__,
            email=str(current_user.email) if 'current_user' in locals() else None,
            endpoint=f"/api/v2/recipes/{recipe_id}/share",
            recipe_id=recipe_id if 'recipe_id' in locals() else None,
            request_method="POST"
        )
        
        await db_logger.log_error(
            error_code="SHARE_CREATE_ERROR",
            error_type=type(e).__name__,
            error_message=str(e),
            user_id=user_id if 'user_id' in locals() else None,
            context={"recipe_id": recipe_id},
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create share link",
        )


@router.get("/shared/{share_token}", summary="Access a shared recipe (read-only)")
async def access_shared_recipe(
    share_token: str,
    session: AsyncSession = Depends(get_session),
    db_logger: DatabaseLogger = Depends(get_db_logger),
):
    """
    Access a recipe using a share token (READ-ONLY).

    SECURITY:
    - Validates token exists, is active, and not expired
    - No authentication required (public access via share token)
    - All access events logged with timestamp and anonymous user tracking
    - Automatic invalidation of expired tokens

    DATA RETURNED:
    - Recipe metadata (name, description, status, dates)
    - Configurations (time, features, models)
    - Backtest results (metrics, charts, predictions)
    - Share metadata (access count, shared date)

    DATA EXCLUDED:
    - User information (creator details, email, etc.)
    - Other users' recipes
    - Private/sensitive fields

    Args:
        share_token: The unique token from the share link
        session: Database session (injected)
        db_logger: Database logger (injected)

    Returns:
        SharedRecipeResponse: Complete recipe data (read-only)

    Raises:
        HTTPException: 404 if token not found
        HTTPException: 403 if token revoked
        HTTPException: 410 if token expired
        HTTPException: 500 if access fails

    Note:
        Shared recipes are read-only and cannot be modified.
        Access count is incremented on each successful access.
        No login required - anyone with the share token can access.
    """
    try:
        # SECURITY: Validate token with comprehensive checks and logging
        share_link = await validate_and_get_share_link(
            share_token,
            session,
            db_logger,
            user_id=None,  # No authenticated user for public access
        )

        # Get the recipe_id and history_id from the validated share link
        recipe_id = share_link.recipe_id
        history_id = share_link.history_id

        # Increment access_count and update last_accessed_at
        share_link.access_count += 1
        share_link.last_accessed_at = datetime.utcnow()
        await session.commit()

        # Track shared recipe access in PostHog
        await posthog_service.track_feature_used(
            email="anonymous",  # Public access, no user logged in
            feature_name="shared_recipe_accessed",
            recipe_id=recipe_id,
            share_token=share_token[:10],  # Partial token for privacy
            access_count=share_link.access_count
        )

        # Fetch the history snapshot with all related data
        # This ensures the shared recipe data is frozen at the version that was shared
        from ...main_tool.utils.logger import logger
        
        history_query = (
            select(RecipeHistory)
            .where(RecipeHistory.id == history_id)
            .options(
                selectinload(RecipeHistory.recipe_snapshot),
                selectinload(RecipeHistory.time_config_snapshot),
                selectinload(RecipeHistory.feature_config_snapshots),
                selectinload(RecipeHistory.model_config_snapshots),
                selectinload(RecipeHistory.backtest_snapshots)
            )
        )
        history_result = await session.execute(history_query)
        history = history_result.scalar_one_or_none()

        if not history:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="History version not found for the shared recipe",
            )

        # Extract data from history snapshots
        recipe_snapshot = history.recipe_snapshot
        time_config_snapshot = history.time_config_snapshot
        feature_config_snapshots = history.feature_config_snapshots
        model_config_snapshots = history.model_config_snapshots
        backtest_snapshots = history.backtest_snapshots

        if not recipe_snapshot:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Recipe snapshot not found for the shared version",
            )

        # SECURITY LOG: Record all access events with timestamp (no user_id for public access)
        await db_logger.log_user_activity(
            user_id=None,  # No authenticated user for public access
            activity_type=ActivityType.RECIPE_VIEW,
            description=f"Accessed shared recipe: {recipe_snapshot.name} via token (public access)",
            log_metadata={
                "action": "shared_recipe_accessed_public",
                "recipe_id": recipe_id,
                "recipe_name": recipe_snapshot.name,
                "history_id": history_id,
                "history_version": history.version_number,
                "share_token_id": share_link.id,
                "share_token": share_token[:10] + "...",  # Partial token for security
                "access_count": share_link.access_count,
                "timestamp": datetime.utcnow().isoformat(),
                "access_type": "public_unauthenticated",
            },
        )

        # Prepare hyperparameters from model config snapshots
        hyperparameters = {}
        for model_snapshot in model_config_snapshots:
            hyperparameters[model_snapshot.model_name] = {
                "model_id": model_snapshot.model_id,
                "parameters": model_snapshot.parameters,
                "pca_enabled": model_snapshot.pca_enabled,
                "pca_varience_threshold": model_snapshot.pca_varience_threshold,
                "pca_method": model_snapshot.pca_method,
            }

        # Process backtest snapshots - download large data from S3 if available
        backtest_data = {}
        equity_curve_data = {}
        return_scatter_data = {}
        binned_return_data = {}

        if backtest_snapshots and len(backtest_snapshots) > 0:
            # Use the first (most recent) backtest snapshot
            backtest_snapshot = backtest_snapshots[0]
            
            try:
                # Download equity curve data from S3
                if backtest_snapshot.equity_curve and backtest_snapshot.equity_curve.startswith("https://"):
                    equity_curve_data = (
                        await s3_service.download_large_data(backtest_snapshot.equity_curve) or {}
                    )
                    logger.info(f"Downloaded equity_curve data for shared recipe {recipe_id}, history {history_id}")

                # Download return scatter data from S3
                if backtest_snapshot.return_scatter and backtest_snapshot.return_scatter.startswith("https://"):
                    return_scatter_data = (
                        await s3_service.download_large_data(backtest_snapshot.return_scatter) or {}
                    )
                    logger.info(f"Downloaded return_scatter data for shared recipe {recipe_id}, history {history_id}")

                # Download binned return data from S3
                if backtest_snapshot.binned_return and backtest_snapshot.binned_return.startswith("https://"):
                    binned_return_data = (
                        await s3_service.download_large_data(backtest_snapshot.binned_return) or {}
                    )
                    logger.info(f"Downloaded binned_return data for shared recipe {recipe_id}, history {history_id}")
            except Exception as s3_error:
                logger.error(
                    f"Failed to download large data from S3 for shared recipe {recipe_id}: {str(s3_error)}"
                )
                # Continue with empty data if S3 download fails

            backtest_data = {
                "metrics": backtest_snapshot.metrics if backtest_snapshot.metrics else {},
                "summary": backtest_snapshot.summary if backtest_snapshot.summary else {},
                "equity_curve": equity_curve_data,
                "return_scatter": return_scatter_data,
                "binned_return": binned_return_data,
                "activity": backtest_snapshot.activity if backtest_snapshot.activity else {},
                "feature_importance": backtest_snapshot.feature_importance if backtest_snapshot.feature_importance else {},
                "total_runtime": backtest_snapshot.total_runtime,
                "trading_parameters": backtest_snapshot.trading_parameters if backtest_snapshot.trading_parameters else {},
                "initial_investment": backtest_snapshot.initial_investment,
                "trading_fee": backtest_snapshot.trading_fee,
                "annual_risk_free_rate": backtest_snapshot.annual_risk_free_rate,
                "backtest_type": backtest_snapshot.backtest_type,
                "strategy_type": backtest_snapshot.strategy_type,
                "latest_predictions": backtest_snapshot.latest_predictions,
                "latest_probabilities": backtest_snapshot.latest_probabilities,
                "latest_date": backtest_snapshot.latest_date.isoformat() if backtest_snapshot.latest_date else None,
            }
        else:
            backtest_data = {
                "metrics": {},
                "summary": {},
                "equity_curve": {},
                "return_scatter": {},
                "binned_return": {},
                "activity": {},
                "feature_importance": {},
                "total_runtime": None,
                "trading_parameters": {},
            }

        # Construct the response from history snapshots
        response_data = {
            "status": "success",
            "message": "Shared recipe retrieved successfully",
            "data": {
                "recipe": {
                    "id": str(recipe_id),
                    "name": recipe_snapshot.name,
                    "description": recipe_snapshot.description,
                    "stock_list": recipe_snapshot.stock_list,
                    "status": recipe_snapshot.status,
                    "normalization": recipe_snapshot.normalization,
                    "created_at": recipe_snapshot.created_at.isoformat(),
                    "last_edited_at": recipe_snapshot.last_edited_at.isoformat(),
                    "shared_version": history.version_number,
                },
                "backtest_result": backtest_data,
                "feature_configs": [
                    {
                        "selected_features": feature_config.selected_features,
                    }
                    for feature_config in feature_config_snapshots
                ],
                "time_config": (
                    {
                        "start_date": time_config_snapshot.start_date.isoformat(),
                        "end_date": time_config_snapshot.end_date.isoformat(),
                        "prediction_horizon": time_config_snapshot.prediction_horizon,
                        "validation_type": time_config_snapshot.validation_type,
                        "train_days": time_config_snapshot.train_days,
                        "test_days": time_config_snapshot.test_days,
                    }
                    if time_config_snapshot
                    else None
                ),
                "hyperparameters": hyperparameters,
            },
        }

        return response_data

    except HTTPException:
        raise
    except Exception as e:
        # Track error in PostHog
        await posthog_service.track_error_occurred(
            user_id=None,
            email="anonymous",
            error_code="SHARE_ACCESS_ERROR",
            error_type=type(e).__name__,
            error_message=str(e),
            endpoint="/shared/{share_token}",
            current_url=f"/shared/{share_token}",
            status_code=500,
            request_method="GET"
        )
        
        await db_logger.log_error(
            error_code="SHARE_ACCESS_ERROR",
            error_type=type(e).__name__,
            error_message=str(e),
            user_id=None,  # No authenticated user for public access
            context={
                "share_token": share_token,
                "access_type": "public_unauthenticated",
            },
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to access shared recipe",
        )


@router.delete(
    "/{recipe_id}/share",
    response_model=RevokeShareResponse,
    status_code=status.HTTP_200_OK,
    summary="Revoke share link",
)
async def revoke_share_link(
    recipe_id: str,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
    db_logger: DatabaseLogger = Depends(get_db_logger),
):
    """
    Revoke an active share link for a recipe.

    SECURITY:
    - Only the recipe creator can revoke share links
    - Validates ownership before revocation
    - All revocation events logged with timestamp and user_id

    BEHAVIOR:
    - Marks all active share links as inactive (is_active = False)
    - Does not delete records (maintains audit trail)
    - Returns count of links revoked

    Args:
        recipe_id: The unique identifier of the recipe
        session: Database session (injected)
        current_user: Authenticated user (injected)
        db_logger: Database logger (injected)

    Returns:
        RevokeShareResponse: Confirmation message, recipe ID, and revoked count

    Raises:
        HTTPException: 404 if recipe or share link not found
        HTTPException: 403 if user is not the recipe creator
        HTTPException: 500 if revocation fails
    """
    try:
        # SECURITY: Verify recipe exists
        recipe_query = select(Recipe).where(Recipe.id == recipe_id)
        recipe_result = await session.execute(recipe_query)
        recipe = recipe_result.scalar_one_or_none()

        if not recipe:
            # Log failed attempt
            await db_logger.log_error(
                error_code="RECIPE_NOT_FOUND",
                error_type="NotFoundError",
                error_message="Attempt to revoke share link for non-existent recipe",
                user_id=current_user.id,
                context={"recipe_id": recipe_id},
            )
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Recipe not found"
            )

        # SECURITY: Validate the current user is the creator of the recipe
        if recipe.created_by != current_user.id:
            # Log unauthorized revocation attempt
            await db_logger.log_error(
                error_code="UNAUTHORIZED_SHARE_REVOCATION",
                error_type="AuthorizationError",
                error_message="Attempt to revoke share link by non-owner",
                user_id=current_user.id,
                context={
                    "recipe_id": recipe_id,
                    "recipe_name": recipe.name,
                    "recipe_owner": recipe.created_by,
                    "attempted_by": current_user.id,
                },
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You don't have permission to revoke share links for this recipe. Only the recipe creator can revoke share links.",
            )

        # Find active share links
        query = select(RecipeShare).where(
            RecipeShare.recipe_id == recipe_id, RecipeShare.is_active
        )
        result = await session.execute(query)
        share_links = result.scalars().all()

        if not share_links:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No active share link found for this recipe",
            )

        # Mark is_active = False for all active share links
        for share_link in share_links:
            share_link.is_active = False

        await session.commit()

        # SECURITY LOG: Record revocation event with full audit trail
        await db_logger.log_user_activity(
            user_id=current_user.id,
            activity_type=ActivityType.RECIPE_UPDATE,
            description=f"Revoked share link for recipe: {recipe.name}",
            log_metadata={
                "action": "share_link_revoked",
                "recipe_id": recipe_id,
                "recipe_name": recipe.name,
                "revoked_count": len(share_links),
                "timestamp": datetime.utcnow().isoformat(),
                "user_id": current_user.id,
                "username": current_user.username,
                "revoked_token_ids": [sl.id for sl in share_links],
            },
        )

        # Track share link revocation in PostHog
        await posthog_service.track_feature_used(
            email=str(current_user.email),
            feature_name="share_link_revoked",
            recipe_id=recipe_id,
            user_id=str(current_user.id),
            revoked_count=len(share_links)
        )

        # Return confirmation message
        return RevokeShareResponse(
            message="Share link revoked successfully",
            recipe_id=recipe_id,
            revoked_count=len(share_links),
        )

    except HTTPException:
        raise
    except Exception as e:
        await session.rollback()
        
        # Track error in PostHog
        await posthog_service.track_error_occurred(
            user_id=str(current_user.id),
            error_code="SHARE_REVOKE_ERROR",
            error_message=str(e),
            error_type=type(e).__name__,
            email=str(current_user.email),
            endpoint=f"/api/v2/recipes/{recipe_id}/share",
            recipe_id=recipe_id,
            request_method="DELETE"
        )
        
        await db_logger.log_error(
            error_code="SHARE_REVOKE_ERROR",
            error_type=type(e).__name__,
            error_message=str(e),
            user_id=current_user.id,
            context={"recipe_id": recipe_id},
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to revoke share link",
        )


# ==================== DUPLICATE ENDPOINT ====================
@router.post(
    "/shared/{share_token}/duplicate",
    response_model=DuplicateSharedRecipeResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Duplicate a shared recipe to My Recipes",
)
async def duplicate_shared_recipe(
    share_token: str,
    req: Request,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
    db_logger: DatabaseLogger = Depends(get_db_logger),
):
    """
    Duplicate a shared recipe to the current user's recipes.

    SECURITY:
    - Validates share token is active and not expired
    - Checks if recipe is premium and validates user subscription level
    - Free/non-subscribed users can only duplicate FREE recipes
    - Premium/admin users can duplicate any recipe (FREE or PREMIUM)
    - Creates a new recipe owned by the current user
    - All duplication events logged with timestamp and user_id
    - Does not require ownership of the original recipe

    PREMIUM CHECK:
    - Recipe is checked against premium tier rules
    - If recipe is PREMIUM and user is not subscribed, returns 402 Payment Required
    - Error response includes detailed reasons and upgrade benefits
    - Premium/admin users bypass this check

    BEHAVIOR:
    - Validates share token exists and is active
    - Uses recipe history snapshots to duplicate the exact version that was shared
    - Creates complete copy from snapshots (metadata, configurations, backtest results)
    - Downloads large backtest data from S3 URLs if available
    - Generates unique name if user already has recipe with same name
    - Copies all related data from snapshots: time_config, feature_configs, model_configs, backtest_results
    - New recipe is fully editable by the user
    - Ensures consistency with the frozen version that was shared

    Args:
        share_token: The unique token from the share link
        session: Database session (injected)
        current_user: Authenticated user (injected)
        db_logger: Database logger (injected)

    Returns:
        DuplicateSharedRecipeResponse: Success message, original recipe ID, new recipe ID, and new recipe name

    Raises:
        HTTPException: 404 if token, recipe, or history version not found
        HTTPException: 402 if recipe is premium and user doesn't have premium subscription
        HTTPException: 410 if token expired
        HTTPException: 403 if token revoked
        HTTPException: 500 if duplication fails
    """
    try:
        # Store user info early to avoid lazy-loading issues
        user_id = current_user.id
        username = current_user.username
        
        # SECURITY: Validate share token (includes checks for expiration and active status)
        share_link = await validate_and_get_share_link(
            share_token, session, db_logger, user_id=user_id
        )

        # Check if recipe is premium and if user has permission to duplicate
        try:
            premium_check = await check_recipe_is_premium(share_token, session)
            
            # Check if user has premium/admin role
            user_has_premium = current_user.role in ["premium", "admin", "trial"]
            
            # If recipe is premium and user doesn't have premium subscription
            if premium_check.is_premium and not user_has_premium:
                # Build detailed upgrade message
                reasons_text = "->".join([f"{reason}" for reason in premium_check.reasons])
                
                # Log the blocked duplication attempt
                await db_logger.log_user_activity(
                    user_id=user_id,
                    activity_type=ActivityType.API_ACCESS,
                    description="Blocked premium recipe duplication - upgrade required",
                    log_metadata={
                        "action": "premium_recipe_duplication_blocked",
                        "share_token": share_token[:10] + "...",
                        "user_role": current_user.role,
                        "recipe_tier": "PREMIUM",
                        "reasons": premium_check.reasons,
                        "timestamp": datetime.utcnow().isoformat(),
                    },
                )
                
                # Track in PostHog
                await posthog_service.track_feature_used(
                    email=str(current_user.email),
                    feature_name="premium_recipe_duplication_blocked",
                    user_id=str(user_id),
                    user_role=current_user.role,
                    recipe_tier="PREMIUM"
                )
                
                # Return proper JSON response with 402 status
                return JSONResponse(
                    status_code=status.HTTP_402_PAYMENT_REQUIRED,
                    content={
                        "error": "Premium subscription required",
                        "message": "This recipe requires a Premium subscription to duplicate and edit.",
                        "tier": "PREMIUM",
                        "reasons": premium_check.reasons,
                        "reasons_formatted": f"This recipe is Premium because:\n{reasons_text}",
                        "upgrade_benefits": [
                            "Duplicate and edit premium recipes",
                            "Use up to 10 models per recipe",
                            "Use up to 10 tickers per recipe",
                            "Access full historical data (pre-2020)",
                            "Use up to 20 features",
                            "Enable PCA analysis",
                            "Extended validation ranges (1-200 days)"
                        ],
                        "current_user_role": current_user.role,
                        "required_role": "premium",
                        "recipe_details": premium_check.details
                    }
                )
        except HTTPException:
            # Re-raise HTTP exceptions (but not the 402 JSONResponse above)
            raise
        except Exception as premium_check_error:
            # Log error but don't block duplication if premium check fails
            # This ensures the feature is fail-safe
            await db_logger.log_error(
                error_code="PREMIUM_CHECK_ERROR",
                error_type=type(premium_check_error).__name__,
                error_message=f"Premium check failed during duplication: {str(premium_check_error)}",
                user_id=user_id,
                context={
                    "share_token": share_token[:10] + "...",
                    "action": "duplicate_shared_recipe"
                },
            )
            # Continue with duplication - fail-safe approach

        # Get the history_id from the share link to duplicate the exact version that was shared
        history_id = share_link.history_id
        
        # Fetch the history snapshot with all related data
        history_query = (
            select(RecipeHistory)
            .where(RecipeHistory.id == history_id)
            .options(
                selectinload(RecipeHistory.recipe_snapshot),
                selectinload(RecipeHistory.time_config_snapshot),
                selectinload(RecipeHistory.feature_config_snapshots),
                selectinload(RecipeHistory.model_config_snapshots),
                selectinload(RecipeHistory.backtest_snapshots)
            )
        )
        history_result = await session.execute(history_query)
        history = history_result.scalar_one_or_none()

        if not history:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="History version not found for the shared recipe",
            )

        # Extract snapshots from history
        recipe_snapshot = history.recipe_snapshot
        time_config_snapshot = history.time_config_snapshot
        feature_config_snapshots = history.feature_config_snapshots
        model_config_snapshots = history.model_config_snapshots
        backtest_snapshots = history.backtest_snapshots

        if not recipe_snapshot:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Recipe snapshot not found for the shared version",
            )

        # Validate time configuration snapshot exists
        if not time_config_snapshot:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Time configuration snapshot not found for the shared version",
            )

        # Create new time configuration from snapshot
        new_time_config = TimeConfiguration(
            start_date=time_config_snapshot.start_date,
            end_date=time_config_snapshot.end_date,
            prediction_horizon=time_config_snapshot.prediction_horizon,
            validation_type=time_config_snapshot.validation_type,
            train_days=time_config_snapshot.train_days,
            test_days=time_config_snapshot.test_days,
            created_at=datetime.utcnow(),
        )
        session.add(new_time_config)
        await session.flush()

        # Helper function to extract copy number from recipe name
        def extract_copy_number(name: str, base_name: str) -> int:
            """
            Extract copy number from recipe name relative to base_name.
            For "A (Copy 1)" with base "A (Copy 1)", looks for pattern "A (Copy 1) (Copy N)"
            """
            # Escape special regex characters in base_name
            escaped_base = re.escape(base_name)
            # Match: base_name followed by " (Copy N)" at the end
            pattern = rf"^{escaped_base} \(Copy (\d+)\)$"
            match = re.match(pattern, name)
            return int(match.group(1)) if match else 0

        # Check if user already has a recipe with the exact same name from snapshot
        base_name = recipe_snapshot.name
        exact_name_query = select(Recipe).where(
            Recipe.name == base_name,
            Recipe.created_by == user_id,
        )
        exact_name_result = await session.execute(exact_name_query)
        exact_name_exists = exact_name_result.scalar_one_or_none() is not None

        if exact_name_exists:
            # User already has a recipe with this exact name, so we need to add copy suffix
            # Query existing copies of THIS specific recipe name for current user
            copy_query = select(Recipe).where(
                Recipe.name.like(f"{base_name} (Copy %)"),
                Recipe.created_by == user_id,  # Only count copies owned by current user
            )
            copy_results = await session.execute(copy_query)
            existing_copies = copy_results.scalars().all()

            # Find the highest copy number relative to this specific base_name
            max_copy_num = 0
            for copy in existing_copies:
                copy_num = extract_copy_number(copy.name, base_name)
                if copy_num > 0:  # Only count valid copy numbers
                    max_copy_num = max(max_copy_num, copy_num)

            # Create new recipe name: base_name + (Copy N)
            new_name = f"{base_name} (Copy {max_copy_num + 1})"
        else:
            # User doesn't have a recipe with this exact name, use the name as-is
            new_name = base_name

        # Create new recipe from snapshot data (without large data first)
        from ...main_tool.utils.logger import logger
        
        new_recipe = Recipe(
            name=new_name,
            description=recipe_snapshot.description,
            created_by=user_id,  # Set owner to current user
            status="duplicated",
            time_config_id=new_time_config.id,
            created_at=datetime.utcnow(),
            last_edited_at=datetime.utcnow(),
            stock_list=recipe_snapshot.stock_list,
            normalization=recipe_snapshot.normalization,
            is_wf_pred_bt=None,  # Will be updated after S3 upload
            os_wf_pred_bt=None,  # Will be updated after S3 upload
        )
        session.add(new_recipe)
        await session.flush()  # Get the new recipe ID
        
        # Now download and upload recipe-level large data (is_wf_pred_bt, os_wf_pred_bt)
        try:
            # Download recipe-level large data from S3 if URLs are provided in snapshot
            is_wf_pred_bt_data = None
            os_wf_pred_bt_data = None
            
            if recipe_snapshot.is_wf_pred_bt and recipe_snapshot.is_wf_pred_bt.startswith("https://"):
                is_wf_pred_bt_data = await s3_service.download_large_data(recipe_snapshot.is_wf_pred_bt)
                if is_wf_pred_bt_data:
                    logger.info(f"Downloaded is_wf_pred_bt data for duplication from history {history_id}")
            
            if recipe_snapshot.os_wf_pred_bt and recipe_snapshot.os_wf_pred_bt.startswith("https://"):
                os_wf_pred_bt_data = await s3_service.download_large_data(recipe_snapshot.os_wf_pred_bt)
                if os_wf_pred_bt_data:
                    logger.info(f"Downloaded os_wf_pred_bt data for duplication from history {history_id}")
            
            # Upload to S3 for the new recipe if data was downloaded
            if is_wf_pred_bt_data or os_wf_pred_bt_data:
                timestamp = datetime.utcnow()
                s3_keys = await s3_service.upload_recipe_large_data(
                    recipe_id=new_recipe.id,  # Use the newly created recipe ID
                    is_wf_pred_bt=is_wf_pred_bt_data,
                    os_wf_pred_bt=os_wf_pred_bt_data,
                    timestamp=timestamp
                )
                # Update the recipe with S3 URLs
                new_recipe.is_wf_pred_bt = s3_keys.get('is_wf_pred_bt')
                new_recipe.os_wf_pred_bt = s3_keys.get('os_wf_pred_bt')
                logger.info(f"Uploaded recipe large data to S3 for duplicated recipe {new_recipe.id}")
        except Exception as recipe_s3_error:
            logger.error(f"Failed to handle recipe large data for duplication: {str(recipe_s3_error)}")
            # Continue with None values if S3 operations fail

        # Copy feature configs from snapshots
        for feature_snapshot in feature_config_snapshots:
            new_feature_config = RecipeFeatureConfig(
                recipe_id=new_recipe.id,
                selected_features=feature_snapshot.selected_features,
                indicator_comp=feature_snapshot.indicator_comp,
                agg_method=feature_snapshot.agg_method,
                created_at=datetime.utcnow(),
            )
            session.add(new_feature_config)

        # Copy model configs from snapshots
        for model_snapshot in model_config_snapshots:
            new_model_config = RecipeModelConfig(
                recipe_id=new_recipe.id,
                model_id=model_snapshot.model_id,
                parameters=model_snapshot.parameters,
                pca_enabled=model_snapshot.pca_enabled,
                pca_varience_threshold=model_snapshot.pca_varience_threshold,
                pca_method=model_snapshot.pca_method,
                created_at=datetime.utcnow(),
            )
            session.add(new_model_config)

        # Copy backtest results from snapshots
        # Download large data from S3 URLs in snapshots and upload to new recipe's S3 location
        from ...main_tool.utils.logger import logger
        
        for backtest_snapshot in backtest_snapshots:
            # Download large data from S3 if URLs are provided
            equity_curve_data = None
            return_scatter_data = None
            binned_return_data = None
            
            try:
                if backtest_snapshot.equity_curve and backtest_snapshot.equity_curve.startswith("https://"):
                    equity_curve_data = await s3_service.download_large_data(backtest_snapshot.equity_curve)
                    if equity_curve_data:
                        logger.info(f"Downloaded equity_curve data for duplication from history {history_id}")
                
                if backtest_snapshot.return_scatter and backtest_snapshot.return_scatter.startswith("https://"):
                    return_scatter_data = await s3_service.download_large_data(backtest_snapshot.return_scatter)
                    if return_scatter_data:
                        logger.info(f"Downloaded return_scatter data for duplication from history {history_id}")
                
                if backtest_snapshot.binned_return and backtest_snapshot.binned_return.startswith("https://"):
                    binned_return_data = await s3_service.download_large_data(backtest_snapshot.binned_return)
                    if binned_return_data:
                        logger.info(f"Downloaded binned_return data for duplication from history {history_id}")
            except Exception as s3_error:
                logger.error(f"Failed to download large data from S3 for duplication: {str(s3_error)}")
                # Continue with None values if S3 download fails
            
            # Upload large data to S3 for the new recipe
            equity_curve_url = None
            return_scatter_url = None
            binned_return_url = None
            
            if equity_curve_data or return_scatter_data or binned_return_data:
                try:
                    # Generate timestamp for this duplication
                    timestamp = datetime.utcnow()
                    
                    # Upload to S3 and get URLs
                    s3_keys = await s3_service.upload_backtest_large_data(
                        recipe_id=new_recipe.id,
                        equity_curve=equity_curve_data,
                        return_scatter=return_scatter_data,
                        binned_return=binned_return_data,
                        timestamp=timestamp
                    )
                    
                    equity_curve_url = s3_keys.get('equity_curve')
                    return_scatter_url = s3_keys.get('return_scatter')
                    binned_return_url = s3_keys.get('binned_return')
                    
                    logger.info(f"Uploaded backtest large data to S3 for duplicated recipe {new_recipe.id}")
                except Exception as upload_error:
                    logger.error(f"Failed to upload large data to S3 for duplicated recipe: {str(upload_error)}")
                    # Continue with None values if S3 upload fails

            new_backtest = BacktestResult(
                recipe_id=new_recipe.id,
                run_at=datetime.utcnow(),
                metrics=backtest_snapshot.metrics if backtest_snapshot.metrics else {},
                activity=backtest_snapshot.activity if backtest_snapshot.activity else {},
                equity_curve=equity_curve_url,  # S3 URL for the duplicated recipe
                return_scatter=return_scatter_url,  # S3 URL for the duplicated recipe
                binned_return=binned_return_url,  # S3 URL for the duplicated recipe
                summary=backtest_snapshot.summary if backtest_snapshot.summary else {},
                feature_importance=backtest_snapshot.feature_importance if backtest_snapshot.feature_importance else {},
                trading_parameters=backtest_snapshot.trading_parameters if backtest_snapshot.trading_parameters else {},
                backtest_type=backtest_snapshot.backtest_type,
                strategy_type=backtest_snapshot.strategy_type,
                initial_investment=backtest_snapshot.initial_investment,
                trading_fee=backtest_snapshot.trading_fee,
                annual_risk_free_rate=backtest_snapshot.annual_risk_free_rate,
                latest_predictions=backtest_snapshot.latest_predictions,
                latest_probabilities=backtest_snapshot.latest_probabilities,
                latest_date=backtest_snapshot.latest_date,
                total_runtime=backtest_snapshot.total_runtime,
            )
            session.add(new_backtest)

        # Flush to ensure all copied records are visible to history snapshotter
        await session.flush()

        # Create initial history snapshot for the duplicated recipe
        # This ensures the duplicated recipe has a history record consistent with other recipes
        try:
            history_service = RecipeHistoryService(session)
            await history_service.create_recipe_snapshot(
                recipe_id=new_recipe.id,
                change_type="duplicate",
                change_description=f"Duplicated from shared recipe {share_link.recipe_id} (history version {history.version_number})",
                created_by=user_id
            )
            logger.info(f"Created history snapshot for duplicated recipe {new_recipe.id}")
        except Exception as history_error:
            # Log error but don't fail duplication if history creation fails
            logger.error(
                f"Failed to create recipe history snapshot for duplicated recipe {new_recipe.id}: {str(history_error)}",
                extra={
                    "original_recipe_id": share_link.recipe_id,
                    "new_recipe_id": new_recipe.id,
                    "history_id": history_id,
                    "user_id": user_id,
                    "error": str(history_error)
                }
            )
            # Continue - recipe duplication succeeded, history is optional

        # Commit all changes
        await session.commit()

        # SECURITY LOG: Record duplication event
        await db_logger.log_user_activity(
            user_id=user_id,
            activity_type=ActivityType.RECIPE_DUPLICATE,
            description=f"Duplicated shared recipe: {recipe_snapshot.name}",
            log_metadata={
                "action": "shared_recipe_duplicated",
                "original_recipe_id": share_link.recipe_id,
                "original_recipe_name": recipe_snapshot.name,
                "history_id": history_id,
                "history_version": history.version_number,
                "new_recipe_id": new_recipe.id,
                "new_recipe_name": new_recipe.name,
                "share_token": share_token[:10] + "...",
                "share_token_id": share_link.id,
                "timestamp": datetime.utcnow().isoformat(),
                "user_id": user_id,
                "username": username,
            },
        )

        # Track successful duplication
        source_type = "community_recipe" if share_link.is_community_recipe else "shared_recipe"
        await posthog_service.track_recipe_duplicated(
            email=current_user.email,
            original_recipe_id=share_link.recipe_id,
            new_recipe_id=str(new_recipe.id),
            user_id=str(user_id),
            source=source_type,
            endpoint=req.url.path,
            current_url=str(req.url)
        )

        return DuplicateSharedRecipeResponse(
            message="Recipe duplicated successfully",
            original_recipe_id=share_link.recipe_id,
            new_recipe_id=new_recipe.id,
            new_recipe_name=new_recipe.name,
        )

    except HTTPException:
        raise
    except Exception as e:
        await session.rollback()
        uid = user_id if 'user_id' in locals() else None
        
        # Track duplication error in PostHog
        await posthog_service.track_error_occurred(
            user_id=uid,
            email=str(current_user.email) if 'current_user' in locals() and current_user else None,
            error_code="SHARE_DUPLICATE_ERROR",
            error_type=type(e).__name__,
            error_message=str(e),
            endpoint=f"/shared/{share_token}/duplicate",
            current_url=f"/shared/{share_token}/duplicate",
            status_code=500,
            request_method="POST"
        )
        
        await db_logger.log_error(
            error_code="SHARE_DUPLICATE_ERROR",
            error_type=type(e).__name__,
            error_message=str(e),
            user_id=uid,
            context={"share_token": share_token[:10] + "..."},
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to duplicate shared recipe",
        )


@router.post(
    "/shared/cleanup-expired",
    response_model=CleanupTokensResponse,
    status_code=status.HTTP_200_OK,
    summary="Cleanup expired share tokens (Admin only)",
)
async def cleanup_expired_tokens(
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
    db_logger: DatabaseLogger = Depends(get_db_logger),
):
    """
    Automatically invalidate all expired share tokens.

    SECURITY:
    - Requires admin privileges
    - All cleanup operations logged with timestamp and user_id

    This endpoint finds all share links that have passed their expiration date
    and marks them as inactive (is_active = False).

    **Note:** This is typically run as a scheduled background job, but can be triggered manually.

    Args:
        session: Database session (injected)
        current_user: Authenticated user (injected)
        db_logger: Database logger (injected)

    Returns:
        CleanupTokensResponse: Status message and count of invalidated tokens

    Raises:
        HTTPException: 403 if user is not an administrator
        HTTPException: 500 if cleanup operation fails
    """
    try:
        # SECURITY: Check if user has admin privileges
        if current_user.role != "admin":
            # Log unauthorized access attempt
            await db_logger.log_error(
                error_code="UNAUTHORIZED_CLEANUP_ATTEMPT",
                error_type="AuthorizationError",
                error_message="Non-admin user attempted to trigger token cleanup",
                user_id=current_user.id,
                context={"user_role": current_user.role, "required_role": "admin"},
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only administrators can manually trigger token cleanup",
            )

        # Find all expired but still active tokens
        query = select(RecipeShare).where(
            RecipeShare.is_active, RecipeShare.expires_at < datetime.utcnow()
        )
        result = await session.execute(query)
        expired_tokens = result.scalars().all()

        # Invalidate all expired tokens
        invalidated_count = 0
        for token in expired_tokens:
            token.is_active = False
            invalidated_count += 1

        if invalidated_count > 0:
            await session.commit()

        # SECURITY LOG: Record cleanup operation with full details
        await db_logger.log_user_activity(
            user_id=current_user.id,
            activity_type=ActivityType.API_ACCESS,
            description="Cleaned up expired share tokens",
            log_metadata={
                "action": "cleanup_expired_tokens",
                "invalidated_count": invalidated_count,
                "timestamp": datetime.utcnow().isoformat(),
                "user_id": current_user.id,
                "username": current_user.username,
                "user_role": current_user.role,
                "invalidated_token_ids": [token.id for token in expired_tokens],
            },
        )

        return {
            "message": f"Successfully invalidated {invalidated_count} expired share token(s)",
            "invalidated_count": invalidated_count,
        }

    except HTTPException:
        raise
    except Exception as e:
        await session.rollback()
        
        # Track error in PostHog
        await posthog_service.track_error_occurred(
            user_id=str(current_user.id),
            email=str(current_user.email),
            error_code="TOKEN_CLEANUP_ERROR",
            error_type=type(e).__name__,
            error_message=str(e),
            endpoint="/shared/cleanup-expired",
            current_url="/shared/cleanup-expired",
            status_code=500,
            request_method="POST"
        )
        
        await db_logger.log_error(
            error_code="TOKEN_CLEANUP_ERROR",
            error_type=type(e).__name__,
            error_message=str(e),
            user_id=current_user.id,
            context={"action": "cleanup_expired_tokens"},
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to cleanup expired tokens",
        )


# ==================== TEMP TEST ENDPOINT ====================


@router.get("/temp/check-premium/{share_token}")
async def temp_check_premium(
    share_token: str,
    session: AsyncSession = Depends(get_session),
):
    """
    TEMPORARY ENDPOINT - Test premium status checker
    
    This endpoint checks if a recipe is premium or free based on the share token.
    Returns detailed information about the premium status and reasons.
    
    Args:
        share_token: The share token to check
        
    Returns:
        Detailed premium status information
    """
    try:
        # Get detailed premium status
        result = await check_recipe_is_premium(share_token, session)
        
        return {
            "success": True,
            "share_token": share_token,
            "is_premium": result.is_premium,
            "tier": "PREMIUM" if result.is_premium else "FREE",
            "reasons": result.reasons,
            "details": result.details,
            "recommendation": {
                "can_edit_directly": not result.is_premium,
                "requires_upgrade_prompt": result.is_premium,
                "message": (
                    "This is a FREE recipe. User can edit directly." 
                    if not result.is_premium 
                    else "This is a PREMIUM recipe. Show upgrade prompt before allowing edit."
                )
            }
        }
        
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e)
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error checking premium status: {str(e)}"
        )


@router.get("/temp/check-premium-simple/{share_token}")
async def temp_check_premium_simple(
    share_token: str,
    session: AsyncSession = Depends(get_session),
):
    """
    TEMPORARY ENDPOINT - Simple boolean premium check
    
    Returns just a boolean indicating if the recipe is premium.
    
    Args:
        share_token: The share token to check
        
    Returns:
        Simple boolean response
    """
    try:
        is_premium = await is_recipe_premium(share_token, session)
        
        return {
            "success": True,
            "share_token": share_token,
            "is_premium": is_premium,
            "tier": "PREMIUM" if is_premium else "FREE"
        }
        
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e)
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error checking premium status: {str(e)}"
        )


@router.get("/temp/check-premium-details/{share_token}")
async def temp_check_premium_details(
    share_token: str,
    session: AsyncSession = Depends(get_session),
):
    """
    TEMPORARY ENDPOINT - Get premium status as dictionary
    
    Returns premium status with reasons as a dictionary.
    
    Args:
        share_token: The share token to check
        
    Returns:
        Dictionary with premium status details
    """
    try:
        details = await get_premium_status_details(share_token, session)
        
        return {
            "success": True,
            "share_token": share_token,
            **details
        }
        
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e)
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error checking premium status: {str(e)}"
        )
