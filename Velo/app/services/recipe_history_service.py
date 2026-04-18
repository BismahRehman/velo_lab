"""
Recipe History Service for managing recipe state transitions.
Handles moving between different versions of recipe history.
"""

from datetime import datetime
from typing import Dict, Any, Optional, List
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy import select, and_, desc
import logging

from ..database.models import (
    Recipe, RecipeHistory, RecipeSnapshot, TimeConfigSnapshot,
    FeatureConfigSnapshot, ModelConfigSnapshot, BacktestSnapshot,
    TimeConfiguration, RecipeFeatureConfig, RecipeModelConfig, BacktestResult
)
from .s3_service import s3_service

logger = logging.getLogger(__name__)

class RecipeHistoryService:
    """Service for managing recipe history state transitions"""
    
    def __init__(self, db_session: AsyncSession):
        self.db = db_session
        self.s3_service = s3_service
    
    async def create_history_snapshot(
        self, 
        recipe_id: str, 
        change_type: str, 
        change_description: Optional[str] = None,
        created_by: str = None
    ) -> str:
        """
        Create a new history snapshot for a recipe.
        
        Args:
            recipe_id: ID of the recipe
            change_type: Type of change ('create', 'update', 'backtest')
            change_description: Optional description of the change
            created_by: User ID who made the change
            
        Returns:
            History ID of the created snapshot
        """
        try:
            # Get the current recipe with all related data
            recipe_query = select(Recipe).options(
                selectinload(Recipe.time_config),
                selectinload(Recipe.feature_configs),
                selectinload(Recipe.model_configs),
                selectinload(Recipe.backtest_results)
            ).where(Recipe.id == recipe_id)
            
            recipe_result = await self.db.execute(recipe_query)
            recipe = recipe_result.scalar_one_or_none()
            
            if not recipe:
                raise ValueError(f"Recipe {recipe_id} not found")
            
            # Get the next version number
            version_query = select(RecipeHistory.version_number).where(
                RecipeHistory.recipe_id == recipe_id
            ).order_by(desc(RecipeHistory.version_number)).limit(1)
            
            version_result = await self.db.execute(version_query)
            last_version = version_result.scalar_one_or_none()
            next_version = (last_version or 0) + 1
            
            # Create history record
            history = RecipeHistory(
                recipe_id=recipe_id,
                version_number=next_version,
                created_by=created_by or recipe.created_by,
                change_type=change_type,
                change_description=change_description
            )
            
            self.db.add(history)
            await self.db.flush()  # Get the history ID
            
            # Create recipe snapshot
            recipe_snapshot = RecipeSnapshot(
                history_id=history.id,
                name=recipe.name,
                description=recipe.description,
                status=recipe.status,
                stock_list=recipe.stock_list,
                normalization=recipe.normalization,
                created_at=recipe.created_at,
                last_edited_at=recipe.last_edited_at
            )
            
            # Handle large data fields - upload to S3 if they exist
            if recipe.is_wf_pred_bt:
                s3_keys = await self.s3_service.upload_recipe_large_data(
                    recipe_id, 
                    is_wf_pred_bt=recipe.is_wf_pred_bt,
                    os_wf_pred_bt=recipe.os_wf_pred_bt,
                    timestamp=datetime.utcnow()
                )
                recipe_snapshot.is_wf_pred_bt = s3_keys.get('is_wf_pred_bt')
                recipe_snapshot.os_wf_pred_bt = s3_keys.get('os_wf_pred_bt')
            
            self.db.add(recipe_snapshot)
            
            # Create time config snapshot if exists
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
            configs = len(recipe.feature_configs)
            logger.info(f"Creating {configs} feature config snapshots for recipe {recipe_id}")
            # Create feature config snapshots
            for feature_config in recipe.feature_configs:
                logger.info(f"Snapshot values: indicator_comp={feature_config.indicator_comp}, agg_method={feature_config.agg_method}")
                feature_snapshot = FeatureConfigSnapshot(
                    history_id=history.id,
                    selected_features=feature_config.selected_features,
                    indicator_comp=feature_config.indicator_comp,
                    agg_method=feature_config.agg_method,
                    created_at=feature_config.created_at
                )
                self.db.add(feature_snapshot)
            
            # Create model config snapshots
            for model_config in recipe.model_configs:
                model_snapshot = ModelConfigSnapshot(
                    history_id=history.id,
                    model_id=model_config.model_id,
                    model_name=model_config.model.name if model_config.model else "Unknown",
                    parameters=model_config.parameters,
                    pca_enabled=model_config.pca_enabled,
                    pca_varience_threshold=model_config.pca_varience_threshold,
                    pca_method=model_config.pca_method,
                    created_at=model_config.created_at
                )
                self.db.add(model_snapshot)
            
            # Create backtest snapshots
            for backtest_result in recipe.backtest_results:
                backtest_snapshot = BacktestSnapshot(
                    history_id=history.id,
                    run_at=backtest_result.run_at,
                    metrics=backtest_result.metrics,
                    activity=backtest_result.activity,
                    summary=backtest_result.summary,
                    feature_importance=backtest_result.feature_importance,
                    trading_parameters=backtest_result.trading_parameters,
                    initial_investment=backtest_result.initial_investment,
                    trading_fee=backtest_result.trading_fee,
                    annual_risk_free_rate=backtest_result.annual_risk_free_rate,
                    backtest_type=backtest_result.backtest_type.value if backtest_result.backtest_type else None,
                    strategy_type=backtest_result.strategy_type.value if backtest_result.strategy_type else None,
                    latest_predictions=backtest_result.latest_predictions,
                    latest_probabilities=backtest_result.latest_probabilities,
                    latest_date=backtest_result.latest_date,
                    total_runtime=backtest_result.total_runtime
                )
                
                # Handle large backtest data - upload to S3 if they exist
                if any([backtest_result.equity_curve, backtest_result.return_scatter, backtest_result.binned_return]):
                    s3_keys = await self.s3_service.upload_backtest_large_data(
                        recipe_id,
                        equity_curve=backtest_result.equity_curve,
                        return_scatter=backtest_result.return_scatter,
                        binned_return=backtest_result.binned_return,
                        timestamp=datetime.utcnow()
                    )
                    backtest_snapshot.equity_curve = s3_keys.get('equity_curve')
                    backtest_snapshot.return_scatter = s3_keys.get('return_scatter')
                    backtest_snapshot.binned_return = s3_keys.get('binned_return')
                
                self.db.add(backtest_snapshot)
            
            await self.db.commit()
            logger.info(f"Created history snapshot for recipe {recipe_id}, version {next_version}")
            return history.id
            
        except Exception as e:
            await self.db.rollback()
            logger.error(f"Failed to create history snapshot for recipe {recipe_id}: {e}")
            raise
    
    async def get_recipe_history(self, recipe_id: str) -> List[Dict[str, Any]]:
        """
        Get all history versions for a recipe.
        
        Args:
            recipe_id: ID of the recipe
            
        Returns:
            List of history records with basic info
        """
        try:
            query = select(RecipeHistory).where(
                RecipeHistory.recipe_id == recipe_id
            ).order_by(desc(RecipeHistory.version_number))
            
            result = await self.db.execute(query)
            histories = result.scalars().all()
            
            return [
                {
                    'id': history.id,
                    'version_number': history.version_number,
                    'change_type': history.change_type,
                    'change_description': history.change_description,
                    'created_at': history.created_at,
                    'created_by': history.created_by
                }
                for history in histories
            ]
            
        except Exception as e:
            logger.error(f"Failed to get recipe history for {recipe_id}: {e}")
            raise
    
    async def restore_recipe_to_version(self, recipe_id: str, history_id: str) -> bool:
        """
        Restore a recipe to a specific history version.
        
        Args:
            recipe_id: ID of the recipe
            history_id: ID of the history version to restore to
            
        Returns:
            True if successful, False otherwise
        """
        try:
            # Get the history record with all snapshots
            history_query = select(RecipeHistory).options(
                selectinload(RecipeHistory.recipe_snapshot),
                selectinload(RecipeHistory.time_config_snapshot),
                selectinload(RecipeHistory.feature_config_snapshots),
                selectinload(RecipeHistory.model_config_snapshots),
                selectinload(RecipeHistory.backtest_snapshots)
            ).where(
                and_(
                    RecipeHistory.id == history_id,
                    RecipeHistory.recipe_id == recipe_id
                )
            )
            
            history_result = await self.db.execute(history_query)
            history = history_result.scalar_one_or_none()
            
            if not history:
                raise ValueError(f"History {history_id} not found for recipe {recipe_id}")
            
            # Get current recipe
            recipe_query = select(Recipe).where(Recipe.id == recipe_id)
            recipe_result = await self.db.execute(recipe_query)
            recipe = recipe_result.scalar_one_or_none()
            
            if not recipe:
                raise ValueError(f"Recipe {recipe_id} not found")
            
            # Restore recipe basic data
            if history.recipe_snapshot:
                recipe.name = history.recipe_snapshot.name
                recipe.description = history.recipe_snapshot.description
                recipe.status = history.recipe_snapshot.status
                recipe.stock_list = history.recipe_snapshot.stock_list
                recipe.normalization = history.recipe_snapshot.normalization
                recipe.last_edited_at = datetime.utcnow()
                
                # Handle large data fields - store S3 keys directly
                recipe.is_wf_pred_bt = history.recipe_snapshot.is_wf_pred_bt
                recipe.os_wf_pred_bt = history.recipe_snapshot.os_wf_pred_bt
            
            # Restore time configuration
            if history.time_config_snapshot:
                # Delete existing time config
                if recipe.time_config_id:
                    time_config_query = select(TimeConfiguration).where(
                        TimeConfiguration.id == recipe.time_config_id
                    )
                    time_config_result = await self.db.execute(time_config_query)
                    existing_time_config = time_config_result.scalar_one_or_none()
                    if existing_time_config:
                        await self.db.delete(existing_time_config)
                
                # Create new time config
                # Use fallback default for validation_type if not present (for old snapshots)
                validation_type = getattr(history.time_config_snapshot, 'validation_type', 'walkforward')
                new_time_config = TimeConfiguration(
                    start_date=history.time_config_snapshot.start_date,
                    end_date=history.time_config_snapshot.end_date,
                    prediction_horizon=history.time_config_snapshot.prediction_horizon,
                    validation_type=validation_type,
                    train_days=history.time_config_snapshot.train_days,
                    test_days=history.time_config_snapshot.test_days
                )
                self.db.add(new_time_config)
                await self.db.flush()
                recipe.time_config_id = new_time_config.id
            
            # Restore feature configurations
            # Delete existing feature configs
            existing_feature_configs = await self.db.execute(
                select(RecipeFeatureConfig).where(RecipeFeatureConfig.recipe_id == recipe_id)
            )
            for config in existing_feature_configs.scalars():
                await self.db.delete(config)
            
            # Create new feature configs
            for feature_snapshot in history.feature_config_snapshots:
                new_feature_config = RecipeFeatureConfig(
                    recipe_id=recipe_id,
                    selected_features=feature_snapshot.selected_features,
                    indicator_comp=feature_snapshot.indicator_comp,
                    agg_method=feature_snapshot.agg_method
                )
                self.db.add(new_feature_config)
            
            # Restore model configurations
            # Delete existing model configs
            existing_model_configs = await self.db.execute(
                select(RecipeModelConfig).where(RecipeModelConfig.recipe_id == recipe_id)
            )
            for config in existing_model_configs.scalars():
                await self.db.delete(config)
            
            # Create new model configs
            for model_snapshot in history.model_config_snapshots:
                new_model_config = RecipeModelConfig(
                    recipe_id=recipe_id,
                    model_id=model_snapshot.model_id,
                    parameters=model_snapshot.parameters,
                    pca_enabled=model_snapshot.pca_enabled,
                    pca_varience_threshold=model_snapshot.pca_varience_threshold,
                    pca_method=model_snapshot.pca_method
                )
                self.db.add(new_model_config)
            
            # Restore backtest results
            # Delete existing backtest results
            existing_backtest_results = await self.db.execute(
                select(BacktestResult).where(BacktestResult.recipe_id == recipe_id)
            )
            for result in existing_backtest_results.scalars():
                await self.db.delete(result)
            
            # Create new backtest results
            for backtest_snapshot in history.backtest_snapshots:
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
                    total_runtime=backtest_snapshot.total_runtime
                )
                
                # Handle large backtest data - store S3 keys directly
                new_backtest_result.equity_curve = backtest_snapshot.equity_curve
                new_backtest_result.return_scatter = backtest_snapshot.return_scatter
                new_backtest_result.binned_return = backtest_snapshot.binned_return
                
                self.db.add(new_backtest_result)
            
            await self.db.commit()
            logger.info(f"Successfully restored recipe {recipe_id} to version {history.version_number}")
            return True
            
        except Exception as e:
            await self.db.rollback()
            logger.error(f"Failed to restore recipe {recipe_id} to version {history_id}: {e}")
            raise
    
    async def get_recipe_version_details(self, recipe_id: str, history_id: str) -> Optional[Dict[str, Any]]:
        """
        Get detailed information about a specific recipe version.
        
        Args:
            recipe_id: ID of the recipe
            history_id: ID of the history version
            
        Returns:
            Detailed recipe data for the specified version
        """
        try:
            # Get the history record with all snapshots
            history_query = select(RecipeHistory).options(
                selectinload(RecipeHistory.recipe_snapshot),
                selectinload(RecipeHistory.time_config_snapshot),
                selectinload(RecipeHistory.feature_config_snapshots),
                selectinload(RecipeHistory.model_config_snapshots),
                selectinload(RecipeHistory.backtest_snapshots)
            ).where(
                and_(
                    RecipeHistory.id == history_id,
                    RecipeHistory.recipe_id == recipe_id
                )
            )
            
            history_result = await self.db.execute(history_query)
            history = history_result.scalar_one_or_none()
            
            if not history:
                return None
            
            # Build the detailed data
            version_data = {
                'history_id': history.id,
                'version_number': history.version_number,
                'change_type': history.change_type,
                'change_description': history.change_description,
                'created_at': history.created_at,
                'created_by': history.created_by,
                'recipe_snapshot': None,
                'time_config_snapshot': None,
                'feature_config_snapshots': [],
                'model_config_snapshots': [],
                'backtest_snapshots': []
            }
            
            # Recipe snapshot
            if history.recipe_snapshot:
                version_data['recipe_snapshot'] = {
                    'name': history.recipe_snapshot.name,
                    'description': history.recipe_snapshot.description,
                    'status': history.recipe_snapshot.status,
                    'stock_list': history.recipe_snapshot.stock_list,
                    'normalization': history.recipe_snapshot.normalization,
                    'created_at': history.recipe_snapshot.created_at,
                    'last_edited_at': history.recipe_snapshot.last_edited_at
                }
            
            # Time config snapshot
            if history.time_config_snapshot:
                version_data['time_config_snapshot'] = {
                    'start_date': history.time_config_snapshot.start_date,
                    'end_date': history.time_config_snapshot.end_date,
                    'prediction_horizon': history.time_config_snapshot.prediction_horizon,
                    'validation_type': getattr(history.time_config_snapshot, 'validation_type', 'walkforward'),
                    'train_days': history.time_config_snapshot.train_days,
                    'test_days': history.time_config_snapshot.test_days
                }
            
            # Feature config snapshots
            for feature_snapshot in history.feature_config_snapshots:
                version_data['feature_config_snapshots'].append({
                    'selected_features': feature_snapshot.selected_features,
                    'indicator_comp': feature_snapshot.indicator_comp,
                    'agg_method': feature_snapshot.agg_method,
                    'created_at': feature_snapshot.created_at
                })
            
            # Model config snapshots
            for model_snapshot in history.model_config_snapshots:
                version_data['model_config_snapshots'].append({
                    'model_id': model_snapshot.model_id,
                    'model_name': model_snapshot.model_name,
                    'parameters': model_snapshot.parameters,
                    'pca_enabled': model_snapshot.pca_enabled,
                    'pca_varience_threshold': model_snapshot.pca_varience_threshold,
                    'pca_method': model_snapshot.pca_method,
                    'created_at': model_snapshot.created_at
                })
            
            # Backtest snapshots
            for backtest_snapshot in history.backtest_snapshots:
                version_data['backtest_snapshots'].append({
                    'run_at': backtest_snapshot.run_at,
                    'metrics': backtest_snapshot.metrics,
                    'activity': backtest_snapshot.activity,
                    'summary': backtest_snapshot.summary,
                    'feature_importance': backtest_snapshot.feature_importance,
                    'trading_parameters': backtest_snapshot.trading_parameters,
                    'initial_investment': backtest_snapshot.initial_investment,
                    'trading_fee': backtest_snapshot.trading_fee,
                    'annual_risk_free_rate': backtest_snapshot.annual_risk_free_rate,
                    'backtest_type': backtest_snapshot.backtest_type,
                    'strategy_type': backtest_snapshot.strategy_type,
                    'latest_predictions': backtest_snapshot.latest_predictions,
                    'latest_probabilities': backtest_snapshot.latest_probabilities,
                    'latest_date': backtest_snapshot.latest_date,
                    'total_runtime': backtest_snapshot.total_runtime
                })
            
            return version_data
            
        except Exception as e:
            logger.error(f"Failed to get recipe version details for {recipe_id}, {history_id}: {e}")
            raise
