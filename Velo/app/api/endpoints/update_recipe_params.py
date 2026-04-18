from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy import select, delete
from sqlalchemy.orm import selectinload, attributes
from ...database.db import get_session
from ...database.models import (
    Recipe,
    Model,
    RecipeModelConfig,
    RecipeFeatureConfig,
    TimeConfiguration,
    User,
    ActivityType,
    BacktestResult,
    BacktestType,
    StrategyType,
)
# from  ...api.endpoints.update_recipe import get_existing_trading_param
from ...core.logging.dependencies import get_db_logger
from ...core.logging.database_logger import DatabaseLogger
from ...core.logging.error_codes import ErrorCode
from datetime import datetime
from typing import Dict, Any
from ...main_tool.new_utils.hyperparameter_validation import (
    validate_hyperparams,
)
from ...main_tool.new_utils.exceptions import create_error_response
from ...main_tool.new_utils.user_friendly_error import get_user_friendly_db_error
from ...core.auth.authentication import get_current_active_user
from ...main_tool.utils.logger import logger
from ..config.config_options import AVAILABLE_MODELS
import asyncio
import traceback

router = APIRouter()


@router.put("/api/v2/recipes/{recipe_id}/params")
async def update_recipe_params(
    recipe_id: str,
    payload: Dict[str, Any],
    request: Request,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
    db_logger: DatabaseLogger = Depends(get_db_logger),
):
    user_id = str(current_user.id)
    try:
        #Log start
        await db_logger.log_user_activity(
            user_id=user_id,
            activity_type=ActivityType.RECIPE_UPDATE,
            description=f"Starting recipe parameter update: {recipe_id}",
            status_code=200,
            request=request,
            log_metadata={"recipe_id": recipe_id, "update_fields": list(payload.keys())},
        )

        logger.debug("Starting recipe parameter update", extra={"recipe_id": recipe_id, "user_id": user_id})

        # Fetch recipe with relations
        result = await db.execute(
            select(Recipe)
            .where(Recipe.id == recipe_id)
            .options(selectinload(Recipe.time_config), selectinload(Recipe.backtest_results))
        )
        recipe = result.scalar_one_or_none()
        if not recipe:
            await db_logger.log_error(
                error_code=ErrorCode.RECIPE_NOT_FOUND.value,
                error_type="NotFoundError",
                error_message=f"Recipe with ID {recipe_id} not found",
                user_id=user_id,
                request=request,
                context={"recipe_id": recipe_id, "endpoint": f"/api/v2/recipes/{recipe_id}/params"},
            )
            return create_error_response(status_code=404, message="Recipe Not Found")

        if recipe.created_by != user_id:
            await db_logger.log_error(
                error_code=ErrorCode.AUTH_INSUFFICIENT_PERMISSIONS.value,
                error_type="AuthorizationError",
                error_message=f"User {user_id} not authorized to update recipe {recipe_id}",
                user_id=user_id,
                request=request,
                context={"recipe_id": recipe_id, "recipe_owner": recipe.created_by},
            )
            return create_error_response(status_code=403, message="You don't have permission to update this recipe")

        #Date validation
        def validate_date(field: str):
            if field in payload:
                try:
                    date_val = datetime.strptime(payload[field], "%Y-%m-%d")
                    if not (datetime(1950, 1, 1) <= date_val <= datetime.now()):
                        raise ValueError
                    return date_val
                except Exception:
                    raise ValueError(f"Invalid {field} format or value.")

        for field in ("start_date", "end_date"):
            if field in payload:
                try:
                    validate_date(field)
                except ValueError as e:
                    return create_error_response(status_code=400, message=str(e))

        #Backtest Configuration
        backtest = recipe.backtest_results[0] if recipe.backtest_results else None
        if not backtest:
            backtest = BacktestResult(
                recipe_id=recipe.id,
                backtest_type=BacktestType.FIXED,  # Default value
                strategy_type=StrategyType.LONG,    # Default value
                initial_investment=1000,          # Default value
                trading_fee=0,                # Default value
            )
            db.add(backtest)
        
        # prob_threshold = payload.get(
        #             "prob_threshold",
        #             get_existing_trading_param("prob_threshold", 0.5),
        #         )

        for key, attr in {
            "initial_investment": "initial_investment",
            "trading_fee": "trading_fee",
            "annual_risk_free_rate": "annual_risk_free_rate",
            "backtest_type": "backtest_type",
            "strategy_type": "strategy_type",
        }.items():
            if key in payload:
                val = payload[key]
                try:
                    if attr == "backtest_type":
                        val = BacktestType(val)
                    elif attr == "strategy_type":
                        val = StrategyType(val)
                    setattr(backtest, attr, val)
                except ValueError as e:
                    return create_error_response(
                        status_code=400, 
                        message=f"Invalid value for {key}: {val}. {str(e)}"
                    )

        # Time Configuration
        time_config = recipe.time_config
        split_type = payload.get("split_type")

        if not time_config:
            time_config = TimeConfiguration(created_at=datetime.utcnow())
            db.add(time_config)

        if "start_date" in payload:
            time_config.start_date = datetime.strptime(payload["start_date"], "%Y-%m-%d").date()
        if "end_date" in payload:
            time_config.end_date = datetime.strptime(payload["end_date"], "%Y-%m-%d").date()
        if "pred_horizon" in payload:
            time_config.prediction_horizon = payload["pred_horizon"]
        if "split_type" in payload:
            time_config.validation_type = split_type

        if split_type == "percent_split":
            time_config.train_days = float(payload.get("is_pct", 0.7)) * 100
            time_config.test_days = float(payload.get("oos_pct", 0.3)) * 100
        elif split_type == "walkforward":
            time_config.train_days = int(payload.get("in_sample", 100))
            time_config.test_days = int(payload.get("out_of_sample", 30))

        await db.flush()
        recipe.time_config_id = time_config.id

        # Models
        if "models_to_run" in payload:
            model_names = payload["models_to_run"]
            existing_models = {
                m.name: m
                for m in (await db.execute(select(Model).where(Model.name.in_(model_names)))).scalars().all()
            }

            for name in model_names:
                if name not in existing_models:
                    cfg = AVAILABLE_MODELS.get(name)
                    if not cfg:
                        return create_error_response(status_code=400, message=f"Model not found: {name}")
                    model = Model(
                        name=name,
                        type=cfg.get("type"),
                        description=cfg.get("description"),
                        default_parameters=cfg.get("default_parameters", {}),
                        parameter_ranges=cfg.get("parameter_ranges", {})
                    )
                    db.add(model)
                    await db.flush()
                    existing_models[name] = model
                

            await db.execute(delete(RecipeModelConfig).where(RecipeModelConfig.recipe_id == recipe.id))
            for model in existing_models.values():
                db.add(
                    RecipeModelConfig(
                        recipe_id=recipe.id,
                        model_id=model.id,
                        parameters={},
                        pca_enabled=False,
                        pca_varience_threshold=0.4,
                        pca_method="linear"
                    )
                )
            await db.flush()

        # Common configs fetch
        configs_result = await db.execute(
            select(RecipeModelConfig, Model).join(Model).where(RecipeModelConfig.recipe_id == recipe.id)
        )
        existing_configs_list = configs_result.all()
        model_names = [model.name for _, model in existing_configs_list]


        # PCA Settings
        pca_enabled_bool = None
        if "enable_pca" in payload:
            pca_enabled_value = payload["enable_pca"]
            if isinstance(pca_enabled_value, str):
                pca_enabled_bool = pca_enabled_value.upper() == "Y"
            elif isinstance(pca_enabled_value, bool):
                pca_enabled_bool = pca_enabled_value
            else:
                return create_error_response(status_code=400, message="enable_pca must be 'Y', 'N', or boolean.")

        pca_variance_val = None
        if "pca_variance" in payload:
            try:
                val = float(payload["pca_variance"])
                if not 0 < val <= 1:
                    raise ValueError("pca_variance must be between 0 and 1.")
                pca_variance_val = val
            except (ValueError, TypeError) as e:
                return create_error_response(status_code=400, message=str(e))

        pca_method_val = None
        if "pca_type" in payload:
            valid_methods = {"linear", "kernel", "nonlinear"}
            method = payload["pca_type"]
            if method not in valid_methods:
                return create_error_response(
                    status_code=400,
                    message=f"Invalid PCA method. Valid options: {', '.join(valid_methods)}",
                )
            pca_method_val = method

        if pca_enabled_bool is not None or pca_variance_val is not None or pca_method_val is not None:
            for config, model in existing_configs_list:
                if pca_enabled_bool is not None:
                    config.pca_enabled = pca_enabled_bool
                if pca_variance_val is not None:
                    config.pca_varience_threshold = pca_variance_val
                if pca_method_val is not None:
                    config.pca_method = pca_method_val
                
                # Ensure other PCA fields have default values if they're NULL
                if config.pca_enabled is None:
                    config.pca_enabled = False
                if config.pca_varience_threshold is None:
                    config.pca_varience_threshold = 0.4
                if config.pca_method is None:
                    config.pca_method = "linear"
                db.add(config)

        # Hyperparameters & Prob Threshold
        if "hyperparams" in payload or "prob_threshold" in payload or "aggregation_method" in payload or "indicator_comp" in payload:
            # Validation for prob_threshold
            if "prob_threshold" in payload:
                prob_val = payload["prob_threshold"]
                if not isinstance(prob_val, (int, float)) or not (0 <= prob_val <= 1):
                    return create_error_response(
                        status_code=400,
                        message="prob_threshold must be a number between 0 and 1.",
                    )
            
            if "aggregation_method" in payload:
                agg_method = payload["aggregation_method"]
                valid_methods = {"nth_row", "agg_row"}
                if agg_method not in valid_methods:
                    return create_error_response(
                        status_code=400,
                        message=f"Invalid aggregation_method. Valid options: {', '.join(valid_methods)}",
                    )
            
            if "indicator_comp" in payload:
                indicator_comp = payload["indicator_comp"]
                valid_comps = {"all_rows", "agg_rows"}
                if indicator_comp not in valid_comps:
                    return create_error_response(
                        status_code=400,
                        message=f"Invalid indicator_comp. Valid options: {', '.join(valid_comps)}",
                    )

            # Validation for hyperparams
            if "hyperparams" in payload:
                valid, msg, model_params = validate_hyperparams(
                    model_names, payload["hyperparams"]
                )
                if not valid:
                    return create_error_response(status_code=400, message=msg)
            else:
                model_params = {}

            for config, model in existing_configs_list:
                # Preserve existing hyperparams if not in payload
                if model.name not in model_params:
                    if config.parameters and "hyperparams" in config.parameters:
                        model_params[model.name] = config.parameters["hyperparams"]

                # Prepare parameters dictionary
                params_to_update = config.parameters or {}
                if "hyperparams" in payload and model.name in model_params:
                    params_to_update["hyperparams"] = model_params[model.name]
                
                if "prob_threshold" in payload:
                    params_to_update["prob_threshold"] = payload["prob_threshold"]

                if "enable_pca" in payload or "pca_variance" in payload or "pca_type" in payload:
                    # Ensure PCA settings are also updated in parameters if needed
                    params_to_update["enable_pca"] = payload["enable_pca"]
                    params_to_update["pca_variance"] = payload["pca_variance"]
                    params_to_update["pca_method"] = payload["pca_type"]

                if "aggregation_method" in payload:
                    params_to_update["aggregation_method"] = payload["aggregation_method"]
                if "indicator_comp" in payload:
                    params_to_update["indicator_comp"] = payload["indicator_comp"]

                config.parameters = params_to_update
                db.add(config)

        # Recipe updates
        for field, value in payload.items():
            if hasattr(recipe, field):
                setattr(recipe, field, value)

        if "tickers" in payload:
            recipe.stock_list = payload["tickers"]
        if "norm_method" in payload:
            recipe.normalization = payload["norm_method"]

        if "indicators" in payload:
            feature_config = (
                await db.scalar(select(RecipeFeatureConfig).where(RecipeFeatureConfig.recipe_id == recipe.id))
            )
            if feature_config:
                feature_config.selected_features = payload["indicators"]
                if "aggregation_method" in payload:
                    feature_config.agg_method = payload["aggregation_method"]
                if "indicator_comp" in payload:
                    feature_config.indicator_comp = payload["indicator_comp"]
            else:
                db.add(
                    RecipeFeatureConfig(
                        recipe_id=recipe.id,
                        selected_features=payload["indicators"],
                        agg_method=payload.get("aggregation_method"),
                        indicator_comp=payload.get("indicator_comp"),
                    )
                )

        recipe.last_edited_at = datetime.utcnow()

        await db.commit()
        logger.debug("Recipe parameters updated successfully", extra={"recipe_id": recipe_id, "user_id": user_id})

        return {"status": "success", "message": "Recipe parameters updated successfully", "recipe_id": recipe_id}

    except SQLAlchemyError as db_error:
        await db.rollback()
        return create_error_response(status_code=400, message=get_user_friendly_db_error(db_error))
    except Exception as e:
        await db.rollback()
        logger.error("Error in update_recipe_params", exc_info=True, extra={"recipe_id": recipe_id, "user_id": user_id})
        return create_error_response(status_code=500, message=f"An unexpected error occurred: {e}")


