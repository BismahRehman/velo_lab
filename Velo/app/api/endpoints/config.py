"""API endpoints for configuration options.

These endpoints provide configuration options for the frontend.
In the future, these will be moved to use database models instead of static configuration.
"""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Dict, Any, Optional
from ...database.db import get_session

import os
import pandas as pd

from ..config.config_options import (
    AVAILABLE_STOCKS,
    AVAILABLE_MODELS,
    NORMALIZATION_METHODS,
    TECHNICAL_INDICATORS,
    TIME_CONFIG,
    PCA_CONFIG,
    STRATEGY_CONFIG,
    AGGREGATION_METHODS,
    OHLCV_COLUMNS,
)
from ...main_tool.utils.fetch_yfinance_data import _resolve_excel_path

router = APIRouter()

# Global cache for tickers data
_tickers_cache: Optional[Dict[str, Any]] = None


def _load_tickers_from_excel() -> Dict[str, Any]:
    """Load tickers from Excel file and return the data structure."""
    excel_path = _resolve_excel_path()
    categories = []

    if os.path.exists(excel_path):
        xls = pd.ExcelFile(excel_path)
        # Use sheet names directly as stock names
        for sheet in xls.sheet_names:
            if not sheet or not isinstance(sheet, str):
                continue
            categories.append(
                {
                    "name": sheet.strip(),
                    "indicators": [],  # Keep empty; indicators are selected elsewhere
                }
            )
    else:
        # Fallback to static configuration
        categories = [
            {"name": stock_name.upper(), "indicators": info}
            for stock_name, info in AVAILABLE_STOCKS.items()
        ]

    return {
        "status": "success",
        "message": "Available Stocks",
        "data": {"categories": categories},
    }


@router.get("/api/v2/available-stocks")
async def get_stocks(db: AsyncSession = Depends(get_session)):
    """
    Get list of all available stocks for recipe creation.
    First time: Load from Excel file and cache the result.
    Subsequent calls: Return cached data for better performance.
    """
    global _tickers_cache

    try:
        # Check if we have cached data
        categories = [
            {
                "name": ticker.upper(),
                "company_name": info[0] if len(info) > 0 else "",
                "exchange_code": info[1] if len(info) > 1 else "",
                "indicators": info[2] if len(info) > 2 else []
            }
            for ticker, info in AVAILABLE_STOCKS.items()
        ]

        return {
            "status": "success",
            "message": "Available Stocks",
            "data": {"categories": categories},
        }

    except Exception as e:
        return {
            "status": "error",
            "message": f"Failed to fetch available stocks: {str(e)}",
        }


@router.get("/api/v2/available-models")
async def get_available_models(db: AsyncSession = Depends(get_session)):
    """Return list of available models and their configurations.

    In the future, this will query the database instead of using static configuration.
    """
    try:
        # TODO: Replace with database query in the future
        return {
            "status": "success",
            "data": {
                "models": [
                    {"id": model_id, **model_info}
                    for model_id, model_info in AVAILABLE_MODELS.items()
                ]
            },
        }
    except Exception as e:
        return {
            "status": "error",
            "message": f"Failed to fetch available models: {str(e)}",
        }


@router.get("/api/v2/normalization-methods")
async def get_normalization_methods(db: AsyncSession = Depends(get_session)):
    """Return available normalization methods.

    In the future, this will query the database instead of using static configuration.
    """
    try:
        # TODO: Replace with database query in the future
        return {
            "status": "success",
            "data": {
                "methods": [
                    {"id": method_id, **method_info}
                    for method_id, method_info in NORMALIZATION_METHODS.items()
                ]
            },
        }
    except Exception as e:
        return {
            "status": "error",
            "message": f"Failed to fetch normalization methods: {str(e)}",
        }


@router.get("/api/v2/technical-indicators")
async def get_technical_indicators(db: AsyncSession = Depends(get_session)):
    """Return available technical indicators.

    In the future, this will query the database instead of using static configuration.
    """
    try:
        # TODO: Replace with database query in the future
        # Group indicators by category
        # categorized_indicators = {}
        # for indicator_id, indicator_info in TECHNICAL_INDICATORS.items():
        #     category = indicator_info.get("category", "other")
        #     if category not in categorized_indicators:
        #         categorized_indicators[category] = []
        #     categorized_indicators[category].append({
        #         "id": indicator_id,
        #         **indicator_info
        #     })

        return {
            "status": "success",
            "message": "Available Technical Indicators",
            "data": {
                "categories": [
                    {"name": category, "indicators": indicators}
                    for category, indicators in TECHNICAL_INDICATORS.items()
                ]
            },
        }
    except Exception as e:
        return {
            "status": "error",
            "message": f"Failed to fetch technical indicators: {str(e)}",
        }


@router.get("/api/v2/configuration-options")
async def get_configuration_options(db: AsyncSession = Depends(get_session)):
    """Return all available configuration options.

    In the future, this will query the database instead of using static configuration.
    """
    try:
        # TODO: Replace with database query in the future
        return {
            "status": "success",
            "data": {
                "time_config": TIME_CONFIG,
                "pca_config": PCA_CONFIG,
                "strategy_config": STRATEGY_CONFIG,
                "aggregation_methods": AGGREGATION_METHODS,
                "ohlcv_columns": OHLCV_COLUMNS,
            },
        }
    except Exception as e:
        return {
            "status": "error",
            "message": f"Failed to fetch configuration options: {str(e)}",
        }
