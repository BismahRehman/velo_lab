"""
Recipe History Service
Handles recipe snapshot creation, history tracking, and reversion functionality.
Updated to handle new large data fields: return_scatter and binned_return
"""

from datetime import datetime
from typing import Dict, Any, List, Optional, Tuple
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, and_, desc
from sqlalchemy.orm import selectinload

from ...database.models import (
    Recipe, RecipeHistory, RecipeSnapshot, TimeConfigSnapshot,
    FeatureConfigSnapshot, ModelConfigSnapshot, BacktestSnapshot,
    RecipeFeatureConfig, RecipeModelConfig, TimeConfiguration, Model, BacktestResult
)
from ...services.s3_service import s3_service
from ...database.db import get_session


class RecipeHistoryService:
    """Service for managing recipe history and snapshots"""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def create_recipe_snapshot(
        self,
        recipe_id: str,
        change_type: str,
        change_description: Optional[str] = None,
        created_by: str = None,
        backtest_result_id: Optional[str] = None
    ) -> str:
        """
        Create a complete snapshot of a recipe and all its related data.
        Returns the history_id of the created snapshot.
        """
        try:
            # Get the current recipe with all related data
            # Note: model_configs has lazy="dynamic" so we can't use selectinload for it
            recipe_query = (
                select(Recipe)
                .where(Recipe.id == recipe_id)
                .options(
                    selectinload(Recipe.time_config),
                    selectinload(Recipe.feature_configs),
                    selectinload(Recipe.backtest_results)
                )
            )
            result = await self.db.execute(recipe_query)
            recipe = result.scalar_one_or_none()

            if not recipe:
                raise ValueError(f"Recipe with id {recipe_id} not found")

            # Get the next version number for this recipe
            version_query = (
                select(func.max(RecipeHistory.version_number))
                .where(RecipeHistory.recipe_id == recipe_id)
            )
            version_result = await self.db.execute(version_query)
            next_version = (version_result.scalar() or 0) + 1

            # Create the main history record
            history = RecipeHistory(
                recipe_id=recipe_id,
                version_number=next_version,
                created_by=created_by or recipe.created_by,
                change_type=change_type,
                change_description=change_description
            )
            self.db.add(history)
            await self.db.flush()  # Get the history ID

            # Create recipe snapshot (including S3 keys for large fields)
            recipe_snapshot = RecipeSnapshot(
                history_id=history.id,
                name=recipe.name,
                description=recipe.description,
                status=recipe.status,
                stock_list=recipe.stock_list,
                normalization=recipe.normalization,
                created_at=recipe.created_at,
                last_edited_at=recipe.last_edited_at,
                # Store S3 keys for large data fields
                is_wf_pred_bt=recipe.is_wf_pred_bt,
                os_wf_pred_bt=recipe.os_wf_pred_bt
            )
            self.db.add(recipe_snapshot)

            # Create time configuration snapshot
            if recipe.time_config:
                # Use fallback default if validation_type not present (for old time configs)
                validation_type = getattr(recipe.time_config, 'validation_type', 'walkforward')
                time_config_snapshot = TimeConfigSnapshot(
                    history_id=history.id,
                    start_date=recipe.time_config.start_date,
                    end_date=recipe.time_config.end_date,
                    prediction_horizon=recipe.time_config.prediction_horizon,
                    validation_type=validation_type,
                    train_days=recipe.time_config.train_days,
                    test_days=recipe.time_config.test_days,
                    created_at=recipe.time_config.created_at
                )
                self.db.add(time_config_snapshot)

            # Create feature configuration snapshots
            for feature_config in recipe.feature_configs:
                feature_snapshot = FeatureConfigSnapshot(
                    history_id=history.id,
                    selected_features=feature_config.selected_features,
                    indicator_comp=feature_config.indicator_comp,
                    agg_method=feature_config.agg_method,
                    created_at=feature_config.created_at
                )
                self.db.add(feature_snapshot)

            # Create model configuration snapshots
            # Since model_configs is lazy="dynamic", we need to query it separately
            # Order by created_at DESC to get the most recent configs first
            model_configs_query = (
                select(RecipeModelConfig)
                .where(RecipeModelConfig.recipe_id == recipe_id)
                .order_by(RecipeModelConfig.created_at.desc())
            )
            model_configs_result = await self.db.execute(model_configs_query)
            model_configs = model_configs_result.scalars().all()

            # Save only the most recently updated config for each unique model_id
            seen_model_ids = set()
            for model_config in model_configs:
                # Skip if we've already saved a more recent config for this model_id
                if model_config.model_id in seen_model_ids:
                    continue
                seen_model_ids.add(model_config.model_id)
                
                # Get the model name separately since we can't eager load it
                model_query = select(Model).where(Model.id == model_config.model_id)
                model_result = await self.db.execute(model_query)
                model = model_result.scalar_one_or_none()
                model_name = model.name if model else "Unknown Model"

                model_snapshot = ModelConfigSnapshot(
                    history_id=history.id,
                    model_id=model_config.model_id,
                    model_name=model_name,
                    parameters=model_config.parameters,
                    pca_enabled=model_config.pca_enabled,
                    pca_varience_threshold=model_config.pca_varience_threshold,
                    pca_method=model_config.pca_method,
                    created_at=model_config.created_at
                )
                self.db.add(model_snapshot)

            # Create backtest result snapshots
            # If backtest_result_id is provided, only snapshot that specific result
            if backtest_result_id:
                backtest_query = select(BacktestResult).where(BacktestResult.id == backtest_result_id)
                backtest_result_exec = await self.db.execute(backtest_query)
                backtests_to_snapshot = [backtest_result_exec.scalar_one_or_none()]
            else:
                # Snapshot all backtest results for the recipe
                backtests_to_snapshot = recipe.backtest_results
            
            for backtest in backtests_to_snapshot:
                if not backtest:
                    continue
                    
                backtest_snapshot = BacktestSnapshot(
                    history_id=history.id,
                    run_at=backtest.run_at,
                    metrics=backtest.metrics,
                    activity=backtest.activity,
                    summary=backtest.summary,
                    feature_importance=backtest.feature_importance,
                    trading_parameters=backtest.trading_parameters,
                    initial_investment=backtest.initial_investment,
                    trading_fee=backtest.trading_fee,
                    annual_risk_free_rate=backtest.annual_risk_free_rate,
                    backtest_type=backtest.backtest_type if backtest.backtest_type else None,
                    strategy_type=backtest.strategy_type if backtest.strategy_type else None,
                    latest_predictions=backtest.latest_predictions,
                    latest_probabilities=backtest.latest_probabilities,
                    latest_date=backtest.latest_date,
                    total_runtime=backtest.total_runtime,
                    # Store S3 keys for large data fields
                    equity_curve=backtest.equity_curve,
                    return_scatter=backtest.return_scatter,
                    binned_return=backtest.binned_return
                )
                self.db.add(backtest_snapshot)
                await self.db.flush()  # Get the backtest snapshot ID

                # Large data is now stored as S3 keys directly in BacktestSnapshot
                # No need for separate BacktestLargeData table

            # Large recipe data is now stored as S3 keys directly in RecipeSnapshot
            # No need for separate RecipeLargeData table

            # Don't commit here - let the calling code handle the commit
            # await self.db.commit()
            return history.id

        except Exception as e:
            await self.db.rollback()
            raise e

    async def get_recipe_history(self, recipe_id: str) -> List[Dict[str, Any]]:
        """Get the complete history of a recipe"""
        try:
            query = (
                select(RecipeHistory)
                .where(RecipeHistory.recipe_id == recipe_id)
                .order_by(RecipeHistory.version_number.desc())
                .options(
                    selectinload(RecipeHistory.recipe_snapshot),
                    selectinload(RecipeHistory.time_config_snapshot),
                    selectinload(RecipeHistory.feature_config_snapshots),
                    selectinload(RecipeHistory.model_config_snapshots),
                    selectinload(RecipeHistory.backtest_snapshots)
                )
            )
            result = await self.db.execute(query)
            histories = result.scalars().all()

            history_list = []
            for history in histories:
                history_data = {
                    "id": history.id,
                    "version_number": history.version_number,
                    "created_at": history.created_at.isoformat(),
                    "change_type": history.change_type,
                    "change_description": history.change_description,
                    "recipe_snapshot": {
                        "name": history.recipe_snapshot.name,
                        "description": history.recipe_snapshot.description,
                        "status": history.recipe_snapshot.status,
                        "stock_list": history.recipe_snapshot.stock_list,
                        "normalization": history.recipe_snapshot.normalization
                    } if history.recipe_snapshot else None,
                    "time_config": {
                        "start_date": history.time_config_snapshot.start_date.isoformat(),
                        "end_date": history.time_config_snapshot.end_date.isoformat(),
                        "prediction_horizon": history.time_config_snapshot.prediction_horizon,
                        "validation_type": getattr(history.time_config_snapshot, 'validation_type', 'walkforward'),
                        "train_days": history.time_config_snapshot.train_days,
                        "test_days": history.time_config_snapshot.test_days
                    } if history.time_config_snapshot else None,
                    "feature_configs": [
                        {
                            "selected_features": config.selected_features,
                            "indicator_comp": config.indicator_comp,
                            "agg_method": config.agg_method,
                            "created_at": config.created_at.isoformat()
                        }
                        for config in history.feature_config_snapshots
                    ],
                    "model_configs": [
                        {
                            "model_id": config.model_id,
                            "model_name": config.model_name,
                            "parameters": config.parameters,
                            "pca_enabled": config.pca_enabled,
                            "pca_varience_threshold": config.pca_varience_threshold,
                            "pca_method": config.pca_method,
                            "created_at": config.created_at.isoformat()
                        }
                        for config in history.model_config_snapshots
                    ],
                    "backtest_results": [
                        {
                            "run_at": backtest.run_at.isoformat(),
                            "metrics": backtest.metrics,
                            "activity": backtest.activity,
                            "return_scatter": backtest.return_scatter,
                            "binned_return": backtest.binned_return,
                            "summary": backtest.summary,
                            "feature_importance": backtest.feature_importance,
                            "trading_parameters": backtest.trading_parameters,
                            "initial_investment": backtest.initial_investment,
                            "trading_fee": backtest.trading_fee,
                            "annual_risk_free_rate": backtest.annual_risk_free_rate,
                            "backtest_type": backtest.backtest_type,
                            "strategy_type": backtest.strategy_type,
                            "latest_predictions": backtest.latest_predictions,
                            "latest_probabilities": backtest.latest_probabilities,
                            "latest_date": backtest.latest_date.isoformat() if backtest.latest_date else None,
                            "total_runtime": backtest.total_runtime,
                            "equity_curve": backtest.equity_curve
                        }
                        for backtest in history.backtest_snapshots
                    ]
                }
                history_list.append(history_data)

            return history_list

        except Exception as e:
            raise e

    async def revert_recipe_to_version(
        self,
        recipe_id: str,
        version_number: int,
        current_user_id: str
    ) -> bool:
        """
        Revert a recipe to a specific version.
        This will restore the recipe and all its related data to the state at that version.
        """
        try:
            # Get the target history record
            history_query = (
                select(RecipeHistory)
                .where(
                    and_(
                        RecipeHistory.recipe_id == recipe_id,
                        RecipeHistory.version_number == version_number
                    )
                )
                .options(
                    selectinload(RecipeHistory.recipe_snapshot),
                    selectinload(RecipeHistory.time_config_snapshot),
                    selectinload(RecipeHistory.feature_config_snapshots),
                    selectinload(RecipeHistory.model_config_snapshots),
                    selectinload(RecipeHistory.backtest_snapshots)
                )
            )
            result = await self.db.execute(history_query)
            target_history = result.scalar_one_or_none()

            if not target_history:
                raise ValueError(f"Version {version_number} not found for recipe {recipe_id}")

            # Get the current recipe
            recipe_query = (
                select(Recipe)
                .where(Recipe.id == recipe_id)
                .options(
                    selectinload(Recipe.time_config),
                    selectinload(Recipe.feature_configs),
                    selectinload(Recipe.backtest_results)
                )
            )
            result = await self.db.execute(recipe_query)
            current_recipe = result.scalar_one_or_none()

            if not current_recipe:
                raise ValueError(f"Recipe {recipe_id} not found")

            # Update recipe basic data
            if target_history.recipe_snapshot:
                current_recipe.name = target_history.recipe_snapshot.name
                current_recipe.description = target_history.recipe_snapshot.description
                current_recipe.status = target_history.recipe_snapshot.status
                current_recipe.stock_list = target_history.recipe_snapshot.stock_list
                current_recipe.normalization = target_history.recipe_snapshot.normalization
                current_recipe.last_edited_at = datetime.utcnow()

            # Restore large data fields
            if target_history.is_wf_pred_bt_data:
                current_recipe.is_wf_pred_bt = target_history.is_wf_pred_bt_data.is_wf_pred_bt
            if target_history.os_wf_pred_bt_data:
                current_recipe.os_wf_pred_bt = target_history.os_wf_pred_bt_data.os_wf_pred_bt

            # Restore time configuration
            if target_history.time_config_snapshot:
                # Check if time config exists, if not create it
                time_config_query = select(TimeConfiguration).where(TimeConfiguration.id == current_recipe.time_config_id)
                time_result = await self.db.execute(time_config_query)
                time_config = time_result.scalar_one_or_none()

                # Use fallback default for validation_type if not present (for old snapshots)
                validation_type = getattr(target_history.time_config_snapshot, 'validation_type', 'walkforward')
                if time_config:
                    time_config.start_date = target_history.time_config_snapshot.start_date
                    time_config.end_date = target_history.time_config_snapshot.end_date
                    time_config.prediction_horizon = target_history.time_config_snapshot.prediction_horizon
                    time_config.validation_type = validation_type
                    time_config.train_days = target_history.time_config_snapshot.train_days
                    time_config.test_days = target_history.time_config_snapshot.test_days
                else:
                    # Create new time config if it doesn't exist
                    new_time_config = TimeConfiguration(
                        start_date=target_history.time_config_snapshot.start_date,
                        end_date=target_history.time_config_snapshot.end_date,
                        prediction_horizon=target_history.time_config_snapshot.prediction_horizon,
                        validation_type=validation_type,
                        train_days=target_history.time_config_snapshot.train_days,
                        test_days=target_history.time_config_snapshot.test_days
                    )
                    self.db.add(new_time_config)
                    await self.db.flush()
                    current_recipe.time_config_id = new_time_config.id

            # Clear and restore feature configurations
            # Delete existing feature configs
            await self.db.execute(
                select(RecipeFeatureConfig).where(RecipeFeatureConfig.recipe_id == recipe_id)
            )
            feature_configs_to_delete = await self.db.execute(
                select(RecipeFeatureConfig).where(RecipeFeatureConfig.recipe_id == recipe_id)
            )
            for config in feature_configs_to_delete.scalars():
                await self.db.delete(config)

            # Create new feature configs from snapshot
            for feature_snapshot in target_history.feature_config_snapshots:
                new_feature_config = RecipeFeatureConfig(
                    recipe_id=recipe_id,
                    selected_features=feature_snapshot.selected_features,
                    indicator_comp=feature_snapshot.indicator_comp,
                    agg_method=feature_snapshot.agg_method,
                    created_at=datetime.utcnow()
                )
                self.db.add(new_feature_config)

            # Clear and restore model configurations
            # Delete existing model configs
            model_configs_query = select(RecipeModelConfig).where(RecipeModelConfig.recipe_id == recipe_id)
            model_configs_result = await self.db.execute(model_configs_query)
            model_configs_to_delete = model_configs_result.scalars().all()
            for config in model_configs_to_delete:
                await self.db.delete(config)

            # Create new model configs from snapshot
            for model_snapshot in target_history.model_config_snapshots:
                new_model_config = RecipeModelConfig(
                    recipe_id=recipe_id,
                    model_id=model_snapshot.model_id,
                    parameters=model_snapshot.parameters,
                    pca_enabled=model_snapshot.pca_enabled,
                    pca_varience_threshold=model_snapshot.pca_varience_threshold,
                    pca_method=model_snapshot.pca_method,
                    created_at=datetime.utcnow()
                )
                self.db.add(new_model_config)

            # Clear and restore backtest results
            # Delete existing backtest results
            backtest_results_to_delete = await self.db.execute(
                select(BacktestResult).where(BacktestResult.recipe_id == recipe_id)
            )
            for backtest in backtest_results_to_delete.scalars():
                await self.db.delete(backtest)

            # Create new backtest results from snapshots
            for backtest_snapshot in target_history.backtest_snapshots:
                new_backtest = BacktestResult(
                    recipe_id=recipe_id,
                    run_at=backtest_snapshot.run_at,
                    metrics=backtest_snapshot.metrics,
                    activity=backtest_snapshot.activity,
                    equity_curve=backtest_snapshot.equity_curve,
                    return_scatter=backtest_snapshot.return_scatter,
                    binned_return=backtest_snapshot.binned_return,
                    summary=backtest_snapshot.summary,
                    feature_importance=backtest_snapshot.feature_importance,
                    trading_parameters=backtest_snapshot.trading_parameters,
                    initial_investment=backtest_snapshot.initial_investment,
                    trading_fee=backtest_snapshot.trading_fee,
                    annual_risk_free_rate=backtest_snapshot.annual_risk_free_rate,
                    backtest_type=backtest_snapshot.backtest_type,
                    strategy_type=backtest_snapshot.strategy_type,
                    latest_predictions=backtest_snapshot.latest_predictions,
                    latest_probabilities=backtest_snapshot.latest_probabilities,
                    latest_date=backtest_snapshot.latest_date,
                    total_runtime=backtest_snapshot.total_runtime
                )
                self.db.add(new_backtest)

            # Create a new history entry for this reversion
            await self.create_recipe_snapshot(
                recipe_id=recipe_id,
                change_type="revert",
                change_description=f"Reverted to version {version_number}",
                created_by=current_user_id
            )

            await self.db.commit()
            return True

        except Exception as e:
            await self.db.rollback()
            raise e

    async def get_recipe_version_details(
        self,
        recipe_id: str,
        version_number: int
    ) -> Optional[Dict[str, Any]]:
        """Get detailed information about a specific recipe version"""
        try:
            query = (
                select(RecipeHistory)
                .where(
                    and_(
                        RecipeHistory.recipe_id == recipe_id,
                        RecipeHistory.version_number == version_number
                    )
                )
                .options(
                    selectinload(RecipeHistory.recipe_snapshot),
                    selectinload(RecipeHistory.time_config_snapshot),
                    selectinload(RecipeHistory.feature_config_snapshots),
                    selectinload(RecipeHistory.model_config_snapshots),
                    selectinload(RecipeHistory.backtest_snapshots)
                )
            )
            result = await self.db.execute(query)
            history = result.scalar_one_or_none()

            if not history:
                return None

            return {
                "id": history.id,
                "version_number": history.version_number,
                "created_at": history.created_at.isoformat(),
                "change_type": history.change_type,
                "change_description": history.change_description,
                "recipe_snapshot": {
                    "name": history.recipe_snapshot.name,
                    "description": history.recipe_snapshot.description,
                    "status": history.recipe_snapshot.status,
                    "stock_list": history.recipe_snapshot.stock_list,
                    "normalization": history.recipe_snapshot.normalization
                } if history.recipe_snapshot else None,
                "time_config": {
                    "start_date": history.time_config_snapshot.start_date.isoformat(),
                    "end_date": history.time_config_snapshot.end_date.isoformat(),
                    "prediction_horizon": history.time_config_snapshot.prediction_horizon,
                    "validation_type": getattr(history.time_config_snapshot, 'validation_type', 'walkforward'),
                    "train_days": history.time_config_snapshot.train_days,
                    "test_days": history.time_config_snapshot.test_days
                } if history.time_config_snapshot else None,
                "feature_configs": [
                    {
                        "selected_features": config.selected_features,
                        "created_at": config.created_at.isoformat()
                    }
                    for config in history.feature_config_snapshots
                ],
                "model_configs": [
                    {
                        "model_id": config.model_id,
                        "model_name": config.model_name,
                        "parameters": config.parameters,
                        "pca_enabled": config.pca_enabled,
                        "pca_varience_threshold": config.pca_varience_threshold,
                        "pca_method": config.pca_method,
                        "created_at": config.created_at.isoformat()
                    }
                    for config in history.model_config_snapshots
                ],
                "backtest_results": [
                    {
                        "run_at": backtest.run_at.isoformat(),
                        "metrics": backtest.metrics,
                        "activity": backtest.activity,
                        "return_scatter": backtest.return_scatter,
                        "binned_return": backtest.binned_return,
                        "summary": backtest.summary,
                        "feature_importance": backtest.feature_importance,
                        "trading_parameters": backtest.trading_parameters,
                        "initial_investment": backtest.initial_investment,
                        "trading_fee": backtest.trading_fee,
                        "annual_risk_free_rate": backtest.annual_risk_free_rate,
                        "backtest_type": backtest.backtest_type,
                        "strategy_type": backtest.strategy_type,
                        "latest_predictions": backtest.latest_predictions,
                        "latest_probabilities": backtest.latest_probabilities,
                        "latest_date": backtest.latest_date.isoformat() if backtest.latest_date else None,
                        "total_runtime": backtest.total_runtime,
                        "equity_curve": backtest.equity_curve
                    }
                    for backtest in history.backtest_snapshots
                ]
            }

        except Exception as e:
            raise e

    async def restore_recipe_to_version(
        self,
        recipe_id: str,
        history_id: str,
        created_by: str
    ) -> Dict[str, Any]:
        """
        Restore a recipe to a specific historical version.
        This method handles all edge cases for model configurations.
        
        Edge Cases Handled:
        1. Previous state had more models than current state
        2. Previous state had fewer models than current state
        3. Previous state had different models than current state
        4. Model parameters changed between states
        5. S3 data restoration for large data fields
        
        Args:
            recipe_id: ID of the recipe to restore
            history_id: ID of the historical version to restore to
            created_by: User ID performing the restoration
            
        Returns:
            Dict containing restoration details and success status
        """
        try:
            # 1. Get the target history record with all snapshots
            history_query = (
                select(RecipeHistory)
                .where(RecipeHistory.id == history_id)
                .where(RecipeHistory.recipe_id == recipe_id)
                .options(
                    selectinload(RecipeHistory.recipe_snapshot),
                    selectinload(RecipeHistory.time_config_snapshot),
                    selectinload(RecipeHistory.feature_config_snapshots),
                    selectinload(RecipeHistory.model_config_snapshots),
                    selectinload(RecipeHistory.backtest_snapshots)
                )
            )
            history_result = await self.db.execute(history_query)
            target_history = history_result.scalar_one_or_none()
            
            if not target_history:
                raise ValueError(f"History record {history_id} not found for recipe {recipe_id}")
            
            # 2. Get current recipe with all related data
            current_recipe_query = (
                select(Recipe)
                .where(Recipe.id == recipe_id)
                .options(
                    selectinload(Recipe.time_config),
                    selectinload(Recipe.feature_configs),
                    selectinload(Recipe.model_configs),
                    selectinload(Recipe.backtest_results)
                )
            )
            current_recipe_result = await self.db.execute(current_recipe_query)
            current_recipe = current_recipe_result.scalar_one_or_none()
            
            if not current_recipe:
                raise ValueError(f"Recipe {recipe_id} not found")
            
            # 3. Create a snapshot of current state before restoration
            current_snapshot_id = await self.create_recipe_snapshot(
                recipe_id=recipe_id,
                change_type="restore_backup",
                change_description=f"Backup before restoring to version {target_history.version_number}",
                created_by=created_by
            )
            
            # 4. Restore Recipe data
            recipe_snapshot = target_history.recipe_snapshot
            if recipe_snapshot:
                current_recipe.name = recipe_snapshot.name
                current_recipe.description = recipe_snapshot.description
                current_recipe.status = recipe_snapshot.status
                current_recipe.stock_list = recipe_snapshot.stock_list
                current_recipe.normalization = recipe_snapshot.normalization
                current_recipe.last_edited_at = datetime.utcnow()
                
                # Restore S3 keys for large data
                current_recipe.is_wf_pred_bt = recipe_snapshot.is_wf_pred_bt
                current_recipe.os_wf_pred_bt = recipe_snapshot.os_wf_pred_bt
            
            # 5. Restore Time Configuration
            time_snapshot = target_history.time_config_snapshot
            if time_snapshot:
                # Use fallback default for validation_type if not present (for old snapshots)
                validation_type = getattr(time_snapshot, 'validation_type', 'walkforward')
                if current_recipe.time_config:
                    # Update existing time config
                    current_recipe.time_config.start_date = time_snapshot.start_date
                    current_recipe.time_config.end_date = time_snapshot.end_date
                    current_recipe.time_config.prediction_horizon = time_snapshot.prediction_horizon
                    current_recipe.time_config.validation_type = validation_type
                    current_recipe.time_config.train_days = time_snapshot.train_days
                    current_recipe.time_config.test_days = time_snapshot.test_days
                else:
                    # Create new time config if it doesn't exist
                    new_time_config = TimeConfiguration(
                        start_date=time_snapshot.start_date,
                        end_date=time_snapshot.end_date,
                        prediction_horizon=time_snapshot.prediction_horizon,
                        validation_type=validation_type,
                        train_days=time_snapshot.train_days,
                        test_days=time_snapshot.test_days
                    )
                    self.db.add(new_time_config)
                    await self.db.flush()
                    current_recipe.time_config_id = new_time_config.id
            
            # 6. Handle Feature Configuration Restoration
            feature_snapshots = target_history.feature_config_snapshots
            if feature_snapshots:
                # Delete current feature configs
                current_feature_configs = await self.db.execute(
                    select(RecipeFeatureConfig).where(RecipeFeatureConfig.recipe_id == recipe_id)
                )
                for config in current_feature_configs.scalars().all():
                    await self.db.delete(config)
                
                # Restore from snapshots
                for feature_snapshot in feature_snapshots:
                    new_feature_config = RecipeFeatureConfig(
                        recipe_id=recipe_id,
                        selected_features=feature_snapshot.selected_features,
                        created_at=datetime.utcnow()
                    )
                    self.db.add(new_feature_config)
            
            # 7. Handle Model Configuration Restoration (CRITICAL PART)
            model_snapshots = target_history.model_config_snapshots
            restored_models = []
            
            if model_snapshots:
                # Get current model configs for comparison
                current_model_configs_query = (
                    select(RecipeModelConfig)
                    .where(RecipeModelConfig.recipe_id == recipe_id)
                )
                current_model_configs_result = await self.db.execute(current_model_configs_query)
                current_model_configs = current_model_configs_result.scalars().all()
                
                # Delete ALL current model configs
                for config in current_model_configs:
                    await self.db.delete(config)
                
                # Restore model configs from snapshots
                for model_snapshot in model_snapshots:
                    # Find or create the model
                    model_query = select(Model).where(Model.id == model_snapshot.model_id)
                    model_result = await self.db.execute(model_query)
                    model = model_result.scalar_one_or_none()
                    
                    if not model:
                        # Model might have been deleted, create a minimal one
                        model = Model(
                            id=model_snapshot.model_id,
                            name=model_snapshot.model_name,
                            type="unknown",
                            description=f"Restored model: {model_snapshot.model_name}",
                            default_parameters={},
                            parameter_ranges={}
                        )
                        self.db.add(model)
                    
                    # Create new model config from snapshot
                    new_model_config = RecipeModelConfig(
                        recipe_id=recipe_id,
                        model_id=model_snapshot.model_id,
                        parameters=model_snapshot.parameters,
                        pca_enabled=model_snapshot.pca_enabled,
                        pca_varience_threshold=model_snapshot.pca_varience_threshold,
                        pca_method=model_snapshot.pca_method,
                        created_at=datetime.utcnow()
                    )
                    self.db.add(new_model_config)
                    restored_models.append({
                        "model_id": model_snapshot.model_id,
                        "model_name": model_snapshot.model_name,
                        "parameters": model_snapshot.parameters
                    })
            
            # 8. Handle Backtest Results Restoration
            backtest_snapshots = target_history.backtest_snapshots
            if backtest_snapshots:
                # Delete current backtest results
                current_backtest_results = await self.db.execute(
                    select(BacktestResult).where(BacktestResult.recipe_id == recipe_id)
                )
                for result in current_backtest_results.scalars().all():
                    await self.db.delete(result)
                
                # Restore from snapshots
                for backtest_snapshot in backtest_snapshots:
                    new_backtest_result = BacktestResult(
                        recipe_id=recipe_id,
                        run_at=backtest_snapshot.run_at,
                        metrics=backtest_snapshot.metrics,
                        activity=backtest_snapshot.activity,
                        summary=backtest_snapshot.summary,
                        feature_importance=backtest_snapshot.feature_importance,
                        trading_parameters=backtest_snapshot.trading_parameters,
                        initial_investment=backtest_snapshot.initial_investment,
                        trading_fee=backtest_snapshot.trading_fee,
                        annual_risk_free_rate=backtest_snapshot.annual_risk_free_rate,
                        backtest_type=backtest_snapshot.backtest_type,
                        strategy_type=backtest_snapshot.strategy_type,
                        latest_predictions=backtest_snapshot.latest_predictions,
                        latest_probabilities=backtest_snapshot.latest_probabilities,
                        latest_date=backtest_snapshot.latest_date,
                        total_runtime=backtest_snapshot.total_runtime,
                        # Restore S3 keys for large data
                        equity_curve=backtest_snapshot.equity_curve,
                        return_scatter=backtest_snapshot.return_scatter,
                        binned_return=backtest_snapshot.binned_return
                    )
                    self.db.add(new_backtest_result)
            
            # 9. Create a new history record for this restoration
            new_history = RecipeHistory(
                recipe_id=recipe_id,
                version_number=target_history.version_number + 1,  # Increment version
                created_at=datetime.utcnow(),
                created_by=created_by,
                change_type="restore",
                change_description=f"Restored to version {target_history.version_number} from {current_snapshot_id}"
            )
            self.db.add(new_history)
            
            # 10. Commit all changes
            await self.db.commit()
            
            # 11. Return restoration details
            return {
                "success": True,
                "message": f"Recipe successfully restored to version {target_history.version_number}",
                "details": {
                    "recipe_id": recipe_id,
                    "restored_to_version": target_history.version_number,
                    "new_version": target_history.version_number + 1,
                    "backup_snapshot_id": current_snapshot_id,
                    "restored_models": restored_models,
                    "restored_at": datetime.utcnow().isoformat(),
                    "restored_by": created_by
                }
            }
            
        except Exception as e:
            await self.db.rollback()
            return {
                "success": False,
                "message": f"Failed to restore recipe: {str(e)}",
                "error": str(e)
            }
