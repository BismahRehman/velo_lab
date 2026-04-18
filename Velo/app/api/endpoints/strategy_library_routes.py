from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select, and_, desc as sql_desc, asc as sql_asc
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload
from typing import Optional
from datetime import datetime, timedelta

from ...database.db import get_session
from ...database.models import (
    User,
    RecipeShare,
    RecipeHistory,
    BacktestSnapshot,
    RecipeSnapshot,
    ActivityType,
)
from ...core.auth.authentication import get_current_active_user
from pydantic import BaseModel, Field
from ...main_tool.utils.logger import logger
from ...core.logging.dependencies import get_db_logger
from ...core.logging.database_logger import DatabaseLogger

from ...services.s3_service import s3_service
from ...services.posthog_service import posthog_service
from .share_recipe import generate_share_token, get_recipe_by_id

router = APIRouter(prefix="/strategy-library", tags=["strategy-library"])


# ==================== Pydantic Schemas ====================


class CommunityRecipeResponse(BaseModel):
    """Response model for a single community recipe"""

    id: str
    history_id: str = Field(..., alias="historyId", description="Recipe History ID")
    name: str
    description: Optional[str] = None
    cagr: Optional[float] = Field(None, description="Compound Annual Growth Rate (%)")
    annualized_return: Optional[float] = Field(
        None, alias="annualizedReturn", description="Annualized Return (%)"
    )
    sharpe_ratio: Optional[float] = Field(
        None, alias="sharpeRatio", description="Sharpe Ratio"
    )
    oos_start_date: Optional[str] = Field(
        None, alias="oosStartDate", description="Out-of-Sample Start Date"
    )
    backtest_type: Optional[str] = Field(
        None, alias="backtestType", description="Backtest Type (Fixed/Compounded)"
    )
    strategy_type: Optional[str] = Field(
        None, alias="strategyType", description="Strategy Type (Long Only/Long & Short)"
    )
    created_by: Optional[str] = Field(
        None, alias="createdBy", description="Username of creator"
    )
    shared_at: Optional[str] = Field(
        None, alias="sharedAt", description="Date when recipe was shared"
    )
    access_count: Optional[int] = Field(
        None, alias="accessCount", description="Number of times accessed"
    )
    tickers: Optional[list] = Field(
        None, description="List of all tickers in the backtest"
    )
    ai_models: Optional[list] = Field(
        None, alias="aiModels", description="List of all AI models used"
    )
    buy_and_hold_annual_return: Optional[float] = Field(
        None, alias="buyAndHoldAnnualReturn", description="Buy and Hold Annual Return (%)"
    )
    ai_model_annual_return: Optional[float] = Field(
        None, alias="aiModelAnnualReturn", description="AI Model Annual Return (%)"
    )
    buy_and_hold_sharpe_ratio: Optional[float] = Field(
        None, alias="buyAndHoldSharpeRatio", description="Buy and Hold Sharpe Ratio"
    )
    ai_model_sharpe_ratio: Optional[float] = Field(
        None, alias="aiModelSharpeRatio", description="AI Model Sharpe Ratio"
    )
    model_health: Optional[str] = Field(
        None, alias="modelHealth", description="Model Health (Severe Overfitting, Overfitting, Healthy, Underfitting)"
    )
    model_health_by_model: Optional[dict] = Field(
        None, alias="modelHealthByModel", description="Model health status for each ticker and AI model"
    )
    ticker_model_data: Optional[dict] = Field(
        None, alias="tickerModelData", description="Detailed metrics for each ticker and each AI model"
    )

    class Config:
        populate_by_name = True
        from_attributes = True


class PaginatedCommunityRecipesResponse(BaseModel):
    """Response model for paginated community recipes"""

    status: str = "success"
    data: dict


class ShareToCommunityRequest(BaseModel):
    """Request schema for sharing a recipe to the community."""

    recipe_id: str = Field(..., description="The ID of the recipe to share.")
    history_id: str = Field(
        ..., description="The history ID of the recipe version to share."
    )

    class Config:
        json_schema_extra = {
            "example": {
                "recipe_id": "41c5cc0b-01be-4bb9-aba9-e413b7ea7d6c",
                "history_id": "abc123-def456-ghi789",
            }
        }


