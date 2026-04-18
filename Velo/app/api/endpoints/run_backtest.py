from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete
from sqlalchemy.orm import selectinload
from sqlalchemy.exc import SQLAlchemyError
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
    BacktestType,
    StrategyType,
)
from datetime import datetime
from typing import Dict, Any, Optional
from ...api.endpoints.recipe_new import determine_model_fit_status
from ...main_tool.utils.classify_predictions import classify_predictions
from ...main_tool.utils.backtest import backtest
from ...main_tool.new_utils.exceptions import create_error_response
from ...main_tool.new_utils.recipe_summary import restructure_summary_results
from ...main_tool.new_utils.user_friendly_error import get_user_friendly_db_error
from ...core.auth.authentication import get_current_active_user
from ...core.logging.dependencies import get_db_logger
from ...core.logging.database_logger import DatabaseLogger
from ...core.logging.error_codes import ErrorCode
from ...main_tool.utils.recipe_history_service import RecipeHistoryService
import pandas as pd
import numpy as np
from ...main_tool.utils.logger import logger
from ...main_tool.common.data_utils import (
    restructure_stocks_results,
    dataframe_to_dict_safe,
    clean_json_data,
)
from ...services.s3_service import s3_service
from ...main_tool.new_utils.graph_functions import (
    calculate_binned_return_analysis,
    calculate_scatter_plot_data,
)
from ...main_tool.new_utils.redis_utils import set_recipe_state
from ...services.posthog_service import posthog_service

router = APIRouter()


