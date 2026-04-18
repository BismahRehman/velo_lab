from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from ...database.db import get_session
from ...database.models import Recipe, BacktestResult, RecipeFeatureConfig, TimeConfiguration, User, RecipeModelConfig, Model
from ..schemas.backtest_result_schema import BacktestResultResponseSchema, BacktestResponse
from ...main_tool.new_utils.exceptions import create_error_response
from ...core.auth.authentication import get_current_active_user
from ...services.s3_service import s3_service
from ...main_tool.utils.logger import logger
import json

router = APIRouter()

@router.get("/api/v2/backtest_results/{recipe_id}", response_model=BacktestResponse)
async def get_backtest_result(
    recipe_id: str,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    try:
        # Fetch the recipe
        recipe_result = await db.execute(select(Recipe).where(Recipe.id == recipe_id))
        recipe = recipe_result.scalar_one_or_none()
        if not recipe:
            return create_error_response(status_code=404, message="Recipe not found")

        # Check if user owns this recipe or is admin
        if recipe.created_by != current_user.id and current_user.role != "admin":
            return create_error_response(
                status_code=403,
                message="You don't have permission to view backtest results for this recipe",
            )

        # Fetch the backtest result
        backtest_result = await db.execute(
            select(BacktestResult).where(BacktestResult.recipe_id == recipe_id)
        )
        backtest = backtest_result.scalar_one_or_none()
        if not backtest:
            return create_error_response(
                status_code=404,
                message="Backtest result not found for the provided recipe ID"
            )

        # Fetch the feature configurations
        feature_config_result = await db.execute(
            select(RecipeFeatureConfig).where(
                RecipeFeatureConfig.recipe_id == recipe_id
            )
        )
        feature_configs = feature_config_result.scalars().all()

        # Fetch the time configuration
        time_config_result = await db.execute(
            select(TimeConfiguration).where(
                TimeConfiguration.id == recipe.time_config_id
            )
        )
        time_config = time_config_result.scalar_one_or_none()
        if not time_config:
            return create_error_response(
                status_code=404,
                message="Time configuration not found for the provided recipe ID",
            )

        # Fetch model configs with hyperparameters
        model_configs_query = (
            select(RecipeModelConfig, Model)
            .join(Model)
            .where(RecipeModelConfig.recipe_id == recipe_id)
            .order_by(RecipeModelConfig.created_at.asc())
        )
        model_configs_result = await db.execute(model_configs_query)
        model_configs = model_configs_result.all()

        # Prepare hyperparameters for response
        hyperparameters = {}
        for model_config, model in model_configs:
            hyperparameters[model.name] = {
                "model_id": model.id,
                "parameters": model_config.parameters,
            }

        # Download large data from S3 if URLs are present
        equity_curve_data = {}
        return_scatter_data = {}
        binned_return_data = {}

        try:
            if backtest.equity_curve and backtest.equity_curve.startswith('https://'):
                equity_curve_data = await s3_service.download_large_data(backtest.equity_curve) or {}
                logger.info(f"Downloaded equity_curve data for recipe {recipe_id}")

            if backtest.return_scatter and backtest.return_scatter.startswith('https://'):
                return_scatter_data = await s3_service.download_large_data(backtest.return_scatter) or {}
                logger.info(f"Downloaded return_scatter data for recipe {recipe_id}")

            if backtest.binned_return and backtest.binned_return.startswith('https://'):
                binned_return_data = await s3_service.download_large_data(backtest.binned_return) or {}
                logger.info(f"Downloaded binned_return data for recipe {recipe_id}")
        except Exception as s3_error:
            logger.error(f"Failed to download large data from S3 for recipe {recipe_id}: {str(s3_error)}")
            # Continue with empty data if S3 download fails
        for feature_config in feature_configs:
            if feature_config.indicator_comp is None:   indicator_comp = "all_rows"
            else:   indicator_comp = feature_config.indicator_comp
            if feature_config.agg_method is None:   agg_method = "agg_row"
            else:   agg_method = feature_config.agg_method
        
        # Construct the response
        response_data = {
            "status": "success",
            "message": "Backtest results retrieved successfully",
            "data": {
            "recipe": {
                "id": str(recipe.id),
                "name": recipe.name,
                "description": recipe.description,
                "stock_list": recipe.stock_list,
                "created_by": recipe.created_by,
                "status": recipe.status,
                "normalization": recipe.normalization,
                "indicator_comp": indicator_comp,
                "aggregation_method": agg_method,
                "created_at": recipe.created_at.isoformat(),
                "last_edited_at": recipe.last_edited_at.isoformat()
            },
            "backtest_result": {
                "metrics": backtest.metrics if backtest.metrics else {},
                "summary": backtest.summary if backtest.summary else {},
                "equity_curve": equity_curve_data,
                "return_scatter": return_scatter_data,
                "binned_return": binned_return_data,
                "activity": backtest.activity if backtest.activity else {},
                "feature_importance": backtest.feature_importance if hasattr(backtest, 'feature_importance') else {},
                "total_runtime": backtest.total_runtime,
                "trading_parameters": backtest.trading_parameters if backtest.trading_parameters else {}
            },
            "feature_configs": [
                {
                    "selected_features": feature_config.selected_features,
                } for feature_config in feature_configs
            ],
            "time_config": {
                "start_date": time_config.start_date.isoformat(),
                "end_date": time_config.end_date.isoformat(),
                "prediction_horizon": time_config.prediction_horizon,
                "validation_type": time_config.validation_type,
                "train_days": time_config.train_days,
                "test_days": time_config.test_days,
            } if time_config else None
        }
        }
        response_data["data"]["hyperparameters"] = hyperparameters

        return response_data

    except Exception as e:

        return create_error_response(
            status_code=500,
            message=f"Failed to fetch backtest results: {str(e)}"
        )