class ShareToCommunityResponse(BaseModel):
    """Response schema for sharing a recipe to the community."""

    message: str
    recipe_id: str
    history_id: str
    share_id: str

    class Config:
        json_schema_extra = {
            "example": {
                "message": "Recipe successfully shared with the community.",
                "recipe_id": "abc123-def456-ghi789",
                "history_id": "xyz789-abc123-def456",
                "share_id": "share123-abc456-def789",
            }
        }


# ==================== Helper Functions ====================


def _extract_from_equity_curve(equity_curve_data: dict) -> dict:
    """Helper to extract comprehensive metrics from nested equity curve data for all tickers and models."""
    try:
        if not equity_curve_data:
            return {}

        # Get all tickers
        tickers = list(equity_curve_data.keys())
        
        # Collect all AI models and their metrics for each ticker
        all_models = set()
        ticker_model_metrics = {}  # {ticker: {model: {metrics}}}
        
        for ticker, ticker_data in equity_curve_data.items():
            if not isinstance(ticker_data, dict):
                continue
                
            models_data = ticker_data.get("models", {})
            ticker_model_metrics[ticker] = {}
            
            for model_name, model_data in models_data.items():
                all_models.add(model_name)
                
                if not isinstance(model_data, dict):
                    continue
                    
                model_metrics = model_data.get("metrics", {})
                
                # Extract buy_and_hold metrics
                buy_and_hold_metrics = model_metrics.get("buy_and_hold", {})
                bh_annual_return = buy_and_hold_metrics.get("annual_return") or buy_and_hold_metrics.get("annualized_return")
                bh_sharpe_ratio = buy_and_hold_metrics.get("sharp_ratio") or buy_and_hold_metrics.get("sharpe_ratio")
                bh_cagr = buy_and_hold_metrics.get("compounded_annual_growth_rate")

                # Extract AI model metrics
                ai_model_metrics = model_metrics.get("model", {})
                ai_annual_return = ai_model_metrics.get("annual_return") or ai_model_metrics.get("annualized_return")
                ai_sharpe_ratio = ai_model_metrics.get("sharp_ratio") or ai_model_metrics.get("sharpe_ratio")
                ai_cagr = ai_model_metrics.get("compounded_annual_growth_rate")
                
                ticker_model_metrics[ticker][model_name] = {
                    "buy_and_hold": {
                        "annual_return": bh_annual_return,
                        "sharpe_ratio": bh_sharpe_ratio,
                        "cagr": bh_cagr,
                    },
                    "ai_model": {
                        "annual_return": ai_annual_return,
                        "sharpe_ratio": ai_sharpe_ratio,
                        "cagr": ai_cagr,
                    }
                }

        # Get aggregated metrics from first ticker/model for backward compatibility
        first_ticker = next(iter(equity_curve_data)) if equity_curve_data else None
        first_model = None
        bh_annual_return = None
        bh_sharpe_ratio = None
        ai_annual_return = None
        ai_sharpe_ratio = None
        cagr = None
        
        if first_ticker and first_ticker in ticker_model_metrics:
            first_model = next(iter(ticker_model_metrics[first_ticker])) if ticker_model_metrics[first_ticker] else None
            if first_model:
                first_metrics = ticker_model_metrics[first_ticker][first_model]
                bh_annual_return = first_metrics["buy_and_hold"]["annual_return"]
                bh_sharpe_ratio = first_metrics["buy_and_hold"]["sharpe_ratio"]
                ai_annual_return = first_metrics["ai_model"]["annual_return"]
                ai_sharpe_ratio = first_metrics["ai_model"]["sharpe_ratio"]
                cagr = first_metrics["buy_and_hold"]["cagr"] or first_metrics["ai_model"]["cagr"]

        return {
            "cagr": cagr,
            "sharpe_ratio": bh_sharpe_ratio or ai_sharpe_ratio,
            "annualized_return": bh_annual_return or ai_annual_return,
            "tickers": tickers,
            "ai_models": list(all_models),
            "buy_and_hold_annual_return": bh_annual_return,
            "ai_model_annual_return": ai_annual_return,
            "buy_and_hold_sharpe_ratio": bh_sharpe_ratio,
            "ai_model_sharpe_ratio": ai_sharpe_ratio,
            "ticker_model_metrics": ticker_model_metrics,  # Complete data for all tickers and models
        }
    except (StopIteration, AttributeError, KeyError) as e:
        logger.error(f"Error extracting from equity_curve: {str(e)}")
        return {}


