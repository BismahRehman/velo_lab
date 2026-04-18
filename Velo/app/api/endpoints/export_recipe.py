from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from ...database.db import get_session
from ...database.models import Recipe, BacktestResult, TimeConfiguration, RecipeFeatureConfig, RecipeModelConfig, Model, User
import pandas as pd
import io
import json
from typing import Optional
from datetime import datetime
import logging
from ...core.auth.authentication import get_current_active_user

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

router = APIRouter()

async def get_recipe_data(recipe, db: AsyncSession):
    """Get all related data for a recipe"""
    try:
        # Get time configuration
        time_config = await db.get(TimeConfiguration, recipe.time_config_id) if recipe.time_config_id else None
        
        # Get feature configs
        feature_config_query = select(RecipeFeatureConfig).where(RecipeFeatureConfig.recipe_id == recipe.id)
        feature_config = await db.execute(feature_config_query)
        feature_config = feature_config.scalar_one_or_none()
        
        # Get model configs
        model_configs_query = select(RecipeModelConfig).where(RecipeModelConfig.recipe_id == recipe.id)
        model_configs = await db.execute(model_configs_query)
        model_configs = model_configs.scalars().all()
        
        # Get latest backtest result
        backtest_query = select(BacktestResult).where(BacktestResult.recipe_id == recipe.id).order_by(BacktestResult.run_at.desc())
        backtest = await db.execute(backtest_query)
        backtest = backtest.scalar_one_or_none()
        
        # Create base recipe data with safe access
        recipe_data = {
            "recipe_id": recipe.id,
            "name": getattr(recipe, 'name', None),
            "description": getattr(recipe, 'description', None),
            "status": getattr(recipe, 'status', None),
            "created_at": recipe.created_at.isoformat() if getattr(recipe, 'created_at', None) else None,
            "last_edited_at": recipe.last_edited_at.isoformat() if getattr(recipe, 'last_edited_at', None) else None,
            "normalization": getattr(recipe, 'normalization', None),
            "stock_list": ",".join(recipe.stock_list) if getattr(recipe, 'stock_list', None) else "",
        }
        
        # Add time configuration
        if time_config:
            recipe_data.update({
                "start_date": time_config.start_date.isoformat() if getattr(time_config, 'start_date', None) else None,
                "end_date": time_config.end_date.isoformat() if getattr(time_config, 'end_date', None) else None,
                "prediction_horizon": getattr(time_config, 'prediction_horizon', None),
                "train_days": getattr(time_config, 'train_days', None),
                "test_days": getattr(time_config, 'test_days', None),
                "validation_type": getattr(time_config, 'validation_type', None),
            })
        
        # Add feature configuration
        if feature_config and getattr(feature_config, 'selected_features', None):
            recipe_data["features"] = json.dumps(feature_config.selected_features)
        
        # Add model configurations
        if model_configs:
            for config in model_configs:
                try:
                    # Get model details safely
                    model_id = getattr(config, 'model_id', 'unknown')
                    model_query = select(Model).where(Model.id == model_id)
                    model = await db.execute(model_query)
                    model = model.scalar_one_or_none()
                    
                    # Create prefix using model name if available, otherwise use ID
                    prefix = f"model_{model.name}_" if model and getattr(model, 'name', None) else f"model_{model_id}_"
                    
                    # Add model configuration data with safe access
                    if hasattr(config, 'parameters') and config.parameters:
                        recipe_data[f"{prefix}parameters"] = json.dumps(config.parameters)
                    else:
                        recipe_data[f"{prefix}parameters"] = "{}"
                    
                    recipe_data[f"{prefix}pca_enabled"] = getattr(config, 'pca_enabled', False)
                    recipe_data[f"{prefix}pca_variance"] = getattr(config, 'pca_varience_threshold', None)
                    recipe_data[f"{prefix}pca_method"] = getattr(config, 'pca_method', None)
                    
                    # Add model metadata if available
                    if model:
                        recipe_data[f"{prefix}type"] = getattr(model, 'type', None)
                        recipe_data[f"{prefix}description"] = getattr(model, 'description', None)
                        if hasattr(model, 'default_parameters') and model.default_parameters:
                            recipe_data[f"{prefix}default_parameters"] = json.dumps(model.default_parameters)
                        if hasattr(model, 'parameter_ranges') and model.parameter_ranges:
                            recipe_data[f"{prefix}parameter_ranges"] = json.dumps(model.parameter_ranges)
                
                except Exception as e:
                    logger.error(f"Error processing model config for recipe {recipe.id}: {str(e)}")
                    continue  # Skip this model config but continue with others
        
        # Add backtest results if available
        if backtest:
            try:
                # Add trading parameters if available
                if getattr(backtest, 'trading_parameters', None):
                    for ticker, models in backtest.trading_parameters.items():
                        if isinstance(models, dict):
                            for model, params in models.items():
                                if isinstance(params, dict):
                                    prefix = f"trading_params_{ticker}_{model}_"
                                    recipe_data.update({f"{prefix}{k}": v for k, v in params.items()})
                
                # Add metrics if available
                if getattr(backtest, 'metrics', None):
                    for ticker, data in backtest.metrics.items():
                        if isinstance(data, dict) and "models" in data:
                            for model, metrics in data["models"].items():
                                if isinstance(metrics, dict):
                                    prefix = f"{ticker}_{model}"
                                    
                                    # Add metrics
                                    if "metrics" in metrics and isinstance(metrics["metrics"], dict):
                                        # In-sample metrics
                                        in_sample = metrics["metrics"].get("in_sample", {})
                                        if isinstance(in_sample, dict):
                                            for metric, value in in_sample.items():
                                                recipe_data[f"metrics_{prefix}_in_sample_{metric}"] = value
                                        
                                        # Out-of-sample metrics
                                        out_sample = metrics["metrics"].get("out_of_sample", {})
                                        if isinstance(out_sample, dict):
                                            for metric, value in out_sample.items():
                                                recipe_data[f"metrics_{prefix}_out_of_sample_{metric}"] = value
                                    
                                    # Add activity metrics
                                    if "activity" in metrics and isinstance(metrics["activity"], dict):
                                        for activity_type, activity_data in metrics["activity"].items():
                                            if isinstance(activity_data, dict):
                                                for metric, value in activity_data.items():
                                                    recipe_data[f"activity_{prefix}_{activity_type}_{metric}"] = value

                # Add equity curve data if available
                if getattr(backtest, 'equity_curve', None):
                    for ticker, data in backtest.equity_curve.items():
                        if isinstance(data, dict) and "models" in data:
                            for model, equity_data in data["models"].items():
                                if isinstance(equity_data, dict):
                                    prefix = f"equity_{ticker}_{model}"
                                    
                                    # Add dates
                                    if "equity_curve" in equity_data and isinstance(equity_data["equity_curve"], dict):
                                        curve_data = equity_data["equity_curve"]
                                        
                                        # Add dates
                                        if "dates" in curve_data:
                                            recipe_data[f"{prefix}_dates"] = json.dumps(curve_data["dates"])
                                        
                                        # Add buy and hold values
                                        if "buy_and_hold" in curve_data and isinstance(curve_data["buy_and_hold"], dict):
                                            bh_data = curve_data["buy_and_hold"]
                                            recipe_data[f"{prefix}_bh_name"] = bh_data.get("name")
                                            recipe_data[f"{prefix}_bh_values"] = json.dumps(bh_data.get("values", []))
                                        
                                        # Add model values
                                        if "model" in curve_data and isinstance(curve_data["model"], dict):
                                            model_data = curve_data["model"]
                                            recipe_data[f"{prefix}_model_name"] = model_data.get("name")
                                            recipe_data[f"{prefix}_model_values"] = json.dumps(model_data.get("values", []))
                
                # Add summary data if available
                if getattr(backtest, 'summary', None):
                    recipe_data["summary"] = json.dumps(backtest.summary)
                
                # Add latest predictions if available
                if getattr(backtest, 'latest_predictions', None):
                    recipe_data["latest_predictions"] = json.dumps(backtest.latest_predictions)
                
                # Add latest probabilities if available
                if getattr(backtest, 'latest_probabilities', None):
                    recipe_data["latest_probabilities"] = json.dumps(backtest.latest_probabilities)
                
                # Add latest date and runtime
                if getattr(backtest, 'latest_date', None):
                    recipe_data["latest_date"] = backtest.latest_date.isoformat()
                if getattr(backtest, 'total_runtime', None):
                    recipe_data["total_runtime"] = float(backtest.total_runtime)
            
            except Exception as e:
                logger.error(f"Error processing backtest results for recipe {recipe.id}: {str(e)}")
        
        return recipe_data
    
    except Exception as e:
        logger.error(f"Error processing recipe {recipe.id}: {str(e)}")
        raise

