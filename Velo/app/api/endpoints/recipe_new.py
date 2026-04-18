from fastapi import APIRouter, Depends, HTTPException, Response, Request
from ...database.models import UserRole
from starlette.requests import Request as StarletteRequest
from starlette.datastructures import URL
from starlette.datastructures import Headers
from sqlalchemy.ext.asyncio import AsyncSession
from multiprocessing import Process, Queue
from sqlalchemy import select, update, delete
from ...database.db import get_session
from ...database.models import (
    Recipe,
    BacktestResult,
    TimeConfiguration,
    Model,
    User,
    RecipeModelConfig,
    RecipeFeatureConfig,
    ActivityType,
    RecipeExecutionLog,
)
from ...core.logging.dependencies import get_db_logger
from ...core.logging.database_logger import DatabaseLogger
from ...core.logging.error_codes import ErrorCode
from datetime import datetime
import numpy as np
import json
import pandas as pd
from typing import Dict, Any, Union
from ...main_tool.new_utils.model_training import run_models
from ...main_tool.new_utils.error_classes import APIError
from ...main_tool.new_utils.exceptions import create_error_response
from ...main_tool.new_utils.recipe_summary import restructure_summary_results
from ...main_tool.new_utils.redis_utils import set_recipe_state, get_recipe_state, delete_recipe_state
from ...main_tool.new_utils.hyperparameter_validation import (
    validate_hyperparams,
    EXPECTED_HYPERPARAMS,
)
from ...main_tool.new_utils.user_friendly_error import get_user_friendly_db_error
from ...main_tool.new_utils.feature_validation import validate_recipe_parameters
from ..schemas.summary_response_schema import SummaryItem
from sqlalchemy.exc import SQLAlchemyError
from ...core.auth.authentication import get_current_active_user, get_current_user
from ...main_tool.utils.logger import logger
from ...main_tool.common.data_utils import (
    restructure_stocks_results,
    dataframe_to_dict_safe,
    clean_json_data,
)
from ..config.config_options import AVAILABLE_MODELS
import time
from ...main_tool.new_utils.graph_functions import (
    calculate_binned_return_analysis,
    calculate_scatter_plot_data,
)

from .stop_recipe import register_recipe_process, unregister_recipe_process
from ...main_tool.utils.recipe_history_service import RecipeHistoryService
from ...main_tool.utils.dict_to_request import dict_to_request
from ...services.s3_service import s3_service
from ...services.posthog_service import posthog_service
from ...services.credit_service import CreditService
from ...database.models import TransactionType
from asyncio import run

router = APIRouter()


def determine_model_fit_status(
    is_accuracy: float,
    oos_accuracy: float,
    is_recall: float = None,
    oos_recall: float = None,
    is_precision: float = None,
    oos_precision: float = None,
    is_f1: float = None,
    oos_f1: float = None,
    is_auc: float = None,
    oos_auc: float = None
) -> str:
    """
    Determine if a model is overfitting, underfitting, or healthy based on IS and OOS metrics.
    
    Args:
        is_accuracy: In-sample accuracy (0-1 range)
        oos_accuracy: Out-of-sample accuracy (0-1 range)
        is_recall: In-sample recall (0-1 range, optional)
        oos_recall: Out-of-sample recall (0-1 range, optional)
        is_precision: In-sample precision (0-1 range, optional)
        oos_precision: Out-of-sample precision (0-1 range, optional)
        is_f1: In-sample F1 score (0-1 range, optional)
        oos_f1: Out-of-sample F1 score (0-1 range, optional)
        is_auc: In-sample AUC (0-1 range, optional)
        oos_auc: Out-of-sample AUC (0-1 range, optional)
    
    Returns:
        String status: 'severe_overfitting', 'overfitting', 'underfitting', or 'healthy'
    
    Classification logic:
    Step 1: Compute final delta
        - For each metric: delta_metric = IS_metric - OOS_metric
        - final_delta = average of all delta_metric values
    
    - severe_overfitting: final_delta >= 0.35
    - overfitting: (IS_average >= 0.70) AND (final_delta >= 0.20)
    - underfitting: (IS_average < 0.55) AND (OOS_average < 0.55)
    - healthy: None of the above conditions
    """
    # Collect all available IS and OOS metrics
    is_metrics = []
    oos_metrics = []
    deltas = []
    
    # Always include accuracy
    is_metrics.append(is_accuracy)
    oos_metrics.append(oos_accuracy)
    deltas.append(is_accuracy - oos_accuracy)
    
    # Add optional metrics if provided
    if is_recall is not None and oos_recall is not None:
        is_metrics.append(is_recall)
        oos_metrics.append(oos_recall)
        deltas.append(is_recall - oos_recall)
    
    if is_precision is not None and oos_precision is not None:
        is_metrics.append(is_precision)
        oos_metrics.append(oos_precision)
        deltas.append(is_precision - oos_precision)
    
    if is_f1 is not None and oos_f1 is not None:
        is_metrics.append(is_f1)
        oos_metrics.append(oos_f1)
        deltas.append(is_f1 - oos_f1)
    
    if is_auc is not None and oos_auc is not None:
        is_metrics.append(is_auc)
        oos_metrics.append(oos_auc)
        deltas.append(is_auc - oos_auc)
    
    # Calculate averages
    final_delta = sum(deltas) / len(deltas)
    is_average = sum(is_metrics) / len(is_metrics)
    oos_average = sum(oos_metrics) / len(oos_metrics)

    # Check for severe overfitting first
    if final_delta >= 0.35:
        return "severe_overfitting"
    
    # Check for overfitting
    if is_average >= 0.70 and final_delta >= 0.20:
        return "overfitting"
    
    # Check for underfitting
    if is_average < 0.55 and oos_average < 0.55:
        return "underfitting"
    
    # Otherwise, model is healthy
    return "healthy"


@router.post("/api/v2/recipes", status_code=201)
async def create_new_recipe(
        recipe_name: str,
        request: Request,
        db: AsyncSession = Depends(get_session),
        current_user: User = Depends(get_current_active_user),
        db_logger: DatabaseLogger = Depends(get_db_logger),
):
    user_id = str(current_user.id)

    # Check if recipe name already exists for this user
    existing_recipe = await db.execute(
        select(Recipe).where(
            Recipe.name == recipe_name, Recipe.created_by == current_user.id
        )
    )

    if existing_recipe.scalar_one_or_none():
        await db_logger.log_error(
            error_code=ErrorCode.RECIPE_VALIDATION_FAILED.value,
            error_type="ValidationError",
            error_message=f"Recipe name '{recipe_name}' already exists for user",
            user_id=user_id,
            request=request,
            context={
                "recipe_name": recipe_name,
                "endpoint": "/api/v2/recipes",
                "operation": "create_recipe",
            },
        )

        # Track error in PostHog
        await posthog_service.track_error_occurred(
            user_id=user_id,
            email=str(current_user.email),
            error_code=ErrorCode.RECIPE_VALIDATION_FAILED.value,
            error_type="ValidationError",
            error_message=f"Recipe name '{recipe_name}' already exists for user",
            endpoint=request.url.path if hasattr(request, 'url') else "/api/v2/recipes",
            current_url=str(request.url) if hasattr(request, 'url') else None,
            status_code=400,
            request_method=request.method if hasattr(request, 'method') else "POST"
        )

        logger.warning(
            "Recipe name already exists",
            extra={
                "user_id": user_id,
                "recipe_name": recipe_name,
                "operation": "create_recipe",
            },
        )
        return create_error_response(
            status_code=400,
            message=f"You already have a recipe named '{recipe_name}'. Please choose a different name.",
        )

    # Create new recipe
    new_recipe = Recipe(
        name=recipe_name,
        status="draft",
        created_by=current_user.id,
        created_at=datetime.utcnow(),
        last_edited_at=datetime.utcnow(),
    )
    db.add(new_recipe)
    await db.commit()
    await db.refresh(new_recipe)

    # Track recipe creation in PostHog
    await posthog_service.track_recipe_created(
        email=str(current_user.email),
        recipe_id=str(new_recipe.id),
        name=recipe_name,
        user_id=str(current_user.id),
        endpoint=request.url.path if hasattr(request, 'url') else None,
        current_url=str(request.url) if hasattr(request, 'url') else None
    )

    return new_recipe


