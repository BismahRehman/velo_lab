import os
import time
import traceback
from datetime import datetime
from fastapi import HTTPException
from ..utils.backtest import backtest
from ..utils.run_model import run_model
from ..utils.filter_nth import filter_nth
from ..utils.filter_agg import filter_agg
from ..utils.target_column import target_column

# from ..utils.results_archive import results_archive
from ..utils.fetch_yfinance_data import fetch_yfinance_data
from ..utils.walkforward_validation import walkforward_validation
from ..utils.get_most_recent_results import get_most_recent_results
from ..utils.calculate_technical_indicators import calculate_technical_indicators
from ..utils.results_archive import results_archive
from ..utils.classify_predictions import classify_predictions
from .date_validation import validate_walkforward_params
from .hyperparameter_validation import validate_hyperparams
from .exceptions import create_error_response
from ..utils.logger import logger  # Use the centralized logger
import pandas as pd
from ..utils.simple_split import percent_split
from ..new_utils.redis_utils import set_recipe_state


async def run_models(
        indicators,
        prob_threshold,
        tickers,
        start_date,
        end_date,
        pred_horizon,
        in_sample,
        out_of_sample,
        models_to_run,
        norm_method,
        enable_pca,
        pca_variance,
        pca_type,
        include_ohlcv,
        feature_importance_switch,
        initial_investment,
        trading_fee,
        backtest_type,
        strategy_type,
        annual_risk_free_rate,
        indicator_comp,
        aggregation_method,
        models_parameters,
        recipe_id,
        split_type,
        is_pct,
        oos_pct
):
    hyperparams = {
        "xgboost": {
            "n_estimators": 200,  # Number of boosting rounds (Typical range: 100-1000)
            "learning_rate": 0.5,  # Learning rate (eta) (Typical range: 0.01-0.3)
            "max_depth": 3,  # Maximum depth of each tree (Typical range: 3-10)
            "min_child_weight": 6,  # Minimum sum of instance weight (hessian) in a child (Typical range: 1-10)
            "subsample": 0.5,  # Fraction of training data to use for each tree (Typical range: 0.5-1.0)
            "colsample_bytree": 0.4,  # Fraction of features to consider for each tree (Typical range: 0.5-1.0)
            "gamma": 1,  # Minimum loss reduction required to make a split (Typical range: 0-5)
            "reg_alpha": 0,  # L1 regularization term on weights (Typical range: 0-10)
            "reg_lambda": 1.0,  # L2 regularization term on weights (Typical range: 0-10)
            "scale_pos_weight": 1,
            # Balancing of positive and negative weights (Typical range: 1-100, depending on class imbalance)
            "objective": "binary:logistic",  # For binary classification (Choose according to the task)
            "max_bin": 512,  # Maximum number of bins for histogram-based splits (Typical range: 128-512)
        },
        "random_forest": {
            "n_estimators": 100,  # Number of trees in the forest (Typical range: 100-1000)
            "max_depth": 5,  # Maximum depth of each tree (Typical range: None or 3-30; None allows full depth)
            "min_samples_split": 2,
            # Minimum number of samples required to split an internal node (Typical range: 2-10)
            "min_samples_leaf": 1,  # Minimum number of samples required to be at a leaf node (Typical range: 1-5)
            "max_features": "sqrt",
            # Number of features to consider when looking for the best split (Typical values: 'sqrt', 'log2', None)
            "bootstrap": True,  # Whether to use bootstrapped samples for building trees (Typical values: True, False)
            "criterion": "gini",  # Function to measure the quality of a split (Typical values: 'gini', 'entropy')
            "class_weight": "balanced",
            # Weights associated with classes (Typical values: None, 'balanced', 'balanced_subsample')
            "oob_score": False,  # Whether to use out-of-bag samples to estimate accuracy (Typical values: True, False)
        },
        "lightgbm": {
            "n_estimators": 1000,  # Number of boosting rounds (Typical range: 100-2000)
            "learning_rate": 0.1,  # Learning rate (Typical range: 0.01-0.3)
            "num_leaves": 50,
            # Maximum number of leaves in each tree (Typical range: 31-256; larger values increase model complexity)
            "max_depth": 7,  # Maximum depth of each tree (Typical range: -1 or 3-15; -1 means no limit)
            "min_child_samples": 50,
            # Minimum number of data points in a leaf (Typical range: 10-100; larger values reduce overfitting)
            "subsample": 0.8,  # Fraction of training data to use for each tree (Typical range: 0.5-1.0)
            "colsample_bytree": 0.8,  # Fraction of features to consider for each tree (Typical range: 0.5-1.0)
            "lambda_l1": 0.1,
            # L1 regularization term on weights (Typical range: 0-10; higher values reduce model complexity)
            "lambda_l2": 0.1,
            # L2 regularization term on weights (Typical range: 0-10; higher values reduce overfitting)
            "objective": "binary",
            # Loss function for binary classification (Typical values: 'binary', 'multiclass', 'regression')
            "scale_pos_weight": 8,
            # Balancing of positive and negative weights (Typical range: 1-100; use for imbalanced datasets)
        },
        "svm": {
            "C": 1.0,  # Regularization parameter (Typical range: 0.01-100)
            "kernel": "rbf",  # Specifies the kernel type (Typical options: 'linear', 'poly', 'rbf', 'sigmoid')
            "gamma": "scale",
            # Kernel coefficient for 'rbf', 'poly', and 'sigmoid' (Typical options: 'scale', 'auto', or a float value)
            "degree": 3,  # Degree of the polynomial kernel function ('poly') (Typical range: 2-5)
            "coef0": 0.0,  # Independent term in kernel function for 'poly' and 'sigmoid' (Typical range: 0-10)
            "shrinking": True,  # Whether to use the shrinking heuristic (Typical values: True, False)
            "tol": 1e-3,  # Tolerance for stopping criteria (Typical range: 1e-4 to 1e-2)
            "max_iter": -1,  # Maximum number of iterations (Typical values: -1 (no limit) or a positive integer)
        },
        "gbm": {
            "n_estimators": 450,  # Number of boosting rounds (Typical range: 100-1000)
            "learning_rate": 0.01,  # Learning rate (shrinkage) (Typical range: 0.01-0.3)
            "max_depth": 3,  # Maximum depth of each tree (Typical range: 3-10)
            "min_samples_split": 20,  # Minimum number of samples required to split a node (Typical range: 2-10)
            "min_samples_leaf": 1,  # Minimum number of samples required to be at a leaf node (Typical range: 1-5)
            "subsample": 1.0,  # Fraction of training data used for each tree (Typical range: 0.5-1.0)
            "max_features": "sqrt",
            # Number of features to consider when looking for the best split (Typical options: 'sqrt', 'log2', None)
            "loss": "exponential",  # Loss function to optimize (Typical options: 'exponential' or 'log_loss')
            "criterion": "squared_error",
            # Function to measure quality of a split (Typical options: 'friedman_mse', 'squared_error')
            "min_impurity_decrease": 0.0,  # Minimum impurity decrease required to split a node (Typical range: 0-0.1)
            "warm_start": False,  # Reuse previous results to add more estimators (Typical values: True, False)
            "validation_fraction": 0.25,
            # Fraction of training data to use as validation data (Typical range: 0.1-0.3, relevant if 'n_iter_no_change' is used)
            "n_iter_no_change": None,
            # Number of iterations with no improvement for early stopping (Typical range: 5-20, used with 'validation_fraction')
            "tol": 1e-4,
        },
        "logistic_regression": {
            "penalty": "l2",  # Regularization type (Typical options: 'l1', 'l2', 'elasticnet', 'none')
            "C": 1.0,  # Inverse of regularization strength (Typical range: 0.001-100)
            "solver": "saga",
            # Optimization algorithm to use (Typical options: 'lbfgs', 'liblinear', 'saga', 'newton-cg')
            "max_iter": 100,  # Maximum number of iterations for convergence (Typical range: 50-1000)
            "tol": 0.0001,  # Tolerance for stopping criteria (Typical range: 1e-5 to 1e-3)
            "fit_intercept": True,  # Whether to include an intercept (Typical values: True, False)
            "class_weight": None,
            # Adjusts weights for classes (Typical options: None, 'balanced', dict of class weights)
            "multi_class": "auto",  # Multi-class strategy (Typical options: 'auto', 'ovr', 'multinomial')
            "l1_ratio": None,  # Elastic net mixing parameter (Typical range: 0-1, used only with 'elasticnet' penalty)
        },
        "catboost": {
            "iterations": 100,  # Number of boosting rounds (Typical range: 100-1000)
            "learning_rate": 0.1,  # Learning rate (Typical range: 0.01-0.3)
            "depth": 6,  # Depth of each tree (Typical range: 3-10)
            "l2_leaf_reg": 3.0,  # L2 regularization term on leaf weights (Typical range: 1-10)
            "border_count": 254,  # Number of splits for numerical features (Typical range: 32-255)
            "bootstrap_type": "Bayesian",
            # Type of sampling for bootstrapping (Typical options: 'Bayesian', 'Bernoulli', 'No', 'Poisson')
            "bagging_temperature": 1.0,
            # Temperature for Bayesian bootstrap (Typical range: 0-10, used with 'Bayesian')
            "random_strength": 1.0,  # Strength of random feature weights for splits (Typical range: 0-10)
            "early_stopping_rounds": 10,  # Stops training if no improvement is observed (Typical range: 10-100)
        },
        "lstm": {
            "sequence_length": 2,
            "layers": [64, 64],
            "dropout": [0.2, 0.2],
            "recurrent_dropout": [0, 0],  # don't change, keep as 0
            "output_units": 1,
            "output_activation": "sigmoid",
            "optimizer": "adam",
            "loss": "binary_crossentropy",
            "epochs": 30,
            "batch_size": 512,
            "learning_rate": 0.005,
            "lstm_activation": "tanh",
        },
        "dnn": {
            "layers": [256, 128, 64],
            "dropout": [0.2, 0.2],
            "output_units": 1,
            "output_activation": "sigmoid",
            "optimizer": "adam",
            "loss": "binary_crossentropy",
            "epochs": 30,
            "batch_size": 64,
            "learning_rate": 0.001,
        },
        "cnn": {
            "filters": [32, 64],
            "kernel_size": 3,
            "conv_activation": "relu",
            "pooling": "max",
            "dense_layers": [64],
            "dropout": [0.2],
            "output_units": 1,
            "output_activation": "sigmoid",
            "optimizer": "adam",
            "loss": "binary_crossentropy",
            "epochs": 30,
            "batch_size": 64,
            "learning_rate": 0.001,
        },
        "rnn": {
            "sequence_length": 2,
            "layers": [64, 64],
            "dropout": [0.2, 0.2],
            "recurrent_dropout": [0, 0],
            "output_units": 1,
            "output_activation": "sigmoid",
            "optimizer": "adam",
            "loss": "binary_crossentropy",
            "epochs": 30,
            "batch_size": 64,
            "learning_rate": 0.001,
            "rnn_activation": "tanh",
        },
        "knn": {
            "n_neighbors": 5,  # Number of neighbors to use (Typical range: 1–50)
            "weights": "uniform",  # Weight function used in prediction (Typical options: 'uniform', 'distance')
            "algorithm": "auto",
            # Algorithm used to compute nearest neighbors (Typical options: 'auto', 'ball_tree', 'kd_tree', 'brute')
            "leaf_size": 30,  # Leaf size passed to BallTree or KDTree (Typical range: 10–100)
            "p": 2,  # Power parameter for the Minkowski metric (2 = Euclidean, 1 = Manhattan)
            "metric": "minkowski",
            # Distance metric (Typical options: 'minkowski', 'euclidean', 'manhattan', 'chebyshev')
            "metric_params": None,  # Additional parameters for the metric (if any)
            "n_jobs": -1,  # Number of parallel jobs to run (-1 means all cores)
        },
        "ann": {
            "hidden_layer_sizes": (128, 64),  # Neurons per hidden layer
            "activation": "relu",  # Hidden layer activation
            "solver": "adam",  # Optimization algorithm
            "alpha": 0.0001,  # L2 regularization
            "learning_rate": "adaptive",  # Learning rate schedule
            "learning_rate_init": 0.001,  # Initial learning rate
            "max_iter": 200,  # Training iterations
            "batch_size": "auto",  # Minibatch size
            "early_stopping": True,  # Enable early stopping
            "validation_fraction": 0.1,  # Validation split for early stopping
            "shuffle": True,  # Shuffle every iteration
        },

    }
    if models_parameters:
        for model, parameters in models_parameters.items():
            if model in hyperparams:
                if "hyperparams" in parameters:
                    hyperparams[model].update(
                        {
                            param: value
                            for param, value in parameters["hyperparams"].items()
                            if param in hyperparams[model]
                        }
                    )
                else:
                    # Handle direct hyperparams structure (from payload)
                    hyperparams[model].update(
                        {
                            param: value
                            for param, value in parameters.items()
                            if param in hyperparams[model]
                        }
                    )

    try:
        start_time = time.time()
        logger.info(
            "Starting model training with preloaded data only",
            extra={
                "tickers": tickers,
                "models": models_to_run,
                "start_date": start_date,
                "end_date": end_date,
                "pred_horizon": pred_horizon,
                "operation": "model_training",
            },
        )

        # Source label for results archive; may remain empty when loading from Excel
        saved_data_file = ""

        logger.info(
            "Fetching market data from preloaded sources",
            extra={
                "tickers": tickers,
                "start_date": start_date,
                "end_date": end_date,
                "operation": "model_training",
            },
        )
        set_recipe_state(
            recipe_id=recipe_id,
            state="fetching_data",
            additional_data={
                "models": f"{', '.join(models_to_run) if models_to_run else 'Unknown'}",
                "message": "Fetching required data"
            }
        )
        # Use the unified preloaded loader which tries:
        # 1) explicit CSV (none provided here)
        # 2) CSVs in data_files folder
        # 3) Excel workbook with one sheet per ticker
        df = fetch_yfinance_data(tickers, start_date, end_date, saved_data_file="")

        logger.info(
            "Market data loaded successfully",
            extra={
                "tickers": tickers,
                "data_shape": df.shape,
                "operation": "model_training",
            },
        )

        logger.info(
            "Calculating target column",
            extra={"pred_horizon": pred_horizon, "operation": "model_training"},
        )
        df_target = target_column(df, pred_horizon)

        if split_type == "walkforward":
            logger.info(
                "Processing technical indicators",
                extra={
                    "indicator_comp": indicator_comp,
                    "aggregation_method": aggregation_method,
                    "operation": "model_training",
                },
            )
            if indicator_comp == "all_rows" and aggregation_method == "nth_row":
                df_indicators_full, df_indicators = calculate_technical_indicators(
                    df_target, indicators
                )
                df_filtered = filter_nth(df_indicators, pred_horizon)
                is_wf, oos_wf = walkforward_validation(
                    df_filtered, in_sample, out_of_sample
                )

            elif indicator_comp == "all_rows" and aggregation_method == "agg_row":
                df_indicators_full, df_indicators = calculate_technical_indicators(
                    df_target, indicators
                )
                df_filtered = filter_agg(df_indicators, pred_horizon)
                is_wf, oos_wf = walkforward_validation(
                    df_filtered, in_sample, out_of_sample
                )

            elif indicator_comp == "agg_rows" and aggregation_method == "nth_row":
                df_filtered = filter_nth(df_target, pred_horizon)
                df_indicators_full, df_indicators = calculate_technical_indicators(
                    df_filtered, indicators
                )
                is_wf, oos_wf = walkforward_validation(
                    df_indicators, in_sample, out_of_sample
                )

            elif indicator_comp == "agg_rows" and aggregation_method == "agg_row":
                df_filtered = filter_agg(df_target, pred_horizon)
                df_indicators_full, df_indicators = calculate_technical_indicators(
                    df_filtered, indicators
                )
                is_wf, oos_wf = walkforward_validation(
                    df_indicators, in_sample, out_of_sample
                )
        elif split_type == "percent_split":
            logger.info(
                "Processing technical indicators for percent split",
                extra={
                    "indicator_comp": indicator_comp,
                    "aggregation_method": aggregation_method,
                    "operation": "model_training",
                },
            )
            if indicator_comp == "all_rows" and aggregation_method == "nth_row":
                df_indicators_full, df_indicators = calculate_technical_indicators(
                    df_target, indicators
                )
                df_filtered = filter_nth(df_indicators, pred_horizon)
                is_wf, oos_wf = percent_split(df_filtered, is_pct, oos_pct)

            elif indicator_comp == "all_rows" and aggregation_method == "agg_row":
                df_indicators_full, df_indicators = calculate_technical_indicators(
                    df_target, indicators
                )
                df_filtered = filter_agg(df_indicators, pred_horizon)
                is_wf, oos_wf = percent_split(df_filtered, is_pct, oos_pct)

            elif indicator_comp == "agg_rows" and aggregation_method == "nth_row":
                df_filtered = filter_nth(df_target, pred_horizon)
                df_indicators_full, df_indicators = calculate_technical_indicators(
                    df_filtered, indicators
                )
                is_wf, oos_wf = percent_split(df_indicators, is_pct, oos_pct)

            elif indicator_comp == "agg_rows" and aggregation_method == "agg_row":
                df_filtered = filter_agg(df_target, pred_horizon)
                df_indicators_full, df_indicators = calculate_technical_indicators(
                    df_filtered, indicators
                )
                is_wf, oos_wf = percent_split(df_indicators, is_pct, oos_pct)

        # Convert include_ohlcv boolean to list of column names
        if include_ohlcv is True:
            include_ohlcv_list = ['Open', 'High', 'Low', 'Close', 'Volume']
        elif include_ohlcv is False:
            include_ohlcv_list = []
        else:
            include_ohlcv_list = include_ohlcv  # Assume it's already a list

        is_wf_pred, oos_wf_pred, model_runtime, feature_importance_class_1 = await run_model(
            is_wf,
            oos_wf,
            models_to_run,
            hyperparams,
            pred_horizon,
            norm_method,
            enable_pca,
            pca_variance,
            pca_type,
            include_ohlcv_list,
            feature_importance_switch,
            recipe_id,
        )
        logger.info(
            "Model training completed",
            extra={
                "models": models_to_run,
                "runtime": model_runtime,
                "operation": "model_training",
            },
        )

        logger.info(
            "Running backtest",
            extra={
                "prob_threshold": prob_threshold,
                "initial_investment": initial_investment,
                "operation": "model_training",
            },
        )
        is_wf_pred_class, oos_wf_pred_class = classify_predictions(
            is_wf_pred, oos_wf_pred, prob_threshold
        )
        is_wf_pred_bt, oos_wf_pred_bt = backtest(
            is_wf_pred_class,
            oos_wf_pred_class,
            initial_investment,
            pred_horizon,
            trading_fee,
            annual_risk_free_rate,
            backtest_type,
        )

        logger.info(
            "Fetching most recent results",
            extra={"tickers": tickers, "operation": "model_training"},
        )
        oos_results_latest, oos_results_yesterday = get_most_recent_results(
            oos_wf_pred_bt, is_wf_pred_bt
        )

        end_time = time.time()
        total_runtime = end_time - start_time

        logger.info(
            "Model execution completed successfully",
            extra={
                "tickers": tickers,
                "models": models_to_run,
                "total_runtime": total_runtime,
                "operation": "model_training",
            },
        )

        logger.info(
            "Archiving and saving results",
            extra={"tickers": tickers, "operation": "model_training"},
        )
        oos_results_yesterday_results_archive = results_archive(
            oos_results_yesterday,
            tickers,
            start_date,
            end_date,
            include_ohlcv,
            indicators,
            pred_horizon,
            in_sample,
            out_of_sample,
            initial_investment,
            models_to_run,
            hyperparams,
            model_runtime,
            total_runtime,
            trading_fee,
            prob_threshold,
            norm_method,
            enable_pca,
            pca_variance,
            pca_type,
            annual_risk_free_rate,
            aggregation_method,
            indicator_comp,
            saved_data_file,
            feature_importance_switch,
        )

        oos_results_yesterday_results_archive.to_excel(
            "output.xlsx", sheet_name="Sheet1", index=False
        )
        oos_wf_pred_bt.to_excel("oos_wf_pred_bt.xlsx", sheet_name="Sheet1", index=False)
        # feature_importance_class_1.to_excel("feature_importance_class_1.xlsx",index=False)
        return (
            is_wf_pred_bt,
            oos_wf_pred_bt,
            oos_results_latest,
            oos_results_yesterday_results_archive,
            total_runtime,
            feature_importance_class_1,
        )

    except Exception as e:
        error_traceback = traceback.format_exc()
        logger.error(
            "Error in model training",
            exc_info=True,
            extra={
                "error": str(e),
                "traceback": error_traceback,
                "tickers": tickers,
                "models": models_to_run,
                "operation": "model_training",
            },
        )
        # Re-raise the exception instead of returning error response
        # This maintains the function's return type contract
        raise Exception(f"Error in running the model: {str(e)}") from e
