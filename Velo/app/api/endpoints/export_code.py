from fastapi import APIRouter, Depends, Response, Request
import os
import pandas as pd
import numpy as np
import json
import zipfile
import io
from datetime import datetime
import warnings
warnings.filterwarnings('ignore')

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import desc

from ...database.models import BacktestResult, Recipe, TimeConfiguration, User, RecipeModelConfig
from ...main_tool.new_utils.exceptions import create_error_response
from ...main_tool.utils.fetch_yfinance_data import _resolve_excel_path
from ...core.auth.authentication import get_current_active_user
from ...database.db import get_session
from ...core.logging.dependencies import get_db_logger
from ...core.logging.database_logger import DatabaseLogger
from ...core.logging.error_codes import ErrorCode
from ...services.posthog_service import posthog_service

router = APIRouter(prefix="", tags=["export_code"])


@router.get("/api/v2/download_notebook/{recipe_id}")
async def export_training_code(
    recipe_id: str,
    request: Request,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
    db_logger: DatabaseLogger = Depends(get_db_logger)
):
    """
    Export a zip file containing tickers.xlsx data and simplified training script.
    Returns a .zip file with data and minimal training code.
    """
    try:
        # Get recipe
        recipe_result = await db.execute(select(Recipe).where(Recipe.id == recipe_id))
        recipe = recipe_result.scalar_one_or_none()
        if not recipe:
            return create_error_response(status_code=404, message="Recipe not found")

        # Check permissions
        if recipe.created_by != current_user.id and current_user.role != "admin":
            return create_error_response(
                status_code=403,
                message="You don't have permission to export this recipe",
            )

        # Get time configuration
        time_config = await db.execute(select(TimeConfiguration).where(TimeConfiguration.id == recipe.time_config_id))
        time_config_result = time_config.scalar_one_or_none()
        if not time_config_result:
            return create_error_response(status_code=400, message="Recipe time configuration not found")
        
        start_date = time_config_result.start_date
        end_date = time_config_result.end_date
        prediction_horizon = time_config_result.prediction_horizon
        validation_type = time_config_result.validation_type
        train_days = time_config_result.train_days
        test_days = time_config_result.test_days
        
        if validation_type == "percent_split":
            train_days = time_config_result.train_days / 100
            test_days = time_config_result.test_days / 100
        else:
            test_days = 0.3

        # Get normalization from recipe
        normalization = recipe.normalization or "standard"
        recipe_name = recipe.name

        # Get backtest results to extract tickers and models
        backtest_result = await db.execute(select(BacktestResult).where(BacktestResult.recipe_id == recipe_id))
        backtest_result = backtest_result.scalar_one_or_none()
        if not backtest_result:
            return create_error_response(status_code=400, message="Recipe has not been executed yet")

        # Extract tickers and models from backtest results
        try:
            if isinstance(backtest_result.summary, str):
                summary = json.loads(backtest_result.summary)
            else:
                summary = backtest_result.summary

            tickers = []
            models_to_run = set()
            
            if isinstance(summary, dict):
                for ticker, data in summary.items():
                    tickers.append(ticker)
                    if isinstance(data, dict) and 'models' in data:
                        models_to_run.update(data['models'].keys())
            
            models_to_run = list(models_to_run)
            
            if not models_to_run or not tickers:
                return create_error_response(status_code=400, message="No valid models or tickers found in backtest results")
                
        except (json.JSONDecodeError, AttributeError) as e:
            return create_error_response(status_code=400, message=f"Invalid backtest results format: {str(e)}")

        # Get model configuration for PCA settings
        model_config_result = await db.execute(
            select(RecipeModelConfig)
            .where(RecipeModelConfig.recipe_id == recipe_id)
            .order_by(desc(RecipeModelConfig.created_at))
            .limit(1)
        )
        model_config = model_config_result.scalar_one_or_none()

        # Initialize PCA settings
        enable_pca = False
        pca_variance = 0.95
        pca_method = "linear"

        if model_config and model_config.parameters:
            try:
                params = model_config.parameters
                if isinstance(params, dict):
                    enable_pca = params.get('enable_pca', False)
                    pca_variance = params.get('pca_variance', 0.95)
                    pca_method = params.get('pca_method', 'linear')
            except (json.JSONDecodeError, AttributeError):
                pass

        # Fetch ticker data for the specified date range
        try:
            excel_path = _resolve_excel_path()
            if not os.path.exists(excel_path):
                return create_error_response(status_code=400, message="Source Excel file not found")
            
            xls = pd.ExcelFile(excel_path)
            ticker_dfs = {}
            
            for ticker in tickers:
                if ticker in xls.sheet_names:
                    df = pd.read_excel(xls, sheet_name=ticker, index_col=0)
                    if not df.empty:
                        # Clean column names
                        df.columns = [c.strip().lower() for c in df.columns]
                        df.index = pd.to_datetime(df.index)
                        
                        # Apply date filtering
                        start_dt = pd.to_datetime(start_date)
                        end_dt = pd.to_datetime(end_date)
                        df = df[(df.index >= start_dt) & (df.index <= end_dt)]
                        
                        if not df.empty:
                            ticker_dfs[ticker] = df
            
            if not ticker_dfs:
                return create_error_response(status_code=400, message="No data found for specified tickers and date range")
                
        except Exception as e:
            return create_error_response(status_code=400, message=f"Failed to fetch ticker data: {str(e)}")

        # Create in-memory zip file
        zip_buffer = io.BytesIO()
        
        with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zip_file:
            # Add tickers.xlsx to zip
            excel_buffer = io.BytesIO()
            with pd.ExcelWriter(excel_buffer, engine='openpyxl') as writer:
                for ticker, df in ticker_dfs.items():
                    # Reset index to make Date a column for better compatibility
                    df_export = df.reset_index()
                    df_export.to_excel(writer, sheet_name=ticker, index=False)
            
            excel_buffer.seek(0)
            zip_file.writestr('tickers.xlsx', excel_buffer.getvalue())

            # Generate simplified training script
            training_script = generate_training_script(
                tickers=tickers,
                start_date=start_date,
                end_date=end_date,
                prediction_horizon=prediction_horizon,
                normalization=normalization,
                enable_pca=enable_pca,
                pca_variance=pca_variance,
                pca_method=pca_method,
                test_size=test_days,
                models=models_to_run
            )
            
            zip_file.writestr('training_script.py', training_script)

            requirements_content = "\n".join([
                "pandas",
                "numpy",
                "scikit-learn",
                "tqdm",
                "joblib",
                "openpyxl",
            ]) + "\n"

            if "lstm" in models_to_run: 
                requirements_content = requirements_content+ "\n".join(["tensorflow"]) + "\n"
            if "xgboost" in models_to_run: 
                requirements_content = requirements_content+ "\n".join(["xgboost"]) + "\n"
            if "catboost" in models_to_run: 
                requirements_content = requirements_content + "\n".join(["catboost"]) + "\n"
            if "lightgbm" in models_to_run: 
                requirements_content = requirements_content + "\n".join(["lightgbm"]) + "\n"
            zip_file.writestr('requirements.txt', requirements_content)

        zip_buffer.seek(0)
        
        # Create filename
        filename = f"{recipe_name}_code.zip"
        
        # Track recipe code export in PostHog
        await posthog_service.track_recipe_exported(
            email=current_user.email,
            recipe_id=recipe_id,
            export_format="zip",
            user_id=str(current_user.id),
            endpoint="/api/v2/download_notebook/{recipe_id}",
            current_url=str(request.url) if request else None,
            screen_name="Recipe Code Export"
        )
        
        return Response(
            content=zip_buffer.getvalue(),
            media_type="application/zip",
            headers={"Content-Disposition": f"attachment; filename={filename}"}
        )

    except Exception as e:
        await db.rollback()
        
        # Track error in PostHog
        await posthog_service.track_error_occurred(
            user_id=str(current_user.id),
            email=str(current_user.email),
            error_code=ErrorCode.INTERNAL_SERVER_ERROR.value,
            error_type="InternalError",
            error_message=f"Error exporting code: {str(e)}",
            recipe_id=recipe_id,
            endpoint=request.url.path if hasattr(request, 'url') else f"/api/v2/download_notebook/{recipe_id}",
            current_url=str(request.url) if hasattr(request, 'url') else None,
            status_code=500,
            request_method=request.method if hasattr(request, 'method') else "GET"
        )
        
        await db_logger.log_error(
            error_code=ErrorCode.INTERNAL_SERVER_ERROR.value,
            error_type="InternalError",
            error_message=f"Error exporting code: {str(e)}",
            user_id=str(current_user.id),
            request=request,
            context={
                "recipe_id": recipe_id,
                "endpoint": "/api/v2/download_notebook/{recipe_id}",
                "operation": "export_code",
            },
        )
        return create_error_response(status_code=500, message=f"Internal server error: {str(e)}")