def _extract_severe_status_from_metrics(metrics_data: dict) -> Optional[str]:
    """Extract severe_status (model health) from metrics data for first model (backward compatibility)."""
    try:
        if not metrics_data:
            return None

        # Try to get severe_status from the first ticker and first model
        for ticker, ticker_data in metrics_data.items():
            if isinstance(ticker_data, dict):
                models = ticker_data.get("models", {})
                for model, model_data in models.items():
                    if isinstance(model_data, dict):
                        model_metrics = model_data.get("metrics", {})
                        if isinstance(model_metrics, dict):
                            severe_status = model_metrics.get("severe_status")
                            if severe_status:
                                return severe_status
        return None
    except (AttributeError, KeyError) as e:
        logger.error(f"Error extracting severe_status: {str(e)}")
        return None


def _extract_all_model_health(metrics_data: dict) -> dict:
    """Extract model health (severe_status) for all models from metrics data."""
    try:
        if not metrics_data:
            logger.info("metrics_data is empty or None")
            return {}

        model_health_map = {}  # {ticker: {model: health_status}}
        
        logger.info(f"Processing metrics_data keys: {list(metrics_data.keys())}")
        
        for ticker, ticker_data in metrics_data.items():
            logger.info(f"Processing ticker: {ticker}, type: {type(ticker_data)}")
            
            if not isinstance(ticker_data, dict):
                logger.warning(f"Ticker data for {ticker} is not a dict: {type(ticker_data)}")
                continue
                
            models = ticker_data.get("models", {})
            logger.info(f"Models for {ticker}: {list(models.keys()) if isinstance(models, dict) else 'not a dict'}")
            
            if not isinstance(models, dict):
                logger.warning(f"Models for {ticker} is not a dict")
                continue
                
            model_health_map[ticker] = {}
            
            for model_name, model_data in models.items():
                logger.info(f"Processing model {model_name} for {ticker}, type: {type(model_data)}")
                
                if isinstance(model_data, dict):
                    # Check if severe_status is directly in model_data
                    if "severe_status" in model_data:
                        severe_status = model_data.get("severe_status")
                        logger.info(f"Found severe_status directly in model_data for {ticker}/{model_name}: {severe_status}")
                        if severe_status:
                            model_health_map[ticker][model_name] = severe_status
                    else:
                        # Check in metrics sub-field
                        model_metrics = model_data.get("metrics", {})
                        logger.info(f"Checking metrics field for {ticker}/{model_name}: {model_metrics.keys() if isinstance(model_metrics, dict) else 'not a dict'}")
                        
                        if isinstance(model_metrics, dict):
                            severe_status = model_metrics.get("severe_status")
                            logger.info(f"Found severe_status in metrics for {ticker}/{model_name}: {severe_status}")
                            if severe_status:
                                model_health_map[ticker][model_name] = severe_status
        
        logger.info(f"Final model_health_map: {model_health_map}")
        return model_health_map
    except (AttributeError, KeyError) as e:
        logger.error(f"Error extracting all model health: {str(e)}")
        return {}


