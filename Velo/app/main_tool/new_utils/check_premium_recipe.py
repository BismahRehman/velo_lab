"""
Recipe Premium Status Checker

This module provides functionality to check whether a recipe is premium or free
based on share token and specific business rules.

Business Rules:
- A recipe is FREE if ALL conditions are met:
  * Contains only 1 model (Logistic Regression OR XGBoost)
  * Contains exactly 1 ticker
  * Data starts from 2020 or later
  * Uses 7 or fewer features
  * PCA is not enabled
  * Walk-forward validation: IS 10-200, OOS 10-200

- A recipe is PREMIUM if ANY of the above rules is violated.
"""

from datetime import datetime
from typing import Dict, Any, List
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from ...database.models import (
    RecipeShare,
    RecipeHistory,
)


class PremiumCheckResult:
    """Result object for premium status check"""
    
    def __init__(self, is_premium: bool, reasons: List[str], details: Dict[str, Any]):
        self.is_premium = is_premium
        self.reasons = reasons
        self.details = details
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary representation"""
        return {
            "is_premium": self.is_premium,
            "reasons": self.reasons,
            "details": self.details
        }


# Free tier allowed models
FREE_TIER_MODELS = {"logistic_regression", "xgboost"}

# Date threshold for free tier (2020-01-01)
FREE_TIER_START_DATE = datetime(2020, 1, 1).date()

# Free tier limits
MAX_FREE_MODELS = 1
MAX_FREE_TICKERS = 1
MAX_FREE_FEATURES = 7
MIN_FREE_IS_DAYS = 10
MAX_FREE_IS_DAYS = 200
MIN_FREE_OOS_DAYS = 10
MAX_FREE_OOS_DAYS = 200


async def check_recipe_is_premium(
    share_token: str,
    session: AsyncSession
) -> PremiumCheckResult:
    """
    Check if a recipe is premium based on share token.
    
    This function retrieves the recipe data from the share token and validates
    against all free tier rules. If ANY rule is violated, the recipe is premium.
    
    Args:
        share_token: The share token for the recipe
        session: Database session
        
    Returns:
        PremiumCheckResult: Object containing premium status, reasons, and details
        
    Raises:
        ValueError: If share token is invalid or recipe data cannot be loaded
    """
    # Fetch the RecipeShare with all related snapshot data
    query = (
        select(RecipeShare)
        .where(RecipeShare.share_token == share_token)
        .options(
            selectinload(RecipeShare.recipe_history).selectinload(RecipeHistory.recipe_snapshot),
            selectinload(RecipeShare.recipe_history).selectinload(RecipeHistory.time_config_snapshot),
            selectinload(RecipeShare.recipe_history).selectinload(RecipeHistory.feature_config_snapshots),
            selectinload(RecipeShare.recipe_history).selectinload(RecipeHistory.model_config_snapshots),
        )
    )
    
    result = await session.execute(query)
    recipe_share = result.scalar_one_or_none()
    
    if not recipe_share:
        raise ValueError(f"Invalid share token: {share_token}")
    
    if not recipe_share.recipe_history:
        raise ValueError(f"Recipe history not found for share token: {share_token}")
    
    history = recipe_share.recipe_history
    
    # Extract all necessary data
    recipe_snapshot = history.recipe_snapshot
    time_config = history.time_config_snapshot
    feature_configs = history.feature_config_snapshots
    model_configs = history.model_config_snapshots
    
    if not recipe_snapshot:
        raise ValueError("Recipe snapshot not found in history")
    
    # Initialize violation tracking
    violations = []
    details = {}
    
    # ==================== RULE 1: Model Check ====================
    # Recipe must have exactly 1 model and it must be Logistic Regression or XGBoost
    num_models = len(model_configs) if model_configs else 0
    details["num_models"] = num_models
    
    if num_models == 0:
        violations.append("No models configured")
    elif num_models > MAX_FREE_MODELS:
        violations.append(f"Uses {num_models} models (Free tier allows only 1)")
    else:
        # Check if the single model is allowed
        model_config = model_configs[0]
        model_name = model_config.model_name
        details["model_name"] = model_name
        
        if model_name not in FREE_TIER_MODELS:
            violations.append(f"Uses '{model_name}' model (Free tier allows only Logistic Regression or XGBoost)")
        
        # Check if PCA is enabled
        if model_config.pca_enabled:
            violations.append("PCA is enabled (not allowed in Free tier)")
        details["pca_enabled"] = model_config.pca_enabled
    
    # ==================== RULE 2: Ticker Check ====================
    # Recipe must have exactly 1 ticker
    stock_list = recipe_snapshot.stock_list or []
    num_tickers = len(stock_list)
    details["num_tickers"] = num_tickers
    details["tickers"] = stock_list
    
    if num_tickers == 0:
        violations.append("No tickers specified")
    elif num_tickers > MAX_FREE_TICKERS:
        violations.append(f"Uses {num_tickers} tickers (Free tier allows only 1)")
    
    # ==================== RULE 3: Data Start Date Check ====================
    # Data must start from 2020 or later
    if time_config:
        start_date = time_config.start_date
        details["start_date"] = start_date.isoformat() if start_date else None
        
        if start_date and start_date < FREE_TIER_START_DATE:
            violations.append(f"Data starts from {start_date.year} (Free tier requires 2020 or later)")
    else:
        violations.append("Time configuration not found")
    
    # ==================== RULE 4: Feature Count Check ====================
    # Recipe must use 7 or fewer features
    num_features = 0
    if feature_configs and len(feature_configs) > 0:
        # Count total selected features across all feature configs
        for feature_config in feature_configs:
            selected_features = feature_config.selected_features or {}
            # Count features that are enabled/selected
            if isinstance(selected_features, dict):
                num_features += len([k for k, v in selected_features.items() if v])
            elif isinstance(selected_features, list):
                num_features += len(selected_features)
    
    details["num_features"] = num_features
    
    if num_features > MAX_FREE_FEATURES:
        violations.append(f"Uses {num_features} features (Free tier allows maximum 7)")
    
    # ==================== RULE 5: Walk-forward Validation Check ====================
    # IS and OOS must be within 10-200 range
    if time_config:
        train_days = time_config.train_days
        test_days = time_config.test_days
        validation_type = time_config.validation_type
        
        details["validation_type"] = validation_type
        details["train_days"] = train_days
        details["test_days"] = test_days
        
        # Check IS (in-sample / train_days)
        if train_days < MIN_FREE_IS_DAYS or train_days > MAX_FREE_IS_DAYS:
            violations.append(
                f"In-Sample period is {train_days} days (Free tier allows 10-200)"
            )
        
        # Check OOS (out-of-sample / test_days)
        if test_days < MIN_FREE_OOS_DAYS or test_days > MAX_FREE_OOS_DAYS:
            violations.append(
                f"Out-of-Sample period is {test_days} days (Free tier allows 10-200)"
            )
    
    # ==================== Determine Premium Status ====================
    # If there are ANY violations, the recipe is premium
    is_premium = len(violations) > 0
    
    # Add normalization info (allowed in free tier, just for info)
    details["normalization"] = recipe_snapshot.normalization
    
    return PremiumCheckResult(
        is_premium=is_premium,
        reasons=violations if is_premium else ["Recipe meets all Free tier requirements"],
        details=details
    )


async def is_recipe_premium(
    share_token: str,
    session: AsyncSession
) -> bool:
    """
    Simple boolean check if recipe is premium.
    
    Args:
        share_token: The share token for the recipe
        session: Database session
        
    Returns:
        bool: True if recipe is premium, False if free
        
    Raises:
        ValueError: If share token is invalid or recipe data cannot be loaded
    """
    result = await check_recipe_is_premium(share_token, session)
    return result.is_premium


async def get_premium_status_details(
    share_token: str,
    session: AsyncSession
) -> Dict[str, Any]:
    """
    Get detailed premium status information.
    
    Args:
        share_token: The share token for the recipe
        session: Database session
        
    Returns:
        Dict containing premium status, reasons, and full details
        
    Raises:
        ValueError: If share token is invalid or recipe data cannot be loaded
    """
    result = await check_recipe_is_premium(share_token, session)
    return result.to_dict()