async def run_recipe(
        payload: Dict[str, Any],
        request: Union[Request, Dict[str, Any]],
        db: AsyncSession = Depends(get_session),
        current_user: User = Depends(get_current_active_user),
        db_logger: DatabaseLogger = Depends(get_db_logger),
):
    # Start execution logging
    execution_log_id = None
    recipe_name = None
    user_id = str(current_user.id)
    try:
        if isinstance(request, dict):
            request = dict_to_request(request)

        start_time = datetime.utcnow()
        recipe_id = payload.get("recipe_id")


        set_recipe_state(
            recipe_id,
            "started",
            {"message": "Recipe execution started", "timestamp": datetime.utcnow().isoformat(), "progress":"10%"}
        )

        start_time = time.time()

        # get recipe name from recipe id
        recipe_name = await db.execute(
            select(Recipe.name).where(Recipe.id == recipe_id)
        )
        recipe_name = recipe_name.scalar_one_or_none()

        if not recipe_name:
            error_msg = f"Recipe not found for id: {recipe_id}"
            set_recipe_state(
                recipe_id,
                "failed",
                {"error": error_msg, "timestamp": datetime.utcnow().isoformat()}
            )
            await db_logger.log_error(
                error_code=ErrorCode.RECIPE_NOT_FOUND.value,
                error_type="RecipeNotFound",
                error_message=f"Recipe not found for id: {recipe_id}",
                user_id=str(current_user.id),
            )
            
            # Track error in PostHog
            await posthog_service.track_error_occurred(
                user_id=str(current_user.id),
                email=str(current_user.email),
                error_code=ErrorCode.RECIPE_NOT_FOUND.value,
                error_type="RecipeNotFound",
                error_message=error_msg,
                recipe_id=recipe_id,
                endpoint=request.url.path if hasattr(request, 'url') else None,
                current_url=str(request.url) if hasattr(request, 'url') else None,
                status_code=404,
                request_method=request.method if hasattr(request, 'method') else None
            )
            return create_error_response(status_code=404, message=error_msg)

        # Update state to indicate recipe execution has started
        set_recipe_state(
            recipe_id,
            "fetching_data",
            {"message": "Fetching data", "timestamp": datetime.utcnow().isoformat()}
        )


        # Create execution log entry for tracking
        execution_log_id = await db_logger.start_recipe_execution(
            recipe_id=recipe_id,
            user_id=str(current_user.id),
            execution_type="training",
            input_parameters=payload,
            request=request,
        )
 

        # Track recipe execution started in PostHog
        num_features = sum(len(v) for v in payload.get("indicators", {}).values())
        # Estimate time
        estimated_minutes = await CreditService.estimate_recipe_execution_time(
            payload=payload,
            recipe_id=recipe_id,
            db=db
        )
        required_credits = await CreditService.calculate_required_credits(estimated_minutes)
        
        await posthog_service.track_recipe_execution_started(
            email=str(current_user.email),
            recipe_id=recipe_id,
            required_credits=required_credits,
            user_id=str(current_user.id),
            estimated_time_minutes=estimated_minutes,
            endpoint=request.url.path if hasattr(request, 'url') else None,
            current_url=str(request.url) if hasattr(request, 'url') else None
        )

        # Log user activity for recipe creation start
        await db_logger.log_user_activity(
            user_id=str(current_user.id),
            activity_type=ActivityType.RECIPE_EXECUTE,
            description=f"Starting recipe execution: {recipe_name}",
            request=request,
            status_code=200,
            log_metadata={
                "recipe_name": recipe_name,
                "models": payload.get("models_to_run", ["xgboost"]),
                "tickers": payload.get("tickers", ["QQQ"]),
                "start_date": payload.get("start_date"),
                "end_date": payload.get("end_date"),
            },
        )

        # Log start of recipe execution
        logger.info(
            "Starting recipe execution",
            extra={
                "user_id": str(current_user.id),
                "recipe_name": recipe_name,
                "operation": "create_recipe",
            },
        )

        # Get indicators from payload and extract OHLCV features
        indicators = payload.get("indicators")
        ohlcv_columns = ["OPEN", "HIGH", "LOW", "CLOSE", "VOLUME"]
        include_ohlcv = [col.title() for col in ohlcv_columns if col in indicators]
        if not include_ohlcv:
            include_ohlcv = ["OPEN", "HIGH", "LOW", "CLOSE", "VOLUME"]
            logger.info(
                "Using default OHLCV columns",
                extra={"user_id": user_id, "recipe_name": recipe_name},
            )

        indicator_list = {
            ind: indicators[ind] for ind in indicators if ind not in ohlcv_columns
        }
        indicators = indicator_list

        # Handle granularity for BSESN and NSEI tickers
        granularity = payload.get("granularity", "day").lower()
        if granularity not in ["day", "minute"]:
            return create_error_response(
                status_code=400,
                message="Invalid granularity. Must be either 'day' or 'minute'"
            )

        tickers = payload.get("tickers", ["QQQ"])
        
        # Check if any non-BSESN/NSEI tickers are used with minute granularity
        if granularity == "minute":
            invalid_tickers = [t for t in tickers if t.upper() not in ["^BSESN", "^NSEI"]]
            if invalid_tickers:
                return create_error_response(
                    status_code=400,
                    message=f"Minute granularity is only allowed for ^BSESN and ^NSEI tickers. Invalid tickers: {', '.join(invalid_tickers)}"
                )
            

        required_data = {
            # Fields required for RecipeCreate
            "name": payload.get("name", "Default Recipe Name"),
            "description": payload.get("description", "Sample description 5"),
            "start_date": payload.get("start_date"),
            "end_date": payload.get("end_date"),
            "pred_horizon": payload.get("pred_horizon", 1),
            "in_sample": payload.get("in_sample", 100),
            "out_of_sample": payload.get("out_of_sample", 30),
            "normalization_method": payload.get("norm_method", "minmax"),
            "created_by": current_user.id,  # Set the creator to current user
            "created_at": datetime.utcnow(),
            "last_edited_at": datetime.utcnow(),
            # Extra fields (not part of RecipeCreate)
            "models_to_run": payload.get("models_to_run", ["xgboost"]),
            "tickers": payload.get("tickers", ["QQQ"]),
            "indicators": indicators,  # Use filtered indicators list
            "aggregation_method": payload.get("aggregation_method", "agg_row"),
            "indicator_comp": payload.get("indicator_comp", "agg_rows"),
            "initial_investment": payload.get("initial_investment", 1000),
            "annual_risk_free_rate": payload.get("annual_risk_free_rate", 0.0),
            "trading_fee": payload.get("trading_fee", 0),
            "backtest_type": payload.get("backtest_type", "fixed"),
            "strategy_type": payload.get("strategy_type", "long"),
            "prob_threshold": payload.get("prob_threshold", 0.5),
            "enable_pca": payload.get("enable_pca", "N"),
            "pca_variance": payload.get("pca_variance", 0.8),
            "pca_type": payload.get("pca_type", "linear"),
            "feature_importance_switch": payload.get("feature_importance_switch", "N"),
            "hyperparams": payload.get("hyperparams", None),
            "split_type": payload.get("split_type", "walkforward"),
            "is_pct": payload.get("is_pct", 0.7),
            "oos_pct": payload.get("oos_pct", 0.3),
            "granularity":granularity,
        }

        # Update state to indicate validation is starting
        set_recipe_state(
            recipe_id,
            "validating",
            {
                "message": "Validating recipe parameters",
                "timestamp": datetime.utcnow().isoformat()
            }
        )

        logger.info(
            "Validating recipe parameters",
            extra={
                "user_id": user_id,
                "recipe_name": recipe_name,
                "parameters": {
                    "start_date": payload.get("start_date"),
                    "end_date": payload.get("end_date"),
                    "models": payload.get("models_to_run", ["xgboost"]),
                },
            },
        )

        if not required_data["start_date"] or not required_data["end_date"]:
            logger.error(
                "Missing start_date or end_date",
                extra={
                    "user_id": user_id,
                    "recipe_name": recipe_name,
                    "error": "start_date and end_date are required fields",
                },
            )
            return create_error_response(
                status_code=400, message="start_date and end_date are required fields"
            )

        if not isinstance(required_data["tickers"], list) or not all(
                isinstance(t, str) for t in required_data["tickers"]
        ):
            logger.error(
                "Invalid tickers",
                extra={
                    "user_id": user_id,
                    "recipe_name": recipe_name,
                    "error": "tickers must be a list of strings",
                },
            )
            return create_error_response(
                status_code=400, message="tickers must be a list of strings"
            )

        if not isinstance(required_data["start_date"], str) or not isinstance(
                required_data["end_date"], str
        ):
            logger.error(
                "Invalid start_date or end_date",
                extra={
                    "user_id": user_id,
                    "recipe_name": recipe_name,
                    "error": "start_date and end_date must be strings in ISO format (YYYY-MM-DD)",
                },
            )
            return create_error_response(
                status_code=400,
                message="start_date and end_date must be strings in ISO format (YYYY-MM-DD)",
            )

        try:
            start_date = datetime.strptime(required_data["start_date"], "%Y-%m-%d")
            end_date = datetime.strptime(required_data["end_date"], "%Y-%m-%d")
            current_date = datetime.now()

            if required_data["start_date"] > required_data["end_date"]:
                logger.error(
                    "Invalid date range",
                    extra={
                        "user_id": user_id,
                        "recipe_name": recipe_name,
                        "error": "start_date cannot be greater than end_date",
                    },
                )
                return create_error_response(
                    status_code=400,
                    message="start_date cannot be greater than end_date",
                )
            # Check if dates are in the future
            if start_date > current_date or end_date > current_date:
                logger.error(
                    "Dates in the future",
                    extra={
                        "user_id": user_id,
                        "recipe_name": recipe_name,
                        "error": "start_date and end_date cannot be in the future",
                    },
                )
                return create_error_response(
                    status_code=400,
                    message="start_date and end_date cannot be in the future",
                )

            # Check if start_date is too old (e.g., before 2000)
            min_date = datetime(2000, 1, 1)
            if end_date < min_date:
                logger.error(
                    "Invalid date range",
                    extra={
                        "user_id": user_id,
                        "recipe_name": recipe_name,
                        "error": "end_date cannot be before year 2000",
                    },
                )
                return create_error_response(
                    status_code=400, message="end_date cannot be before year 2000"
                )

        except ValueError:
            logger.error(
                "Invalid date format",
                extra={
                    "user_id": user_id,
                    "recipe_name": recipe_name,
                    "error": "start_date and end_date must be strings in ISO format (YYYY-MM-DD)",
                },
            )
            return create_error_response(
                status_code=400,
                message="start_date and end_date must be strings in ISO format (YYYY-MM-DD)",
            )
            # raise HTTPException(status_code=400, detail="start_date and end_date must be in the format YYYY-MM-DD")

        if not isinstance(required_data["indicators"], dict):
            logger.error(
                "Invalid indicators",
                extra={
                    "user_id": user_id,
                    "recipe_name": recipe_name,
                    "error": "indicators must be in correct format",
                },
            )
            return create_error_response(
                status_code=400, message="indicators must be in correct format"
            )
            # raise HTTPException(status_code=400, detail="indicators must be a dictionary")

        if not isinstance(required_data["models_to_run"], list) or not all(
                isinstance(m, str) for m in required_data["models_to_run"]
        ):
            logger.error(
                "Invalid models_to_run",
                extra={
                    "user_id": user_id,
                    "recipe_name": recipe_name,
                    "error": "models_to_run must be a list of strings",
                },
            )
            return create_error_response(
                status_code=400, message="models_to_run must be a list of strings"
            )

        if (
                not isinstance(required_data["pred_horizon"], int)
                or required_data["pred_horizon"] < 0
        ):
            logger.error(
                "Invalid prediction horizon",
                extra={
                    "user_id": user_id,
                    "recipe_name": recipe_name,
                    "error": "prediction_horizon must be a positive integer greater than 1.",
                },
            )
            return create_error_response(
                status_code=400,
                message="prediction_horizon must be a positive integer greater than 1.",
            )

        if (
                not isinstance(required_data["in_sample"], int)
                or required_data["in_sample"] <= 0
        ):
            logger.error(
                "Invalid in_sample",
                extra={
                    "user_id": user_id,
                    "recipe_name": recipe_name,
                    "error": "train_days must be a positive integer greater than 1",
                },
            )
            return create_error_response(
                status_code=400,
                message="train_days must be a positive integer greater than 1",
            )

        if (
                not isinstance(required_data["out_of_sample"], int)
                or required_data["out_of_sample"] <= 0
        ):
            logger.error(
                "Invalid out_of_sample",
                extra={
                    "user_id": user_id,
                    "recipe_name": recipe_name,
                    "error": "test_days must be a positive integer greater than 1",
                },
            )
            return create_error_response(
                status_code=400,
                message="test_days must be a positive integer greater than 1",
            )

        if (
                not isinstance(required_data["initial_investment"], (int, float))
                or required_data["initial_investment"] < 0
        ):
            logger.error(
                "Invalid initial_investment",
                extra={
                    "user_id": user_id,
                    "recipe_name": recipe_name,
                    "error": "initial_investment must be a non-negative number",
                },
            )
            return create_error_response(
                status_code=400,
                message="initial_investment must be a non-negative number",
            )

        if (
                not isinstance(required_data["annual_risk_free_rate"], (int, float))
                or required_data["annual_risk_free_rate"] < 0
        ):
            logger.error(
                "Invalid annual_risk_free_rate",
                extra={
                    "user_id": user_id,
                    "recipe_name": recipe_name,
                    "error": "annual_risk_free_rate must be a non-negative number",
                },
            )
            return create_error_response(
                status_code=400,
                message="annual_risk_free_rate must be a non-negative number",
            )

        if (
                not isinstance(required_data["trading_fee"], (int, float))
                or required_data["trading_fee"] < 0
        ):
            logger.error(
                "Invalid trading_fee",
                extra={
                    "user_id": user_id,
                    "recipe_name": recipe_name,
                    "error": "trading_fee must be a non-negative number",
                },
            )
            return create_error_response(
                status_code=400, message="trading_fee must be a non-negative number"
            )

        if not isinstance(required_data["backtest_type"], (str)) or not (
                required_data["backtest_type"] in ("fixed", "compounded")
        ):
            logger.error(
                "Invalid backtest_type",
                extra={
                    "user_id": user_id,
                    "recipe_name": recipe_name,
                    "error": "Backtest type can only be between 'fixed' and 'compounded'",
                },
            )
            return create_error_response(
                status_code=400,
                message="Backtest type can only be between 'fixed' and 'compounded'",
            )

        if not isinstance(required_data["strategy_type"], (str)) or not (
                required_data["strategy_type"] in ("long", "short")
        ):
            logger.error(
                "Invalid strategy_type",
                extra={
                    "user_id": user_id,
                    "recipe_name": recipe_name,
                    "error": "Strategy type type can only be between 'long' and 'short'",
                },
            )
            import traceback

            traceback.print_exc()
            return create_error_response(
                status_code=400,
                message="Strategy type type can only be between 'long' and 'short'"
            )

        if not isinstance(required_data["prob_threshold"], (int, float)) or not (
                0 <= required_data["prob_threshold"] <= 1
        ):
            logger.error(
                "Invalid prob_threshold",
                extra={
                    "user_id": user_id,
                    "recipe_name": recipe_name,
                    "error": "prob_threshold must be a number between 0 and 1",
                },
            )
            return create_error_response(
                status_code=400,
                message="prob_threshold must be a number between 0 and 1",
            )

        if not isinstance(required_data["pca_variance"], (int, float)) or not (
                0 <= required_data["pca_variance"] <= 1
        ):
            logger.error(
                "Invalid pca_variance",
                extra={
                    "user_id": user_id,
                    "recipe_name": recipe_name,
                    "error": "pca_variance must be a number between 0 and 1",
                },
            )
            return create_error_response(
                status_code=400, message="pca_variance must be a number between 0 and 1"
            )

        valid_enable_pca_values = ["Y", "N"]
        if required_data["enable_pca"] not in valid_enable_pca_values:
            logger.error(
                "Invalid enable_pca",
                extra={
                    "user_id": user_id,
                    "recipe_name": recipe_name,
                    "error": "enable_pca must be 'Y' or 'N'",
                },
            )
            return create_error_response(
                status_code=400, message="enable_pca must be 'Y' or 'N'"
            )

        valid_feature_importance_values = ["Y", "N"]
        if (
                required_data["feature_importance_switch"]
                not in valid_feature_importance_values
        ):
            error_msg = "feature_importance_switch must be 'Y' or 'N'"
            set_recipe_state(
                recipe_id,
                "validation_failed",
                {"error": error_msg, "timestamp": datetime.utcnow().isoformat()}
            )
            logger.error(
                "Invalid feature_importance_switch",
                extra={
                    "user_id": user_id,
                    "recipe_name": recipe_name,
                    "error": "feature_importance_switch must be 'Y' or 'N'",
                },
            )
            return create_error_response(
                status_code=400, message="feature_importance_switch must be 'Y' or 'N'"
            )

        if required_data["pred_horizon"] >= required_data["in_sample"]:
            error_msg = "prediction horizon must be less than in_sample period"
            set_recipe_state(
                recipe_id,
                "validation_failed",
                {"error": error_msg, "timestamp": datetime.utcnow().isoformat()}
            )
            logger.error(
                "Invalid prediction horizon",
                extra={
                    "user_id": user_id,
                    "recipe_name": recipe_name,
                    "error": "prediction horizon must be less than in_sample period",
                },
            )
            return create_error_response(status_code=400, message=error_msg)

        # Update state to indicate validation passed and starting model training
        set_recipe_state(
            recipe_id,
            "preprocessing",
            {
                "message": "Preprocessing data",
                "timestamp": datetime.utcnow().isoformat(),
                "progress":"20%"
            }
        )
        credit_transaction = None
        # Skip credit check for admin users
        if current_user.role != UserRole.ADMIN:
            # ========== CREDIT CHECK AND DEDUCTION ==========
            # Estimate execution time and required credits
            estimated_minutes = await CreditService.estimate_recipe_execution_time(
                payload=payload,
                recipe_id=recipe_id,
                db=db
            )
            required_credits = await CreditService.calculate_required_credits(estimated_minutes)

            # Check if user has sufficient credits
            has_credits, current_balance, credit_message = await CreditService.check_credits(
                user_id=user_id,
                required_credits=required_credits,
                db=db
            )

            if not has_credits:
                error_msg = f"Insufficient credits. {credit_message}. Please purchase credits or upgrade to premium plan."
                set_recipe_state(
                    recipe_id,
                    "failed",
                    {"error": error_msg, "timestamp": datetime.utcnow().isoformat()}
                )
                await db_logger.log_error(
                    error_code=ErrorCode.RECIPE_EXECUTION_FAILED.value,
                    error_type="InsufficientCredits",
                    error_message=error_msg,
                    user_id=user_id,
                    request=request,
                    context={
                        "recipe_id": recipe_id,
                        "required_credits": required_credits,
                        "current_balance": current_balance,
                        "estimated_minutes": estimated_minutes,
                    },
                )
                return create_error_response(
                    status_code=402,  # 402 Payment Required
                    message=error_msg
                )

            # Deduct credits before starting execution
            try:
                credit_transaction = await CreditService.deduct_credits(
                    user_id=user_id,
                    amount=required_credits,
                    transaction_type=TransactionType.RECIPE_RUN,
                    db=db,
                    recipe_id=recipe_id,
                    description=f"Recipe execution: {recipe_name} (estimated {estimated_minutes:.2f} minutes)",
                    metadata={
                        "recipe_id": recipe_id,
                        "recipe_name": recipe_name,
                        "estimated_minutes": estimated_minutes,
                        "required_credits": required_credits,
                    }
                )
                await db.commit()  # Commit credit deduction immediately
                logger.info(
                    f"Deducted {required_credits} credits for recipe execution",
                    extra={
                        "user_id": user_id,
                        "recipe_id": recipe_id,
                        "required_credits": required_credits,
                        "estimated_minutes": estimated_minutes,
                    }
                )
            except Exception as credit_error:
                await db.rollback()
                error_msg = f"Failed to deduct credits: {str(credit_error)}"
                set_recipe_state(
                    recipe_id,
                    "failed",
                    {"error": error_msg, "timestamp": datetime.utcnow().isoformat()}
                )
                logger.error(f"Credit deduction error: {str(credit_error)}")
                return create_error_response(status_code=500, message=error_msg)
            # ========== END CREDIT CHECK AND DEDUCTION ==========

        if required_data["hyperparams"] is None:
            required_data["hyperparams"] = {
                model: EXPECTED_HYPERPARAMS[model]
                for model in required_data["models_to_run"]
                if model in EXPECTED_HYPERPARAMS
            }

        else:
            for model in required_data["models_to_run"]:
                if model not in required_data["hyperparams"]:
                    required_data["hyperparams"][model] = EXPECTED_HYPERPARAMS[model]

        valid, validation_message, model_parameter = validate_hyperparams(
            required_data["models_to_run"], required_data["hyperparams"]
        )

        if not valid:
            logger.error(
                "Invalid hyperparameters",
                extra={
                    "user_id": user_id,
                    "recipe_name": recipe_name,
                    "error": validation_message,
                },
            )
            return create_error_response(status_code=400, message=validation_message)

        try:
            # Start recipe execution logging
            # execution_log_id = await db_logger.start_recipe_execution(
            #     recipe_id=None,  # Will be updated after recipe creation
            #     user_id=user_id,
            #     execution_type="recipe_creation",
            #     input_parameters={
            #         "recipe_name": recipe_name,
            #         "models": required_data["models_to_run"],
            #         "tickers": required_data["tickers"],
            #         "start_date": required_data["start_date"],
            #         "end_date": required_data["end_date"],
            #         "indicators": list(required_data["indicators"].keys()),
            #     },
            # )

            logger.info(
                "Starting model training",
                extra={
                    "user_id": user_id,
                    "recipe_name": recipe_name,
                    "models": payload.get("models_to_run", ["xgboost"]),
                },
            )

            # Update execution status to running before starting models
            if execution_log_id:
                await db.execute(
                    update(RecipeExecutionLog)
                    .where(RecipeExecutionLog.id == execution_log_id)
                    .values(status="running")
                )
                await db.commit()
            if required_data['granularity'] == "minute":
                tickers = [f"{t}_Min" if t.upper() in ["^BSESN", "^NSEI"] else t for t in tickers]
            
            results = await run_models(
                indicators=required_data["indicators"],
                tickers=tickers,
                models_to_run=required_data["models_to_run"],
                start_date=required_data["start_date"],
                end_date=required_data["end_date"],
                prob_threshold=required_data["prob_threshold"],
                in_sample=required_data["in_sample"],
                out_of_sample=required_data["out_of_sample"],
                initial_investment=required_data["initial_investment"],
                annual_risk_free_rate=required_data["annual_risk_free_rate"],
                trading_fee=required_data["trading_fee"],
                backtest_type=required_data["backtest_type"],
                strategy_type=required_data["strategy_type"],
                pred_horizon=required_data["pred_horizon"],
                norm_method=required_data["normalization_method"],
                enable_pca=required_data["enable_pca"],
                pca_variance=required_data["pca_variance"],
                pca_type=required_data["pca_type"],
                indicator_comp=required_data["indicator_comp"],
                aggregation_method=required_data["aggregation_method"],
                include_ohlcv=include_ohlcv,  # Use extracted OHLCV features
                feature_importance_switch=required_data["feature_importance_switch"],
                models_parameters=model_parameter,
                recipe_id=recipe_id,
                split_type=payload.get("split_type", "walkforward"),
                is_pct=payload.get("is_pct", 0.8),
                oos_pct=payload.get("oos_pct", 0.2)
            )
            if not isinstance(results, tuple) or len(results) != 6:
                error_body = results.body.decode("utf-8")
                error_data = json.loads(error_body)
                error_msg = str(error_data["message"])
                if "Ticker" in error_msg:
                    error_msg = "Unable to fetch Ticker due to RateLimiting, Please try again after some time"
                elif "Error in running the model" in error_msg:
                    min_required_days = max(
                        required_data["pred_horizon"]
                        * 10,  # At least 10 prediction periods
                        required_data["in_sample"]
                        + required_data["out_of_sample"],  # Combined training periods
                        30,  # Minimum trading days
                    )
                    date_diff = (end_date - start_date).days
                    suggested_days = (
                            min_required_days * 2
                    )  # Double the minimum days for better variation
                    error_msg = f"{error_msg}\nPlease try reducing the prediction horizon or other parameters."

                import traceback

                error_traceback = traceback.format_exc()
                logger.error(
                    "Model execution failed",
                    extra={
                        "user_id": user_id,
                        "recipe_name": recipe_name,
                        "error": error_msg,
                        "traceback": error_traceback,
                    },
                )
                # Refund credits on model execution failure
                if credit_transaction:
                    try:
                        await CreditService.refund_credits(
                            user_id=user_id,
                            amount=required_credits,
                            original_transaction_id=credit_transaction.id,
                            db=db,
                            recipe_id=recipe_id,
                            description=f"Refund for failed recipe execution: {recipe_name}",
                        )
                        await db.commit()
                        logger.info(f"Refunded {required_credits} credits for failed recipe execution")
                    except Exception as refund_error:
                        logger.error(f"Failed to refund credits: {str(refund_error)}")

                return create_error_response(
                    status_code=400,
                    message=f"Model execution failed: {error_msg}\nTraceback:\n{error_traceback}",
                )

            (
                is_wf_pred_bt,
                oos_wf_pred_bt,
                oos_results_latest,
                oos_results_yesterday_results_archive,
                total_runtime,
                feature_importance_df,
            ) = results

        except Exception as e:
            await db.rollback()
            import traceback

            x = traceback.print_exc()

            # Refund credits on exception
            if credit_transaction:
                try:
                    await CreditService.refund_credits(
                        user_id=user_id,
                        amount=required_credits,
                        original_transaction_id=credit_transaction.id,
                        db=db,
                        recipe_id=recipe_id,
                        description=f"Refund for failed recipe execution: {recipe_name}",
                    )
                    await db.commit()
                    logger.info(f"Refunded {required_credits} credits for failed recipe execution")
                except Exception as refund_error:
                    logger.error(f"Failed to refund credits: {str(refund_error)}")

            # Log execution error
            if execution_log_id:
                await db_logger.complete_recipe_execution(
                    execution_log_id=execution_log_id,
                    status="failed",
                    output_summary={
                        "error_type": type(e).__name__,
                        "error_message": str(e),
                        "traceback": traceback.format_exc(),
                    },
                )

            # Log error
            await db_logger.log_error(
                error_code=ErrorCode.RECIPE_EXECUTION_FAILED.value,
                error_type=type(e).__name__,
                error_message=str(e),
                user_id=user_id,
                request=request,
                exception=e,
                context={
                    "recipe_name": recipe_name,
                    "endpoint": "/api/v2/recipes",
                    "operation": "recipe_creation",
                    "models": required_data.get("models_to_run", []),
                },
            )

            logger.error(
                "Unexpected error",
                exc_info=True,
                extra={
                    "recipe_id": None,
                    "user_id": user_id,
                    "error": str(x),
                },
            )
            return create_error_response(
                status_code=400, message=f"An unexpected error occurred: {str(x)}"
            )

        if not feature_importance_df.empty:
            feature_importance_results = {}
            for (ticker, model), group in feature_importance_df.groupby(
                    ["Ticker", "Model"]
            ):
                if ticker not in feature_importance_results:
                    feature_importance_results[ticker] = {}

                group = group.dropna(subset=["Feature Importance Score (abs)"])
                top_features = group.nlargest(
                    min(5, len(group)), "Feature Importance Score (abs)"
                ).copy()

                if top_features.empty:
                    continue

                total_importance_topN = top_features[
                    "Feature Importance Score (abs)"
                ].sum()
                top_features["Feature Importance Percentage"] = (
                                                                        top_features["Feature Importance Score (abs)"]
                                                                        / total_importance_topN
                                                                ) * 100

                feature_importance_results[ticker][model] = {
                    row["Feature Name"]: {
                        "percentage": (
                            round(float(row["Feature Importance Percentage"]), 2)
                            if not pd.isna(row["Feature Importance Percentage"])
                            else 0.0
                        )
                    }
                    for _, row in top_features.iterrows()
                }
        else:
            feature_importance_results = {}

        query = select(User.id).order_by(User.created_at.desc()).limit(1)
        result = await db.execute(query)
        latest_user_id = result.scalar()

        stocks_results = {}
        # stocks_results["granularity"] = required_data["granularity"],
        # oos_wf_pred_bt = oos_wf_pred_bt.iloc[:-1]
        for ticker in required_data["tickers"]:

            if ticker not in stocks_results:
                stocks_results[ticker] = {"models": {}}
            if required_data['granularity'] == 'day':
                ticker_is_wf = is_wf_pred_bt[is_wf_pred_bt["Ticker"] == ticker]
                ticker_oos_wf = oos_wf_pred_bt[oos_wf_pred_bt["Ticker"] == ticker]
                # ticker_oos_wf =ticker_oos_wf.iloc[:-1]
                ticker_latest = oos_results_latest[oos_results_latest["Ticker"] == ticker]
            else:
                ticker1 = f"{ticker}_Min" if ticker.upper() in ["^BSESN", "^NSEI"] else ticker
                ticker_is_wf = is_wf_pred_bt[is_wf_pred_bt["Ticker"] == ticker1]
                ticker_oos_wf = oos_wf_pred_bt[oos_wf_pred_bt["Ticker"] == ticker1]
                # ticker_oos_wf =ticker_oos_wf.iloc[:-1]
                ticker_latest = oos_results_latest[oos_results_latest["Ticker"] == ticker1]
            for model in required_data["models_to_run"]:

                if model not in stocks_results[ticker]["models"]:
                    stocks_results[ticker]["models"][model] = {}

                model_is_wf_pred_bt = ticker_is_wf[is_wf_pred_bt["Model"] == model]
                model_oos_wf_pred_bt = ticker_oos_wf[oos_wf_pred_bt["Model"] == model]
                model_oos_wf_pred_bt = model_oos_wf_pred_bt.iloc[:-1]
                model_oos_results_latest = ticker_latest[
                    oos_results_latest["Model"] == model
                    ]

                is_accuracy = float(
                    model_is_wf_pred_bt["Accuracy_All_IS"].unique()[0]
                )
                oos_accuracy = float(
                    model_oos_wf_pred_bt["Accuracy_All_OOS"].unique()[0]
                )
                is_recall = float(
                    model_is_wf_pred_bt["Recall_All_IS"].unique()[0]
                )
                oos_recall = float(
                    model_oos_wf_pred_bt["Recall_All_OOS"].unique()[0]
                )
                is_precision = float(
                    model_is_wf_pred_bt["Precision_All_IS"].unique()[0]
                )
                oos_precision = float(
                    model_oos_wf_pred_bt["Precision_All_OOS"].unique()[0]
                )
                is_f1 = float(
                    model_is_wf_pred_bt["F1 Score_All_IS"].unique()[0]
                )
                oos_f1 = float(
                    model_oos_wf_pred_bt["F1 Score_All_OOS"].unique()[0]
                )
                is_auc = float(
                    model_is_wf_pred_bt["AUC-ROC_All_IS"].unique()[0]
                )
                oos_auc = float(
                    model_oos_wf_pred_bt["AUC-ROC_All_OOS"].unique()[0]
                )

                print(f"==================All metrics are: \n is_accuracy: {is_accuracy}, \noos_accuracy: {oos_accuracy}, \nis_recall: {is_recall}, \noos_recall: {oos_recall}, \nis_precision: {is_precision}, \noos_precision: {oos_precision}, \nis_f1: {is_f1}, \noos_f1: {oos_f1}, \nis_auc: {is_auc}, \noos_auc: {oos_auc}")

                # Determine overfitting status
                severe_status = determine_model_fit_status(is_accuracy, oos_accuracy, is_recall, oos_recall, is_precision, oos_precision, is_f1, oos_f1, is_auc, oos_auc)

                stocks_results[ticker]["models"][model]["metrics"] = {
                    "in_sample": {
                        "accuracy": is_accuracy,
                        "recall": float(
                            model_is_wf_pred_bt["Recall_All_IS"].unique()[0]
                        ),
                        "f1_score": float(
                            model_is_wf_pred_bt["F1 Score_All_IS"].unique()[0]
                        ),
                        "auc_roc": float(
                            model_is_wf_pred_bt["AUC-ROC_All_IS"].unique()[0]
                        ),
                        "precision": float(
                            model_is_wf_pred_bt["Precision_All_IS"].unique()[0]
                        ),
                    },
                    "out_of_sample": {
                        "accuracy": oos_accuracy,
                        "recall": float(
                            model_oos_wf_pred_bt["Recall_All_OOS"].unique()[0]
                        ),
                        "f1_score": float(
                            model_oos_wf_pred_bt["F1 Score_All_OOS"].unique()[0]
                        ),
                        "auc_roc": float(
                            model_oos_wf_pred_bt["AUC-ROC_All_OOS"].unique()[0]
                        ),
                        "precision": float(
                            model_oos_wf_pred_bt["Precision_All_OOS"].unique()[0]
                        ),
                    },
                    "severe_status": severe_status,
                }

                stocks_results[ticker]["models"][model]["activity"] = {
                    "granularity": required_data.get("granularity", "day"),
                    "buy_and_hold": {
                        "buy_days": (
                            int(model_oos_wf_pred_bt["Total_Days"].iloc[-1])
                            if not pd.isna(model_oos_wf_pred_bt["Total_Days"].iloc[-1])
                            else 0
                        ),
                        "sell_days": 0,
                        "dollars_risked": (
                            float((int(model_oos_wf_pred_bt["Total_Days"].iloc[-1])) * required_data['initial_investment'])
                            if not pd.isna(model_oos_wf_pred_bt["Total_Days"].iloc[-1])
                            else 0
                        ),
                        "buy_activity": 100.0,
                        
                    },
                    "model": {
                        "buy_days": (
                            int(
                                model_oos_wf_pred_bt[
                                    model_oos_wf_pred_bt["Prediction"] == 1
                                    ]["Date"].count()
                                * required_data["pred_horizon"]
                            )
                            if not pd.isna(
                                model_oos_wf_pred_bt["Model_Traded_Days"].iloc[-1]
                            )
                            else 0
                        ),
                        "sell_days": (
                            int(
                                model_oos_wf_pred_bt[
                                    model_oos_wf_pred_bt["Prediction"] == 0
                                    ]["Date"].count()
                                * required_data["pred_horizon"]
                            )
                            if not pd.isna(
                                model_oos_wf_pred_bt["Model_Do_Nothing_Days"].iloc[-1]
                            )
                            else 0
                        ),
                        "dollars_risked": (
                            float((int(
                                model_oos_wf_pred_bt[
                                    model_oos_wf_pred_bt["Prediction"] == 1
                                    ]["Date"].count()
                                * required_data["pred_horizon"]
                            )) * required_data['initial_investment'])
                            if not pd.isna(
                                model_oos_wf_pred_bt["Model_Traded_Days"].iloc[-1]
                            )
                            else 0
                        ),
                        "buy_activity": (
                            float(
                                model_oos_wf_pred_bt["Model_Traded_Days"].iloc[-1]
                                / model_oos_wf_pred_bt["Total_Days"].iloc[-1]
                                * 100
                            )
                            if not pd.isna(
                                model_oos_wf_pred_bt["Model_Active_Trading_Days"].iloc[
                                    -1
                                ]
                            )
                            else 0
                        ),
                    },
                }
                years = (pd.to_datetime(required_data["end_date"]) - pd.to_datetime(required_data["start_date"])).days / 365.25
                

                stocks_results[ticker]["models"][model]["equity_curve"] = {
                    "metrics": {
                        "buy_and_hold": {
                            "ending_value": (
                                float(model_oos_wf_pred_bt["BH_Value"].iloc[-1])
                                if not pd.isna(
                                    model_oos_wf_pred_bt["BH_Value"].iloc[-1]
                                )
                                else 0
                            ),
                            "activity_adjusted_value": (
                                float(model_oos_wf_pred_bt["BH_Value"].iloc[-1] / 1)
                                if not pd.isna(
                                    model_oos_wf_pred_bt["BH_Value"].iloc[-1]
                                )
                                else 0
                            ),
                            "sharp_ratio": (
                                float(
                                    model_oos_wf_pred_bt[
                                        "BH_Annualized_Sharpe_Ratio"
                                    ].iloc[-1]
                                )
                                if not pd.isna(
                                    model_oos_wf_pred_bt[
                                        "BH_Annualized_Sharpe_Ratio"
                                    ].iloc[-1]
                                )
                                else 0
                            ),
                            "max_drawdown": (
                                float(model_oos_wf_pred_bt["BH_MDD"].iloc[-1])
                                if not pd.isna(model_oos_wf_pred_bt["BH_MDD"].iloc[-1])
                                else 0
                            ),
                            "compounded_annual_growth_rate": (
                                (lambda end_value, years: 
                                    round(((end_value - required_data['initial_investment']) / required_data['initial_investment'])*100, 2)
                                    if required_data['backtest_type'].upper() == "COMPOUNDED" and end_value > 0
                                    else round((end_value / required_data['initial_investment'])*100, 2)
                                    if required_data['backtest_type'].upper() == "FIXED" and required_data['initial_investment'] > 0 and years > 0
                                    else 0
                                )(
                                    float(model_oos_wf_pred_bt["BH_Value"].iloc[-1]) if not pd.isna(model_oos_wf_pred_bt["BH_Value"].iloc[-1]) else 0,
                                    years
                                ) if len(model_oos_wf_pred_bt) > 1 and required_data['initial_investment'] > 0 else 0
                            ),
                            "annual_return": (
                            (lambda end_value, years: 
                                round((((1 + ((end_value - required_data['initial_investment']) / required_data['initial_investment']))**(1 / years) - 1)*100), 1)
                                if required_data['backtest_type'].upper() == "COMPOUNDED" and end_value > 0 and years > 0
                                else round((((1 + (end_value / required_data['initial_investment']))**(1 / years) - 1)*100), 1)
                                if required_data['backtest_type'].upper() == "FIXED" and required_data['initial_investment'] > 0 and years > 0
                                else 0.0
                            )(
                                float(model_oos_wf_pred_bt["BH_Value"].iloc[-1]) if not pd.isna(model_oos_wf_pred_bt["BH_Value"].iloc[-1]) else 0.0,
                                years
                            ) if len(model_oos_wf_pred_bt) > 1 and required_data['initial_investment'] > 0 else 0.0
                        ),
                        },
                        "model": {
                            "ending_value": (
                                float(model_oos_wf_pred_bt["Model_Value"].iloc[-1])
                                if not pd.isna(
                                    model_oos_wf_pred_bt["Model_Value"].iloc[-1]
                                )
                                else 0
                            ),
                            "activity_adjusted_value": (
                                float(
                                    model_oos_wf_pred_bt["Model_Value"].iloc[-1]
                                    / (
                                            model_oos_wf_pred_bt["Model_Traded_Days"].iloc[
                                                -1
                                            ]
                                            / model_oos_wf_pred_bt["Total_Days"].iloc[-1]
                                    )
                                )
                                if not pd.isna(
                                    model_oos_wf_pred_bt[
                                        "Model_Value_Over_Activity"
                                    ].iloc[-1]
                                )
                                else 0
                            ),
                            "sharp_ratio": (
                                float(
                                    model_oos_wf_pred_bt[
                                        "Model_Annualized_Sharpe_Ratio"
                                    ].iloc[-1]
                                )
                                if not pd.isna(
                                    model_oos_wf_pred_bt[
                                        "Model_Annualized_Sharpe_Ratio"
                                    ].iloc[-1]
                                )
                                else 0
                            ),
                            "max_drawdown": (
                                float(model_oos_wf_pred_bt["Model_MDD"].iloc[-1])
                                if not pd.isna(
                                    model_oos_wf_pred_bt["Model_MDD"].iloc[-1]
                                )
                                else 0
                            ),
                            "compounded_annual_growth_rate": (
                                (lambda end_value, years: 
                                    round(((end_value - required_data['initial_investment']) / required_data['initial_investment'])*100, 2)
                                    if required_data['backtest_type'].upper() == "COMPOUNDED" and end_value > 0
                                    else round((end_value / required_data['initial_investment'])*100, 2)
                                    if required_data['backtest_type'].upper() == "FIXED" and required_data['initial_investment'] > 0 and years > 0
                                    else 0
                                )(
                                    float(model_oos_wf_pred_bt["Model_Value"].iloc[-1]) if not pd.isna(model_oos_wf_pred_bt["Model_Value"].iloc[-1]) else 0,
                                    years
                                ) if len(model_oos_wf_pred_bt) > 1 and required_data['initial_investment'] > 0 else 0
                            ),
                            "annual_return": (
                            (lambda end_value, years: 
                                round((((1 + ((end_value - required_data['initial_investment']) / required_data['initial_investment']))**(1 / years) - 1)*100), 1)
                                if required_data['backtest_type'].upper() == "COMPOUNDED" and end_value > 0 and years > 0
                                else round((((1 + (end_value / required_data['initial_investment']))**(1 / years) - 1)*100), 1)
                                if required_data['backtest_type'].upper() == "FIXED" and required_data['initial_investment'] > 0 and years > 0
                                else 0.0
                            )(
                                float(model_oos_wf_pred_bt["Model_Value"].iloc[-1]) if not pd.isna(model_oos_wf_pred_bt["Model_Value"].iloc[-1]) else 0,
                                years
                            ) if len(model_oos_wf_pred_bt) > 1 and required_data['initial_investment'] > 0 else 0
                        ),
                        },
                    },
                    "chart_data": {
                        "dates": model_oos_wf_pred_bt["Date"]
                        .dt.strftime("%Y-%m-%d")
                        .tolist(),
                        "buy_and_hold": {
                            "name": "Buy and Hold",
                            "values": model_oos_wf_pred_bt["BH_Value"]
                            .fillna(0)
                            .tolist(),
                        },
                        "model": {
                            "name": model,
                            "values": model_oos_wf_pred_bt["Model_Value"]
                            .fillna(0)
                            .tolist(),
                        },
                    },
                }

                stocks_results[ticker]["models"][model]["return_scatter"] = (
                    calculate_scatter_plot_data(model_oos_wf_pred_bt)
                )

                stocks_results[ticker]["models"][model]["binned_return"] = (
                    calculate_binned_return_analysis(model_oos_wf_pred_bt)
                )

                stocks_results[ticker]["models"][model]["latest_predictions"] = (
                    model_oos_results_latest["Prediction"].to_dict()
                )
                stocks_results[ticker]["models"][model]["latest_probabilities"] = (
                    model_oos_results_latest["Prediction_Prob"].to_dict()
                )
                stocks_results[ticker]["models"][model]["latest_dates"] = (
                    pd.to_datetime(model_oos_results_latest["Date"].max())
                )

        final_data = restructure_stocks_results(stocks_results)
        final_summary_data = restructure_summary_results(stocks_results)

        try:
            logger.info(
                "Saving recipe to database",
                extra={"user_id": user_id, "recipe_name": recipe_name},
            )

            set_recipe_state(
                recipe_id,
                "saving_result",
                {
                    "message": "Saving recipe result to database",
                    "timestamp": datetime.utcnow().isoformat(),
                    "progress":"90%"
                }
            )

            # Check if recipe exists in database
            existing_recipe = None
            if recipe_id:
                existing_recipe_query = select(Recipe).where(Recipe.id == recipe_id)
                existing_recipe_result = await db.execute(existing_recipe_query)
                existing_recipe = existing_recipe_result.scalar_one_or_none()

            # Prepare time_config data
            if required_data["split_type"] == "walkforward":
                time_config_data = {
                    "start_date": datetime.strptime(
                        required_data["start_date"], "%Y-%m-%d"
                    ).date(),
                    "end_date": datetime.strptime(
                        required_data["end_date"], "%Y-%m-%d"
                    ).date(),
                    "prediction_horizon": required_data["pred_horizon"],
                    "validation_type": "walkforward",
                    "train_days": required_data["in_sample"],
                    "test_days": required_data["out_of_sample"],
                }
            elif required_data["split_type"] == "percent_split":
                is_pct = required_data.get("is_pct", 0.7)
                oos_pct = required_data.get("oos_pct", 0.3)
                train_days = int(100 * is_pct)
                test_days = int(100 * oos_pct)

                time_config_data = {
                    "start_date": datetime.strptime(
                        required_data["start_date"], "%Y-%m-%d"
                    ).date(),
                    "end_date": datetime.strptime(
                        required_data["end_date"], "%Y-%m-%d"
                    ).date(),
                    "prediction_horizon": required_data["pred_horizon"],
                    "validation_type": "percent_split",
                    "train_days": train_days,
                    "test_days": test_days,
                }

            # Update existing time_config or create new
            if existing_recipe and existing_recipe.time_config_id:
                # Fetch and update existing time_config
                time_config_query = select(TimeConfiguration).where(
                    TimeConfiguration.id == existing_recipe.time_config_id)
                time_config_result = await db.execute(time_config_query)
                time_config = time_config_result.scalar_one_or_none()

                if time_config:
                    # Update existing time_config
                    for key, value in time_config_data.items():
                        setattr(time_config, key, value)
                    logger.info("Updated existing TimeConfiguration",
                                extra={"recipe_id": recipe_id, "time_config_id": time_config.id})
                else:
                    # Create new time_config
                    time_config = TimeConfiguration(**time_config_data)
                    db.add(time_config)
            else:
                # Create new time_config
                time_config = TimeConfiguration(**time_config_data)
                db.add(time_config)

            await db.flush()

            is_wf_pred_bt = is_wf_pred_bt.replace(
                [float("inf"), float("-inf"), np.nan], None
            )
            oos_wf_pred_bt = oos_wf_pred_bt.replace(
                [float("inf"), float("-inf"), np.nan], None
            )

            # First convert DataFrames to dictionaries with safe values
            is_wf_pred_bt_dict = dataframe_to_dict_safe(is_wf_pred_bt)
            os_wf_pred_bt_dict = dataframe_to_dict_safe(oos_wf_pred_bt)

            # Then clean any remaining NaN values in the nested dictionaries
            is_wf_pred_bt_clean = clean_json_data(is_wf_pred_bt_dict)
            os_wf_pred_bt_clean = clean_json_data(os_wf_pred_bt_dict)

            # Update existing recipe or create new
            if existing_recipe:
                # Update existing recipe
                recipe = existing_recipe
                # Only update name/description if provided in payload
                if payload.get("name"):
                    recipe.name = payload.get("name")
                if payload.get("description"):
                    recipe.description = payload.get("description")
                recipe.stock_list = required_data["tickers"]
                recipe.time_config_id = time_config.id
                recipe.normalization = required_data["normalization_method"]
                recipe.status = "created"
                recipe.last_edited_at = datetime.utcnow()
                logger.info("Updated existing recipe", extra={"recipe_id": recipe.id})
            else:
                # Create new recipe
                recipe = Recipe(
                    name=required_data["name"],
                    description=required_data["description"],
                    created_by=current_user.id,
                    created_at=datetime.utcnow(),
                    stock_list=required_data["tickers"],
                    time_config_id=time_config.id,
                    normalization=required_data["normalization_method"],
                    status="created",
                    is_wf_pred_bt=None,  # NULL initially
                    os_wf_pred_bt=None,  # NULL initially
                )
                db.add(recipe)

            await db.flush()  # This will persist the updates or generate the recipe ID

            # Generate single timestamp for all S3 uploads
            upload_timestamp = datetime.utcnow()

            # Now upload large data to S3 with the actual recipe ID
            try:
                recipe_s3_keys = await s3_service.upload_recipe_large_data(
                    recipe_id=recipe.id,
                    is_wf_pred_bt=is_wf_pred_bt_clean,
                    os_wf_pred_bt=os_wf_pred_bt_clean,
                    timestamp=upload_timestamp
                )
                logger.info(
                    "Uploaded recipe large data to S3",
                    extra={
                        "user_id": user_id,
                        "recipe_id": recipe.id,
                        "s3_keys": recipe_s3_keys
                    }
                )

                # Update recipe with S3 keys
                recipe.is_wf_pred_bt = recipe_s3_keys.get('is_wf_pred_bt')
                recipe.os_wf_pred_bt = recipe_s3_keys.get('os_wf_pred_bt')

            except Exception as s3_error:
                logger.error(
                    "Failed to upload recipe large data to S3",
                    extra={
                        "user_id": user_id,
                        "recipe_id": recipe.id,
                        "error": str(s3_error)
                    }
                )
                # Keep NULL values if S3 upload fails
                pass

            # Update existing RecipeFeatureConfig or create new
            existing_feature_config_query = select(RecipeFeatureConfig).where(
                RecipeFeatureConfig.recipe_id == recipe.id)
            existing_feature_config_result = await db.execute(existing_feature_config_query)
            existing_feature_config = existing_feature_config_result.scalar_one_or_none()

            if existing_feature_config:
                # Update existing feature config
                existing_feature_config.selected_features = payload.get("indicators")
                if "aggregation_method" in payload:
                    existing_feature_config.agg_method = payload.get("aggregation_method")
                if "indicator_comp" in payload:
                    existing_feature_config.indicator_comp = payload.get("indicator_comp")
                logger.info("Updated existing RecipeFeatureConfig", extra={"recipe_id": recipe.id})
            else:
                # Create new feature config
                recipe_feature_config = RecipeFeatureConfig(
                    recipe_id=recipe.id,
                    selected_features=payload.get("indicators"),
                    agg_method=payload.get("aggregation_method"),
                    indicator_comp=payload.get("indicator_comp"),
                    created_at=datetime.utcnow(),
                )
                db.add(recipe_feature_config)

            models = []
            for model_name in required_data["models_to_run"]:
                model = await db.execute(select(Model).where(Model.name == model_name))
                model = model.scalar_one_or_none()

                if not model:
                    # Populate required fields from AVAILABLE_MODELS if available
                    cfg = AVAILABLE_MODELS.get(model_name)
                    if cfg:
                        model = Model(
                            name=model_name,
                            type=cfg.get("type"),
                            description=cfg.get("description"),
                            default_parameters=cfg.get("default_parameters", {}),
                            parameter_ranges=cfg.get("parameter_ranges", {}),
                        )
                    else:
                        # Fallback minimal, ensure required not-null fields
                        model = Model(
                            name=model_name,
                            type="custom",
                            description=None,
                            default_parameters={},
                            parameter_ranges={},
                        )
                    db.add(model)
                    await db.flush()

                models.append(model)

            for model in models:
                # Check if RecipeModelConfig already exists for this recipe and model
                existing_model_config_query = select(RecipeModelConfig).where(
                    (RecipeModelConfig.recipe_id == recipe.id) &
                    (RecipeModelConfig.model_id == model.id)
                )
                existing_model_config_result = await db.execute(existing_model_config_query)
                existing_model_config = existing_model_config_result.scalar_one_or_none()

                if existing_model_config:
                    # Update existing model config
                    existing_model_config.parameters = {
                        "hyperparams": model_parameter[model.name],
                        "prob_threshold": required_data["prob_threshold"],
                        "enable_pca": required_data["enable_pca"],
                        "pca_variance": required_data.get("pca_variance", 0.8),
                        "pca_method": required_data.get("pca_method", "linear"),
                    }
                    existing_model_config.pca_enabled = required_data["enable_pca"] == "Y"
                    existing_model_config.pca_method = required_data.get("pca_method", None)
                    logger.info("Updated existing RecipeModelConfig",
                                extra={"recipe_id": recipe.id, "model_id": model.id})
                else:
                    # Create new model config
                    model_config = RecipeModelConfig(
                        model_id=model.id,
                        recipe_id=recipe.id,
                        parameters={
                            "hyperparams": model_parameter[model.name],
                            "prob_threshold": required_data["prob_threshold"],
                            "enable_pca": required_data["enable_pca"],
                            "pca_variance": required_data.get("pca_variance", 0.8),
                            "pca_method": required_data.get("pca_method", "linear"),
                        },
                        pca_enabled=required_data["enable_pca"] == "Y",
                        pca_method=required_data.get("pca_method", None),
                        created_at=datetime.utcnow(),
                    )
                    db.add(model_config)

            trading_parameters = {
                "initial_investment": required_data["initial_investment"],
                "prob_threshold": required_data["prob_threshold"],
                "trading_fee": required_data["trading_fee"],
                "backtest_type": required_data["backtest_type"],
                "strategy_type": required_data["strategy_type"],
            }

            # Upload backtest large data to S3 and get S3 keys (using same timestamp)
            try:
                backtest_s3_keys = await s3_service.upload_backtest_large_data(
                    recipe_id=recipe.id,
                    equity_curve=final_data["equity_curve"],
                    return_scatter=final_data["return_scatter"],
                    binned_return=final_data["binned_return"],
                    timestamp=upload_timestamp
                )
                logger.info(
                    "Uploaded backtest large data to S3",
                    extra={
                        "user_id": user_id,
                        "recipe_id": recipe.id,
                        "s3_keys": backtest_s3_keys
                    }
                )
            except Exception as s3_error:
                logger.error(
                    "Failed to upload backtest large data to S3",
                    extra={
                        "user_id": user_id,
                        "recipe_id": recipe.id,
                        "error": str(s3_error)
                    }
                )
                # Continue without S3 upload for now
                backtest_s3_keys = {'equity_curve': None, 'return_scatter': None, 'binned_return': None}

            # Check if BacktestResult exists for this recipe and update it, otherwise create new
            existing_backtest_query = select(BacktestResult).where(BacktestResult.recipe_id == recipe.id).order_by(
                BacktestResult.run_at.desc()).limit(1)
            existing_backtest_result = await db.execute(existing_backtest_query)
            existing_backtest = existing_backtest_result.scalar_one_or_none()
            is_update = existing_backtest is not None

            if existing_backtest:
                # Update existing BacktestResult
                existing_backtest.run_at = datetime.utcnow()
                existing_backtest.metrics = final_data["metrics"]
                existing_backtest.activity = final_data["activity"]
                existing_backtest.equity_curve = backtest_s3_keys.get('equity_curve')
                existing_backtest.return_scatter = backtest_s3_keys.get('return_scatter')
                existing_backtest.binned_return = backtest_s3_keys.get('binned_return')
                existing_backtest.latest_predictions = final_data["latest_predictions"]
                existing_backtest.latest_probabilities = final_data["latest_probabilities"]
                existing_backtest.summary = final_summary_data["summary"]
                existing_backtest.feature_importance = feature_importance_results
                existing_backtest.trading_parameters = trading_parameters
                existing_backtest.backtest_type = required_data["backtest_type"].upper()
                existing_backtest.strategy_type = required_data["strategy_type"].upper()
                existing_backtest.trading_fee = required_data["trading_fee"]
                existing_backtest.annual_risk_free_rate = required_data["annual_risk_free_rate"]
                existing_backtest.initial_investment = required_data["initial_investment"]
                existing_backtest.total_runtime = float(total_runtime)

                backtest_result = existing_backtest
                logger.info("Updated existing BacktestResult",
                            extra={"recipe_id": recipe.id, "backtest_result_id": backtest_result.id})
            else:
                # Create new BacktestResult
                backtest_result = BacktestResult(
                    recipe_id=recipe.id,
                    run_at=datetime.utcnow(),
                    metrics=final_data["metrics"],
                    activity=final_data["activity"],
                    equity_curve=backtest_s3_keys.get('equity_curve'),  # S3 key for large data
                    return_scatter=backtest_s3_keys.get('return_scatter'),  # S3 key for large data
                    binned_return=backtest_s3_keys.get('binned_return'),  # S3 key for large data
                    latest_predictions=final_data["latest_predictions"],
                    latest_probabilities=final_data["latest_probabilities"],
                    summary=final_summary_data["summary"],
                    feature_importance=feature_importance_results,
                    trading_parameters=trading_parameters,
                    backtest_type=required_data["backtest_type"].upper(),
                    strategy_type=required_data["strategy_type"].upper(),
                    trading_fee=required_data["trading_fee"],
                    annual_risk_free_rate=required_data["annual_risk_free_rate"],
                    initial_investment=required_data["initial_investment"],
                    total_runtime=float(total_runtime),
                )
                db.add(backtest_result)
                logger.info("Created new BacktestResult", extra={"recipe_id": recipe.id})

            await db.flush()  # Flush to make backtest_result available for snapshot

            # Create initial history snapshot for the new recipe BEFORE committing
            try:
                history_service = RecipeHistoryService(db)
                history_id = await history_service.create_recipe_snapshot(
                    recipe_id=recipe.id,
                    change_type="create",
                    change_description="Initial recipe creation",
                    created_by=user_id
                )
                logger.info(
                    "Created initial recipe history snapshot",
                    extra={
                        "recipe_id": recipe.id,
                        "history_id": history_id,
                        "user_id": user_id
                    }
                )
            except Exception as history_error:
                logger.error(
                    "Failed to create initial recipe history snapshot",
                    extra={
                        "recipe_id": recipe.id,
                        "user_id": user_id,
                        "error": str(history_error)
                    }
                )
                # Don't fail the recipe creation if history tracking fails

            await db.commit()

            end_time = time.time()
            total_runtime = end_time - start_time

            print("total_runtime in recipe_new.py", total_runtime)

            # Complete recipe execution logging
            if execution_log_id:
                await db_logger.complete_recipe_execution(
                    execution_log_id=execution_log_id,
                    status="completed",
                    output_summary={
                        "recipe_id": recipe.id,
                        "backtest_result_id": backtest_result.id,
                        "models_trained": required_data["models_to_run"],
                        "tickers": required_data["tickers"],
                        "total_runtime": total_runtime,
                        "normalization_method": recipe.normalization,
                    },
                    resource_usage={
                        "total_runtime": total_runtime,
                        "models_count": len(required_data["models_to_run"]),
                        "tickers_count": len(required_data["tickers"]),
                    },
                )

            # Log successful recipe creation activity
            await db_logger.log_user_activity(
                user_id=user_id,
                activity_type=ActivityType.RECIPE_CREATE,
                description=f"Successfully created recipe: {recipe_name}",
                request=request,
                status_code=201,
                execution_time=total_runtime,
                log_metadata={
                    "recipe_id": recipe.id,
                    "recipe_name": recipe_name,
                    "models": required_data["models_to_run"],
                    "tickers": required_data["tickers"],
                    "total_runtime": total_runtime,
                },
            )

            # Update state to completed
            set_recipe_state(
                recipe_id,
                "completed",
                {
                    "message": "Recipe execution completed successfully",
                    "timestamp": datetime.utcnow().isoformat(),
                    "total_runtime": backtest_result.total_runtime,
                    "models_trained": required_data["models_to_run"],
                    "progress":"100%"
                }
            )

            # Track successful recipe execution completion in PostHog
            await posthog_service.track_recipe_execution_completed(
                email=str(current_user.email),
                recipe_id=recipe_id,
                execution_time_seconds=backtest_result.total_runtime,
                payload=payload,
                user_id=str(current_user.id),
                endpoint=request.url.path if hasattr(request, 'url') else None,
                current_url=str(request.url) if hasattr(request, 'url') else None
            )

            return {
                "status": "success",
                "message": "Recipe created and models trained successfully",
                "data": {
                    "recipe_id": recipe.id,
                    "backtest_result_id": backtest_result.id,
                    "normalization_method": recipe.normalization,
                    "stocks": {
                        ticker: {
                            "models": {
                                model: {
                                    "metrics": stocks_results[ticker]["models"][model][
                                        "metrics"
                                    ],
                                    "activity": stocks_results[ticker]["models"][model][
                                        "activity"
                                    ],
                                    "equity_curve": stocks_results[ticker]["models"][
                                        model
                                    ]["equity_curve"],
                                    "return_scatter": stocks_results[ticker]["models"][
                                        model
                                    ].get("return_scatter"),
                                    "binned_return": stocks_results[ticker]["models"][
                                        model
                                    ].get("binned_return"),
                                    "latest_predictions": stocks_results[ticker][
                                        "models"
                                    ][model]["latest_predictions"],
                                    "latest_probabilities": stocks_results[ticker][
                                        "models"
                                    ][model]["latest_probabilities"],
                                }
                                for model in required_data["models_to_run"]
                            }
                        }
                        for ticker in required_data["tickers"]
                    },
                    "total_runtime": backtest_result.total_runtime,
                    "summary": final_summary_data["summary"],
                    "feature_importance": feature_importance_results,
                    "trading_parameters": backtest_result.trading_parameters,
                },
            }

        except SQLAlchemyError as db_error:
            await db.rollback()
            user_friendly_message = get_user_friendly_db_error(db_error)
            logger.error(
                "Database error",
                exc_info=True,
                extra={
                    "user_id": user_id,
                    "recipe_name": recipe_name,
                    "error": user_friendly_message,
                },
            )
            return create_error_response(status_code=400, message=user_friendly_message)

    except HTTPException as http_error:
        logger.error(
            "HTTP error",
            exc_info=True,
            extra={
                "user_id": user_id,
                "recipe_name": recipe_name,
                "status_code": http_error.status_code,
                "error": http_error.detail,
            },
        )
        
        # Track error in PostHog
        await posthog_service.track_error_occurred(
            user_id=user_id,
            email=str(current_user.email) if current_user else None,
            error_code="HTTP_ERROR",
            error_type="HTTPException",
            error_message=str(http_error.detail),
            recipe_id=recipe_id if 'recipe_id' in locals() else None,
            endpoint=request.url.path if hasattr(request, 'url') else None,
            current_url=str(request.url) if hasattr(request, 'url') else None,
            status_code=http_error.status_code,
            request_method=request.method if hasattr(request, 'method') else None
        )
        
        await db.rollback()
        return create_error_response(
            status_code=http_error.status_code, message=http_error.detail
        )

    except Exception as e:
        await db.rollback()
        import traceback

        error_traceback = traceback.format_exc()
        error_message = str(e)

        # Update state to failed
        current_recipe_id = recipe_id if 'recipe_id' in locals() else None
        if current_recipe_id:
            set_recipe_state(
                current_recipe_id,
                "failed",
                {
                    "error": error_message,
                    "error_type": type(e).__name__,
                    "timestamp": datetime.utcnow().isoformat(),
                    "traceback": error_traceback
                }
            )

        if isinstance(request, dict):
            request = dict_to_request(request)

        # Refund credits on exception
        if credit_transaction:
            try:
                await CreditService.refund_credits(
                    user_id=user_id,
                    amount=required_credits,
                    original_transaction_id=credit_transaction.id,
                    db=db,
                    recipe_id=recipe_id,
                    description=f"Refund for failed recipe execution: {recipe_name}",
                )
                await db.commit()
                logger.info(f"Refunded {required_credits} credits for failed recipe execution")
            except Exception as refund_error:
                logger.error(f"Failed to refund credits: {str(refund_error)}")

        # Track failed execution in PostHog
        if current_recipe_id:
            await posthog_service.track_recipe_execution_failed(
                email=str(current_user.email),
                recipe_id=current_recipe_id,
                error_type=type(e).__name__,
                error_message=str(e),
                user_id=str(current_user.id),
                execution_time_seconds=None,
                credits_refunded=None,
                endpoint=request.url.path if hasattr(request, 'url') else None,
                current_url=str(request.url) if hasattr(request, 'url') else None
            )

        # Log execution error if execution was started
        if execution_log_id:
            await db_logger.complete_recipe_execution(
                execution_log_id=execution_log_id,
                status="failed",
                output_summary={
                    "error_type": type(e).__name__,
                    "error_message": str(e),
                    "traceback": error_traceback,
                },
            )

        # Log error
        await db_logger.log_error(
            error_code=ErrorCode.RECIPE_EXECUTION_FAILED.value,
            error_type=type(e).__name__,
            error_message=str(e),
            user_id=user_id,
            request=request,
            exception=e,
            context={
                "endpoint": "/api/v2/recipes",
                "operation": "recipe_creation",
                "recipe_name": recipe_name if "recipe_name" in locals() else None,
            },
        )

        # Track error in PostHog
        await posthog_service.track_error_occurred(
            user_id=user_id,
            email=str(current_user.email) if current_user else None,
            error_code=ErrorCode.RECIPE_EXECUTION_FAILED.value,
            error_type=type(e).__name__,
            error_message=str(e),
            recipe_id=current_recipe_id,
            endpoint=request.url.path if hasattr(request, 'url') else "/api/v2/recipes",
            current_url=str(request.url) if hasattr(request, 'url') else None,
            stack_trace=error_traceback,
            status_code=500,
            request_method=request.method if hasattr(request, 'method') else None
        )

        logger.error(
            "Error in create_new_recipe",
            exc_info=True,
            extra={
                "error": str(e),
                "traceback": error_traceback,
                "user_id": user_id,
                "recipe_name": payload.get("name", "unknown"),
                "tickers": payload.get("tickers", []),
            },
        )
        return create_error_response(
            status_code=500,
            message=f"An unexpected error occurred: {str(e)}\nTraceback:\n{error_traceback}",
        )