async def extract_metrics_from_backtest(backtest_snapshot: BacktestSnapshot) -> dict:
    """Extract comprehensive performance metrics from backtest snapshot efficiently."""
    if not backtest_snapshot:
        return {}

    metrics = {}
    equity_curve_data = {}

    # First, try to get metrics from the equity curve data from S3
    if backtest_snapshot.equity_curve and backtest_snapshot.equity_curve.startswith(
        "https://"
    ):
        try:
            equity_curve_data = (
                await s3_service.download_large_data(backtest_snapshot.equity_curve)
                or {}
            )
            if equity_curve_data:
                metrics = _extract_from_equity_curve(equity_curve_data)
        except Exception as s3_error:
            logger.error(
                f"Failed to download or parse equity_curve from S3: {str(s3_error)}"
            )

    # Extract model health for all models from backtest_snapshot.metrics
    if backtest_snapshot.metrics and isinstance(backtest_snapshot.metrics, dict):
        logger.info(f"backtest_snapshot.metrics structure: {backtest_snapshot.metrics}")
        
        # Get model health for all models
        all_model_health = _extract_all_model_health(backtest_snapshot.metrics)
        if all_model_health:
            metrics["model_health_by_ticker_model"] = all_model_health
        
        # Get first model health for backward compatibility
        severe_status = _extract_severe_status_from_metrics(backtest_snapshot.metrics)
        if severe_status:
            metrics["model_health"] = severe_status

    # If metrics are not found in equity_curve, fallback to summary field
    if (
        not any([metrics.get("cagr"), metrics.get("sharpe_ratio"), metrics.get("annualized_return")])
        and backtest_snapshot.summary
        and isinstance(backtest_snapshot.summary, dict)
    ):
        summary = backtest_snapshot.summary
        oos_metrics = (
            summary.get("oos_metrics")
            or summary.get("out_of_sample")
            or summary.get("os")
            or summary
        )

        metrics["cagr"] = oos_metrics.get("cagr") or oos_metrics.get("CAGR")
        metrics["sharpe_ratio"] = oos_metrics.get("sharpe_ratio") or oos_metrics.get(
            "sharpe"
        )
        metrics["annualized_return"] = oos_metrics.get(
            "annualized_return"
        ) or oos_metrics.get("annual_return")

    # Final fallback to the metrics field for basic metrics
    if (
        not any([metrics.get("cagr"), metrics.get("sharpe_ratio"), metrics.get("annualized_return")])
        and backtest_snapshot.metrics
        and isinstance(backtest_snapshot.metrics, dict)
    ):
        oos = (
            backtest_snapshot.metrics.get("oos_metrics")
            or backtest_snapshot.metrics.get("out_of_sample")
            or {}
        )
        metrics["cagr"] = metrics.get("cagr") or oos.get("cagr") or oos.get("CAGR")
        metrics["sharpe_ratio"] = (
            metrics.get("sharpe_ratio") or oos.get("sharpe_ratio") or oos.get("sharpe")
        )
        metrics["annualized_return"] = (
            metrics.get("annualized_return")
            or oos.get("annualized_return")
            or oos.get("annual_return")
        )

    return metrics


def build_community_recipes_query(recipe_id: Optional[str] = None):
    """Build optimized query for community recipes with eager loading."""
    query = (
        select(RecipeShare)
        .join(RecipeHistory, RecipeShare.history_id == RecipeHistory.id)
        .options(
            joinedload(RecipeShare.recipe_history).joinedload(
                RecipeHistory.recipe_snapshot
            ),
            joinedload(RecipeShare.recipe_history).joinedload(
                RecipeHistory.backtest_snapshots
            ),
            joinedload(RecipeShare.recipe_history).joinedload(
                RecipeHistory.time_config_snapshot
            ),
            joinedload(RecipeShare.recipe_history).joinedload(
                RecipeHistory.created_by_user
            ),
        )
        .where(
            and_(
                RecipeShare.is_active.is_(True),
                RecipeShare.is_community_recipe.is_(True),
                RecipeShare.expires_at > datetime.utcnow(),
                RecipeShare.recipe_id == recipe_id if recipe_id else True,
            )
        )
    )
    return query


async def format_recipe_for_response(
    recipe_share: RecipeShare,
    recipe_snapshot: RecipeSnapshot,
    backtest_snapshot: Optional[BacktestSnapshot],
    history: RecipeHistory,
) -> dict:
    """Format recipe data for API response efficiently."""
    metrics = await extract_metrics_from_backtest(backtest_snapshot)

    print('metrics in format_recipe_for_response:', metrics)

    # Get OOS start date
    oos_start_date = None
    if history.time_config_snapshot and history.time_config_snapshot.start_date:
        start_date = history.time_config_snapshot.start_date
        oos_start_date = (
            start_date.isoformat()
            if hasattr(start_date, "isoformat")
            else str(start_date)
        )

    # Get backtest and strategy types
    backtest_type = (
        backtest_snapshot.backtest_type.value
        if backtest_snapshot and backtest_snapshot.backtest_type
        else None
    )
    strategy_type = (
        backtest_snapshot.strategy_type.value
        if backtest_snapshot and backtest_snapshot.strategy_type
        else None
    )

    return {
        "id": recipe_share.recipe_id,
        "historyId": recipe_share.history_id,
        "share_token": recipe_share.share_token,
        "name": recipe_snapshot.name if recipe_snapshot else "Unknown",
        "description": recipe_snapshot.description if recipe_snapshot else None,
        # "cagr": metrics.get("cagr"),
        # "annualizedReturn": metrics.get("annualized_return"),
        # "sharpeRatio": metrics.get("sharpe_ratio"),
        "oosStartDate": oos_start_date,
        "backtestType": backtest_type.capitalize() if backtest_type else None,
        "strategyType": (
            strategy_type.replace("_", " ").title() if strategy_type else None
        ),
        "createdBy": (
            history.created_by_user.username if history.created_by_user else None
        ),
        "sharedAt": (
            recipe_share.created_at.isoformat() if recipe_share.created_at else None
        ),
        "accessCount": recipe_share.access_count,
        "tickers": metrics.get("tickers"),
        "aiModels": metrics.get("ai_models"),
        # "buyAndHoldAnnualReturn": metrics.get("buy_and_hold_annual_return"),
        # "aiModelAnnualReturn": metrics.get("ai_model_annual_return"),
        # "buyAndHoldSharpeRatio": metrics.get("buy_and_hold_sharpe_ratio"),
        # "aiModelSharpeRatio": metrics.get("ai_model_sharpe_ratio"),
        # "modelHealth": metrics.get("model_health"),
        "modelHealthByModel": metrics.get("model_health_by_ticker_model"),
        "tickerModelData": metrics.get("ticker_model_metrics"),
    }


