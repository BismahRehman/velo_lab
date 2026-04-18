from fastapi import APIRouter, Depends, Request, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from pydantic import BaseModel, Field
from typing import Optional
from ...database.db import get_session
from ...database.models import Recipe, User, ActivityType, RecipeHistory, RecipeSnapshot
from ...core.logging.dependencies import get_db_logger
from ...core.logging.database_logger import DatabaseLogger
from ...core.logging.error_codes import ErrorCode
from ...main_tool.new_utils.exceptions import create_error_response
from ...core.auth.authentication import get_current_active_user
from ...main_tool.utils.logger import logger
from ...services.posthog_service import posthog_service
from datetime import datetime

router = APIRouter()


async def update_recipe_snapshots_name(db: AsyncSession, recipe_id: str, new_name: str) -> int:
    """
    Update the name in all recipe snapshots for a given recipe.
    
    Args:
        db: Database session
        recipe_id: ID of the recipe
        new_name: New name to set in all snapshots
        
    Returns:
        int: Number of snapshots updated
    """
    try:
        # Get all recipe snapshots for this recipe through the history
        snapshots_query = select(RecipeSnapshot).join(RecipeHistory).where(
            RecipeHistory.recipe_id == recipe_id
        )
        snapshots_result = await db.execute(snapshots_query)
        snapshots = snapshots_result.scalars().all()
        
        # Update each snapshot's name
        for snapshot in snapshots:
            snapshot.name = new_name
            db.add(snapshot)
        
        logger.info(
            f"Updated name in {len(snapshots)} recipe snapshots",
            extra={"recipe_id": recipe_id, "new_name": new_name, "snapshot_count": len(snapshots)}
        )
        
        return len(snapshots)
        
    except Exception as e:
        logger.error(
            "Error updating recipe snapshots name",
            exc_info=True,
            extra={"recipe_id": recipe_id, "new_name": new_name, "error": str(e)}
        )
        raise


class UpdateRecipeNameRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=255, description="New name for the recipe")


class UpdateRecipeNameResponse(BaseModel):
    status: str
    message: str
    data: Optional[dict] = None