@router.get("/api/v2/recipes/{recipe_id}/params")
async def get_recipe_params(
    recipe_id: str,
    request: Request,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
    db_logger: DatabaseLogger = Depends(get_db_logger),
):
    user_id = str(current_user.id)
    try:
        await db_logger.log_user_activity(
            user_id=user_id,
            activity_type=ActivityType.RECIPE_VIEW,
            description=f"Fetching recipe parameter details: {recipe_id}",
            status_code=200,
            request=request,
            log_metadata={"recipe_id": recipe_id},
        )

        # Fetch recipe with its relations
        recipe_query = (
            select(Recipe)
            .where(Recipe.id == recipe_id)
            .options(
                selectinload(Recipe.time_config),
                selectinload(Recipe.backtest_results),
            )
        )
        recipe_result = await db.execute(recipe_query)
        recipe = recipe_result.scalar_one_or_none()

        # Handle recipe not found
        if not recipe:
            await db_logger.log_error(
                error_code=ErrorCode.RECIPE_NOT_FOUND.value,
                error_type="NotFoundError",
                error_message=f"Recipe with ID {recipe_id} not found",
                user_id=user_id,
                request=request,
                context={"recipe_id": recipe_id},
            )
            return create_error_response(status_code=404, message="Recipe Not Found")

        # Check permission
        if recipe.created_by != user_id:
            await db_logger.log_error(
                error_code=ErrorCode.AUTH_INSUFFICIENT_PERMISSIONS.value,
                error_type="AuthorizationError",
                error_message=f"User {user_id} not authorized to view recipe {recipe_id}",
                user_id=user_id,
                request=request,
                context={"recipe_id": recipe_id, "recipe_owner": recipe.created_by},
            )
            return create_error_response(
                status_code=403,
                message="You don't have permission to view this recipe",
            )

        time_cfg = recipe.time_config
        backtest = recipe.backtest_results[0] if recipe.backtest_results else None

        # Fetch all model configs & features
        feature_cfg_query = select(RecipeFeatureConfig).where(
            RecipeFeatureConfig.recipe_id == recipe.id
        )
        model_cfg_query = (
            select(RecipeModelConfig, Model)
            .join(Model)
            .where(RecipeModelConfig.recipe_id == recipe.id)
        )

        feature_cfg_result, model_cfg_result = await asyncio.gather(
            db.execute(feature_cfg_query),
            db.execute(model_cfg_query),
        )

        feature_cfg = feature_cfg_result.scalar_one_or_none()
        model_cfgs = model_cfg_result.all()

        # Extract model details, hyperparams & PCA settings
        model_details, hyperparams = [], {}
        pca_enabled, pca_variance, pca_method = False, 0.4, "linear"
        prob_threshold = 0.5  # Default value
        aggregation_method = "agg_row"  # Default value
        indicator_comp = "all_rows"  # Default value
        aggregation_method_from_params = False
        indicator_comp_from_params = False
        if model_cfgs:
            # Get PCA settings & prob_threshold from the first config
            first_config, _ = model_cfgs[0]
            pca_enabled = first_config.pca_enabled if first_config.pca_enabled is not None else False
            pca_variance = first_config.pca_varience_threshold if first_config.pca_varience_threshold is not None else 0.4
            pca_method = first_config.pca_method if first_config.pca_method is not None else "linear"


            if first_config.parameters and "prob_threshold" in first_config.parameters:
                prob_threshold = first_config.parameters["prob_threshold"]
            
            if first_config.parameters and "aggregation_method" in first_config.parameters:
                aggregation_method = first_config.parameters["aggregation_method"]
                aggregation_method_from_params = True
            
            if first_config.parameters and "indicator_comp" in first_config.parameters:
                indicator_comp = first_config.parameters["indicator_comp"]
                indicator_comp_from_params = True

            for config, model in model_cfgs:
                model_details.append(
                    {
                        "model_name": model.name,
                        "description": model.description,
                        "type": model.type,
                    }
                )

                params = config.parameters or {}
                if "hyperparams" in params:
                    hyperparams[model.name] = params["hyperparams"]
                else:
                    logger.debug(
                        f"No hyperparams found for model {model.name}",
                        extra={"parameters": params},
                    )

        if feature_cfg:
            if not aggregation_method_from_params and feature_cfg.agg_method is not None:
                aggregation_method = feature_cfg.agg_method
            if not indicator_comp_from_params and feature_cfg.indicator_comp is not None:
                indicator_comp = feature_cfg.indicator_comp

        #Build response
        response = {
            "recipe_id": recipe.id,
            "name": recipe.name,
            "description": recipe.description,
            "created_by": recipe.created_by,
            "last_edited_at": recipe.last_edited_at,
            "validation_type": time_cfg.validation_type if time_cfg else None,
            "pred_horizon": time_cfg.prediction_horizon if time_cfg else None,
            "start_date": str(time_cfg.start_date) if time_cfg else None,
            "end_date": str(time_cfg.end_date) if time_cfg else None,
            "models": model_details,
            "hyperparams": hyperparams,
            "enable_pca": "Y" if pca_enabled else "N",
            "pca_variance": pca_variance,
            "pca_type": pca_method,
            "prob_threshold": prob_threshold,
            "indicators": feature_cfg.selected_features if feature_cfg else [],
            "tickers": recipe.stock_list,
            "normalization": recipe.normalization,
            "initial_investment": backtest.initial_investment if backtest else None,
            "trading_fee": backtest.trading_fee if backtest else None,
            "backtest_type": backtest.backtest_type.value if backtest else None,
            "strategy_type": backtest.strategy_type.value if backtest else None,
            "aggregation_method": aggregation_method,
            "indicator_comp": indicator_comp,
        }


        # Validation type-specific fields
        if time_cfg:
            if time_cfg.validation_type == "percent_split":
                response["is_pct"] = time_cfg.train_days
                response["oos_pct"] = time_cfg.test_days
            elif time_cfg.validation_type == "walkforward":
                response["in_sample"] = time_cfg.train_days
                response["out_of_sample"] = time_cfg.test_days

        return {"status": "success", "data": response}

    except SQLAlchemyError as db_error:
        await db.rollback()
        user_msg = get_user_friendly_db_error(db_error)
        logger.error(
            "Database error during recipe detail retrieval",
            extra={"recipe_id": recipe_id, "user_id": user_id, "error": str(db_error)},
        )
        return create_error_response(status_code=400, message=user_msg)

    except Exception as e:
        await db.rollback()
        logger.error(
            "Error in get_recipe_params",
            exc_info=True,
            extra={
                "error": str(e),
                "user_id": user_id,
                "recipe_id": recipe_id,
                "traceback": traceback.format_exc(),
            },
        )
        return create_error_response(
            status_code=500, message=f"An unexpected error occurred: {str(e)}"
        )