# ==================== Sorting Helper ====================


class RecipeSorter:
    """A helper class to sort community recipes with complex rules."""

    def __init__(self, sort_by: str, order: str):
        self.sort_by = sort_by
        self.descending = order == "desc"

    def sort(self, recipes: list[dict]) -> list[dict]:
        """Sorts the list of recipes in place."""
        recipes.sort(key=self._get_sort_key)
        return recipes

    def _get_sort_key(self, recipe: dict) -> tuple:
        """Generate a sort key for a given recipe."""
        primary_value = self._get_primary_value(recipe)
        is_na = self._is_na(primary_value)

        # N/A values are sorted last in descending order, and first in ascending order.
        na_bucket = 1 if is_na else 0
        if self.descending:
            na_bucket = 1 - na_bucket  # Invert for descending

        # Normalize value for consistent comparison
        norm_value = self._normalize_value(primary_value)

        # For descending order, we need to invert the value for sorting
        if self.descending and norm_value is not None:
            if isinstance(norm_value, (int, float)):
                norm_value = -norm_value
            elif isinstance(norm_value, str):
                # Simple string inversion for sorting
                norm_value = "".join(chr(255 - ord(c)) for c in norm_value)
            elif isinstance(norm_value, tuple): # For lists
                norm_value = tuple("".join(chr(255 - ord(c)) for c in item) for item in norm_value)


        # Deterministic tie-breaker
        tie_breaker = (
            self._normalize_value(recipe.get("id"), str),
            self._normalize_value(recipe.get("historyId"), str),
        )

        return (na_bucket, norm_value, tie_breaker)

    def _get_primary_value(self, recipe: dict):
        """Extracts the primary value from a recipe based on sort_by field."""
        if self.sort_by == "name":
            return recipe.get("name")
        if self.sort_by == "tickers":
            return recipe.get("tickers")
        if self.sort_by == "ai_models":
            return recipe.get("aiModels")
        if self.sort_by == "backtest_type":
            return recipe.get("backtestType")
        if self.sort_by == "strategy_type":
            return recipe.get("strategyType")
        if self.sort_by == "model_health":
            # Use the first model's health for sorting
            health_by_model = recipe.get("modelHealthByModel")
            if health_by_model:
                for ticker_health in health_by_model.values():
                    for health in ticker_health.values():
                        return health
            return None
        if self.sort_by == "oos_start_date":
            return recipe.get("oosStartDate")

        # For metric-based sorting, find the first available value
        if self.sort_by in [
            "BH_annualized_return",
            "BH_sharpe_ratio",
            "annualized_return",
            "sharpe_ratio",
        ]:
            ticker_model_data = recipe.get("tickerModelData", {})
            for ticker_data in ticker_model_data.values():
                for model_data in ticker_data.values():
                    if self.sort_by == "BH_annualized_return":
                        return model_data.get("buy_and_hold", {}).get("annual_return")
                    if self.sort_by == "BH_sharpe_ratio":
                        return model_data.get("buy_and_hold", {}).get("sharpe_ratio")
                    if self.sort_by == "annualized_return":
                        return model_data.get("ai_model", {}).get("annual_return")
                    if self.sort_by == "sharpe_ratio":
                        return model_data.get("ai_model", {}).get("sharpe_ratio")
        return None

    def _is_na(self, value) -> bool:
        """Check if a value is considered 'Not Available'."""
        if value is None:
            return True
        if isinstance(value, float) and (value != value):  # Check for NaN
            return True
        if isinstance(value, str) and value.strip().lower() in {
            "",
            "n/a",
            "na",
            "nan",
            "none",
        }:
            return True
        return False

    def _normalize_value(self, value, target_type=None):
        """Normalize value for consistent sorting."""
        if self._is_na(value):
            return None

        if target_type is str or isinstance(value, str):
            return str(value).strip().lower()
        if target_type is float or isinstance(value, (int, float)):
            try:
                return float(value)
            except (ValueError, TypeError):
                return None
        if isinstance(value, list):
            return tuple(sorted([str(v).strip().lower() for v in value]))
        if isinstance(value, datetime):
            return value.timestamp()

        return str(value).strip().lower()


