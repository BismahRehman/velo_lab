from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from ...database.db import get_session
from ...database.models import Recipe, RecipeFeatureConfig, RecipeModelConfig, TimeConfiguration, BacktestResult, User
from datetime import datetime
from ...main_tool.new_utils.exceptions import create_error_response
from ...core.auth.authentication import get_current_active_user
from typing import Dict, Any
import re
from ...main_tool.utils.logger import logger
from ...services.s3_service import s3_service
from ...main_tool.utils.recipe_history_service import RecipeHistoryService
from ...services.posthog_service import posthog_service

router = APIRouter()


@router.post("/api/v2/recipes/{recipe_id}/duplicate", status_code=201)
async def duplicate_recipe(
        recipe_id: str,
        request: Request,
        db: AsyncSession = Depends(get_session),
        current_user: User = Depends(get_current_active_user)
):
    try:
        # Fetch the original recipe
        query = select(Recipe).where(Recipe.id == recipe_id)
        result = await db.execute(query)
        original_recipe = result.scalar_one_or_none()

        if not original_recipe:
            return create_error_response(
                status_code=404,
                message=f"Recipe with id {recipe_id} not found"
            )

        # Check if user has permission to duplicate this recipe
        if original_recipe.created_by != current_user.id and current_user.role != "admin":
            return create_error_response(
                status_code=403,
                message="You don't have permission to duplicate this recipe"
            )

        # Fetch original time configuration
        time_query = select(TimeConfiguration).where(TimeConfiguration.id == original_recipe.time_config_id)
        time_result = await db.execute(time_query)
        original_time_config = time_result.scalar_one_or_none()

        if not original_time_config:
            return create_error_response(
                status_code=404,
                message=f"Time configuration not found for recipe {recipe_id}"
            )

        # Create new time configuration
        new_time_config = TimeConfiguration(
            start_date=original_time_config.start_date,
            end_date=original_time_config.end_date,
            prediction_horizon=original_time_config.prediction_horizon,
            validation_type=original_time_config.validation_type,
            train_days=original_time_config.train_days,
            test_days=original_time_config.test_days,
            created_at=datetime.utcnow()
        )
        db.add(new_time_config)
        await db.flush()

        # Determine copy number for current user's recipes only
        def extract_copy_number(name: str) -> int:
            match = re.search(r'\(Copy (\d+)\)$', name)
            return int(match.group(1)) if match else 0

        # Query existing copies for current user
        copy_query = select(Recipe).where(
            Recipe.name.like(f"{original_recipe.name}%"),
            Recipe.created_by == current_user.id  # Only count copies owned by current user
        )
        copy_results = await db.execute(copy_query)
        existing_copies = copy_results.scalars().all()

        # Find the highest copy number
        max_copy_num = 0
        for copy in existing_copies:
            copy_num = extract_copy_number(copy.name)
            max_copy_num = max(max_copy_num, copy_num)

        # Create new recipe name
        new_name = (
            f"{original_recipe.name} (Copy {max_copy_num + 1})"
            if max_copy_num > 0
            else f"{original_recipe.name} (Copy 1)"
        )

        # Create new recipe with all original fields but set created_by to current user
        # Use database-stored large data keys for duplication to avoid async I/O issues
        is_wf_pred_bt_data = original_recipe.is_wf_pred_bt
        os_wf_pred_bt_data = original_recipe.os_wf_pred_bt

        new_recipe = Recipe(
            name=new_name,
            description=original_recipe.description,
            created_by=current_user.id,  # Set owner to current user
            status="duplicated",
            time_config_id=new_time_config.id,
            created_at=datetime.utcnow(),
            last_edited_at=datetime.utcnow(),
            stock_list=original_recipe.stock_list,
            normalization=original_recipe.normalization,
            is_wf_pred_bt=is_wf_pred_bt_data,
            os_wf_pred_bt=os_wf_pred_bt_data
        )
        db.add(new_recipe)
        await db.flush()

        # Fetch and copy feature configs
        feature_query = select(RecipeFeatureConfig).where(RecipeFeatureConfig.recipe_id == recipe_id)
        feature_results = await db.execute(feature_query)
        original_features = feature_results.scalars().all()

        for feature_config in original_features:
            new_feature_config = RecipeFeatureConfig(
                recipe_id=new_recipe.id,
                selected_features=feature_config.selected_features,
                created_at=datetime.utcnow()
            )
            db.add(new_feature_config)

        # Fetch and copy model configs
        model_query = select(RecipeModelConfig).where(RecipeModelConfig.recipe_id == recipe_id)
        model_results = await db.execute(model_query)
        original_models = model_results.scalars().all()

        for model_config in original_models:
            new_model_config = RecipeModelConfig(
                recipe_id=new_recipe.id,
                model_id=model_config.model_id,
                parameters=model_config.parameters,
                pca_enabled=model_config.pca_enabled,
                pca_varience_threshold=model_config.pca_varience_threshold,
                pca_method=model_config.pca_method,
                created_at=datetime.utcnow()
            )
            db.add(new_model_config)

        # Fetch and copy backtest results
        backtest_query = select(BacktestResult).where(BacktestResult.recipe_id == recipe_id)
        backtest_results = await db.execute(backtest_query)
        original_backtests = backtest_results.scalars().all()

        for backtest in original_backtests:
            new_backtest = BacktestResult(
                recipe_id=new_recipe.id,
                run_at=datetime.utcnow(),
                metrics=backtest.metrics,
                activity=backtest.activity,
                equity_curve=backtest.equity_curve,
                return_scatter=backtest.return_scatter,
                binned_return=backtest.binned_return,
                summary=backtest.summary,
                feature_importance=backtest.feature_importance,
                backtest_type=backtest.backtest_type,
                strategy_type=backtest.strategy_type,
                trading_parameters=backtest.trading_parameters,
                latest_predictions=backtest.latest_predictions,
                latest_probabilities=backtest.latest_probabilities,
                latest_date=backtest.latest_date,
                total_runtime=backtest.total_runtime
            )
            db.add(new_backtest)

        # Flush to ensure all copied records are visible to history snapshotter
        await db.flush()

        # Create initial history snapshot for the duplicated recipe (ensures parity with main models)
        try:
            history_service = RecipeHistoryService(db)
            await history_service.create_recipe_snapshot(
                recipe_id=new_recipe.id,
                change_type="duplicate",
                change_description=f"Duplicated from recipe {recipe_id}",
                created_by=str(current_user.id)
            )
        except Exception as history_error:
            # Do not fail duplication if history creation fails, but log it
            logger.error(
                "Failed to create recipe history snapshot for duplication",
                extra={
                    "source_recipe_id": recipe_id,
                    "new_recipe_id": new_recipe.id,
                    "user_id": str(current_user.id),
                    "error": str(history_error)
                }
            )

        await db.commit()

        # Track recipe duplication in PostHog
        await posthog_service.track_recipe_duplicated(
            email=str(current_user.email),
            original_recipe_id=recipe_id,
            new_recipe_id=str(new_recipe.id),
            user_id=str(current_user.id),
            source="own_recipe",
            endpoint=request.url.path if hasattr(request, 'url') else None,
            current_url=str(request.url) if hasattr(request, 'url') else None
        )

        return {
            "status": "success",
            "message": "Recipe duplicated successfully",
            "data": {
                "id": new_recipe.id,
                "name": new_recipe.name,
                "description": new_recipe.description,
                "status": new_recipe.status,
                "created_by": new_recipe.created_by,
                "stock_list": new_recipe.stock_list,
                "normalization": new_recipe.normalization,
                "created_at": new_recipe.created_at,
                "last_edited_at": new_recipe.last_edited_at,
                "time_config_id": new_time_config.id
            }
        }

    except Exception as e:
        await db.rollback()
        
        # Track error in PostHog
        await posthog_service.track_error_occurred(
            user_id=str(current_user.id),
            email=str(current_user.email),
            error_code="RECIPE_DUPLICATE_ERROR",
            error_type=type(e).__name__,
            error_message=str(e),
            recipe_id=recipe_id if 'recipe_id' in locals() else None,
            endpoint=request.url.path if hasattr(request, 'url') else f"/api/v2/recipes/{recipe_id}/duplicate",
            current_url=str(request.url) if hasattr(request, 'url') else None,
            status_code=500,
            request_method=request.method if hasattr(request, 'method') else "POST"
        )
        
        return create_error_response(
            status_code=500,
            message=f"Failed to duplicate recipe: {str(e)}"
        )