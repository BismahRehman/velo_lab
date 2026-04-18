from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete
from ...database.db import get_session
from ...database.models import Recipe, BacktestResult, TimeConfiguration, RecipeFeatureConfig, RecipeModelConfig, User, ActivityType, CreditTransaction
from ..schemas.recipe import APIResponseSchema
from ...core.auth.authentication import get_current_active_user
from ...main_tool.utils.logger import logger
from ...core.logging.dependencies import get_db_logger
from ...core.logging.database_logger import DatabaseLogger
from ...core.logging.error_codes import ErrorCode
from ...services.posthog_service import posthog_service

router = APIRouter()

@router.delete("/api/v2/recipes/{recipe_id}", response_model=APIResponseSchema)
async def delete_recipe(
    recipe_id: str,
    request: Request,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
    db_logger: DatabaseLogger = Depends(get_db_logger)
):
    try:
        # Find the recipe
        query = select(Recipe).where(Recipe.id == recipe_id)
        result = await db.execute(query)
        recipe = result.scalar_one_or_none()
        
        if not recipe:
            await db_logger.log_error(
                error_code=ErrorCode.RECIPE_NOT_FOUND.value,
                error_type="NotFoundError",
                error_message=f"Recipe with ID {recipe_id} not found for deletion",
                user_id=str(current_user.id),
                request=request,
                context={"recipe_id": recipe_id, "operation": "delete_recipe"}
            )
            return JSONResponse(
                status_code=404,
                content={
                    "status": "error",
                    "message": "Recipe not found",
                    "data": None
                }
            )

        # Check ownership
        if recipe.created_by != current_user.id and current_user.role != "admin":
            await db_logger.log_error(
                error_code=ErrorCode.AUTH_INSUFFICIENT_PERMISSIONS.value,
                error_type="AuthorizationError",
                error_message=f"User {current_user.id} not authorized to delete recipe {recipe_id}",
                user_id=str(current_user.id),
                request=request,
                context={"recipe_id": recipe_id, "owner_id": recipe.created_by}
            )
            return JSONResponse(
                status_code=403,
                content={
                    "status": "error",
                    "message": "You do not have permission to delete this recipe",
                    "data": None
                }
            )

        # Store recipe details for response before deletion
        recipe_details = {
            "id": str(recipe.id),
            "name": recipe.name,
            "description": recipe.description
        }
        
        try:
            # Log the start of the deletion
            await db_logger.log_user_activity(
                user_id=str(current_user.id),
                activity_type=ActivityType.RECIPE_DELETE,
                description=f"Attempting to delete recipe: {recipe.name} ({recipe_id})",
                request=request,
                log_metadata={"recipe_id": recipe_id, "recipe_name": recipe.name}
            )

            # Delete associated RecipeShare links first (to handle shared recipes)
            from ...database.models import RecipeShare
            share_query = delete(RecipeShare).where(RecipeShare.recipe_id == recipe.id)
            await db.execute(share_query)

            # Delete associated BacktestResult first (no dependencies)
            backtest_query = delete(BacktestResult).where(BacktestResult.recipe_id == recipe.id)
            await db.execute(backtest_query)

            # Delete associated RecipeFeatureConfig (no dependencies)
            feature_config_query = delete(RecipeFeatureConfig).where(RecipeFeatureConfig.recipe_id == recipe.id)
            await db.execute(feature_config_query)

            # Delete associated RecipeModelConfig (no dependencies)
            model_config_query = delete(RecipeModelConfig).where(RecipeModelConfig.recipe_id == recipe.id)
            await db.execute(model_config_query)

            # Delete associated CreditTransactions that reference this recipe
            credit_transaction_query = delete(CreditTransaction).where(CreditTransaction.recipe_id == recipe.id)
            await db.execute(credit_transaction_query)

            # Store the time_config_id if it exists
            time_config_id = recipe.time_config_id
            
            # Remove the reference to time_config before deleting
            if time_config_id:
                recipe.time_config_id = None
                await db.flush()

            # Delete the recipe
            await db.delete(recipe)
            
            # Now delete the TimeConfiguration if it existed
            if time_config_id:
                time_config_query = delete(TimeConfiguration).where(TimeConfiguration.id == time_config_id)
                await db.execute(time_config_query)

            await db.commit()

            # Track recipe deletion in PostHog
            await posthog_service.track_recipe_deleted(
                email=current_user.email,
                recipe_id=recipe_id,
                recipe_name=recipe_details['name'],
                user_id=str(current_user.id),
                endpoint=request.url.path if hasattr(request, 'url') else None,
                current_url=str(request.url) if hasattr(request, 'url') else None
            )

            await db_logger.log_user_activity(
                user_id=str(current_user.id),
                activity_type=ActivityType.RECIPE_DELETE,
                description=f"Successfully deleted recipe: {recipe_details['name']} ({recipe_id})",
                request=request,
                status_code=200,
                log_metadata={"recipe_id": recipe_id, "recipe_name": recipe_details['name']}
            )

            return APIResponseSchema(
                status="success",
                message=f"Recipe '{recipe_details['name']}' and all associated data deleted successfully",
                data=None
            )

        except Exception as e:
            await db.rollback()
            
            # Track error in PostHog
            await posthog_service.track_error_occurred(
                user_id=str(current_user.id),
                email=str(current_user.email),
                error_code=ErrorCode.DATABASE_ERROR.value,
                error_type="DatabaseError",
                error_message=f"Failed to delete recipe {recipe_id}: {str(e)}",
                recipe_id=recipe_id,
                endpoint=request.url.path if hasattr(request, 'url') else f"/api/v2/recipes/{recipe_id}",
                current_url=str(request.url) if hasattr(request, 'url') else None,
                status_code=500,
                request_method=request.method if hasattr(request, 'method') else "DELETE"
            )
            
            await db_logger.log_error(
                error_code=ErrorCode.DATABASE_ERROR.value,
                error_type="DatabaseError",
                error_message=f"Failed to delete recipe {recipe_id}: {str(e)}",
                user_id=str(current_user.id),
                request=request,
                exception=e,
                context={"recipe_id": recipe_id, "operation": "delete_recipe_commit"}
            )
            raise HTTPException(
                status_code=500,
                detail=f"Failed to delete recipe and associated data: {str(e)}"
            )

    except Exception as e:
        await db.rollback()
        
        # Track error in PostHog
        await posthog_service.track_error_occurred(
            user_id=str(current_user.id) if 'current_user' in locals() else None,
            email=str(current_user.email) if 'current_user' in locals() and current_user else None,
            error_code=ErrorCode.API_ENDPOINT_ERROR.value,
            error_type="EndpointError",
            error_message=f"An unexpected error occurred in delete_recipe for recipe {recipe_id}: {str(e)}",
            recipe_id=recipe_id,
            endpoint=request.url.path if hasattr(request, 'url') else f"/api/v2/recipes/{recipe_id}",
            current_url=str(request.url) if hasattr(request, 'url') else None,
            status_code=500,
            request_method=request.method if hasattr(request, 'method') else "DELETE"
        )
        
        await db_logger.log_error(
            error_code=ErrorCode.API_ENDPOINT_ERROR.value,
            error_type="EndpointError",
            error_message=f"An unexpected error occurred in delete_recipe for recipe {recipe_id}: {str(e)}",
            user_id=str(current_user.id) if 'current_user' in locals() else None,
            request=request,
            exception=e,
            context={"recipe_id": recipe_id, "operation": "delete_recipe_outer"}
        )
        raise HTTPException(
            status_code=500,
            detail=f"An unexpected error occurred: {str(e)}"
        )