# ==================== API Endpoints ====================


@router.get("/community-recipes", response_model=PaginatedCommunityRecipesResponse)
async def get_community_recipes(
    skip: int = Query(0, ge=0, description="Number of records to skip"),
    limit: int = Query(
        20, ge=1, le=100, description="Maximum number of records to return"
    ),
    sort_by: str = Query(
        "shared_at",
        description="Field to sort by (name, tickers, ai_models, BH_sharpe_ratio, sharpe_ratio, BH_annualized_return, annualized_return, shared_at, access_count, model_health, oos_start_date, backtest_type, strategy_type)",
    ),
    order: str = Query("desc", description="Sort order (asc or desc)"),
    search: Optional[str] = Query(None, description="Search by recipe name"),
    backtest_type: Optional[str] = Query(
        None, description="Filter by backtest type (fixed, compounded, all)"
    ),
    strategy_type: Optional[str] = Query(
        None, description="Filter by strategy type (long_only, long_and_short, all)"
    ),
    db: AsyncSession = Depends(get_session),
    # current_user: User = Depends(get_current_active_user)
):
    """
    Get community-shared trading recipes from RecipeShare table with filtering and sorting.

    Fetches only recipes where is_community_recipe is TRUE with performance metrics.
    Supports search, filtering by backtest/strategy type, and sorting with proper N/A handling.

    **Parameters:**
    - **skip**: Number of records to skip for pagination (default: 0)
    - **limit**: Maximum number of records to return (default: 20, max: 100)
    - **sort_by**: Field to sort by - name, tickers, ai_models, BH_sharpe_ratio, sharpe_ratio, BH_annualized_return, annualized_return, backtest_type, strategy_type, shared_at, access_count (default: shared_at)
    - **order**: Sort order - asc or desc (default: desc)
    - **search**: Search by recipe name (case-insensitive partial match)
    - **backtest_type**: Filter by backtest type - fixed, compounded, or all (default: all)
    - **strategy_type**: Filter by strategy type - long_only, long_and_short, or all (default: all)

    **Sorting Behavior:**
    - N/A, None, or null values are treated specially:
      - Descending: highest → lowest → N/A (N/A at the end)
      - Ascending: N/A → lowest → highest (N/A at the beginning)

    **Returns:**
    - List of community recipes with performance metrics including recipe_id and history_id
    """

    # Validate parameters
    valid_sort_fields = [
        "name",
        "tickers",
        "ai_models",
        "BH_annualized_return",
        "annualized_return",
        "BH_sharpe_ratio",
        "sharpe_ratio",
        "model_health",
        "oos_start_date",
        "backtest_type",
        "strategy_type",
        "shared_at",
        "access_count",  # Added to allow sorting by access count
    ]
    if sort_by not in valid_sort_fields or order not in ["asc", "desc"]:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid parameters. sort_by must be one of {valid_sort_fields}, order must be 'asc' or 'desc'",
        )

    # Validate filter parameters
    valid_backtest_types = ["fixed", "compounded", "all", None]
    # Include 'long_only' to match filter handling below
    valid_strategy_types = ["long", "short", "long_only", "long_and_short", "all", None]


    if backtest_type and backtest_type.lower() not in valid_backtest_types:
        raise HTTPException(
            status_code=400,
            detail="Invalid backtest_type. Must be one of: fixed, compounded, all",
        )

    if strategy_type and strategy_type.lower() not in valid_strategy_types:
        raise HTTPException(
            status_code=400,
            detail="Invalid strategy_type. Must be one of: long, short, long_and_short, all",
        )

    try:
        # Build base query with eager loading
        query = build_community_recipes_query()

        # Apply database-level sorting for direct columns with deterministic tie-breakers
        # Tie-breaker ordering ensures stability when primary sort values are equal.
        sort_func = sql_desc if order == "desc" else sql_asc
        if sort_by == "shared_at":
            query = query.order_by(
                sort_func(RecipeShare.created_at),  # primary
                sql_asc(RecipeShare.recipe_id),     # stable tie-breaker
            )
        elif sort_by == "access_count":
            query = query.order_by(
                sort_func(RecipeShare.access_count),
                sql_asc(RecipeShare.created_at),   # secondary
                sql_asc(RecipeShare.recipe_id),    # tie-breaker
            )

        # Execute query
        result = await db.execute(query)
        recipe_shares = result.unique().scalars().all()

        # Format recipes with metrics
        formatted_recipes = []
        for share in recipe_shares:
            if share.recipe_history:
                formatted_recipe = await format_recipe_for_response(
                    share,
                    share.recipe_history.recipe_snapshot,
                    (
                        share.recipe_history.backtest_snapshots[0]
                        if share.recipe_history.backtest_snapshots
                        else None
                    ),
                    share.recipe_history,
                )
                formatted_recipes.append(formatted_recipe)

        # Apply search filter
        if search:
            search_lower = search.lower().strip()
            formatted_recipes = [
                recipe
                for recipe in formatted_recipes
                if search_lower in (recipe.get("name") or "").lower()
            ]

        # Apply backtest type filter
        if backtest_type and backtest_type.lower() != "all":
            backtest_filter = backtest_type.lower().capitalize()
            formatted_recipes = [
                recipe
                for recipe in formatted_recipes
                if recipe.get("backtestType")
                and recipe.get("backtestType").lower() == backtest_filter.lower()
            ]

        # Apply strategy type filter
        if strategy_type and strategy_type.lower() != "all":
            # Convert long_only to "Long Only", long_and_short to "Long & Short"
            if strategy_type.lower() == "long_only":
                strategy_filter = "Long Only"
            elif strategy_type.lower() == "long_and_short":
                strategy_filter = "Long & Short"
            else:
                strategy_filter = strategy_type

            formatted_recipes = [
                recipe
                for recipe in formatted_recipes
                if recipe.get("strategyType")
                and recipe.get("strategyType").lower() == strategy_filter.lower()
            ]

        # Apply Python-level sorting for derived fields if not handled by the database
        if sort_by not in ["shared_at", "access_count"]:
            sorter = RecipeSorter(sort_by, order)
            formatted_recipes = sorter.sort(formatted_recipes)

        # Apply pagination
        total = len(formatted_recipes)
        paginated_recipes = formatted_recipes[skip : skip + limit]

        return {
            "status": "success",
            "data": {
                "recipes": paginated_recipes,
                "total": total,
                "skip": skip,
                "limit": limit,
                "sort_by": sort_by,
                "order": order,
                "filters": {
                    "search": search,
                    "backtest_type": backtest_type,
                    "strategy_type": strategy_type,
                },
            },
        }

    except Exception as e:
        # Track error in PostHog
        await posthog_service.track_error_occurred(
            user_id=None,
            email="anonymous",
            error_code="COMMUNITY_RECIPES_FETCH_ERROR",
            error_type=type(e).__name__,
            error_message=f"Error fetching community recipes: {str(e)}",
            endpoint="/strategy-library/community-recipes",
            current_url="/strategy-library/community-recipes",
            status_code=500,
            request_method="GET"
        )
        
        raise HTTPException(
            status_code=500, detail=f"Error fetching community recipes: {str(e)}"
        )