def generate_training_script(tickers, start_date, end_date, prediction_horizon, normalization, 
                           enable_pca, pca_variance, pca_method, test_size, models):
    """
    Generate simplified training script with only essential components
    """
    model_templates = {
        "random_forest": {
            "imports": ["from sklearn.ensemble import RandomForestClassifier"],
            "factory": "RandomForestClassifier(n_estimators=200, random_state=self.config['random_state'])",
        },
        "logistic_regression": {
            "imports": ["from sklearn.linear_model import LogisticRegression"],
            "factory": "LogisticRegression(random_state=self.config['random_state'], max_iter=1000)",
        },
        "svm": {
            "imports": ["from sklearn.svm import SVC"],
            "factory": "SVC(random_state=self.config['random_state'], probability=True)",
        },
        "gbm": {
            "imports": ["from sklearn.ensemble import HistGradientBoostingClassifier"],
            "factory": "HistGradientBoostingClassifier(random_state=self.config['random_state'])",
        },
        "knn": {
            "imports": ["from sklearn.neighbors import KNeighborsClassifier"],
            "factory": "KNeighborsClassifier(n_neighbors=5)",
        },
        "xgboost": {
            "imports": ["import xgboost as xgb"],
            "factory": (
                "xgb.XGBClassifier(n_estimators=400, learning_rate=0.05, max_depth=6, "
                "subsample=0.8, colsample_bytree=0.8, random_state=self.config['random_state'], "
                "eval_metric='logloss', n_jobs=-1)"
            ),
        },
        "lightgbm": {
            "imports": ["import lightgbm as lgb"],
            "factory": (
                "lgb.LGBMClassifier(n_estimators=400, learning_rate=0.05, num_leaves=64, "
                "subsample=0.8, colsample_bytree=0.8, random_state=self.config['random_state'])"
            ),
        },
        "catboost": {
            "imports": ["from catboost import CatBoostClassifier"],
            "factory": (
                "CatBoostClassifier(iterations=500, learning_rate=0.05, depth=6, verbose=False, "
                "random_seed=self.config['random_state'])"
            ),
        },
        "lstm": {
            "imports": [
                "from tensorflow.keras.models import Sequential",
                "from tensorflow.keras.layers import LSTM, Dense",
                "from tensorflow.keras.optimizers import Adam",
            ],
            "factory": "LSTMClassifier(units=64, epochs=20, batch_size=64)",
            "helper": """
class LSTMClassifier:
    def __init__(self, units=64, epochs=20, batch_size=64):
        self.units = units
        self.epochs = epochs
        self.batch_size = batch_size
        self.model = None

    def fit(self, X, y):
        X_arr = np.asarray(X)
        y_arr = np.asarray(y)
        X_arr = X_arr.reshape((X_arr.shape[0], 1, X_arr.shape[1]))
        model = Sequential()
        model.add(LSTM(self.units, input_shape=(1, X_arr.shape[2])))
        model.add(Dense(1, activation='sigmoid'))
        model.compile(
            loss='binary_crossentropy',
            optimizer=Adam(learning_rate=0.001),
            metrics=['accuracy']
        )
        model.fit(
            X_arr,
            y_arr,
            epochs=self.epochs,
            batch_size=self.batch_size,
            verbose=0
        )
        self.model = model
        return self

    def predict(self, X):
        X_arr = np.asarray(X)
        X_arr = X_arr.reshape((X_arr.shape[0], 1, X_arr.shape[1]))
        preds = self.model.predict(X_arr, verbose=0)
        return (preds > 0.5).astype(int).ravel()
""",
        },
    }

    unique_models: List[str] = []
    for model_name in models or []:
        if model_name not in unique_models:
            unique_models.append(model_name)

    model_import_lines: List[str] = []
    model_dict_lines: List[str] = []
    helper_blocks: List[str] = []

    for model_name in unique_models:
        template = model_templates.get(model_name.lower())
        if not template:
            continue
        for imp in template.get("imports", []):
            if imp not in model_import_lines:
                model_import_lines.append(imp)
        factory = template.get("factory")
        if factory:
            model_dict_lines.append(f"            '{model_name}': {factory},")
        helper = template.get("helper")
        if helper and helper not in helper_blocks:
            helper_blocks.append(helper.strip("\n"))

    model_imports_code = "\n".join(model_import_lines)
    if model_imports_code:
        model_imports_code += "\n"

    model_dict_code = "\n".join(model_dict_lines) if model_dict_lines else "            # No supported models configured"
    helper_code = "\n\n".join(helper_blocks)
    if helper_code:
        helper_code += "\n\n"
    
    script = f'''#!/usr/bin/env python3
"""
Simplified Model Training Script
Generated for: {", ".join(tickers)}
Date range: {start_date} to {end_date}
"""

# Data preprocessing
import pandas as pd
import numpy as np
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import StandardScaler, MinMaxScaler, RobustScaler, MaxAbsScaler, Normalizer
from sklearn.decomposition import PCA
from sklearn.metrics import accuracy_score, precision_score, recall_score, f1_score
{model_imports_code}import warnings
warnings.filterwarnings('ignore')

# Configuration
config = {{
    "tickers": {tickers},
    "start_date": "{start_date}",
    "end_date": "{end_date}",
    "prediction_horizon": {prediction_horizon},
    "normalization": "{normalization}",
    "enable_pca": {enable_pca=='Y'},
    "pca_variance": {pca_variance},
    "pca_method": "{pca_method}",
    "test_size": {test_size},
    "random_state": 42
}}

{helper_code}

class SimpleModelTrainer:
    def __init__(self, config):
        self.config = config
        self.data = {{}}
        self.models = {{}}
        self.results = {{}}
        
    def load_data(self):
        """Fetch raw data"""
        print("Loading data from tickers.xlsx...")
        
        # Load data from Excel file
        xls = pd.ExcelFile('tickers.xlsx')
        
        for ticker in self.config["tickers"]:
            if ticker in xls.sheet_names:
                df = pd.read_excel(xls, sheet_name=ticker)
                df['Date'] = pd.to_datetime(df['Date'])
                df.set_index('Date', inplace=True)
                
                # Apply date filtering
                start_date = pd.to_datetime(self.config["start_date"])
                end_date = pd.to_datetime(self.config["end_date"])
                df = df[(df.index >= start_date) & (df.index <= end_date)]
                
                self.data[ticker] = df
                print(f"Loaded {{len(df)}} rows for {{ticker}}")
        
        if not self.data:
            raise ValueError("No data loaded")
    
    def apply_aggregations_target_column(self):
        """Apply aggregations and create target column"""
        print("Applying aggregations and creating target column...")
        
        for ticker, df in self.data.items():
            df = df.copy()
            
            # Create target column (next period direction)
            df['target'] = (df['close'].shift(-self.config["prediction_horizon"]) > df['close']).astype(int)
            
            # Drop NaN rows
            df = df.dropna()
            
            # Basic features - moving averages
            df['sma_5'] = df['close'].rolling(window=5).mean()
            df['sma_10'] = df['close'].rolling(window=10).mean()
            df['sma_20'] = df['close'].rolling(window=20).mean()
            
            # Price changes
            df['pct_change_1'] = df['close'].pct_change(1)
            df['pct_change_5'] = df['close'].pct_change(5)
            
            # Volatility
            df['volatility_5'] = df['pct_change_1'].rolling(window=5).std()
            
            # Drop NaN rows from feature calculations
            df = df.dropna()
            
            self.data[ticker] = df
    
    def feature_calculation(self):
        """Calculate additional features"""
        print("Calculating features...")
        
        for ticker, df in self.data.items():
            df = df.copy()
            
            df = df.drop(columns=["ticker"], errors="ignore")
            
            # RSI
            delta = df['close'].diff()
            gain = (delta.where(delta > 0, 0)).rolling(window=14).mean()
            loss = (-delta.where(delta < 0, 0)).rolling(window=14).mean()
            rs = gain / loss
            df['rsi_14'] = 100 - (100 / (1 + rs))
            
            # Bollinger Bands
            df['bb_middle'] = df['close'].rolling(window=20).mean()
            bb_std = df['close'].rolling(window=20).std()
            df['bb_upper'] = df['bb_middle'] + (bb_std * 2)
            df['bb_lower'] = df['bb_middle'] - (bb_std * 2)
            
            # Drop NaN rows
            df = df.dropna()
            
            self.data[ticker] = df
    
    def apply_pca_if_applicable(self):
        """Apply PCA if enabled"""
        if not self.config["enable_pca"]:
            print("PCA disabled")
            return
        
        print("Applying PCA...")
        
        for ticker, df in self.data.items():
            # Separate features and target
            feature_cols = [col for col in df.columns if col != 'target']
            X = df[feature_cols]
            
            # Apply PCA
            pca = PCA(
                n_components=self.config["pca_variance"],
                random_state=self.config["random_state"]
            )
            X_pca = pca.fit_transform(X)
            
            # Create new DataFrame with PCA components
            pca_cols = [f'PC_{{i+1}}' for i in range(X_pca.shape[1])]
            df_pca = pd.DataFrame(X_pca, columns=pca_cols, index=df.index)
            df_pca['target'] = df['target'].values
            
            self.data[ticker] = df_pca
            
            print(f"{{ticker}}: Reduced {{X.shape[1]}} features to {{X_pca.shape[1]}} components")
    
    def split_train_test(self):
        """Split data into train and test sets"""
        print("Splitting into train and test sets...")
        
        for ticker, df in self.data.items():
            # Separate features and target
            feature_cols = [col for col in df.columns if col != 'target']
            X = df[feature_cols]
            y = df['target']
            
            # Split data (no shuffling for time series)
            X_train, X_test, y_train, y_test = train_test_split(
                X, y,
                test_size=self.config["test_size"],
                random_state=self.config["random_state"],
                shuffle=False
            )
            
            self.data[ticker] = {{
                'X_train': X_train,
                'X_test': X_test,
                'y_train': y_train,
                'y_test': y_test
            }}
            
            print(f"{{ticker}}: Train={{len(X_train)}}, Test={{len(X_test)}}")
    
    def normalization_only_do_the_one_that_is_applied(self):
        """Apply normalization method"""
        print(f"Applying {{self.config['normalization']}} normalization...")
        
        scaler = None
        if self.config["normalization"] == "standard":
            scaler = StandardScaler()
        elif self.config["normalization"] == "minmax":
            scaler = MinMaxScaler()
        elif self.config["normalization"] == "robust":
            scaler = RobustScaler()
        elif self.config["normalization"] == "maxabs":
            scaler = MaxAbsScaler()
        elif self.config["normalization"] == "l2":
            scaler = Normalizer()
        
        if scaler is None:
            print("No normalization applied")
            return
        
        for ticker, data in self.data.items():
            X_train_scaled = scaler.fit_transform(data['X_train'])
            X_test_scaled = scaler.transform(data['X_test'])
            
            # Convert back to DataFrame to preserve column names
            feature_cols = data['X_train'].columns
            data['X_train'] = pd.DataFrame(X_train_scaled, columns=feature_cols, index=data['X_train'].index)
            data['X_test'] = pd.DataFrame(X_test_scaled, columns=feature_cols, index=data['X_test'].index)
            
            # Store scaler for potential inverse transform
            data['scaler'] = scaler
    
    def get_model(self, model_name):
        """Get model instance"""
        models = {{
{model_dict_code}
        }}
        return models.get(model_name.lower())
    
    def train_models(self):
        """Train models and evaluate"""
        print("Training models...")
        
        models_to_train = {models}
        
        for ticker, data in self.data.items():
            print(f"\\nTraining models for {{ticker}}...")
            ticker_results = {{}}
            
            for model_name in models_to_train:
                model = self.get_model(model_name)
                if model is None:
                    print(f"  {{model_name}}: Model not found")
                    continue
                
                try:
                    # Train model
                    model.fit(data['X_train'], data['y_train'])
                    
                    # Make predictions
                    y_train_pred = model.predict(data['X_train'])
                    y_test_pred = model.predict(data['X_test'])
                    
                    # Calculate metrics
                    train_accuracy = accuracy_score(data['y_train'], y_train_pred)
                    test_accuracy = accuracy_score(data['y_test'], y_test_pred)
                    test_precision = precision_score(data['y_test'], y_test_pred, average='weighted', zero_division=0)
                    test_recall = recall_score(data['y_test'], y_test_pred, average='weighted', zero_division=0)
                    test_f1 = f1_score(data['y_test'], y_test_pred, average='weighted', zero_division=0)
                    
                    ticker_results[model_name] = {{
                        'train_accuracy': train_accuracy,
                        'test_accuracy': test_accuracy,
                        'precision': test_precision,
                        'recall': test_recall,
                        'f1_score': test_f1
                    }}
                    
                    print(f"  {{model_name}}: Train Acc={{train_accuracy:.4f}}, Test Acc={{test_accuracy:.4f}}")
                    print(f"    Precision={{test_precision:.4f}}, Recall={{test_recall:.4f}}, F1={{test_f1:.4f}}")
                    
                except Exception as e:
                    print(f"  {{model_name}}: Error - {{str(e)}}")
                    continue
            
            self.results[ticker] = ticker_results
    
    def run_all_steps(self):
        """Run all processing steps"""
        print("Starting simplified model training pipeline...")
        print("=" * 50)
        
        # Execute pipeline steps
        self.load_data()
        print()
        
        self.apply_aggregations_target_column()
        print()
        
        self.feature_calculation()
        print()
        
        self.apply_pca_if_applicable()
        print()
        
        self.split_train_test()
        print()
        
        self.normalization_only_do_the_one_that_is_applied()
        print()
        
        self.train_models()
        print()
        
        # Print final results summary
        print("=" * 50)
        print("FINAL RESULTS")
        print("=" * 50)
        
        for ticker, models in self.results.items():
            print(f"\\n{{ticker}}:")
            for model_name, metrics in models.items():
                print(f"  {{model_name}}:")
                print(f"    Test Accuracy: {{metrics['test_accuracy']:.4f}}")
                print(f"    Precision: {{metrics['precision']:.4f}}")
                print(f"    Recall: {{metrics['recall']:.4f}}")
                print(f"    F1 Score: {{metrics['f1_score']:.4f}}")

# Main execution
if __name__ == "__main__":
    # Initialize trainer
    trainer = SimpleModelTrainer(config)
    
    # Run complete pipeline
    trainer.run_all_steps()
'''
    
    return script