@router.get("/api/v2/recipes/check_name")
async def check_recipe_name(
    recipe_name: str,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user)
):
    """
    Check if a recipe name already exists for the current user.
    Recipe name is passed as a query parameter to handle special characters like '/', '#', etc.
    """
    try:
        logger.debug("Checking recipe name existence", extra={
            'recipe_name': recipe_name,
            'user_id': str(current_user.id)
        })
        
        # Query to check if recipe name exists for current user
        query = select(Recipe).where(
            Recipe.name == recipe_name,
            Recipe.created_by == current_user.id
        )
        result = await db.execute(query)
        existing_recipe = result.scalar_one_or_none()
        
        if existing_recipe:
            logger.debug("Recipe name already exists", extra={
                'recipe_name': recipe_name,
                'user_id': str(current_user.id)
            })
            return {
                "exists": True,
                "message": "Recipe name already exists"
            }
            
        logger.debug("Recipe name is available", extra={
            'recipe_name': recipe_name,
            'user_id': str(current_user.id)
        })
        return {
            "exists": False,
            "message": "Recipe name is available"
        }

    except Exception as e:
        logger.error("Error checking recipe name", extra={
            'recipe_name': recipe_name,
            'user_id': str(current_user.id),
            'error': str(e)
        })
        raise HTTPException(
            status_code=500,
            detail=f"Error checking recipe name: {str(e)}"
        )