@router.get("/community-recipes/{recipe_id}")
async def get_community_recipe_details(
    recipe_id: str,
    db: AsyncSession = Depends(get_session),
    # current_user: User = Depends(get_current_active_user),
):
    """
    Get detailed information about a specific community recipe.

    **Parameters:**
    - **recipe_id**: The ID of the recipe to fetch

    **Returns:**
    - Detailed information about the community recipe
    """
    try:
        # Use shared query builder with recipe_id filter
        query = build_community_recipes_query(recipe_id=recipe_id)

        result = await db.execute(query)
        recipe_share = result.unique().scalar_one_or_none()

        if not recipe_share or not recipe_share.recipe_history:
            raise HTTPException(
                status_code=404,
                detail="Community recipe not found or no longer available",
            )
        history = recipe_share.recipe_history
        formatted_recipe = await format_recipe_for_response(
            recipe_share,
            history.recipe_snapshot,
            history.backtest_snapshots[0] if history.backtest_snapshots else None,
            history,
        )

        return {"status": "success", "data": formatted_recipe}

    except HTTPException:
        raise
    except Exception as e:
        # Track error in PostHog
        await posthog_service.track_error_occurred(
            user_id=None,
            email="anonymous",
            error_code="COMMUNITY_RECIPE_DETAILS_ERROR",
            error_type=type(e).__name__,
            error_message=f"Error fetching community recipe details: {str(e)}",
            recipe_id=recipe_id if 'recipe_id' in locals() else None,
            endpoint=f"/strategy-library/community-recipes/{recipe_id}",
            current_url=f"/strategy-library/community-recipes/{recipe_id}",
            status_code=500,
            request_method="GET"
        )
        
        raise HTTPException(
            status_code=500, detail=f"Error fetching community recipe details: {str(e)}"
        )