@router.post("/api/v2/recipes/{recipe_id}/backtest")
async def run_backtest_only(
    recipe_id: str,
    payload: Dict[str, Any],
    request: Request,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
    db_logger: DatabaseLogger = Depends(get_db_logger),
):
    """
    Run backtest on existing recipe without retraining the model.
    This endpoint uses the stored predictions from a completed recipe to run backtesting
    with different trading parameters, saving computational resources.

    Expected payload:
    {
        "initial_investment": 10000,
        "annual_risk_free_rate": 0.02,
        "trading_fee": 0.001,
        "prob_threshold": 0.5,
        "backtest_type": "fixed",  # or "compounded"
        "strategy_type": "long"    # or "short"
    }
    """

    set_recipe_state(
        recipe_id,
        "starting",
        {"message": "Initializing backtest execution", "timestamp": datetime.utcnow().isoformat(), "progress":"0%"},
        model="",
        
    )

    # Extract user ID early to avoid session issues in exception handlers
    user_id = str(current_user.id)

    # Initialize variables with defaults to avoid UnboundLocalError in exception handlers
    backtest_type = "fixed"
    strategy_type = "long"
    initial_investment = 10000
    trading_fee = 0.0
    prob_threshold = 0.5
    annual_risk_free_rate = 0.0

    # Start execution logging
    execution_log_id = None
    try:
        # Log the start of backtest execution
        execution_log_id = await db_logger.start_recipe_execution(
            recipe_id=recipe_id,
            user_id=user_id,
            execution_type="backtest",
            input_parameters=payload,
            request=request,
        )

        # Log user activity
        await db_logger.log_user_activity(
            user_id=user_id,
            activity_type=ActivityType.RECIPE_BACKTEST,
            description=f"Starting backtest for recipe {recipe_id}",
            request=request,
            log_metadata={
                "recipe_id": recipe_id,
                "payload_keys": list(payload.keys()),
                "execution_log_id": execution_log_id,
            },
        )

        # Fetch the recipe with all related data
        query = (
            select(Recipe)
            .where(Recipe.id == recipe_id)
            .where(Recipe.created_by == user_id)  # Ensure user owns the recipe
            .options(
                selectinload(Recipe.time_config), selectinload(Recipe.feature_configs)
            )
        )
        result = await db.execute(query)
        recipe = result.scalar_one_or_none()

        if not recipe:
            # Log the error
            await db_logger.log_error(
                error_code=ErrorCode.RECIPE_NOT_FOUND.value,
                error_type="RecipeNotFoundError",
                error_message=f"Recipe {recipe_id} not found or user doesn't have permission",
                user_id=user_id,
                recipe_id=recipe_id,
                execution_log_id=execution_log_id,
                request=request,
            )
            
            return create_error_response(
                status_code=404,
                message="Recipe not found or you don't have permission to access it",
            )

        # Check if recipe has stored predictions (i.e., has been trained)
        if not recipe.is_wf_pred_bt or not recipe.os_wf_pred_bt:
            # Log the validation error
            await db_logger.log_error(
                error_code=ErrorCode.RECIPE_VALIDATION_FAILED.value,
                error_type="RecipeValidationError",
                error_message="Recipe must be trained first before running backtest. No stored predictions found.",
                user_id=user_id,
                recipe_id=recipe_id,
                execution_log_id=execution_log_id,
                request=request,
            )
            
            return create_error_response(
                status_code=400,
                message="Recipe must be trained first before running backtest. No stored predictions found.",
            )

        # Get existing backtest results for default values
        existing_backtest = await db.execute(
            select(BacktestResult)
            .where(BacktestResult.recipe_id == recipe.id)
            .order_by(BacktestResult.run_at.desc())
            .limit(1)
        )
        existing_backtest = existing_backtest.scalar_one_or_none()

        # Extract parameters from payload with defaults
        initial_investment = payload.get(
            "initial_investment",
            existing_backtest.initial_investment if existing_backtest else initial_investment,
        )
        trading_fee = payload.get(
            "trading_fee", existing_backtest.trading_fee if existing_backtest else trading_fee
        )
        prob_threshold = payload.get("prob_threshold", prob_threshold)
        backtest_type = payload.get(
            "backtest_type",
            existing_backtest.backtest_type if existing_backtest else backtest_type,
        )
        strategy_type = payload.get(
            "strategy_type",
            existing_backtest.strategy_type if existing_backtest else strategy_type,
        )
        annual_risk_free_rate = payload.get(
            "annual_risk_free_rate",
            existing_backtest.annual_risk_free_rate if existing_backtest else annual_risk_free_rate,
        )

        logger.info(
            f"Starting backtest-only for recipe {recipe_id}",
            extra={
                "recipe_id": recipe_id,
                "user_id": user_id,
                "initial_investment": initial_investment,
                "trading_fee": trading_fee,
                "backtest_type": backtest_type,
            },
        )

        # Delete existing backtest results
        await db.execute(
            delete(BacktestResult).where(BacktestResult.recipe_id == recipe.id)
        )

        # Download prediction data from S3 if they are URLs, then convert to DataFrames
        is_wf_pred_bt_data = None
        os_wf_pred_bt_data = None

        set_recipe_state(
            recipe_id,
            "backtesting",
            {"message": "Backtesting", "timestamp": datetime.utcnow().isoformat(), "progress":"50%"},
            model="",
            
        )
        try:
            if not recipe.is_wf_pred_bt:
                raise ValueError("recipe.is_wf_pred_bt is None or empty")
            
            if isinstance(recipe.is_wf_pred_bt, str) and recipe.is_wf_pred_bt.startswith('https://'):
                # Download from S3
                is_wf_pred_bt_data = await s3_service.download_large_data(recipe.is_wf_pred_bt)
                if not is_wf_pred_bt_data:
                    raise ValueError("Failed to download is_wf_pred_bt data from S3")
                logger.info(f"Downloaded is_wf_pred_bt data from S3 for recipe {recipe_id}")
            else:
                # If it's not a string (i.e., it's already data), use it directly
                is_wf_pred_bt_data = recipe.is_wf_pred_bt
        except Exception as e:
            logger.error(f"Failed to get is_wf_pred_bt data for recipe {recipe_id}: {str(e)}")
            return create_error_response(
                status_code=400,
                message="Failed to retrieve in-sample prediction data. Please ensure the recipe has been trained first.",
            )

        try:
            if not recipe.os_wf_pred_bt:
                raise ValueError("recipe.os_wf_pred_bt is None or empty")
            
            if isinstance(recipe.os_wf_pred_bt, str) and recipe.os_wf_pred_bt.startswith('https://'):
                # Download from S3
                os_wf_pred_bt_data = await s3_service.download_large_data(recipe.os_wf_pred_bt)
                if not os_wf_pred_bt_data:
                    raise ValueError("Failed to download os_wf_pred_bt data from S3")
                logger.info(f"Downloaded os_wf_pred_bt data from S3 for recipe {recipe_id}")
            else:
                # If it's not a string (i.e., it's already data), use it directly
                os_wf_pred_bt_data = recipe.os_wf_pred_bt
        except Exception as e:
            logger.error(f"Failed to get os_wf_pred_bt data for recipe {recipe_id}: {str(e)}")
            return create_error_response(
                status_code=400,
                message="Failed to retrieve out-of-sample prediction data. Please ensure the recipe has been trained first.",
            )

        # Convert downloaded data to DataFrames
        if not is_wf_pred_bt_data:
            return create_error_response(
                status_code=400,
                message="In-sample prediction data is empty. Please ensure the recipe has been trained first.",
            )
        
        if not os_wf_pred_bt_data:
            return create_error_response(
                status_code=400,
                message="Out-of-sample prediction data is empty. Please ensure the recipe has been trained first.",
            )

        is_wf_pred_bt = pd.DataFrame(is_wf_pred_bt_data)
        os_wf_pred_bt = pd.DataFrame(os_wf_pred_bt_data)

        # Log parameters for debugging
        logger.debug(
            "Starting backtest with parameters:",
            extra={
                "is_wf_pred_shape": is_wf_pred_bt.shape,
                "oos_wf_pred_shape": os_wf_pred_bt.shape,
                "pred_horizon": recipe.time_config.prediction_horizon,
                "backtest_type": backtest_type,
            },
        )

        # Run classify_predictions with probability threshold
        _, os_wf_pred_bt = classify_predictions(
            is_wf_pred_bt, os_wf_pred_bt, prob_threshold
        )

        # Run backtest with new parameters
        results = backtest(
            is_wf_pred=is_wf_pred_bt,
            oos_wf_pred=os_wf_pred_bt,
            initial_investment=initial_investment,
            pred_horizon=recipe.time_config.prediction_horizon,
            trading_fee=trading_fee,
            backtest_type=backtest_type,
            annual_risk_free_rate=annual_risk_free_rate,
        )
        start_date = recipe.time_config.start_date
        end_date = recipe.time_config.end_date
        years = (end_date - start_date).days / 365.25
        logger.info(f"Years: {years}")

        # Unpack results
        is_wf_pred_bt, os_wf_pred_bt = results

        # Process results similar to create recipe
        stocks_results = {}

        # Get tickers and models from recipe configs
        model_configs = await db.execute(
            select(RecipeModelConfig, Model)
            .join(Model, RecipeModelConfig.model_id == Model.id)
            .where(RecipeModelConfig.recipe_id == recipe.id)
        )
        model_configs = model_configs.all()
        models_to_run = [model.name for _, model in model_configs]

        tickers = recipe.stock_list if recipe.stock_list else []

        for ticker in tickers:
            if ticker not in stocks_results:
                stocks_results[ticker] = {"models": {}}

            ticker_is_wf = is_wf_pred_bt[is_wf_pred_bt["Ticker"] == ticker]
            ticker_oos_wf = os_wf_pred_bt[os_wf_pred_bt["Ticker"] == ticker]

            # Skip if no results for this ticker
            if ticker_is_wf.empty or ticker_oos_wf.empty:
                logger.warning(f"No results found for ticker {ticker}")
                continue

            for model in models_to_run:
                if model not in stocks_results[ticker]["models"]:
                    stocks_results[ticker]["models"][model] = {}

                # Filter data for specific model
                model_is_wf_pred_bt = ticker_is_wf[ticker_is_wf["Model"] == model]
                model_oos_wf_pred_bt = ticker_oos_wf[ticker_oos_wf["Model"] == model]

                # Skip if no results for this model
                if model_is_wf_pred_bt.empty or model_oos_wf_pred_bt.empty:
                    logger.warning(
                        f"No results found for model {model} on ticker {ticker}"
                    )
                    continue

                # Remove last row to avoid incomplete data
                model_oos_wf_pred_bt = model_oos_wf_pred_bt.iloc[:-1]

                # Calculate metrics with error handling
                is_accuracy = (
                    float(model_is_wf_pred_bt["Accuracy_All_IS"].unique()[0])
                    if not model_is_wf_pred_bt.empty
                    and len(model_is_wf_pred_bt["Accuracy_All_IS"].unique()) > 0
                    else 0.0
                )
                oos_accuracy = (
                    float(model_oos_wf_pred_bt["Accuracy_All_OOS"].unique()[0])
                    if not model_oos_wf_pred_bt.empty
                    and len(model_oos_wf_pred_bt["Accuracy_All_OOS"].unique()) > 0
                    else 0.0
                )
                
                # Extract all metrics for overfitting status determination
                is_recall = (
                    float(model_is_wf_pred_bt["Recall_All_IS"].unique()[0])
                    if not model_is_wf_pred_bt.empty
                    and len(model_is_wf_pred_bt["Recall_All_IS"].unique()) > 0
                    else 0.0
                )
                oos_recall = (
                    float(model_oos_wf_pred_bt["Recall_All_OOS"].unique()[0])
                    if not model_oos_wf_pred_bt.empty
                    and len(model_oos_wf_pred_bt["Recall_All_OOS"].unique()) > 0
                    else 0.0
                )
                is_precision = (
                    float(model_is_wf_pred_bt["Precision_All_IS"].unique()[0])
                    if not model_is_wf_pred_bt.empty
                    and len(model_is_wf_pred_bt["Precision_All_IS"].unique()) > 0
                    else 0.0
                )
                oos_precision = (
                    float(model_oos_wf_pred_bt["Precision_All_OOS"].unique()[0])
                    if not model_oos_wf_pred_bt.empty
                    and len(model_oos_wf_pred_bt["Precision_All_OOS"].unique()) > 0
                    else 0.0
                )
                is_f1 = (
                    float(model_is_wf_pred_bt["F1 Score_All_IS"].unique()[0])
                    if not model_is_wf_pred_bt.empty
                    and len(model_is_wf_pred_bt["F1 Score_All_IS"].unique()) > 0
                    else 0.0
                )
                oos_f1 = (
                    float(model_oos_wf_pred_bt["F1 Score_All_OOS"].unique()[0])
                    if not model_oos_wf_pred_bt.empty
                    and len(model_oos_wf_pred_bt["F1 Score_All_OOS"].unique()) > 0
                    else 0.0
                )
                is_auc = (
                    float(model_is_wf_pred_bt["AUC-ROC_All_IS"].unique()[0])
                    if not model_is_wf_pred_bt.empty
                    and len(model_is_wf_pred_bt["AUC-ROC_All_IS"].unique()) > 0
                    else 0.0
                )
                oos_auc = (
                    float(model_oos_wf_pred_bt["AUC-ROC_All_OOS"].unique()[0])
                    if not model_oos_wf_pred_bt.empty
                    and len(model_oos_wf_pred_bt["AUC-ROC_All_OOS"].unique()) > 0
                    else 0.0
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
                        "recall": (
                            float(model_is_wf_pred_bt["Recall_All_IS"].unique()[0])
                            if not model_is_wf_pred_bt.empty
                            and len(model_is_wf_pred_bt["Recall_All_IS"].unique()) > 0
                            else 0.0
                        ),
                        "f1_score": (
                            float(model_is_wf_pred_bt["F1 Score_All_IS"].unique()[0])
                            if not model_is_wf_pred_bt.empty
                            and len(model_is_wf_pred_bt["F1 Score_All_IS"].unique()) > 0
                            else 0.0
                        ),
                        "auc_roc": (
                            float(model_is_wf_pred_bt["AUC-ROC_All_IS"].unique()[0])
                            if not model_is_wf_pred_bt.empty
                            and len(model_is_wf_pred_bt["AUC-ROC_All_IS"].unique()) > 0
                            else 0.0
                        ),
                        "precision": (
                            float(model_is_wf_pred_bt["Precision_All_IS"].unique()[0])
                            if not model_is_wf_pred_bt.empty
                            and len(model_is_wf_pred_bt["Precision_All_IS"].unique())
                            > 0
                            else 0.0
                        ),
                    },
                    "out_of_sample": {
                        "accuracy": oos_accuracy,
                        "recall": (
                            float(model_oos_wf_pred_bt["Recall_All_OOS"].unique()[0])
                            if not model_oos_wf_pred_bt.empty
                            and len(model_oos_wf_pred_bt["Recall_All_OOS"].unique()) > 0
                            else 0.0
                        ),
                        "f1_score": (
                            float(model_oos_wf_pred_bt["F1 Score_All_OOS"].unique()[0])
                            if not model_oos_wf_pred_bt.empty
                            and len(model_oos_wf_pred_bt["F1 Score_All_OOS"].unique())
                            > 0
                            else 0.0
                        ),
                        "auc_roc": (
                            float(model_oos_wf_pred_bt["AUC-ROC_All_OOS"].unique()[0])
                            if not model_oos_wf_pred_bt.empty
                            and len(model_oos_wf_pred_bt["AUC-ROC_All_OOS"].unique())
                            > 0
                            else 0.0
                        ),
                        "precision": (
                            float(model_oos_wf_pred_bt["Precision_All_OOS"].unique()[0])
                            if not model_oos_wf_pred_bt.empty
                            and len(model_oos_wf_pred_bt["Precision_All_OOS"].unique())
                            > 0
                            else 0.0
                        ),
                    },
                    "severe_status": severe_status,
                }

                stocks_results[ticker]["models"][model]["activity"] = {
                    "buy_and_hold": {
                        "buy_days": (
                            int(model_oos_wf_pred_bt["Total_Days"].iloc[-1])
                            if not pd.isna(model_oos_wf_pred_bt["Total_Days"].iloc[-1])
                            else 0
                        ),
                        "sell_days": 0,
                        "dollars_risked": (
                            float(int(model_oos_wf_pred_bt["Total_Days"].iloc[-1])*initial_investment)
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
                                * recipe.time_config.prediction_horizon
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
                                * recipe.time_config.prediction_horizon
                            )
                            if not pd.isna(
                                model_oos_wf_pred_bt["Model_Do_Nothing_Days"].iloc[-1]
                            )
                            else 0
                        ),
                        "dollars_risked": (
                            float(int(
                                model_oos_wf_pred_bt[
                                    model_oos_wf_pred_bt["Prediction"] == 1
                                ]["Date"].count()
                                * recipe.time_config.prediction_horizon
                            ) * initial_investment)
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
                                    float(model_oos_wf_pred_bt["BH_Value"].iloc[-1]) if not pd.isna(model_oos_wf_pred_bt["BH_Value"].iloc[-1]) else 0.0,
                                    years
                                ) if len(model_oos_wf_pred_bt) > 1 and initial_investment > 0 else 0.0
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
                                if not pd.isna(model_oos_wf_pred_bt["Model_MDD"].iloc[-1])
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
                                    float(model_oos_wf_pred_bt["Model_Value"].iloc[-1]) if not pd.isna(model_oos_wf_pred_bt["Model_Value"].iloc[-1]) else 0.0,
                                    years
                                ) if len(model_oos_wf_pred_bt) > 1 and initial_investment > 0 else 0.0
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
                # Add scatter plot and binned return calculations
                stocks_results[ticker]["models"][model]["return_scatter"] = (
                    calculate_scatter_plot_data(model_oos_wf_pred_bt)
                )

                stocks_results[ticker]["models"][model]["binned_return"] = (
                    calculate_binned_return_analysis(model_oos_wf_pred_bt)
                )

                # Add latest predictions and probabilities from existing data
                # Get the latest data for this model
                model_latest_data = model_oos_wf_pred_bt[model_oos_wf_pred_bt["Date"] == model_oos_wf_pred_bt["Date"].max()]

                # Debug logging
                logger.debug(f"Model {model} latest data shape: {model_latest_data.shape}")
                logger.debug(f"Model {model} columns: {model_oos_wf_pred_bt.columns.tolist()}")

                if not model_latest_data.empty and "Prediction" in model_latest_data.columns and "Prediction_Prob" in model_latest_data.columns:
                    stocks_results[ticker]["models"][model]["latest_predictions"] = (
                        model_latest_data["Prediction"].to_dict()
                    )
                    stocks_results[ticker]["models"][model]["latest_probabilities"] = (
                        model_latest_data["Prediction_Prob"].to_dict()
                    )
                    stocks_results[ticker]["models"][model]["latest_dates"] = (
                        pd.to_datetime(model_latest_data["Date"].max())
                    )
                    logger.debug(f"Model {model} latest predictions: {len(stocks_results[ticker]['models'][model]['latest_predictions'])}")
                else:
                    # Fallback to empty data if no latest data found
                    logger.warning(f"No latest data found for model {model}")
                    stocks_results[ticker]["models"][model]["latest_predictions"] = {}
                    stocks_results[ticker]["models"][model]["latest_probabilities"] = {}
                    stocks_results[ticker]["models"][model]["latest_dates"] = None

        # Calculate summary like in create_recipe
        final_data = restructure_stocks_results(stocks_results)
        summary = restructure_summary_results(stocks_results)

        # Clean data for JSON serialization
        is_wf_pred_bt = is_wf_pred_bt.replace([float("inf"), float("-inf")], None)
        os_wf_pred_bt = os_wf_pred_bt.replace([float("inf"), float("-inf")], None)

        # Convert DataFrames to dictionaries with safe values
        is_wf_pred_bt_dict = dataframe_to_dict_safe(is_wf_pred_bt)
        os_wf_pred_bt_dict = dataframe_to_dict_safe(os_wf_pred_bt)

        # Clean any remaining NaN values
        is_wf_pred_bt_clean = clean_json_data(is_wf_pred_bt_dict)
        os_wf_pred_bt_clean = clean_json_data(os_wf_pred_bt_dict)

        # Upload backtest large data to S3 and get S3 keys
        try:
            backtest_s3_keys = await s3_service.upload_backtest_large_data(
                recipe_id=recipe.id,
                equity_curve=final_data["equity_curve"],
                return_scatter=final_data.get("return_scatter", {}),
                binned_return=final_data.get("binned_return", {}),
                timestamp=datetime.utcnow()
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

        # Create new backtest result
        try:
            new_backtest = BacktestResult(
                recipe_id=recipe.id,
                run_at=datetime.utcnow(),
                metrics=final_data["metrics"],
                activity=final_data["activity"],
                equity_curve=backtest_s3_keys.get('equity_curve'),  # S3 key for large data
                return_scatter=backtest_s3_keys.get('return_scatter'),  # S3 key for large data
                binned_return=backtest_s3_keys.get('binned_return'),  # S3 key for large data
                latest_predictions=final_data["latest_predictions"],
                latest_probabilities=final_data["latest_probabilities"],
                summary=summary["summary"],
                trading_parameters={
                    "initial_investment": initial_investment,
                    "prob_threshold": prob_threshold,
                    "trading_fee": trading_fee,
                    "backtest_type": backtest_type,
                    "strategy_type": strategy_type,
                    "annual_risk_free_rate": annual_risk_free_rate,
                },
                backtest_type=BacktestType(backtest_type.lower()),
                initial_investment=initial_investment,
                trading_fee=trading_fee,
                annual_risk_free_rate=annual_risk_free_rate,
                strategy_type=StrategyType(strategy_type.lower()),
                total_runtime=0.0,  # No model training, so runtime is 0
            )

            db.add(new_backtest)
            await db.flush()  # Flush to make backtest_result available for snapshot


            try:
                history_service = RecipeHistoryService(db)
                history_id = await history_service.create_recipe_snapshot(
                    recipe_id=recipe.id,
                    change_type="backtest_update",
                    change_description=f"Backtest completed successfully for recipe {recipe_id}",
                    created_by=str(current_user.id)
                )
                
                logger.info(
                    "Created recipe history snapshot for backtest update",
                    extra={
                        "recipe_id": recipe.id,
                        "history_id": history_id,
                        "user_id": str(current_user.id)
                    }
                )
                
            except Exception as history_error:
                logger.error(
                    "Failed to create recipe history snapshot for backtest update",
                    extra={
                        "recipe_id": recipe.id,
                        "user_id": str(current_user.id),
                        "error": str(history_error)
                    }
                )




            await db.commit()
            
            # Track successful backtest completion in PostHog
            await posthog_service.track_backtest_completed(
                email=str(current_user.email),
                recipe_id=recipe_id,
                initial_investment=initial_investment,
                trading_fee=trading_fee,
                prob_threshold=prob_threshold,
                annual_risk_free_rate=annual_risk_free_rate,
                strategy_type=strategy_type,
                backtest_type=backtest_type,
                user_id=user_id,
                endpoint=request.url.path if hasattr(request, 'url') else None,
                current_url=str(request.url) if hasattr(request, 'url') else None
            )
            
        except SQLAlchemyError as db_error:
            await db.rollback()
            user_friendly_message = get_user_friendly_db_error(db_error)

            # Track backtest failure in PostHog
            await posthog_service.track_backtest_failed(
                email=str(current_user.email),
                recipe_id=recipe_id,
                backtest_type=backtest_type,
                error_message=str(db_error),
                user_id=user_id
            )
            
            # Log the database error
            await db_logger.log_error(
                error_code=ErrorCode.DATABASE_QUERY_FAILED.value,
                error_type=type(db_error).__name__,
                error_message=str(db_error),
                user_id=user_id,
                recipe_id=recipe_id,
                execution_log_id=execution_log_id,
                request=request,
                exception=db_error,
                context={
                    "operation": "create_backtest_result",
                    "backtest_type": backtest_type,
                    "strategy_type": strategy_type,
                },
            )

            logger.error(
                "Error creating backtest result",
                extra={
                    "recipe_id": recipe_id,
                    "user_id": user_id,
                    "error": str(db_error),
                },
            )
            return create_error_response(status_code=400, message=user_friendly_message)

        # Fetch updated recipe data for response
        query = (
            select(Recipe)
            .where(Recipe.id == recipe_id)
            .options(
                selectinload(Recipe.time_config), selectinload(Recipe.feature_configs)
            )
        )
        result = await db.execute(query)
        recipe = result.scalar_one_or_none()

        # Fetch model configs
        model_configs_query = (
            select(RecipeModelConfig, Model)
            .join(Model)
            .where(RecipeModelConfig.recipe_id == recipe_id)
        )
        model_configs_result = await db.execute(model_configs_query)
        model_configs = model_configs_result.all()

        # Fetch feature configs
        feature_configs_query = select(RecipeFeatureConfig).where(
            RecipeFeatureConfig.recipe_id == recipe_id
        )
        feature_configs_result = await db.execute(feature_configs_query)
        feature_configs = feature_configs_result.scalars().all()

        # Download large data from S3 if URLs are present
        equity_curve_data = None
        return_scatter_data = None
        binned_return_data = None

        try:
            if new_backtest and new_backtest.equity_curve:
                if isinstance(new_backtest.equity_curve, str) and new_backtest.equity_curve.startswith('https://'):
                    equity_curve_data = await s3_service.download_large_data(new_backtest.equity_curve) or {}
                    logger.info(f"Downloaded equity_curve data for recipe {recipe_id}")
                elif not isinstance(new_backtest.equity_curve, str):
                    # If it's not a string (i.e., it's already data), use it directly
                    equity_curve_data = new_backtest.equity_curve

            if new_backtest and new_backtest.return_scatter:
                if isinstance(new_backtest.return_scatter, str) and new_backtest.return_scatter.startswith('https://'):
                    return_scatter_data = await s3_service.download_large_data(new_backtest.return_scatter) or {}
                    logger.info(f"Downloaded return_scatter data for recipe {recipe_id}")
                elif not isinstance(new_backtest.return_scatter, str):
                    # If it's not a string (i.e., it's already data), use it directly
                    return_scatter_data = new_backtest.return_scatter

            if new_backtest and new_backtest.binned_return:
                if isinstance(new_backtest.binned_return, str) and new_backtest.binned_return.startswith('https://'):
                    binned_return_data = await s3_service.download_large_data(new_backtest.binned_return) or {}
                    logger.info(f"Downloaded binned_return data for recipe {recipe_id}")
                elif not isinstance(new_backtest.binned_return, str):
                    # If it's not a string (i.e., it's already data), use it directly
                    binned_return_data = new_backtest.binned_return
        except Exception as s3_error:
            logger.error(f"Failed to download large data from S3 for recipe {recipe_id}: {str(s3_error)}")
            # Continue with fallback to original values if S3 download fails

        # Construct response
        response_data = {
            "recipe": {
                "id": str(recipe.id),
                "name": recipe.name,
                "description": recipe.description,
                "stock_list": recipe.stock_list,
                "created_by": recipe.created_by,
                "status": "backtest_completed",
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
                "equity_curve": equity_curve_data if equity_curve_data is not None else (
                    new_backtest.equity_curve if new_backtest and new_backtest.equity_curve else {}
                ),
                "return_scatter": return_scatter_data if return_scatter_data is not None else (
                    new_backtest.return_scatter if new_backtest and new_backtest.return_scatter else {}
                ),
                "binned_return": binned_return_data if binned_return_data is not None else (
                    new_backtest.binned_return if new_backtest and new_backtest.binned_return else {}
                ),
                "activity": (
                    new_backtest.activity
                    if new_backtest and new_backtest.activity
                    else {}
                ),
                "backtest_type": new_backtest.backtest_type if new_backtest else None,
                "strategy_type": new_backtest.strategy_type if new_backtest else None,
                "feature_importance": (
                    new_backtest.feature_importance
                    if new_backtest and hasattr(new_backtest, "feature_importance")
                    else {}
                ),
                "total_runtime": new_backtest.total_runtime if new_backtest else None,
                "trading_parameters": (
                    new_backtest.trading_parameters
                    if new_backtest and new_backtest.trading_parameters
                    else {}
                ),
                "latest_predictions": (
                    new_backtest.latest_predictions
                    if new_backtest and new_backtest.latest_predictions
                    else {}
                ),
                "latest_probabilities": (
                    new_backtest.latest_probabilities
                    if new_backtest and new_backtest.latest_probabilities
                    else {}
                ),
                "initial_investment": (
                    new_backtest.initial_investment if new_backtest else None
                ),
                "trading_fee": new_backtest.trading_fee if new_backtest else None,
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

        # Add hyperparameters
        hyperparameters = {}
        for model_config, model in model_configs:
            if model:
                hyperparameters[model.name] = {
                    "model_id": model.id,
                    "parameters": model_config.parameters,
                }
        response_data["hyperparameters"] = hyperparameters

        # Complete execution logging
        await db_logger.complete_recipe_execution(
            execution_log_id=execution_log_id,
            status="completed",
            output_summary={
                "success": True,
                "backtest_type": backtest_type,
                "strategy_type": strategy_type,
                "initial_investment": initial_investment,
                "trading_fee": trading_fee,
                "total_runtime": 0.0,
            },
        )

        # Log successful completion
        await db_logger.log_user_activity(
            user_id=user_id,
            activity_type=ActivityType.RECIPE_BACKTEST,
            description=f"Backtest completed successfully for recipe {recipe_id}",
            request=request,
            status_code=200,
            execution_time=0.0,
            log_metadata={
                "recipe_id": recipe_id,
                "backtest_type": backtest_type,
                "strategy_type": strategy_type,
                "execution_log_id": execution_log_id,
            },
        )


        logger.info(
            f"Backtest completed successfully for recipe {recipe_id}",
            extra={
                "recipe_id": recipe_id,
                "user_id": user_id,
                "total_runtime": 0.0,
            },
        )

        set_recipe_state(
            recipe_id,
            "completed",
            {"message": "Backtesting completed", "timestamp": datetime.utcnow().isoformat(), "progress":"100%"},
            model="",
            
        )

        return {
            "status": "success",
            "message": "Backtest completed successfully",
            "data": response_data,
        }


    except Exception as e:
        await db.rollback()
        import traceback

        error_traceback = traceback.format_exc()
        
        # Track backtest failure in PostHog
        await posthog_service.track_backtest_failed(
            email=str(current_user.email),
            recipe_id=recipe_id,
            backtest_type=backtest_type,
            error_message=str(e),
            user_id=user_id
        )
        
        # Track error in PostHog
        await posthog_service.track_error_occurred(
            user_id=user_id,
            error_code=ErrorCode.BACKTEST_EXECUTION_FAILED.value,
            error_message=str(e),
            error_type=type(e).__name__,
            email=str(current_user.email),
            endpoint=f"/api/v2/recipes/{recipe_id}/backtest",
            recipe_id=recipe_id,
            stack_trace=error_traceback,
            request_method="POST",
            status_code=500
        )
        
        # Log the error to database
        try:
            await db_logger.log_error(
                error_code=ErrorCode.BACKTEST_EXECUTION_FAILED.value,
                error_type=type(e).__name__,
                error_message=str(e),
                user_id=user_id,
                recipe_id=recipe_id,
                execution_log_id=execution_log_id,
                request=request,
                exception=e,
                context={
                    "function": "run_backtest_only",
                    "payload_keys": list(payload.keys()) if payload else [],
                },
            )
            
            # Complete execution logging with failure status
            if execution_log_id:
                await db_logger.complete_recipe_execution(
                    execution_log_id=execution_log_id,
                    status="failed",
                    error_details={
                        "error_type": type(e).__name__,
                        "error_message": str(e),
                        "stack_trace": error_traceback,
                    },
                )
        except Exception as log_error:
            logger.error(f"Failed to log error to database: {str(log_error)}")

        logger.error(
            "Error in run_backtest_only",
            exc_info=True,
            extra={
                "error": str(e),
                "traceback": error_traceback,
                "user_id": user_id,
                "recipe_id": recipe_id,
            },
        )
        return create_error_response(
            status_code=500,
            message=f"An unexpected error occurred during backtest: {str(e)}",
        )