@router.put("/api/v2/recipes/{recipe_id}/name", response_model=UpdateRecipeNameResponse)
async def update_recipe_name(
    recipe_id: str,
    request_data: UpdateRecipeNameRequest,
    request: Request,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
    db_logger: DatabaseLogger = Depends(get_db_logger),
):
    """
    Update the name of an existing recipe.
    
    Args:
        recipe_id: The ID of the recipe to update
        request_data: The new name for the recipe
        request: FastAPI request object
        db: Database session
        current_user: Current authenticated user
        db_logger: Database logger for activity tracking
        
    Returns:
        UpdateRecipeNameResponse: Success response with updated recipe data
    """
    user_id = str(current_user.id)
    new_name = request_data.name.strip()
    
    try:
        # Log the start of the operation
        await db_logger.log_user_activity(
            user_id=user_id,
            activity_type=ActivityType.RECIPE_UPDATE,
            description=f"Starting recipe name update: {recipe_id}",
            status_code=200,
            request=request,
            log_metadata={"recipe_id": recipe_id, "new_name": new_name},
        )

        logger.debug("Starting recipe name update", extra={"recipe_id": recipe_id, "user_id": user_id, "new_name": new_name})

        # Fetch the recipe
        query = select(Recipe).where(Recipe.id == recipe_id)
        result = await db.execute(query)
        recipe = result.scalar_one_or_none()

        if not recipe:
            await db_logger.log_error(
                error_code=ErrorCode.RECIPE_NOT_FOUND.value,
                error_type="NotFoundError",
                error_message=f"Recipe with ID {recipe_id} not found",
                user_id=user_id,
                request=request,
                context={"recipe_id": recipe_id, "endpoint": f"/api/v2/recipes/{recipe_id}/name"},
            )
            return create_error_response(
                status_code=404,
                message=f"Recipe with id {recipe_id} not found"
            )

        # Check if user has permission to update this recipe
        if recipe.created_by != user_id and current_user.role != "admin":
            await db_logger.log_error(
                error_code=ErrorCode.AUTH_INSUFFICIENT_PERMISSIONS.value,
                error_type="AuthorizationError",
                error_message=f"User {user_id} not authorized to update recipe {recipe_id}",
                user_id=user_id,
                request=request,
                context={"recipe_id": recipe_id, "recipe_owner": recipe.created_by},
            )
            return create_error_response(
                status_code=403,
                message="You don't have permission to update this recipe"
            )

        # Check if the new name is the same as the current name
        if recipe.name == new_name:
            # Still check how many snapshots exist for consistency
            snapshots_query = select(RecipeSnapshot).join(RecipeHistory).where(
                RecipeHistory.recipe_id == recipe_id
            )
            snapshots_result = await db.execute(snapshots_query)
            snapshots = snapshots_result.scalars().all()
            
            return UpdateRecipeNameResponse(
                status="success",
                message="Recipe name is already set to the requested name",
                data={
                    "id": recipe.id,
                    "name": recipe.name,
                    "description": recipe.description,
                    "created_by": recipe.created_by,
                    "status": recipe.status,
                    "last_edited_at": recipe.last_edited_at,
                    "snapshots_updated": 0,
                    "total_snapshots": len(snapshots)
                }
            )

        # Check if a recipe with the same name already exists for this user
        existing_recipe_query = select(Recipe).where(
            Recipe.name == new_name,
            Recipe.created_by == user_id,
            Recipe.id != recipe_id  # Exclude the current recipe
        )
        existing_result = await db.execute(existing_recipe_query)
        existing_recipe = existing_result.scalar_one_or_none()

        if existing_recipe:
            return create_error_response(
                status_code=400,
                message=f"A recipe with the name '{new_name}' already exists. Please choose a different name."
            )

        # Store the old name for logging
        old_name = recipe.name

        # Update the recipe name
        recipe.name = new_name
        recipe.last_edited_at = datetime.utcnow()

        # Update the name in all recipe snapshots (history versions)
        snapshot_count = await update_recipe_snapshots_name(db, recipe_id, new_name)

        # Commit the changes
        await db.commit()

        logger.info(
            "Recipe name updated successfully",
            extra={
                "recipe_id": recipe_id,
                "user_id": user_id,
                "old_name": old_name,
                "new_name": new_name
            }
        )

        # Log successful completion
        await db_logger.log_user_activity(
            user_id=user_id,
            activity_type=ActivityType.RECIPE_UPDATE,
            description=f"Successfully updated recipe name from '{old_name}' to '{new_name}'",
            status_code=200,
            request=request,
            log_metadata={
                "recipe_id": recipe_id,
                "old_name": old_name,
                "new_name": new_name
            },
        )

        # Track recipe update in PostHog with email, endpoint and url
        await posthog_service.track_recipe_updated(
            email=current_user.email,
            recipe_id=recipe_id,
            updated_fields=["name"],
            user_id=user_id,
            endpoint=request.url.path,
            current_url=str(request.url),
            old_name=old_name,
            new_name=new_name
        )

        return UpdateRecipeNameResponse(
            status="success",
            message="Recipe name updated successfully",
            data={
                "id": recipe.id,
                "name": recipe.name,
                "description": recipe.description,
                "created_by": recipe.created_by,
                "status": recipe.status,
                "last_edited_at": recipe.last_edited_at,
                "old_name": old_name,
                "snapshots_updated": snapshot_count
            }
        )

    except Exception as e:
        await db.rollback()
        logger.error(
            "Error updating recipe name",
            exc_info=True,
            extra={
                "recipe_id": recipe_id,
                "user_id": user_id,
                "new_name": new_name,
                "error": str(e)
            }
        )
        
        # Track error in PostHog
        await posthog_service.track_error_occurred(
            user_id=user_id,
            email=str(current_user.email),
            error_code=ErrorCode.INTERNAL_SERVER_ERROR.value,
            error_type="InternalServerError",
            error_message=f"Failed to update recipe name: {str(e)}",
            recipe_id=recipe_id,
            endpoint=request.url.path if hasattr(request, 'url') else f"/api/v2/recipes/{recipe_id}/name",
            current_url=str(request.url) if hasattr(request, 'url') else None,
            status_code=500,
            request_method=request.method if hasattr(request, 'method') else "PUT"
        )
        
        # Log the error
        await db_logger.log_error(
            error_code=ErrorCode.INTERNAL_SERVER_ERROR.value,
            error_type="InternalServerError",
            error_message=f"Failed to update recipe name: {str(e)}",
            user_id=user_id,
            request=request,
            context={
                "recipe_id": recipe_id,
                "new_name": new_name,
                "endpoint": f"/api/v2/recipes/{recipe_id}/name"
            },
        )
        
        return create_error_response(
            status_code=500,
            message=f"Failed to update recipe name: {str(e)}"
        )
