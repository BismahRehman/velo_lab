from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy import select, delete
from sqlalchemy.orm import selectinload
from ...database.db import get_session
from ...database.models import (
    Recipe,
    BacktestResult,
    TimeConfiguration,
    Model,
    RecipeModelConfig,
    RecipeFeatureConfig,
    User,
    ActivityType,
    RecipeExecutionLog,
)
from ...core.logging.dependencies import get_db_logger
from ...api.endpoints.recipe_new import determine_model_fit_status
from ...core.logging.database_logger import DatabaseLogger
from ...core.logging.error_codes import ErrorCode
from datetime import datetime
from typing import Dict, Any
from ...main_tool.new_utils.model_training import run_models
from ...main_tool.utils.classify_predictions import classify_predictions
from ...main_tool.utils.backtest import backtest
from ...main_tool.new_utils.hyperparameter_validation import (
    validate_hyperparams,
    EXPECTED_HYPERPARAMS,
)
from ...main_tool.new_utils.exceptions import create_error_response
from ...main_tool.new_utils.recipe_summary import restructure_summary_results
from ...main_tool.new_utils.user_friendly_error import get_user_friendly_db_error
import json
from ...core.auth.authentication import get_current_active_user
import pandas as pd
from typing import Union
import numpy as np
from ...main_tool.utils.logger import logger
from ...main_tool.common.data_utils import (
    restructure_stocks_results,
    dataframe_to_dict_safe,
    clean_json_data,
)
from ..config.config_options import AVAILABLE_MODELS
from ...main_tool.new_utils.graph_functions import (
    calculate_binned_return_analysis,
    calculate_scatter_plot_data,
)
from ...main_tool.utils.recipe_history_service import RecipeHistoryService
from ...services.s3_service import s3_service
from ...services.credit_service import CreditService
from ...database.models import TransactionType, UserRole

from ...main_tool.utils.dict_to_request import dict_to_request
from ...main_tool.new_utils.redis_utils import set_recipe_state  # <-- Add this import
from ...services.posthog_service import posthog_service

router = APIRouter()