@router.post(
    "/share-to-community",
    response_model=ShareToCommunityResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Share a recipe to the community",
)
async def share_to_community(
    request: ShareToCommunityRequest,
    req: Request,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
    db_logger: DatabaseLogger = Depends(get_db_logger),
):
    """
    Share a specific version of a recipe to the community, making it visible in the strategy library.

    SECURITY:
    - Only the recipe owner can share to the community.
    - Validates recipe ownership and history version.
    - All sharing events are logged.

    BEHAVIOR:
    - Creates a long-lived share link with `is_community_recipe` set to TRUE.
    - The link is tied to the specific recipe version (history_id).
    - Uses a secure, randomly generated token.
    """
    try:
        user_id = current_user.id
        username = current_user.username
        recipe_id = request.recipe_id

        # 1. Validate recipe ownership
        recipe = await get_recipe_by_id(recipe_id, session, user_id)

        # 2. Validate the history_id
        history_query = select(RecipeHistory).where(
            RecipeHistory.id == request.history_id, RecipeHistory.recipe_id == recipe_id
        )
        history_result = await session.execute(history_query)
        history_version = history_result.scalars().first()

        if not history_version:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Recipe history version not found for this recipe.",
            )

        # 3. Create a new share link for the community
        share_token = generate_share_token()
        # Set a long expiration for community recipes (e.g., 10 years)
        expires_at = datetime.utcnow() + timedelta(days=365 * 10)

        new_share = RecipeShare(
            recipe_id=recipe_id,
            created_by=user_id,
            history_id=history_version.id,
            share_token=share_token,
            is_active=True,
            expires_at=expires_at,
            access_count=0,
            is_community_recipe=True,  # Key field for community sharing
        )

        session.add(new_share)
        await session.commit()
        await session.refresh(new_share)

        # 4. Log the community sharing event
        await db_logger.log_user_activity(
            user_id=user_id,
            activity_type=ActivityType.RECIPE_CREATE,
            description=f"Shared recipe to community: {recipe.name}",
            log_metadata={
                "action": "community_share_created",
                "recipe_id": recipe_id,
                "history_id": history_version.id,
                "share_id": new_share.id,
                "username": username,
            },
        )

        # Track recipe sharing to community in PostHog
        await posthog_service.track_recipe_shared(
            email=current_user.email,
            recipe_id=recipe_id,
            share_method="lib_share",
            user_id=str(user_id),
            endpoint=req.url.path,
            current_url=str(req.url)
        )

        # 5. Return the response
        return ShareToCommunityResponse(
            message="Recipe successfully shared with the community.",
            recipe_id=recipe_id,
            history_id=history_version.id,
            share_id=new_share.id,
        )

    except HTTPException:
        raise
    except Exception as e:
        await session.rollback()
        
        # Track error in PostHog
        await posthog_service.track_error_occurred(
            user_id=user_id if "user_id" in locals() else None,
            email=str(current_user.email) if 'current_user' in locals() and current_user else None,
            error_code="COMMUNITY_SHARE_ERROR",
            error_type=type(e).__name__,
            error_message=str(e),
            recipe_id=request.recipe_id if 'request' in locals() else None,
            endpoint=req.url.path if hasattr(req, 'url') else "/strategy-library/share-to-community",
            current_url=str(req.url) if hasattr(req, 'url') else None,
            status_code=500,
            request_method=req.method if hasattr(req, 'method') else "POST"
        )
        
        await db_logger.log_error(
            error_code="COMMUNITY_SHARE_ERROR",
            error_type=type(e).__name__,
            error_message=str(e),
            user_id=user_id if "user_id" in locals() else None,
            context={"recipe_id": request.recipe_id, "history_id": request.history_id},
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to share recipe to the community.",
        )