@router.get("/api/v2/export-recipes")
async def export_recipes(
    recipe_id: Optional[str] = None, 
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user)
):
    """
    Export recipes to CSV format. If recipe_id is provided, exports only that recipe.
    Otherwise exports all recipes owned by the current user.
    """
    try:
        if recipe_id:
            # Export single recipe
            recipe_query = select(Recipe).where(Recipe.id == recipe_id)
            if current_user.role != "admin":
                recipe_query = recipe_query.where(Recipe.created_by == current_user.id)
            
            result = await db.execute(recipe_query)
            recipe = result.scalar_one_or_none()
            
            if not recipe:
                raise HTTPException(status_code=404, detail="Recipe not found or you don't have permission to access it")
            
            recipes_data = [await get_recipe_data(recipe, db)]
        else:
            # Export all recipes owned by the current user
            query = select(Recipe).where(Recipe.created_by == current_user.id)
            result = await db.execute(query)
            recipes = result.scalars().all()
            
            recipes_data = []
            for recipe in recipes:
                try:
                    recipe_data = await get_recipe_data(recipe, db)
                    recipes_data.append(recipe_data)
                except Exception as e:
                    logger.error(f"Error processing recipe {recipe.id}: {str(e)}")
                    continue
        
        if not recipes_data:
            raise HTTPException(status_code=404, detail="No recipes found")
        
        # Convert to DataFrame and export to CSV
        df = pd.DataFrame(recipes_data)
        
        # Create in-memory buffer
        buffer = io.StringIO()
        df.to_csv(buffer, index=False)
        buffer.seek(0)
        
        # Generate filename with user identifier
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"recipe_export_{current_user.username}_{timestamp}.csv"
        
        # Return streaming response
        return StreamingResponse(
            iter([buffer.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename={filename}"}
        )
    
    except Exception as e:
        logger.error(f"Export failed: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Export failed: {str(e)}")