async def update_recipe(
        recipe_id: str,
        payload: Dict[str, Any],
        request: Union[Request, Dict[str, Any]],
        db: AsyncSession = Depends(get_session),
        current_user: User = Depends(get_current_active_user),
        db_logger: DatabaseLogger = Depends(get_db_logger),
):
    # Start execution logging
    # Set initial state similar to recipe_new.py
    set_recipe_state(
        recipe_id,
        "started",
        {"message": "Recipe update started", "timestamp": datetime.utcnow().isoformat(), "progress":"10%"}
    )
    execution_log_id = None
    user_id = str(current_user.id)  # Store user ID to avoid session issues later
    user_role = current_user.role  # Store user role to avoid session issues later
    try:
        if isinstance(request, dict):
            request = dict_to_request(request)
        # Log user activity for recipe update start
        await db_logger.log_user_activity(
            user_id=user_id,
            activity_type=ActivityType.RECIPE_UPDATE,
            description=f"Starting recipe update: {recipe_id}",
            status_code=200,
            request=request,
            log_metadata={
                "recipe_id": recipe_id,
                "update_fields": list(payload.keys()),
            },
        )

        logger.debug(
            "Starting recipe update",
            extra={"recipe_id": recipe_id, "user_id": user_id},
        )

        # Find the recipe
        query = (
            select(Recipe)
            .where(Recipe.id == recipe_id)
            .options(selectinload(Recipe.time_config))
        )
        result = await db.execute(query)
        recipe = result.scalar_one_or_none()

        if not recipe:
            # Log error for recipe not found
            await db_logger.log_error(
                error_code=ErrorCode.RECIPE_NOT_FOUND.value,
                error_type="NotFoundError",
                error_message=f"Recipe with ID {recipe_id} not found",
                user_id=user_id,
                request=request,
                context={
                    "recipe_id": recipe_id,
                    "endpoint": f"/api/v2/recipes/{recipe_id}",
                    "operation": "update_recipe",
                },
            )

            logger.error(
                "Recipe not found",
                extra={"recipe_id": recipe_id, "user_id": user_id},
            )
            return create_error_response(status_code=404, message="Recipe Not Found")

        # Check if user owns this recipe or is admin
        if recipe.created_by != user_id and user_role != "admin":
            # Log authorization error
            await db_logger.log_error(
                error_code=ErrorCode.AUTH_INSUFFICIENT_PERMISSIONS.value,
                error_type="AuthorizationError",
                error_message=f"User {user_id} not authorized to update recipe {recipe_id}",
                user_id=user_id,
                request=request,
                context={
                    "recipe_id": recipe_id,
                    "recipe_owner": recipe.created_by,
                    "endpoint": f"/api/v2/recipes/{recipe_id}",
                    "operation": "update_recipe",
                },
            )

            logger.error(
                "Not authorized to update this recipe",
                extra={"recipe_id": recipe_id, "user_id": user_id},
            )
            return create_error_response(
                status_code=403,
                message="You don't have permission to update this recipe",
            )

        logger.debug(
            "Found recipe",
            extra={"recipe_id": recipe_id, "user_id": user_id},
        )
        set_recipe_state(
            recipe_id,
            "validating",
            {"message": "Validating recipe parameters", "timestamp": datetime.utcnow().isoformat()}
        )
        # Validate payload fields similar to create_new_recipe
        if "start_date" in payload or "end_date" in payload:
            current_date = datetime.now()
            min_date = datetime(2000, 1, 1)

            if "start_date" in payload:
                start_date = payload.get("start_date", None)

                if not isinstance(start_date, str):
                    logger.error(
                        "Invalid start_date format",
                        extra={"recipe_id": recipe_id, "user_id": user_id},
                    )
                    return create_error_response(
                        status_code=400,
                        message="start_date and end_date must be strings in ISO format (YYYY-MM-DD)",
                    )
                try:
                    start_date = datetime.strptime(start_date, "%Y-%m-%d")
                except ValueError:
                    logger.error(
                        "Invalid start_date format",
                        extra={"recipe_id": recipe_id, "user_id": user_id},
                    )
                    return create_error_response(
                        status_code=400,
                        message="start_date and end_date must be strings in ISO format (YYYY-MM-DD)",
                    )

                if start_date > current_date:
                    logger.error(
                        "start_date cannot be in the future",
                        extra={"recipe_id": recipe_id, "user_id": user_id},
                    )
                    return create_error_response(
                        status_code=400,
                        message="start_date and end_date cannot be in the future",
                    )


            if "end_date" in payload:
                end_date = payload.get("end_date", None)

                if not isinstance(end_date, str):
                    logger.error(
                        "Invalid end_date format",
                        extra={"recipe_id": recipe_id, "user_id": user_id},
                    )
                    return create_error_response(
                        status_code=400,
                        message="start_date and end_date must be strings in ISO format (YYYY-MM-DD)",
                    )

                try:
                    end_date = datetime.strptime(end_date, "%Y-%m-%d")
                except ValueError:
                    logger.error(
                        "Invalid end_date format",
                        extra={"recipe_id": recipe_id, "user_id": user_id},
                    )
                    return create_error_response(
                        status_code=400,
                        message="start_date and end_date must be strings in ISO format (YYYY-MM-DD)",
                    )

                if end_date > current_date:
                    logger.error(
                        "end_date cannot be in the future",
                        extra={"recipe_id": recipe_id, "user_id": user_id},
                    )
                    return create_error_response(
                        status_code=400,
                        message="start_date and end_date cannot be in the future",
                    )

                if end_date < min_date:
                    logger.error(
                        "end_date cannot be before year 2000",
                        extra={"recipe_id": recipe_id, "user_id": user_id},
                    )
                    return create_error_response(
                        status_code=400, message="end_date cannot be before year 2000"
                    )
        years = (end_date - start_date).days / 365.25
        logger.info(f"Years: {years}")
        if "tickers" in payload:
            if not isinstance(payload["tickers"], list) or not all(
                    isinstance(t, str) for t in payload["tickers"]
            ):
                logger.error(
                    "Invalid tickers format",
                    extra={"recipe_id": recipe_id, "user_id": user_id},
                )
                raise HTTPException(
                    status_code=400, detail="tickers must be a list of strings"
                )

        if "indicators" in payload:
            if not isinstance(payload["indicators"], dict):
                logger.error(
                    "Invalid indicators format",
                    extra={"recipe_id": recipe_id, "user_id": user_id},
                )
                return create_error_response(
                    status_code=400, message="indicators must be in correct format"
                )
            indicators = payload.get("indicators")
            ohlcv_columns = ["OPEN", "HIGH", "LOW", "CLOSE", "VOLUME"]
            include_ohlcv = [col.title() for col in ohlcv_columns if col in indicators]
            if not include_ohlcv:
                include_ohlcv = ["OPEN", "HIGH", "LOW", "CLOSE", "VOLUME"]

            # Remove OHLCV columns from indicators list since they'll be handled separately
            indicator_list = {
                ind: indicators[ind] for ind in indicators if ind not in ohlcv_columns
            }
            # if not indicator_list:
            #     indicator_list = [{"SMA": [2]}]
            indicators = indicator_list

        if "models_to_run" in payload:
            if not isinstance(payload["models_to_run"], list) or not all(
                    isinstance(m, str) for m in payload["models_to_run"]
            ):
                logger.error(
                    "Invalid models_to_run format",
                    extra={"recipe_id": recipe_id, "user_id": user_id},
                )
                return create_error_response(
                    status_code=400, message="models_to_run must be a list of strings"
                )
        if "pred_horizon" in payload:
            if (
                    not isinstance(payload["pred_horizon"], int)
                    or payload["pred_horizon"] <= 0
            ):
                logger.error(
                    "Invalid pred_horizon format",
                    extra={"recipe_id": recipe_id, "user_id": user_id},
                )
                return create_error_response(
                    status_code=400,
                    message="prediction_horizon must be a positive integer greater than 1.",
                )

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

        if "in_sample" in payload:
            if not isinstance(payload["in_sample"], int) or payload["in_sample"] <= 0:
                logger.error(
                    "Invalid in_sample format",
                    extra={"recipe_id": recipe_id, "user_id": user_id},
                )
                return create_error_response(
                    status_code=400,
                    message="train_days must be a positive integer greater than 1",
                )

        if "out_of_sample" in payload:
            if (
                    not isinstance(payload["out_of_sample"], int)
                    or payload["out_of_sample"] <= 0
            ):
                logger.error(
                    "Invalid out_of_sample format",
                    extra={"recipe_id": recipe_id, "user_id": user_id},
                )
                return create_error_response(
                    status_code=400,
                    message="test_days must be a positive integer greater than 1",
                )

        if "initial_investment" in payload:
            if (
                    not isinstance(payload["initial_investment"], (int, float))
                    or payload["initial_investment"] < 0
            ):
                logger.error(
                    "Invalid initial_investment format",
                    extra={"recipe_id": recipe_id, "user_id": user_id},
                )
                return create_error_response(
                    status_code=400,
                    message="initial_investment must be a non-negative number",
                )

        if "annual_risk_free_rate" in payload:
            if (
                    not isinstance(payload["annual_risk_free_rate"], (int, float))
                    or payload["annual_risk_free_rate"] < 0
            ):
                logger.error(
                    "Invalid annual_risk_free_rate format",
                    extra={"recipe_id": recipe_id, "user_id": user_id},
                )
                return create_error_response(
                    status_code=400,
                    message="annual_risk_free_rate must be a non-negative number",
                )

        if "trading_fee" in payload:
            if (
                    not isinstance(payload["trading_fee"], (int, float))
                    or payload["trading_fee"] < 0
                    or payload["trading_fee"] > 1
            ):
                logger.error(
                    "Invalid trading_fee format",
                    extra={"recipe_id": recipe_id, "user_id": user_id},
                )
                return create_error_response(
                    status_code=400, message="trading_fee must be a non-negative number"
                )
        if "backtest_type" in payload:
            if not isinstance(payload["backtest_type"], (str)) or not (
                    payload["backtest_type"] in ("fixed", "compounded")
            ):
                logger.error(
                    "Invalid backtest_type format",
                    extra={"recipe_id": recipe_id, "user_id": user_id},
                )
                return create_error_response(
                    status_code=400,
                    message="Backtest type can only be between 'fixed' and 'compounded'",
                )
        if "strategy_type" in payload:
            if not isinstance(payload["strategy_type"], (str)) or not (
                    payload["strategy_type"] in ("long", "short")
            ):
                logger.error(
                    "Invalid strategy_type format",
                    extra={"recipe_id": recipe_id, "user_id": user_id},
                )
                return create_error_response(
                    status_code=400,
                    message="Strategy type type can only be between 'Long' and 'Short",
                )
        if "prob_threshold" in payload:
            if not isinstance(payload["prob_threshold"], (int, float)) or not (
                    0 <= payload["prob_threshold"] <= 1
            ):
                logger.error(
                    "Invalid prob_threshold format",
                    extra={"recipe_id": recipe_id, "user_id": user_id},
                )
                return create_error_response(
                    status_code=400,
                    message="prob_threshold must be a float between 0 and 0.7",
                )
        if "pca_variance" in payload:
            if not isinstance(payload["pca_variance"], (int, float)) or not (
                    0 <= payload["pca_variance"] <= 1
            ):
                logger.error(
                    "Invalid pca_variance format",
                    extra={"recipe_id": recipe_id, "user_id": user_id},
                )
                return create_error_response(
                    status_code=400,
                    message="pca_variance must be a number between 0 and 1",
                )

        if "enable_pca" in payload:
            valid_enable_pca_values = ["Y", "N"]
            if payload["enable_pca"] not in valid_enable_pca_values:
                logger.error(
                    "Invalid enable_pca format",
                    extra={"recipe_id": recipe_id, "user_id": user_id},
                )
                return create_error_response(
                    status_code=400, message="enable_pca must be 'Y' or 'N'"
                )

        if "feature_importance_switch" in payload:
            valid_feature_importance_values = ["Y", "N"]
            if (
                    payload["feature_importance_switch"]
                    not in valid_feature_importance_values
            ):
                logger.error(
                    "Invalid feature_importance_switch format",
                    extra={"recipe_id": recipe_id, "user_id": user_id},
                )
                return create_error_response(
                    status_code=400,
                    message="feature_importance_switch must be 'Y' or 'N'",
                )

        # Update TimeConfiguration if it exists
        time_config = recipe.time_config
        if not time_config:
            # If no time_config, create a new one
            if "split_type" in payload:
                if payload["split_type"] == "walkforward":
                    time_config = TimeConfiguration(
                        start_date=datetime.strptime(
                            payload.get("start_date", recipe.time_config.start_date.strftime('%Y-%m-%d')), "%Y-%m-%d"
                        ).date(),
                        end_date=datetime.strptime(
                            payload.get("end_date", recipe.time_config.end_date.strftime('%Y-%m-%d')), "%Y-%m-%d"
                        ).date(),
                        prediction_horizon=payload.get("pred_horizon", recipe.time_config.prediction_horizon),
                        validation_type="walkforward",
                        train_days=payload.get("in_sample", recipe.time_config.train_days),
                        test_days=payload.get("out_of_sample", recipe.time_config.test_days),
                    )
                elif payload["split_type"] == "percent_split":
                    start_date_str = payload.get("start_date")
                    end_date_str = payload.get("end_date")
                    if not start_date_str or not end_date_str:
                        raise HTTPException(
                            status_code=400,
                            message="start_date and end_date are required for percent_split when no time_config exists.",
                        )
                    start_date_dt = datetime.strptime(start_date_str, "%Y-%m-%d").date()
                    end_date_dt = datetime.strptime(end_date_str, "%Y-%m-%d").date()
                    total_days = (end_date_dt - start_date_dt).days
                    is_pct = payload.get("is_pct", 0.7)
                    oos_pct = payload.get("oos_pct", 0.3)
                    train_days = int(total_days * is_pct)
                    test_days = int(total_days * oos_pct)

                    time_config = TimeConfiguration(
                        start_date=start_date_dt,
                        end_date=end_date_dt,
                        prediction_horizon=payload.get("pred_horizon"),
                        validation_type="percent_split",
                        train_days=train_days,
                        test_days=test_days,
                    )
                db.add(time_config)
                recipe.time_config = time_config
        else:
            # If time_config exists, update it
            if "start_date" in payload:
                time_config.start_date = datetime.strptime(
                    payload["start_date"], "%Y-%m-%d"
                ).date()
            if "end_date" in payload:
                time_config.end_date = datetime.strptime(
                    payload["end_date"], "%Y-%m-%d"
                ).date()
            if "pred_horizon" in payload:
                time_config.prediction_horizon = payload["pred_horizon"]

            if "split_type" in payload:
                time_config.validation_type = (
                    "walkforward"
                    if payload["split_type"] == "walkforward"
                    else "percent_split"
                )
                if payload["split_type"] == "walkforward":
                    if "in_sample" in payload:
                        time_config.train_days = payload["in_sample"]
                    if "out_of_sample" in payload:
                        time_config.test_days = payload["out_of_sample"]
                elif payload["split_type"] == "percent_split":
                    start_date_dt = (
                        datetime.strptime(payload["start_date"], "%Y-%m-%d").date()
                        if "start_date" in payload
                        else time_config.start_date
                    )
                    end_date_dt = (
                        datetime.strptime(payload["end_date"], "%Y-%m-%d").date()
                        if "end_date" in payload
                        else time_config.end_date
                    )
                    # total_days = (end_date_dt - start_date_dt).days

                    # When 'is_pct' or 'oos_pct' is provided, it implies a recalculation based on percentages.
                    if "is_pct" in payload or "oos_pct" in payload:
                        is_pct_val = payload.get("is_pct", 0.7)  # Default to 0.7 if only oos_pct is given
                        oos_pct_val = payload.get("oos_pct", 1.0 - is_pct_val)

                        # Ensure they sum to 1.0 if both are provided
                        if "is_pct" in payload and "oos_pct" in payload:
                            if payload["is_pct"] + payload["oos_pct"] != 1.0:
                                # Or handle as an error
                                pass
                        elif "is_pct" in payload:
                            oos_pct_val = 1.0 - payload["is_pct"]
                        elif "oos_pct" in payload:
                            is_pct_val = 1.0 - payload["oos_pct"]

                        time_config.train_days = int(100 * is_pct_val)
                        time_config.test_days = int(100 * oos_pct_val)
                    # else:
                    #     # If only dates change, recalculate days based on existing proportions
                    #     if time_config.train_days + time_config.test_days > 0:
                    #         total_split_days = time_config.train_days + time_config.test_days
                    #         is_pct_ratio = time_config.train_days / total_split_days
                    #         oos_pct_ratio = time_config.test_days / total_split_days
                    #         time_config.train_days = int(total_days * is_pct_ratio)
                    #         time_config.test_days = int(total_days * oos_pct_ratio)
                if "start_date" in payload:
                    time_config.start_date = datetime.strptime(
                        payload["start_date"], "%Y-%m-%d"
                    ).date()
                if "end_date" in payload:
                    time_config.end_date = datetime.strptime(
                        payload["end_date"], "%Y-%m-%d"
                    ).date()
                if "pred_horizon" in payload:
                    time_config.prediction_horizon = payload["pred_horizon"]

        # Update RecipeModelConfig if models_to_run is provided
        if "models_to_run" in payload:
            # First, validate that all models exist
            model_names = payload.get("models_to_run", ["xgboost"])

            models = []
            for model_name in model_names:
                model_result = await db.execute(
                    select(Model).where(Model.name == model_name)
                )
                model = model_result.scalar_one_or_none()
                if not model:
                    # If model not in DB, create it from AVAILABLE_MODELS config
                    cfg = AVAILABLE_MODELS.get(model_name)
                    if cfg:
                        model = Model(
                            name=model_name,
                            type=cfg.get("type"),
                            description=cfg.get("description"),
                            default_parameters=cfg.get("default_parameters", {}),
                            parameter_ranges=cfg.get("parameter_ranges", {}),
                        )
                        db.add(model)
                        await db.flush()  # Ensure model gets an ID before use
                    else:
                        # If model is not in config, it's an invalid model name
                        logger.error(
                            "Model not found in configuration",
                            extra={
                                "recipe_id": recipe_id,
                                "user_id": user_id,
                                "missing_model": model_name,
                            },
                        )
                        return create_error_response(
                            status_code=400, message=f"Model not found: {model_name}"
                        )
                models.append(model)

            models_by_name = {model.name: model for model in models}

            # Get existing model configs for parameter preservation
            configs_query = (
                select(RecipeModelConfig, Model)
                .join(Model)
                .where(RecipeModelConfig.recipe_id == recipe.id)
                .order_by(RecipeModelConfig.created_at.asc())
            )
            existing_configs_result = await db.execute(configs_query)
            existing_configs = {
                model.name: config for config, model in existing_configs_result.all()
            }
            # remove any configs no longer selected
            selected_model_ids = [models_by_name[name].id for name in model_names]
            await db.execute(
                delete(RecipeModelConfig).where(
                    RecipeModelConfig.recipe_id == recipe.id,
                    RecipeModelConfig.model_id.notin_(selected_model_ids),
                )
            )
            # Initialize hyperparameters dictionary
            model_hyperparams = {}
            # Handle hyperparameters for each model
            for model_name in model_names:
                if (
                        "hyperparams" in payload
                        and payload["hyperparams"]
                        and model_name in payload["hyperparams"]
                ):
                    # Use new parameters from payload if provided
                    model_hyperparams[model_name] = payload["hyperparams"][model_name]
                elif model_name in existing_configs:
                    # Keep existing parameters for models that aren't being updated
                    model_hyperparams[model_name] = existing_configs[
                        model_name
                    ].parameters.get("hyperparams", {})
                else:
                    # Use default parameters for new models
                    model_hyperparams[model_name] = EXPECTED_HYPERPARAMS.get(
                        model_name, {}
                    )

            # Validate all hyperparameters
            valid, validation_message, model_parameter = validate_hyperparams(
                model_names, model_hyperparams
            )
            if not valid:
                logger.error(
                    "Invalid hyperparameters",
                    extra={
                        "recipe_id": recipe_id,
                        "user_id": user_id,
                        "validation_message": validation_message,
                    },
                )
                return create_error_response(
                    status_code=400, message=validation_message
                )

            # Delete existing model configs
            for model_name in model_names:
                model = models_by_name[model_name]

                # Look up existing config for this model
                existing_config = next(
                    (
                        config
                        for config, m in existing_configs_result.all()
                        if m.name == model_name
                    ),
                    None,
                )
                existing_params = existing_config.parameters if existing_config else {}

                # Prepare new parameters dict, merging with existing ones
                new_parameters = {
                    "hyperparams": model_parameter[
                        model_name
                    ],  # Required/validated input
                    "prob_threshold": payload.get(
                        "prob_threshold", existing_params.get("prob_threshold", 0.5)
                    ),
                    "enable_pca": payload.get(
                        "enable_pca", existing_params.get("enable_pca", "N")
                    ),
                    "pca_variance": payload.get(
                        "pca_variance", existing_params.get("pca_variance", 0.8)
                    ),
                    "pca_method": payload.get(
                        "pca_type", existing_params.get("pca_method", "linear")
                    ),
                }

                # PCA-specific fields (outside of parameters JSON)
                pca_enabled = (
                        payload.get(
                            "enable_pca",
                            existing_config.pca_enabled if existing_config else "N",
                        )
                        == "Y"
                )
                pca_variance = (
                    payload.get(
                        "pca_variance",
                        (
                            existing_config.pca_varience_threshold
                            if existing_config
                            else 0.8
                        ),
                    )
                    if pca_enabled
                    else None
                )
                pca_method = (
                    payload.get(
                        "pca_type",
                        existing_config.pca_method if existing_config else "linear",
                    )
                    if pca_enabled
                    else None
                )

                if existing_config:
                    # ✅ Update existing config
                    existing_config.parameters = new_parameters
                    existing_config.pca_enabled = pca_enabled
                    existing_config.pca_varience_threshold = pca_variance
                    existing_config.pca_method = pca_method
                else:
                    # ✅ Create new config
                    new_model_config = RecipeModelConfig(
                        recipe_id=recipe.id,
                        model_id=model.id,
                        parameters=new_parameters,
                        pca_enabled=pca_enabled,
                        pca_varience_threshold=pca_variance,
                        pca_method=pca_method,
                    )
                    db.add(new_model_config)

            # ✅ Save all changes
            await db.flush()

        # Handle hyperparameters-only updates
        elif "hyperparams" in payload:

            set_recipe_state(
                recipe_id,
                "validating",
                {"message": "Validating hyperparameters", "timestamp": datetime.utcnow().isoformat()}
            )
            configs_query = (
                select(RecipeModelConfig, Model)
                .join(Model)
                .where(RecipeModelConfig.recipe_id == recipe.id)
                .order_by(RecipeModelConfig.created_at.asc())
            )
            existing_configs_result = await db.execute(configs_query)
            existing_configs_list = existing_configs_result.all()

            if not existing_configs_list:
                logger.error(
                    "No existing model configs found for hyperparameter update",
                    extra={"recipe_id": recipe_id, "user_id": user_id},
                )
                return create_error_response(
                    status_code=400,
                    message="No existing models found to update hyperparameters for",
                )

            # Extract model names and validate hyperparameters
            model_names = [model.name for _, model in existing_configs_list]

            # Initialize hyperparameters dictionary
            model_hyperparams = {}
            for config, model in existing_configs_list:
                model_name = model.name
                # Start with existing parameters
                existing_hyperparams = config.parameters.get("hyperparams", {})

                if model_name in payload["hyperparams"]:
                    # Merge existing with new parameters (new parameters override existing)
                    merged_hyperparams = existing_hyperparams.copy()
                    merged_hyperparams.update(payload["hyperparams"][model_name])
                    model_hyperparams[model_name] = merged_hyperparams
                else:
                    # Keep existing parameters if no updates provided
                    model_hyperparams[model_name] = existing_hyperparams

            # Validate all hyperparameters
            valid, validation_message, model_parameter = validate_hyperparams(
                model_names, model_hyperparams
            )
            if not valid:
                logger.error(
                    "Invalid hyperparameters",
                    extra={
                        "recipe_id": recipe_id,
                        "user_id": user_id,
                        "validation_message": validation_message,
                    },
                )
                return create_error_response(
                    status_code=400, message=validation_message
                )

            # Delete existing model configs
            try:
                await db.execute(
                    delete(RecipeModelConfig).where(
                        RecipeModelConfig.recipe_id == recipe.id
                    )
                )

                # Re-create model configs with updated hyperparameters
                for config, model in existing_configs_list:
                    model_name = model.name
                    existing_params = config.parameters.copy()

                    # Update hyperparams in the parameters dict
                    existing_params["hyperparams"] = model_parameter[model_name]

                    # Create new model config with updated parameters
                    new_model_config = RecipeModelConfig(
                        recipe_id=recipe.id,
                        model_id=model.id,
                        parameters=existing_params,
                        pca_enabled=config.pca_enabled,
                        pca_varience_threshold=config.pca_varience_threshold,
                        pca_method=config.pca_method,
                    )
                    db.add(new_model_config)

                # Save all changes
                await db.flush()
                logger.debug(
                    "Hyperparameters updated successfully",
                    extra={"recipe_id": recipe_id, "user_id": user_id},
                )
            except Exception as e:
                await db.rollback()
                logger.error(
                    "Error updating hyperparameters",
                    extra={
                        "recipe_id": recipe_id,
                        "user_id": user_id,
                        "error": str(e),
                    },
                )
                return create_error_response(
                    status_code=500, message="Error updating hyperparameters"
                )

        # Update recipe fields
        for field, value in payload.items():
            if field not in [
                "results",
                "time_config_id",
                "feature_configs",
                "model_configs",
                "indicators",
                "tickers",
            ] and hasattr(recipe, field):
                setattr(recipe, field, value)

        # Handle tickers update (maps to stock_list)
        if "tickers" in payload:
            recipe.stock_list = payload["tickers"]

        # Handle indicators update (features)
        if "indicators" in payload:
            # Get or create feature config
            feature_config_query = select(RecipeFeatureConfig).where(
                RecipeFeatureConfig.recipe_id == recipe.id
            )
            feature_config_result = await db.execute(feature_config_query)
            feature_config = feature_config_result.scalar_one_or_none()

            if feature_config:
                feature_config.selected_features = payload.get("indicators")
                if "aggregation_method" in payload:
                    feature_config.agg_method = payload.get("aggregation_method")
                if "indicator_comp" in payload:
                    feature_config.indicator_comp = payload.get("indicator_comp")
            else:
                new_feature_config = RecipeFeatureConfig(
                    recipe_id=recipe.id,
                    selected_features=payload.get("indicators"),
                    agg_method=payload.get("aggregation_method"),
                    indicator_comp=payload.get("indicator_comp"),
                )
                db.add(new_feature_config)
                await db.flush()

        # Update last edited timestamp
        recipe.last_edited_at = datetime.utcnow()

        # If only name is being updated, create history snapshot and commit
        if set(payload.keys()) == {'name'}:
            # Create history snapshot for name update BEFORE committing
            try:
                history_service = RecipeHistoryService(db)
                history_id = await history_service.create_recipe_snapshot(
                    recipe_id=recipe.id,
                    change_type="update",
                    change_description=f"Recipe name updated to '{recipe.name}'",
                    created_by=str(current_user.id)
                )
                logger.info(
                    "Created recipe history snapshot for name update",
                    extra={
                        "recipe_id": recipe.id,
                        "history_id": history_id,
                        "user_id": str(current_user.id)
                    }
                )
            except Exception as history_error:
                logger.error(
                    "Failed to create recipe history snapshot for name update",
                    extra={
                        "recipe_id": recipe.id,
                        "user_id": str(current_user.id),
                        "error": str(history_error)
                    }
                )

            await db.commit()
            return {
                "status": "success",
                "message": "Recipe name updated successfully",
                "data": {
                    "id": str(recipe.id),
                    "name": recipe.name,
                    "last_edited_at": recipe.last_edited_at.isoformat(),
                },
            }

        # Prepare to run models if necessary fields were updated
        model_related_fields = {
            "start_date",
            "end_date",
            "pred_horizon",
            "in_sample",
            "out_of_sample",
            "models_to_run",
            "selected_features",
            "indicators",
            "tickers",
            "norm_method",
            "enable_pca",
            "pca_variance",
            "pca_type",
            "feature_importance_switch",
            "hyperparams",
            "split_type",
            "is_pct",
            "oos_pct",
        }

        backtest_only_fields = {
            "backtest_type",
            "strategy_type",
            "annual_risk_free_rate",
            "initial_investment",
            "prob_threshold",
            "trading_fee",
        }
        # Check if only backtest-related fields are being updated
        updated_fields = set(payload.keys())
        needs_full_model_run = bool(updated_fields & model_related_fields)
        needs_backtest_only = (
                bool(updated_fields & backtest_only_fields) and not needs_full_model_run
        )
        logger.info(f"UPDATE ANALYSIS: Fields being updated: {updated_fields}")
        logger.info(
            f"UPDATE ANALYSIS: Model-related fields detected: {updated_fields & model_related_fields}"
        )
        logger.info(
            f"UPDATE ANALYSIS: Backtest-only fields detected: {updated_fields & backtest_only_fields}"
        )
        logger.info(f"UPDATE ANALYSIS: Needs full model run: {needs_full_model_run}")
        logger.info(f"UPDATE ANALYSIS: Needs backtest only: {needs_backtest_only}")

        if needs_full_model_run:
            logger.info(
                "UPDATE STRATEGY: Will use NEW prediction data from model training"
            )
        elif needs_backtest_only:
            logger.info(
                "UPDATE STRATEGY: Will use EXISTING prediction data from recipe"
            )
        else:
            logger.info(
                "UPDATE STRATEGY: No model or backtest fields detected, will use existing data"
            )

        if needs_backtest_only:
            try:
                # Delete existing backtest results
                await db.execute(delete(BacktestResult).where(BacktestResult.recipe_id == recipe.id))
                # Convert stored predictions to DataFrames
                is_wf_pred_bt = pd.DataFrame(recipe.is_wf_pred_bt)
                oos_wf_pred_bt = pd.DataFrame(recipe.os_wf_pred_bt)  # Fixed attribute name

                # Log parameters for debugging
                logger.debug("Starting backtest with parameters:")
                logger.debug(f"is_wf_pred shape: {is_wf_pred_bt.shape}")
                logger.debug(f"oos_wf_pred shape: {oos_wf_pred_bt.shape}")
                logger.debug(f"pred_horizon: {recipe.time_config.prediction_horizon}")
                logger.debug(f"backtest_type: {payload.get('backtest_type', 'fixed')}")

                # Import backtest function here to avoid naming conflicts
                from ...main_tool.utils.backtest import backtest

                # Get existing model configs to use their values
                existing_model_configs = await db.execute(
                    select(RecipeModelConfig).where(
                        RecipeModelConfig.recipe_id == recipe.id
                    )
                )
                existing_model_configs = {
                    config.model_id: config
                    for config in existing_model_configs.scalars().all()
                }

                # Get existing backtest results for trading parameters
                existing_backtest = await db.execute(
                    select(BacktestResult)
                    .where(BacktestResult.recipe_id == recipe.id)
                    .order_by(BacktestResult.run_at.desc())
                    .limit(1)
                )
                existing_backtest = existing_backtest.scalar_one_or_none()

                # Helper function to safely get trading parameters from existing backtest
                def get_existing_trading_param(param_name, default_value):
                    if not existing_backtest or not existing_backtest.trading_parameters:
                        return default_value

                    trading_params = existing_backtest.trading_parameters

                    # If it's a string (S3 URL), we can't access it directly, use default
                    if isinstance(trading_params, str):
                        return default_value

                    # If it's a dict, get the parameter
                    if isinstance(trading_params, dict):
                        return trading_params.get(param_name, default_value)

                    return default_value

                # Use existing values if not provided in payload
                initial_investment = payload.get(
                    "initial_investment",
                    existing_backtest.initial_investment if existing_backtest else 1000,
                )
                trading_fee = payload.get(
                    "trading_fee",
                    existing_backtest.trading_fee if existing_backtest else 0.0,
                )
                prob_threshold = payload.get(
                    "prob_threshold",
                    get_existing_trading_param("prob_threshold", 0.5),
                )
                backtest_type = payload.get(
                    "backtest_type",
                    existing_backtest.backtest_type if existing_backtest else "fixed",
                )
                strategy_type = payload.get(
                    "strategy_type",
                    existing_backtest.strategy_type if existing_backtest else "Long",
                )
                annual_risk_free_rate = payload.get(
                    "annual_risk_free_rate",
                    (
                        existing_backtest.annual_risk_free_rate
                        if existing_backtest
                        else 0.0
                    ),
                )
                # Run classify_predictions with all three required arguments
                is_wf_pred_bt, oos_wf_pred_bt = classify_predictions(
                    is_wf_pred_bt, oos_wf_pred_bt, prob_threshold
                )
                # Run backtest with existing values

                set_recipe_state(
                    recipe_id,
                    "backtesting",
                    {"message": "Backtesting recipe", "timestamp": datetime.utcnow().isoformat(),"progress":"20%"}
                )

                results = backtest(
                    is_wf_pred=is_wf_pred_bt,
                    oos_wf_pred=oos_wf_pred_bt,
                    initial_investment=initial_investment,
                    pred_horizon=recipe.time_config.prediction_horizon,
                    trading_fee=trading_fee,
                    backtest_type=backtest_type,
                    annual_risk_free_rate=annual_risk_free_rate,
                )
                set_recipe_state(
                    recipe_id,
                    "processing",
                    {"message": "Processing backtest results", "timestamp": datetime.utcnow().isoformat()}
                )
                # Unpack results tuple - backtest only returns is_backtest_df and oos_backtest_df
                is_wf_pred_bt, oos_wf_pred_bt = results

                # Process results similar to create recipe
                stocks_results = {}

                # Get tickers and models from recipe configs
                model_configs = await db.execute(
                    select(RecipeModelConfig, Model)
                    .join(Model, RecipeModelConfig.model_id == Model.id)
                    .where(RecipeModelConfig.recipe_id == recipe.id)
                    .order_by(RecipeModelConfig.created_at.asc())
                )
                model_configs = model_configs.all()
                models_to_run = [model.name for _, model in model_configs]

                tickers = recipe.stock_list if recipe.stock_list else []
                for ticker in tickers:
                    if ticker not in stocks_results:
                        stocks_results[ticker] = {"models": {}}

                    ticker_is_wf = is_wf_pred_bt[is_wf_pred_bt["Ticker"] == ticker]
                    ticker_oos_wf = oos_wf_pred_bt[oos_wf_pred_bt["Ticker"] == ticker]

                    # Skip if no results for this ticker
                    if ticker_is_wf.empty or ticker_oos_wf.empty:
                        logger.warning(f"No results found for ticker {ticker}")
                        continue

                    for model in models_to_run:
                        if model not in stocks_results[ticker]["models"]:
                            stocks_results[ticker]["models"][model] = {}

                        # Use correct filtering
                        model_is_wf_pred_bt = ticker_is_wf[
                            ticker_is_wf["Model"] == model
                            ]
                        model_oos_wf_pred_bt = ticker_oos_wf[
                            ticker_oos_wf["Model"] == model
                            ]
                        model_oos_wf_pred_bt = model_oos_wf_pred_bt.iloc[:-1]

                        # Skip if no results for this model
                        if model_is_wf_pred_bt.empty or model_oos_wf_pred_bt.empty:
                            logger.warning(
                                f"No results found for model {model} on ticker {ticker}"
                            )
                            continue

                        model_oos_wf_pred_bt = model_oos_wf_pred_bt.iloc[:-1]

                        # Calculate metrics with error handling
                        is_accuracy = (
                            float(
                                model_is_wf_pred_bt["Accuracy_All_IS"].unique()[
                                    0
                                ]
                            )
                            if not model_is_wf_pred_bt.empty
                               and len(
                                model_is_wf_pred_bt["Accuracy_All_IS"].unique()
                            )
                               > 0
                            else 0.0
                        )
                        oos_accuracy = (
                            float(
                                model_oos_wf_pred_bt[
                                    "Accuracy_All_OOS"
                                ].unique()[0]
                            )
                            if not model_oos_wf_pred_bt.empty
                               and len(
                                model_oos_wf_pred_bt[
                                    "Accuracy_All_OOS"
                                ].unique()
                            )
                               > 0
                            else 0.0
                        )
                        
                        # Extract all metrics for overfitting status determination
                        is_recall = (
                            float(
                                model_is_wf_pred_bt["Recall_All_IS"].unique()[0]
                            )
                            if not model_is_wf_pred_bt.empty
                               and len(
                                model_is_wf_pred_bt["Recall_All_IS"].unique()
                            )
                               > 0
                            else 0.0
                        )
                        oos_recall = (
                            float(
                                model_oos_wf_pred_bt["Recall_All_OOS"].unique()[0]
                            )
                            if not model_oos_wf_pred_bt.empty
                               and len(
                                model_oos_wf_pred_bt["Recall_All_OOS"].unique()
                            )
                               > 0
                            else 0.0
                        )
                        is_precision = (
                            float(
                                model_is_wf_pred_bt["Precision_All_IS"].unique()[0]
                            )
                            if not model_is_wf_pred_bt.empty
                               and len(
                                model_is_wf_pred_bt["Precision_All_IS"].unique()
                            )
                               > 0
                            else 0.0
                        )
                        oos_precision = (
                            float(
                                model_oos_wf_pred_bt["Precision_All_OOS"].unique()[0]
                            )
                            if not model_oos_wf_pred_bt.empty
                               and len(
                                model_oos_wf_pred_bt["Precision_All_OOS"].unique()
                            )
                               > 0
                            else 0.0
                        )
                        is_f1 = (
                            float(
                                model_is_wf_pred_bt["F1 Score_All_IS"].unique()[0]
                            )
                            if not model_is_wf_pred_bt.empty
                               and len(
                                model_is_wf_pred_bt["F1 Score_All_IS"].unique()
                            )
                               > 0
                            else 0.0
                        )
                        oos_f1 = (
                            float(
                                model_oos_wf_pred_bt["F1 Score_All_OOS"].unique()[0]
                            )
                            if not model_oos_wf_pred_bt.empty
                               and len(
                                model_oos_wf_pred_bt["F1 Score_All_OOS"].unique()
                            )
                               > 0
                            else 0.0
                        )
                        is_auc = (
                            float(
                                model_is_wf_pred_bt["AUC-ROC_All_IS"].unique()[0]
                            )
                            if not model_is_wf_pred_bt.empty
                               and len(
                                model_is_wf_pred_bt["AUC-ROC_All_IS"].unique()
                            )
                               > 0
                            else 0.0
                        )
                        oos_auc = (
                            float(
                                model_oos_wf_pred_bt["AUC-ROC_All_OOS"].unique()[0]
                            )
                            if not model_oos_wf_pred_bt.empty
                               and len(
                                model_oos_wf_pred_bt["AUC-ROC_All_OOS"].unique()
                            )
                               > 0
                            else 0.0
                        )
                        
                        # Determine overfitting status using all metrics
                        severe_status = determine_model_fit_status(
                            is_accuracy, oos_accuracy,
                            is_recall, oos_recall,
                            is_precision, oos_precision,
                            is_f1, oos_f1,
                            is_auc, oos_auc
                        )
                        
                        stocks_results[ticker]["models"][model]["metrics"] = {
                            "in_sample": {
                                "accuracy": is_accuracy,
                                "recall": (
                                    float(
                                        model_is_wf_pred_bt["Recall_All_IS"].unique()[0]
                                    )
                                    if not model_is_wf_pred_bt.empty
                                       and len(
                                        model_is_wf_pred_bt["Recall_All_IS"].unique()
                                    )
                                       > 0
                                    else 0.0
                                ),
                                "f1_score": (
                                    float(
                                        model_is_wf_pred_bt["F1 Score_All_IS"].unique()[
                                            0
                                        ]
                                    )
                                    if not model_is_wf_pred_bt.empty
                                       and len(
                                        model_is_wf_pred_bt["F1 Score_All_IS"].unique()
                                    )
                                       > 0
                                    else 0.0
                                ),
                                "auc_roc": (
                                    float(
                                        model_is_wf_pred_bt["AUC-ROC_All_IS"].unique()[
                                            0
                                        ]
                                    )
                                    if not model_is_wf_pred_bt.empty
                                       and len(
                                        model_is_wf_pred_bt["AUC-ROC_All_IS"].unique()
                                    )
                                       > 0
                                    else 0.0
                                ),
                                "precision": (
                                    float(
                                        model_is_wf_pred_bt[
                                            "Precision_All_IS"
                                        ].unique()[0]
                                    )
                                    if not model_is_wf_pred_bt.empty
                                       and len(
                                        model_is_wf_pred_bt["Precision_All_IS"].unique()
                                    )
                                       > 0
                                    else 0.0
                                ),
                            },
                            "out_of_sample": {
                                "accuracy": oos_accuracy,
                                "recall": (
                                    float(
                                        model_oos_wf_pred_bt["Recall_All_OOS"].unique()[
                                            0
                                        ]
                                    )
                                    if not model_oos_wf_pred_bt.empty
                                       and len(
                                        model_oos_wf_pred_bt["Recall_All_OOS"].unique()
                                    )
                                       > 0
                                    else 0.0
                                ),
                                "f1_score": (
                                    float(
                                        model_oos_wf_pred_bt[
                                            "F1 Score_All_OOS"
                                        ].unique()[0]
                                    )
                                    if not model_oos_wf_pred_bt.empty
                                       and len(
                                        model_oos_wf_pred_bt[
                                            "F1 Score_All_OOS"
                                        ].unique()
                                    )
                                       > 0
                                    else 0.0
                                ),
                                "auc_roc": (
                                    float(
                                        model_oos_wf_pred_bt[
                                            "AUC-ROC_All_OOS"
                                        ].unique()[0]
                                    )
                                    if not model_oos_wf_pred_bt.empty
                                       and len(
                                        model_oos_wf_pred_bt["AUC-ROC_All_OOS"].unique()
                                    )
                                       > 0
                                    else 0.0
                                ),
                                "precision": (
                                    float(
                                        model_oos_wf_pred_bt[
                                            "Precision_All_OOS"
                                        ].unique()[0]
                                    )
                                    if not model_oos_wf_pred_bt.empty
                                       and len(
                                        model_oos_wf_pred_bt[
                                            "Precision_All_OOS"
                                        ].unique()
                                    )
                                       > 0
                                    else 0.0
                                ),
                            },
                            "severe_status": severe_status,
                        }

                        stocks_results[ticker]["models"][model]["activity"] = {
                            "granularity": granularity,
                            "buy_and_hold": {
                                "buy_days": (
                                    int(model_oos_wf_pred_bt["Total_Days"].iloc[-1])
                                    if not pd.isna(
                                        model_oos_wf_pred_bt["Total_Days"].iloc[-1]
                                    )
                                    else 0
                                ),
                                "sell_days": 0,
                                "dollars_risked": (
                                    float(int(model_oos_wf_pred_bt["Total_Days"].iloc[-1]) * initial_investment)
                                    if not pd.isna(
                                        model_oos_wf_pred_bt["Total_Days"].iloc[-1]
                                    )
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
                                        * recipe.time_config.prediction_horizon
                                    )
                                    if not pd.isna(
                                        model_oos_wf_pred_bt["Model_Traded_Days"].iloc[
                                            -1
                                        ]
                                    )
                                    else 0
                                ),
                                "sell_days": (
                                    int(
                                        model_oos_wf_pred_bt[
                                            model_oos_wf_pred_bt["Prediction"] == 0
                                            ]["Date"].count()
                                        * recipe.time_config.prediction_horizon
                                    )
                                    if not pd.isna(
                                        model_oos_wf_pred_bt[
                                            "Model_Do_Nothing_Days"
                                        ].iloc[-1]
                                    )
                                    else 0
                                ),
                                "dollars_risked": (
                                    float(int(
                                        model_oos_wf_pred_bt[
                                            model_oos_wf_pred_bt["Prediction"] == 1
                                            ]["Date"].count()
                                        * recipe.time_config.prediction_horizon) * initial_investment)
                                    
                                    if not pd.isna(
                                        model_oos_wf_pred_bt["Model_Traded_Days"].iloc[
                                            -1
                                        ]
                                    )
                                    else 0
                                ),
                                "buy_activity": (
                                    float(
                                        model_oos_wf_pred_bt["Model_Traded_Days"].iloc[
                                            -1
                                        ]
                                        / model_oos_wf_pred_bt["Total_Days"].iloc[-1]
                                        * 100
                                    )
                                    if not pd.isna(
                                        model_oos_wf_pred_bt[
                                            "Model_Active_Trading_Days"
                                        ].iloc[-1]
                                    )
                                    else 0
                                ),
                            },
                        }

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
                                        float(
                                            model_oos_wf_pred_bt["BH_Value"].iloc[-1]
                                            / 1
                                        )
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
                                        if not pd.isna(
                                            model_oos_wf_pred_bt["BH_MDD"].iloc[-1]
                                        )
                                        else 0
                                    ),
                                    "compounded_annual_growth_rate": (
                                        (lambda end_value, years: 
                                            round(((end_value - initial_investment) / initial_investment)*100, 2)
                                            if backtest_type.upper() == "COMPOUNDED" and end_value > 0
                                            else round((end_value / initial_investment)*100, 2)
                                            if backtest_type.upper() == "FIXED" and initial_investment > 0 and years > 0
                                            else 0
                                        )(
                                            float(model_oos_wf_pred_bt["BH_Value"].iloc[-1]) if not pd.isna(model_oos_wf_pred_bt["BH_Value"].iloc[-1]) else 0,
                                            years
                                        ) if len(model_oos_wf_pred_bt) > 1 and initial_investment > 0 else 0
                                    ),
                                    "annual_return": (
                                        (lambda end_value, years: 
                                            round((((1 + ((end_value - initial_investment) / initial_investment))**(1 / years) - 1)*100), 1)
                                            if backtest_type.upper() == "COMPOUNDED" and end_value > 0 and years > 0
                                            else round((((1 + (end_value / initial_investment))**(1 / years) - 1)*100), 1)
                                            if backtest_type.upper() == "FIXED" and initial_investment > 0 and years > 0
                                            else 0.0
                                        )(
                                            float(model_oos_wf_pred_bt["BH_Value"].iloc[-1]) if not pd.isna(model_oos_wf_pred_bt["BH_Value"].iloc[-1]) else 0,
                                            years
                                        ) if len(model_oos_wf_pred_bt) > 1 and initial_investment > 0 else 0
                                    ),      
                                },
                                "model": {
                                    "ending_value": (
                                        float(
                                            model_oos_wf_pred_bt["Model_Value"].iloc[-1]
                                        )
                                        if not pd.isna(
                                            model_oos_wf_pred_bt["Model_Value"].iloc[-1]
                                        )
                                        else 0
                                    ),
                                    "activity_adjusted_value": (
                                        float(
                                            model_oos_wf_pred_bt["Model_Value"].iloc[-1]
                                            / (
                                                    model_oos_wf_pred_bt[
                                                        "Model_Traded_Days"
                                                    ].iloc[-1]
                                                    / model_oos_wf_pred_bt[
                                                        "Total_Days"
                                                    ].iloc[-1]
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
                                        float(
                                            model_oos_wf_pred_bt["Model_MDD"].iloc[-1]
                                        )
                                        if not pd.isna(
                                            model_oos_wf_pred_bt["Model_MDD"].iloc[-1]
                                        )
                                        else 0
                                    ),
                                    "compounded_annual_growth_rate": (
                                        (lambda end_value, years: 
                                            round(((end_value - initial_investment) / initial_investment)*100, 2)
                                            if backtest_type.upper() == "COMPOUNDED" and end_value > 0
                                            else round((end_value / initial_investment)*100, 2)
                                            if backtest_type.upper() == "FIXED" and initial_investment > 0 and years > 0
                                            else 0
                                        )(
                                            float(model_oos_wf_pred_bt["Model_Value"].iloc[-1]) if not pd.isna(model_oos_wf_pred_bt["Model_Value"].iloc[-1]) else 0,
                                            years
                                        ) if len(model_oos_wf_pred_bt) > 1 and initial_investment > 0 else 0
                                    ),
                                    "annual_return": (
                                        (lambda end_value, years: 
                                            round((((1 + ((end_value - initial_investment) / initial_investment))**(1 / years) - 1)*100), 1)
                                            if backtest_type.upper() == "COMPOUNDED" and end_value > 0 and years > 0
                                            else round((((1 + (end_value / initial_investment))**(1 / years) - 1)*100), 1)
                                            if backtest_type.upper() == "FIXED" and initial_investment > 0 and years > 0
                                            else 0.0
                                        )(
                                            float(model_oos_wf_pred_bt["Model_Value"].iloc[-1]) if not pd.isna(model_oos_wf_pred_bt["Model_Value"].iloc[-1]) else 0,
                                            years
                                        ) if len(model_oos_wf_pred_bt) > 1 and initial_investment > 0 else 0
                                    ),
                                },
                            },
                            "chart_data": {
                                "dates": pd.to_datetime(model_oos_wf_pred_bt["Date"])
                                .dt.strftime("%Y-%m-%d")
                                .tolist(),
                                "buy_and_hold": {
                                    "name": "Buy and Hold",
                                    "values": model_oos_wf_pred_bt["BH_Value"]
                                    .fillna(0)
                                    .astype(float)
                                    .tolist(),
                                },
                                "model": {
                                    "name": model,
                                    "values": model_oos_wf_pred_bt["Model_Value"]
                                    .fillna(0)
                                    .astype(float)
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

                # Calculate summary like in create_recipe
                final_data = restructure_stocks_results(stocks_results)
                summary = restructure_summary_results(stocks_results)

                is_wf_pred_bt = is_wf_pred_bt.replace(
                    [float("inf"), float("-inf")], None
                )
                oos_wf_pred_bt = oos_wf_pred_bt.replace(
                    [float("inf"), float("-inf")], None
                )

                # First convert DataFrames to dictionaries with safe values
                is_wf_pred_bt_dict = dataframe_to_dict_safe(is_wf_pred_bt)
                oos_wf_pred_bt_dict = dataframe_to_dict_safe(oos_wf_pred_bt)

                # Then clean any remaining NaN values in the nested dictionaries
                is_wf_pred_bt_clean = clean_json_data(is_wf_pred_bt_dict)
                oos_wf_pred_bt_clean = clean_json_data(oos_wf_pred_bt_dict)
                # Create new backtest result with summary
                try:
                    set_recipe_state(
                        recipe_id,
                        "saving_result",
                        {"message": "Saving result to Cloud", "timestamp": datetime.utcnow().isoformat(), "progress":"90%"}
                    )

                    new_backtest = BacktestResult(
                        recipe_id=recipe.id,
                        run_at=datetime.utcnow(),
                        metrics=final_data['metrics'],
                        activity=final_data['activity'],
                        equity_curve=final_data['equity_curve'],
                        return_scatter=final_data['return_scatter'],
                        binned_return=final_data['binned_return'],
                        summary=summary['summary'],
                        trading_parameters={
                            "initial_investment": initial_investment,
                            "prob_threshold": prob_threshold,
                            "trading_fee": trading_fee,
                            "backtest_type": backtest_type,
                            "strategy_type": strategy_type
                        },
                        backtest_type=backtest_type.upper(),
                        initial_investment=initial_investment,
                        trading_fee=trading_fee,
                        annual_risk_free_rate=annual_risk_free_rate,
                        strategy_type=strategy_type.upper(),
                        total_runtime=0.0
                    )

                    db.add(new_backtest)
                    await db.commit()
                    await db.refresh(new_backtest)

                except SQLAlchemyError as db_error:
                    await db.rollback()
                    user_friendly_message = get_user_friendly_db_error(db_error)
                    logger.error(
                        "Error creating backtest result",
                        extra={
                            "recipe_id": recipe_id,
                            "user_id": user_id,
                            "error": str(db_error),
                        },
                    )
                    return create_error_response(
                        status_code=400, message=user_friendly_message
                    )

                # Fetch all required data for response
                query = (
                    select(Recipe)
                    .where(Recipe.id == recipe_id)
                    .options(
                        selectinload(Recipe.time_config),
                        selectinload(Recipe.feature_configs),
                    )
                )
                result = await db.execute(query)
                recipe = result.scalar_one_or_none()

                # Fetch model configs separately
                model_configs_query = (
                    select(RecipeModelConfig, Model)
                    .join(Model)
                    .where(RecipeModelConfig.recipe_id == recipe_id)
                    .order_by(RecipeModelConfig.created_at.asc())
                )
                model_configs_result = await db.execute(model_configs_query)
                model_configs = model_configs_result.all()

                # Fetch feature configs
                feature_configs_query = select(RecipeFeatureConfig).where(
                    RecipeFeatureConfig.recipe_id == recipe_id
                )
                feature_configs_result = await db.execute(feature_configs_query)
                feature_configs = feature_configs_result.scalars().all()

                # Construct the response
                response_data = {
                    "recipe": {
                        "id": str(recipe.id),
                        "name": recipe.name,
                        "description": recipe.description,
                        "stock_list": recipe.stock_list,
                        "created_by": recipe.created_by,
                        "status": "modified",
                        "normalization": recipe.normalization,
                        "created_at": recipe.created_at.isoformat(),
                        "last_edited_at": recipe.last_edited_at.isoformat(),
                    },
                    "backtest_result": {
                        "metrics": (
                            new_backtest.metrics
                            if new_backtest and new_backtest.metrics
                            else {}
                        ),
                        "summary": (
                            new_backtest.summary
                            if new_backtest and new_backtest.summary
                            else {}
                        ),
                        "equity_curve": (
                            new_backtest.equity_curve
                            if new_backtest and new_backtest.equity_curve
                            else {}
                        ),
                        "return_scatter": (
                            new_backtest.return_scatter
                            if new_backtest and new_backtest.return_scatter
                            else {}
                        ),
                        "binned_return": (
                            new_backtest.binned_return
                            if new_backtest and new_backtest.binned_return
                            else {}
                        ),
                        "activity": (
                            new_backtest.activity
                            if new_backtest and new_backtest.activity
                            else {}
                        ),
                        "backtest_type": (
                            new_backtest.backtest_type
                            if new_backtest and new_backtest.backtest_type
                            else {}
                        ),
                        "strategy_type": (
                            new_backtest.strategy_type
                            if new_backtest and new_backtest.strategy_type
                            else {}
                        ),
                        "feature_importance": (
                            new_backtest.feature_importance
                            if new_backtest
                               and hasattr(new_backtest, "feature_importance")
                            else {}
                        ),
                        "total_runtime": (
                            new_backtest.total_runtime if new_backtest else None
                        ),
                        "trading_parameters": (
                            new_backtest.trading_parameters
                            if new_backtest and new_backtest.trading_parameters
                            else {}
                        ),
                        "initial_investment": (
                            new_backtest.initial_investment
                            if new_backtest and new_backtest.initial_investment
                            else None
                        ),
                        "trading_fee": (
                            new_backtest.trading_fee
                            if new_backtest and new_backtest.trading_fee
                            else None
                        ),
                    },
                    "feature_configs": [
                        {
                            "selected_features": feature_config.selected_features,
                        }
                        for feature_config in feature_configs
                    ],
                    "time_config": (
                        {
                            "start_date": recipe.time_config.start_date.isoformat(),
                            "end_date": recipe.time_config.end_date.isoformat(),
                            "prediction_horizon": recipe.time_config.prediction_horizon,
                            "train_days": recipe.time_config.train_days,
                            "test_days": recipe.time_config.test_days,
                            "validation_type": recipe.time_config.validation_type,
                        }
                        if recipe.time_config
                        else None
                    ),
                }
                hyperparameters = {}
                for model_config, model in model_configs:
                    if model:
                        hyperparameters[model.name] = {
                            "model_id": model.id,
                            "parameters": model_config.parameters,
                        }

                response_data["hyperparameters"] = hyperparameters

                return {
                    "status": "success",
                    "message": "Recipe updated successfully",
                    "data": response_data,
                }

            except Exception as e:
                await db.rollback()
                logger.error(
                    "Error during backtest processing",
                    extra={
                        "recipe_id": recipe_id,
                        "user_id": user_id,
                        "error": str(e),
                    },
                )
                return create_error_response(
                    status_code=400,
                    message=f"Error during backtest processing: {str(e)}",
                )

        elif needs_full_model_run:
            logger.info(
                "FULL MODEL RUN UPDATE: Will generate NEW prediction data from model training"
            )
            logger.info(
                "FULL MODEL RUN UPDATE: User provided new model/data parameters, will retrain models"
            )
            logger.debug("Preparing to process updates...")

            set_recipe_state(
                recipe_id,
                "preprocessing",
                {"message": "Preprocessing full model run", "timestamp": datetime.utcnow().isoformat(), "progress":"20%"}
            )

            # Check if there's already a running execution for this recipe
            # running_execution_check = await db.execute(
            #     select(RecipeExecutionLog)
            #     .where(RecipeExecutionLog.recipe_id == recipe_id)
            #     .where(RecipeExecutionLog.status.in_(["started", "running"]))
            #     .order_by(RecipeExecutionLog.started_at.desc())
            # )
            # running_execution = running_execution_check.scalar_one_or_none()

            # if running_execution:
            #     logger.warning(
            #         f"Recipe {recipe_id} is already running. Rejecting concurrent execution request.",
            #         extra={
            #             "recipe_id": recipe_id,
            #             "user_id": user_id,
            #             "existing_execution_id": running_execution.id,
            #             "existing_execution_started_at": running_execution.started_at,
            #         },
            #     )
            #     return create_error_response(
            #         status_code=409,
            #         message="This recipe is already running. Please wait for the current execution to complete before starting another run.",
            #     )

            # # Delete existing backtest results
            # await db.execute(delete(BacktestResult).where(BacktestResult.recipe_id == recipe.id))
            # logging.debug("Deleted existing backtest results")

            # Get current recipe state
            time_config = recipe.time_config
            logger.debug(
                f"Time config: {time_config.__dict__ if time_config else None}"
            )

            model_configs = await db.execute(
                select(RecipeModelConfig, Model)
                .join(Model, RecipeModelConfig.model_id == Model.id)
                .where(RecipeModelConfig.recipe_id == recipe.id)
                .order_by(RecipeModelConfig.created_at.asc())
            )
            model_configs = model_configs.all()
            logger.debug(
                f"Found {len(model_configs) if model_configs else 0} model configs"
            )

            # Get feature config for indicators
            feature_config = await db.execute(
                select(RecipeFeatureConfig).where(
                    RecipeFeatureConfig.recipe_id == recipe.id
                )
            )
            feature_config = feature_config.scalar_one_or_none()
            logger.debug(f"Feature config found: {feature_config is not None}")

            current_indicators = (
                feature_config.selected_features if feature_config else {}
            )
            ohlcv_columns = ["OPEN", "HIGH", "LOW", "CLOSE", "VOLUME"]
            include_ohlcv = [
                col.title() for col in current_indicators.keys() if col in ohlcv_columns
            ]
            if not include_ohlcv:
                include_ohlcv = ["OPEN", "HIGH", "LOW", "CLOSE", "VOLUME"]

            # Remove OHLCV columns from indicators list since they'll be handled separately
            indicator_list = {
                ind: current_indicators[ind]
                for ind in current_indicators
                if ind not in ohlcv_columns
            }
            # if not indicator_list:
            #     indicator_list = [{"SMA": [2]}]
            current_indicators = indicator_list
            logger.debug(f"Current indicators: {current_indicators}")

            # Process indicators based on whether they're in payload
            if "indicators" in payload:
                indicators = payload.get("indicators")
                ohlcv_columns = ["OPEN", "HIGH", "LOW", "CLOSE", "VOLUME"]
                include_ohlcv = [
                    col.title() for col in ohlcv_columns if col in indicators
                ]
                if not include_ohlcv:
                    include_ohlcv = ["OPEN", "HIGH", "LOW", "CLOSE", "VOLUME"]
                indicator_list = {
                    ind: indicators[ind]
                    for ind in indicators
                    if ind not in ohlcv_columns
                }
                current_indicators = indicator_list
            else:
                current_indicators = (
                    feature_config.selected_features if feature_config else {}
                )
                ohlcv_columns = ["OPEN", "HIGH", "LOW", "CLOSE", "VOLUME"]
                include_ohlcv = [
                    col.title()
                    for col in current_indicators.keys()
                    if col in ohlcv_columns
                ]
                if not include_ohlcv:
                    include_ohlcv = ["OPEN", "HIGH", "LOW", "CLOSE", "VOLUME"]

                # Remove OHLCV columns from indicators list since they'll be handled separately
                indicator_list = {
                    ind: current_indicators[ind]
                    for ind in current_indicators
                    if ind not in ohlcv_columns
                }
                current_indicators = indicator_list

            # Get most recent backtest result
            latest_backtest = await db.execute(
                select(BacktestResult)
                .where(BacktestResult.recipe_id == recipe.id)
                .order_by(BacktestResult.run_at.desc())
            )
            latest_backtest = latest_backtest.scalar_one_or_none()
            logger.debug(f"Latest backtest found: {latest_backtest is not None}")

            await db.execute(
                delete(BacktestResult).where(BacktestResult.recipe_id == recipe.id)
            )
            logger.debug("Deleted existing backtest results")

            # Helper function to safely get trading parameters
            def get_trading_param(param_name, default_value):
                if not latest_backtest or not latest_backtest.trading_parameters:
                    return default_value

                trading_params = latest_backtest.trading_parameters

                # If it's a string (S3 URL), we can't access it directly, use default
                if isinstance(trading_params, str):
                    return default_value

                # If it's a dict, get the parameter
                if isinstance(trading_params, dict):
                    return trading_params.get(param_name, default_value)

                return default_value

            # Define current state from existing values or defaults
            # Get model parameters from existing configs
            model_parameters = {}
            if "hyperparams" in payload:
                valid, validation_message, model_parameters = validate_hyperparams(
                    payload.get(
                        "models_to_run",
                        [config.model.name for config, _ in model_configs],
                    ),
                    payload["hyperparams"],
                )
                if not valid:
                    raise HTTPException(status_code=400, detail=validation_message)
            else:
                model_names_to_run = payload.get(
                    "models_to_run", [config.model.name for config, _ in model_configs]
                )
                model_parameters = {
                    model: EXPECTED_HYPERPARAMS[model]
                    for model in model_names_to_run
                    if model in EXPECTED_HYPERPARAMS
                }

            current_state = {
                "indicators": current_indicators,
                "tickers": payload.get("tickers", recipe.stock_list),
                "models_to_run": payload.get(
                    "models_to_run", [config.model.name for config, _ in model_configs]
                ),
                "start_date": payload.get(
                    "start_date", time_config.start_date.strftime("%Y-%m-%d")
                ),
                "end_date": payload.get(
                    "end_date", time_config.end_date.strftime("%Y-%m-%d")
                ),
                "prob_threshold": payload.get(
                    "prob_threshold",
                    get_trading_param("prob_threshold", 0.5),
                ),
                "in_sample": payload.get("in_sample", time_config.train_days),
                "out_of_sample": payload.get("out_of_sample", time_config.test_days),
                "initial_investment": payload.get(
                    "initial_investment",
                    latest_backtest.initial_investment if latest_backtest else 1000,
                ),
                "annual_risk_free_rate": payload.get(
                    "annual_risk_free_rate",
                    latest_backtest.annual_risk_free_rate if latest_backtest else 0.0,
                ),
                "backtest_type": payload.get(
                    "backtest_type",
                    latest_backtest.backtest_type.value if latest_backtest else "fixed",
                ),
                "strategy_type": payload.get(
                    "strategy_type",
                    latest_backtest.strategy_type.value if latest_backtest else "Long",
                ),
                "trading_fee": payload.get(
                    "trading_fee",
                    latest_backtest.trading_fee if latest_backtest else 0.0,
                ),
                "norm_method": payload.get(
                    "norm_method", recipe.normalization or "zscore"
                ),
                "enable_pca": payload.get("enable_pca", "N"),
                "pca_variance": payload.get("pca_variance", 0.8),
                "pca_type": payload.get("pca_type", "linear"),
                "feature_importance_switch": payload.get(
                    "feature_importance_switch", "N"
                ),
                "indicator_comp": payload.get("indicator_comp", "agg_rows"),
                "aggregation_method": payload.get("aggregation_method", "agg_row"),
                "pred_horizon": payload.get(
                    "pred_horizon", time_config.prediction_horizon
                ),
                "models_parameters": payload.get("hyperparams", model_parameters),
                "split_type": payload.get("split_type", "walkforward"),
                "is_pct": payload.get("is_pct", 0.7),
                "oos_pct": payload.get("oos_pct", 0.3),
                "granularity": granularity
            }

            # Start execution logging for model run
            execution_log_id = await db_logger.start_recipe_execution(
                recipe_id=recipe_id,
                user_id=user_id,
                execution_type="training",
                input_parameters=current_state,
                request=request,
            )
            logger.info(f"Started recipe execution with log ID: {execution_log_id}")
            # Skip credit check for admin users
            credit_transaction = None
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
                credit_transaction = None
                try:
                    credit_transaction = await CreditService.deduct_credits(
                        user_id=user_id,
                        amount=required_credits,
                        transaction_type=TransactionType.RECIPE_UPDATE,
                        db=db,
                        recipe_id=recipe_id,
                        description=f"Recipe update: {recipe.name} (estimated {estimated_minutes:.2f} minutes)",
                        metadata={
                            "recipe_id": recipe_id,
                            "recipe_name": recipe.name,
                            "estimated_minutes": estimated_minutes,
                            "required_credits": required_credits,
                        }
                    )
                    await db.commit()  # Commit credit deduction immediately
                    logger.info(
                        f"Deducted {required_credits} credits for recipe update",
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

            try:
                set_recipe_state(
                    recipe_id,
                    "preprocessing",
                    {"message": "Preprocessing data for model training", "timestamp": datetime.utcnow().isoformat(), "progress":"20%"}
                )
                logger.debug("Running models with updated parameters")
                if current_state['granularity'] == "minute":
                    tickers = [f"{t}_Min" if t.upper() in ["^BSESN", "^NSEI"] else t for t in tickers]
                results = await run_models(
                    indicators=current_state["indicators"],
                    tickers=tickers,
                    models_to_run=current_state["models_to_run"],
                    start_date=current_state["start_date"],
                    end_date=current_state["end_date"],
                    prob_threshold=current_state["prob_threshold"],
                    in_sample=current_state["in_sample"],
                    out_of_sample=current_state["out_of_sample"],
                    initial_investment=current_state["initial_investment"],
                    annual_risk_free_rate=current_state["annual_risk_free_rate"],
                    trading_fee=current_state["trading_fee"],
                    backtest_type=current_state["backtest_type"],
                    strategy_type=current_state["strategy_type"],
                    pred_horizon=current_state["pred_horizon"],
                    norm_method=current_state["norm_method"],
                    enable_pca=current_state["enable_pca"],
                    pca_variance=current_state["pca_variance"],
                    pca_type=current_state["pca_type"],
                    indicator_comp=current_state["indicator_comp"],
                    aggregation_method=current_state["aggregation_method"],
                    include_ohlcv=include_ohlcv,
                    feature_importance_switch=current_state[
                        "feature_importance_switch"
                    ],
                    models_parameters=current_state["models_parameters"],
                    recipe_id=recipe_id,
                    split_type=current_state["split_type"],
                    is_pct=current_state["is_pct"],
                    oos_pct=current_state["oos_pct"],
                )
                set_recipe_state(
                    recipe_id,
                    "trained",
                    {"message": "Models trained successfully", "timestamp": datetime.utcnow().isoformat(), "progress":"90%"}
                )
                # Unpack the results tuple
                (
                    is_wf_pred_bt,
                    oos_wf_pred_bt,
                    oos_results_latest,
                    oos_results_yesterday_results_archive,
                    total_runtime,
                    feature_importance_df,
                ) = results

            except HTTPException:
                # Mark execution as failed before re-raising
                await db_logger.complete_recipe_execution(
                    execution_log_id=execution_log_id,
                    status="failed",
                    output_summary={
                        "error": "HTTP Exception during model execution",
                        "error_type": "HTTP_Exception",
                    },
                )
                if credit_transaction:
                    try:
                        await CreditService.refund_credits(
                            user_id=user_id,
                            amount=required_credits,
                            original_transaction_id=credit_transaction.id,
                            db=db,
                            recipe_id=recipe_id,
                            description=f"Refund for failed recipe update: {recipe.name}",
                        )
                        await db.commit()
                        logger.info(f"Refunded {required_credits} credits for failed recipe update")
                    except Exception as refund_error:
                        logger.error(f"Failed to refund credits: {str(refund_error)}")
                raise
            except Exception as e:

                set_recipe_state(
                    recipe_id,
                    "failed",
                    {"message": "Failed to process model execution", "timestamp": datetime.utcnow().isoformat()}
                )
                
                # Refund credits on exception
                if credit_transaction:
                    try:
                        await CreditService.refund_credits(
                            user_id=user_id,
                            amount=required_credits,
                            original_transaction_id=credit_transaction.id,
                            db=db,
                            recipe_id=recipe_id,
                            description=f"Refund for failed recipe update: {recipe.name}",
                        )
                        await db.commit()
                        logger.info(f"Refunded {required_credits} credits for failed recipe update")
                    except Exception as refund_error:
                        logger.error(f"Failed to refund credits: {str(refund_error)}")
                
                logger.error(
                    f"Unexpected error during model execution: {str(e)}",
                    extra={
                        "recipe_id": recipe_id,
                        "user_id": user_id,
                        "error": str(e),
                    },
                )
                # Mark execution as failed
                if execution_log_id:
                    await db_logger.complete_recipe_execution(
                        execution_log_id=execution_log_id,
                        status="failed",
                        output_summary={
                            "error": str(e),
                            "error_type": type(e).__name__,
                        },
                    )
                return create_error_response(
                    status_code=400,
                    message=f"Unexpected error during model execution: {str(e)}",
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
                                                                            top_features[
                                                                                "Feature Importance Score (abs)"]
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
            # Store the results
            stocks_results = {}
            # oos_wf_pred_bt = oos_wf_pred_bt.iloc[:-1]
            model_configs = await db.execute(
                select(RecipeModelConfig, Model)
                .join(Model, RecipeModelConfig.model_id == Model.id)
                .where(RecipeModelConfig.recipe_id == recipe.id)
                .order_by(RecipeModelConfig.created_at.asc())
            )
            model_configs = model_configs.all()
            models_to_run = [model.name for _, model in model_configs]

            tickers = recipe.stock_list if recipe.stock_list else []
            for ticker in tickers:
                if ticker not in stocks_results:
                    stocks_results[ticker] = {"models": {}}
                if current_state['granularity'] == 'day':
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

                for model in models_to_run:

                    if model not in stocks_results[ticker]["models"]:
                        stocks_results[ticker]["models"][model] = {}

                    # Use same filtering as create_recipe
                    model_is_wf_pred_bt = ticker_is_wf[ticker_is_wf["Model"] == model]
                    model_oos_wf_pred_bt = ticker_oos_wf[
                        ticker_oos_wf["Model"] == model
                        ]
                    model_oos_wf_pred_bt = model_oos_wf_pred_bt.iloc[:-1]
                    model_oos_results_latest = ticker_latest[
                        ticker_latest["Model"] == model
                        ]

                    # Skip if no results for this model
                    if model_is_wf_pred_bt.empty or model_oos_wf_pred_bt.empty:
                        logger.warning(
                            f"No results found for model {model} on ticker {ticker}"
                        )
                        continue

                    is_accuracy = float(
                        model_is_wf_pred_bt["Accuracy_All_IS"].unique()[0]
                    )
                    oos_accuracy = float(
                        model_oos_wf_pred_bt["Accuracy_All_OOS"].unique()[0]
                    )
                    
                    # Extract all metrics for overfitting status determination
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
                    
                    # Determine overfitting status using all metrics
                    severe_status = determine_model_fit_status(
                        is_accuracy, oos_accuracy,
                        is_recall, oos_recall,
                        is_precision, oos_precision,
                        is_f1, oos_f1,
                        is_auc, oos_auc
                    )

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
                        "granularity": granularity,
                        "buy_and_hold": {
                            "buy_days": (
                                int(model_oos_wf_pred_bt["Total_Days"].iloc[-1])
                                if not pd.isna(
                                    model_oos_wf_pred_bt["Total_Days"].iloc[-1]
                                )
                                else 0
                            ),
                            "sell_days": 0,
                            "dollars_risked": (
                                float((int(model_oos_wf_pred_bt["Total_Days"].iloc[-1]))* current_state['initial_investment'])
                                if not pd.isna(
                                    model_oos_wf_pred_bt["Total_Days"].iloc[-1]
                                )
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
                                    * current_state["pred_horizon"]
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
                                    * current_state["pred_horizon"]
                                )
                                if not pd.isna(
                                    model_oos_wf_pred_bt["Model_Do_Nothing_Days"].iloc[
                                        -1
                                    ]
                                )
                                else 0
                            ),
                            "dollars_risked": (
                                float((int(
                                    model_oos_wf_pred_bt[
                                        model_oos_wf_pred_bt["Prediction"] == 1
                                        ]["Date"].count()
                                    * current_state["pred_horizon"]
                                )) * current_state['initial_investment'])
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
                                    model_oos_wf_pred_bt[
                                        "Model_Active_Trading_Days"
                                    ].iloc[-1]
                                )
                                else 0
                            ),
                        },
                    }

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
                                    if not pd.isna(
                                        model_oos_wf_pred_bt["BH_MDD"].iloc[-1]
                                    )
                                    else 0
                                ),
                                "compounded_annual_growth_rate": (
                                    (lambda end_value, years: 
                                        round(((end_value - current_state['initial_investment']) / current_state['initial_investment'])*100, 2)
                                        if current_state['backtest_type'].upper() == "COMPOUNDED" and end_value > 0
                                        else round((end_value / current_state['initial_investment'])*100, 2)
                                        if current_state['backtest_type'].upper() == "FIXED" and current_state['initial_investment'] > 0 and years > 0
                                        else 0
                                    )(
                                        float(model_oos_wf_pred_bt["BH_Value"].iloc[-1]) if not pd.isna(model_oos_wf_pred_bt["BH_Value"].iloc[-1]) else 0,
                                        years
                                    ) if len(model_oos_wf_pred_bt) > 1 and current_state['initial_investment'] > 0 else 0
                                ),
                                "annual_return": (
                                    (lambda end_value, years: 
                                        round((((1 + ((end_value - current_state['initial_investment']) / current_state['initial_investment']))**(1 / years) - 1)*100), 1)
                                        if current_state['backtest_type'].upper() == "COMPOUNDED" and end_value > 0 and years > 0
                                        else round((((1 + (end_value / current_state['initial_investment']))**(1 / years) - 1)*100), 1)
                                        if current_state['backtest_type'].upper() == "FIXED" and current_state['initial_investment'] > 0 and years > 0
                                        else 0.0
                                    )(
                                        float(model_oos_wf_pred_bt["BH_Value"].iloc[-1]) if not pd.isna(model_oos_wf_pred_bt["BH_Value"].iloc[-1]) else 0,
                                        years
                                    ) if len(model_oos_wf_pred_bt) > 1 and current_state['initial_investment'] > 0 else 0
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
                                                model_oos_wf_pred_bt[
                                                    "Model_Traded_Days"
                                                ].iloc[-1]
                                                / model_oos_wf_pred_bt["Total_Days"].iloc[
                                                    -1
                                                ]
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
                                        round(((end_value - current_state['initial_investment']) / current_state['initial_investment'])*100, 2)
                                        if current_state['backtest_type'].upper() == "COMPOUNDED" and end_value > 0
                                        else round((end_value / current_state['initial_investment'])*100, 2)
                                        if current_state['backtest_type'].upper() == "FIXED" and current_state['initial_investment'] > 0 and years > 0
                                        else 0
                                    )(
                                        float(model_oos_wf_pred_bt["Model_Value"].iloc[-1]) if not pd.isna(model_oos_wf_pred_bt["Model_Value"].iloc[-1]) else 0,
                                        years
                                    ) if len(model_oos_wf_pred_bt) > 1 and current_state['initial_investment'] > 0 else 0
                                ),
                                "annual_return": (
                                    (lambda end_value, years: 
                                        round((((1 + ((end_value - current_state['initial_investment']) / current_state['initial_investment']))**(1 / years) - 1)*100), 1)
                                        if current_state['backtest_type'].upper() == "COMPOUNDED" and end_value > 0 and years > 0
                                        else round((((1 + (end_value / current_state['initial_investment']))**(1 / years) - 1)*100), 1)
                                        if current_state['backtest_type'].upper() == "FIXED" and current_state['initial_investment'] > 0 and years > 0
                                        else 0.0
                                    )(
                                    float(model_oos_wf_pred_bt["Model_Value"].iloc[-1]) if not pd.isna(model_oos_wf_pred_bt["Model_Value"].iloc[-1]) else 0,
                                    years
                                ) if len(model_oos_wf_pred_bt) > 1 and current_state['initial_investment'] > 0 else 0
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
                                .astype(float)
                                .tolist(),
                            },
                            "model": {
                                "name": model,
                                "values": model_oos_wf_pred_bt["Model_Value"]
                                .fillna(0)
                                .astype(float)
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

            is_wf_pred_bt = is_wf_pred_bt.replace([float("inf"), float("-inf")], None)
            oos_wf_pred_bt = oos_wf_pred_bt.replace([float("inf"), float("-inf")], None)

            # First convert DataFrames to dictionaries with safe values
            is_wf_pred_bt_dict = dataframe_to_dict_safe(is_wf_pred_bt)
            oos_wf_pred_bt_dict = dataframe_to_dict_safe(oos_wf_pred_bt)

            # Then clean any remaining NaN values in the nested dictionaries
            is_wf_pred_bt_clean = clean_json_data(is_wf_pred_bt_dict)
            oos_wf_pred_bt_clean = clean_json_data(oos_wf_pred_bt_dict)

            # Upload recipe large data to S3 and get S3 keys
            try:
                recipe_s3_keys = await s3_service.upload_recipe_large_data(
                    recipe_id=recipe.id,
                    is_wf_pred_bt=is_wf_pred_bt_clean,
                    os_wf_pred_bt=oos_wf_pred_bt_clean,
                    timestamp=datetime.utcnow()
                )
                logger.info(
                    "Uploaded recipe large data to S3",
                    extra={
                        "user_id": str(current_user.id),
                        "recipe_id": recipe.id,
                        "s3_keys": recipe_s3_keys
                    }
                )
            except Exception as s3_error:
                logger.error(
                    "Failed to upload recipe large data to S3",
                    extra={
                        "user_id": str(current_user.id),
                        "recipe_id": recipe.id,
                        "error": str(s3_error)
                    }
                )
                # Continue without S3 upload for now
                recipe_s3_keys = {'is_wf_pred_bt': None, 'os_wf_pred_bt': None}

            # Update recipe normalization method
            recipe.normalization = current_state["norm_method"]
            recipe.is_wf_pred_bt = recipe_s3_keys.get('is_wf_pred_bt')  # S3 key for large data
            recipe.os_wf_pred_bt = recipe_s3_keys.get('os_wf_pred_bt')  # S3 key for large data
            db.add(recipe)

            # Convert latest_predictions DataFrame to a serializable format
            latest_predictions = {}
            if isinstance(oos_results_latest, pd.DataFrame):
                for col in oos_results_latest.columns:
                    if pd.api.types.is_datetime64_any_dtype(oos_results_latest[col]):
                        # Convert datetime columns to string
                        latest_predictions[col] = (
                            oos_results_latest[col].dt.strftime("%Y-%m-%d").to_dict()
                        )
                    else:
                        # Convert other columns ensuring they're JSON serializable
                        latest_predictions[col] = (
                            oos_results_latest[col]
                            .apply(
                                lambda x: (
                                    float(x) if isinstance(x, (int, float)) else str(x)
                                )
                            )
                            .to_dict()
                        )

            trading_parameters = {
                "initial_investment": current_state["initial_investment"],
                "prob_threshold": current_state["prob_threshold"],
                "trading_fee": current_state["trading_fee"],
                "backtest_type": current_state["backtest_type"],
                "strategy_type": current_state["strategy_type"],
            }

            # Upload backtest large data to S3 and get S3 keys
            try:
                set_recipe_state(
                    recipe_id,
                    "saving_result",
                    {"message": "Saving result to Cloud", "timestamp": datetime.utcnow().isoformat(),"progress":"90%"}
                )
                backtest_s3_keys = await s3_service.upload_backtest_large_data(
                    recipe_id=recipe.id,
                    equity_curve=final_data['equity_curve'],
                    return_scatter=final_data['return_scatter'],
                    binned_return=final_data['binned_return'],
                    timestamp=datetime.utcnow()
                )
                logger.info(
                    "Uploaded backtest large data to S3",
                    extra={
                        "user_id": str(current_user.id),
                        "recipe_id": recipe.id,
                        "s3_keys": backtest_s3_keys
                    }
                )
            except Exception as s3_error:
                logger.error(
                    "Failed to upload backtest large data to S3",
                    extra={
                        "user_id": str(current_user.id),
                        "recipe_id": recipe.id,
                        "error": str(s3_error)
                    }
                )
                # Continue without S3 upload for now
                backtest_s3_keys = {'equity_curve': None, 'return_scatter': None, 'binned_return': None}

            # Create backtest result
            backtest_result = BacktestResult(
                recipe_id=recipe.id,
                run_at=datetime.utcnow(),
                metrics=final_data['metrics'],
                activity=final_data['activity'],
                equity_curve=backtest_s3_keys.get('equity_curve'),  # S3 key for large data
                return_scatter=backtest_s3_keys.get('return_scatter'),  # S3 key for large data
                binned_return=backtest_s3_keys.get('binned_return'),  # S3 key for large data
                latest_predictions=final_data['latest_predictions'],
                latest_probabilities=final_data['latest_probabilities'],
                summary=final_summary_data['summary'],
                trading_parameters=trading_parameters,
                backtest_type=current_state["backtest_type"].upper(),
                strategy_type=current_state["strategy_type"].upper(),
                trading_fee=float(current_state['trading_fee']),
                initial_investment=int(current_state['initial_investment']),
                annual_risk_free_rate=float(current_state['annual_risk_free_rate']),
                total_runtime=float(total_runtime)
            )

            db.add(backtest_result)
            await db.flush()  # Flush to make backtest_result available for snapshot
            logger.debug("Added backtest result to database")

        # Create history snapshot for recipe update BEFORE committing
        try:
            history_service = RecipeHistoryService(db)
            history_id = await history_service.create_recipe_snapshot(
                recipe_id=recipe.id,
                change_type="update",
                change_description="Recipe updated with new configuration and backtest results",
                created_by=str(current_user.id)
            )
            logger.info(
                "Created recipe history snapshot for update",
                extra={
                    "recipe_id": recipe.id,
                    "history_id": history_id,
                    "user_id": str(current_user.id)
                }
            )
        except Exception as history_error:
            logger.error(
                "Failed to create recipe history snapshot for update",
                extra={
                    "recipe_id": recipe.id,
                    "user_id": str(current_user.id),
                    "error": str(history_error)
                }
            )

        await db.commit()
        logger.debug("Database changes committed")
        set_recipe_state(
            recipe_id,
            "completed",
            {"message": "Recipe updated successfully", "timestamp": datetime.utcnow().isoformat(), "progress":"100%"}
        )
        # Complete execution logging if it was started (full model run)
        if execution_log_id:
            await db_logger.complete_recipe_execution(
                execution_log_id=execution_log_id,
                status="completed",
                output_summary={"message": "Recipe updated successfully with new model run"},
            )
            logger.info(f"Completed recipe execution with log ID: {execution_log_id}")

        # Fetch the backtest result
        backtest_result = await db.execute(
            select(BacktestResult).where(BacktestResult.recipe_id == recipe_id)
        )
        backtest = backtest_result.scalar_one_or_none()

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
        # Construct the response
        response_data = {
            "recipe": {
                "id": str(recipe.id),
                "name": recipe.name,
                "description": recipe.description,
                "stock_list": recipe.stock_list,
                "created_by": recipe.created_by,
                "status": "modified",
                "normalization": recipe.normalization,
                "created_at": recipe.created_at.isoformat(),
                "last_edited_at": recipe.last_edited_at.isoformat(),
            },
            "backtest_result": {
                "metrics": backtest.metrics if backtest and backtest.metrics else {},
                "summary": backtest.summary if backtest and backtest.summary else {},
                "equity_curve": (
                    backtest.equity_curve if backtest and backtest.equity_curve else {}
                ),
                "return_scatter": (
                    backtest.return_scatter
                    if backtest and backtest.return_scatter
                    else {}
                ),
                "binned_return": (
                    backtest.binned_return
                    if backtest and backtest.binned_return
                    else {}
                ),
                "activity": backtest.activity if backtest and backtest.activity else {},
                "backtest_type": (
                    backtest.backtest_type
                    if backtest and backtest.backtest_type
                    else {}
                ),
                "strategy_type": (
                    backtest.strategy_type
                    if backtest and backtest.strategy_type
                    else {}
                ),
                "feature_importance": (
                    backtest.feature_importance
                    if backtest and hasattr(backtest, "feature_importance")
                    else {}
                ),
                "total_runtime": backtest.total_runtime if backtest else None,
                "trading_parameters": (
                    backtest.trading_parameters
                    if backtest and backtest.trading_parameters
                    else {}
                ),
            },
            "feature_configs": [
                {
                    "id": feature_config.id,
                    "recipe_id": feature_config.recipe_id,
                    "selected_features": feature_config.selected_features,
                    "created_at": feature_config.created_at.isoformat(),
                }
                for feature_config in feature_configs
            ],
            "time_config": (
                {
                    "id": time_config.id,
                    "start_date": time_config.start_date.isoformat(),
                    "end_date": time_config.end_date.isoformat(),
                    "prediction_horizon": time_config.prediction_horizon,
                    "train_days": time_config.train_days,
                    "test_days": time_config.test_days,
                    "created_at": time_config.created_at.isoformat(),
                    "validation_type": time_config.validation_type,
                }
                if time_config
                else None
            ),
        }
        hyperparameters = {}
        for model_config, model in model_configs:
            if model:
                hyperparameters[model.name] = {
                    "model_id": model.id,
                    "parameters": model_config.parameters,
                }

        response_data["hyperparameters"] = hyperparameters
        
        # Track recipe update in PostHog
        await posthog_service.track_recipe_updated(
            user_id=str(user_id),
            email=str(current_user.email),
            recipe_id=recipe_id,
            updated_fields=updated_fields,
            endpoint=request.url.path if hasattr(request, 'url') else None,
            current_url=str(request.url) if hasattr(request, 'url') else None,
        )
        
        return {
            "status": "success",
            "message": "Recipe updated successfully",
            "data": response_data,
        }

    except SQLAlchemyError as db_error:
        await db.rollback()
        set_recipe_state(
            recipe_id,
            "failed",
            {"message": "Failed to update recipe", "timestamp": datetime.utcnow().isoformat()}
        )
        user_friendly_message = get_user_friendly_db_error(db_error)
        
        # Track error in PostHog
        await posthog_service.track_error_occurred(
            user_id=user_id,
            email=str(current_user.email) if current_user else None,
            error_code=ErrorCode.DATABASE_ERROR.value,
            error_type="SQLAlchemyError",
            error_message=str(db_error),
            recipe_id=recipe_id,
            endpoint=request.url.path if hasattr(request, 'url') else "/api/v2/recipes/update",
            current_url=str(request.url) if hasattr(request, 'url') else None,
            status_code=400,
            request_method=request.method if hasattr(request, 'method') else None
        )
        
        logger.error(
            "Database error",
            extra={
                "recipe_id": recipe_id,
                "user_id": user_id,
                "error": str(db_error),
            },
        )
        return create_error_response(status_code=400, message=user_friendly_message)

    except Exception as e:

        await db.rollback()
        set_recipe_state(
            recipe_id,
            "failed",
            {"message": "Failed to update recipe", "timestamp": datetime.utcnow().isoformat()}
        )

        import traceback

        traceback.print_exc()

        error_traceback = traceback.format_exc()
        
        # Track error in PostHog
        await posthog_service.track_error_occurred(
            user_id=user_id,
            email=str(current_user.email) if current_user else None,
            error_code=ErrorCode.RECIPE_EXECUTION_FAILED.value,
            error_type=type(e).__name__,
            error_message=str(e),
            recipe_id=recipe_id,
            endpoint=request.url.path if hasattr(request, 'url') else "/api/v2/recipes/update",
            current_url=str(request.url) if hasattr(request, 'url') else None,
            stack_trace=error_traceback,
            status_code=500,
            request_method=request.method if hasattr(request, 'method') else None
        )
        
        logger.error(
            "Error in update_recipe",
            exc_info=True,
            extra={
                "error": str(e),
                "traceback": error_traceback,
                "user_id": user_id,
                "recipe_name": payload.get("name", "unknown"),
                "recipe_id": recipe_id,
            },
        )
        return create_error_response(
            status_code=500,
            message=f"An unexpected error occurred: {str(e)}\nTraceback:\n{error_traceback}",
        )