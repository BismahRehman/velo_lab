from fastapi import APIRouter, HTTPException
from datetime import date, datetime
from typing import Dict, List
import pandas as pd
import pandas_market_calendars as mcal
import os

from ...api.schemas.feature_validation_schema import (
    StockValidationRequest,
    ValidationResponse,
)

router = APIRouter()


def _resolve_excel_path() -> str:
    # This file lives at: velo-be/Velo/app/api/endpoints/feature_validation.py
    # Excel lives at:     velo-be/stock_data.xlsx
    # Go up 4 levels to reach repo root (velo-be/)
    excel_path = os.path.join(
        os.path.dirname(__file__), "..", "..", "..", "..", "stock_data.xlsx"
    )
    return os.path.abspath(excel_path)


def _get_ticker_date_bounds_from_excel(ticker: str) -> Dict[str, date]:
    excel_path = _resolve_excel_path()
    if not os.path.exists(excel_path):
        return {}

    try:
        xls = pd.ExcelFile(excel_path)
        sheet = ticker
        if sheet not in xls.sheet_names:
            if ticker.upper() in xls.sheet_names:
                sheet = ticker.upper()
            elif ticker.lower() in xls.sheet_names:
                sheet = ticker.lower()
            else:
                return {}

        df = pd.read_excel(xls, sheet_name=sheet)
        # Normalize columns
        cols = {c.lower().strip(): c for c in df.columns}
        date_col = cols.get("date")
        if not date_col:
            return {}
        df[date_col] = pd.to_datetime(df[date_col])
        if df.empty:
            return {}
        first_date = df[date_col].min().date()
        last_date = df[date_col].max().date()
        return {"first": first_date, "last": last_date}
    except Exception:
        return {}


@router.post("/validate-features/", response_model=ValidationResponse)
async def validate_features(request: StockValidationRequest):
    """
    Validates parameters in correct order using preloaded data availability from Excel:
    1. Check if total points needed < available days
    2. Check after prediction horizon reduction
    3. Check after indicator period reduction
    """
    try:
        # Get NYSE calendar for accurate market days
        nyse = mcal.get_calendar("NYSE")
        market_days = nyse.valid_days(
            start_date=request.start_date, end_date=request.end_date
        )
        total_market_days = len(market_days)

        # Determine per-ticker available market days using Excel bounds
        market_days_per_ticker: Dict[str, int] = {}
        warnings: List[str] = []

        for ticker in request.tickers:
            bounds = _get_ticker_date_bounds_from_excel(ticker)
            if not bounds:
                market_days_per_ticker[ticker] = 0
                warnings.append(
                    f"No preloaded data found for ticker {ticker} in the Excel workbook."
                )
                continue

            start = (
                max(request.start_date, bounds["first"])
                if bounds.get("first")
                else request.start_date
            )
            end = (
                min(request.end_date, bounds["last"])
                if bounds.get("last")
                else request.end_date
            )
            if start > end:
                market_days_per_ticker[ticker] = 0
            else:
                valid_days = nyse.valid_days(start, end)
                market_days_per_ticker[ticker] = len(valid_days)

        min_days = min(market_days_per_ticker.values()) if market_days_per_ticker else 0
        total_points = request.in_sample + request.out_of_sample

        # Initialize response
        validation = {
            "is_valid": True,
            "errors": [],
            "warnings": warnings,
            "market_days": market_days_per_ticker,
            "data_points": {
                "total_days": min_days,
                "required_points": total_points,
                "initial": 0,
                "after_indicators": 0,
                "final_points": 0,
            },
        }

        # If any ticker has zero days, warn the user
        zero_day_tickers = [t for t, d in market_days_per_ticker.items() if d == 0]
        if zero_day_tickers:
            validation["warnings"].append(
                f"No overlapping data within the selected date range for: {zero_day_tickers}."
            )

        # 1. First convert market days to prediction points
        available_points = (
            min_days // request.pred_horizon if request.pred_horizon > 0 else 0
        )
        validation["data_points"]["initial"] = available_points

        # 2. Check if we have enough points for in_sample + out_sample
        if total_points > available_points:
            validation["is_valid"] = False
            validation["errors"].append(
                f"Total points needed ({total_points}) cannot be more than available points ({available_points}). "
                f"Please reduce in_sample ({request.in_sample}) + out_of_sample ({request.out_of_sample}) "
                f"or increase date range."
            )
            return ValidationResponse(**validation)

        # 3. Calculate impact of indicator periods
        max_indicator_period = (
            max(
                [
                    period
                    for periods in request.indicators.values()
                    for period in periods
                ]
            )
            if request.indicators
            else 0
        )

        points_after_indicators = available_points - max_indicator_period
        validation["data_points"]["after_indicators"] = points_after_indicators
        validation["data_points"]["final_points"] = points_after_indicators

        if points_after_indicators < total_points:
            validation["is_valid"] = False
            validation["errors"].append(
                f"After indicator period of {max_indicator_period} days, only {points_after_indicators} points available "
                f"but need {total_points} points. Consider:\n"
                f"• Using shorter indicator periods\n"
                f"• Reducing total points needed\n"
                f"• Increasing date range"
            )
            return ValidationResponse(**validation)

        # 4. Add warnings if close to limits
        if validation["is_valid"]:
            buffer_points = points_after_indicators - total_points
            min_buffer = max(
                5, int(total_points * 0.1)
            )  # At least 5 points or 10% buffer

            if buffer_points < min_buffer:
                validation["warnings"].append(
                    f"Only {buffer_points} extra points available. For better model performance, consider:\n"
                    f"• Using shorter indicator periods (current max: {max_indicator_period})\n"
                    f"• Reducing prediction horizon (current: {request.pred_horizon})\n"
                    f"• Reducing total points needed (current: {total_points})\n"
                    f"• Increasing date range"
                )

        return ValidationResponse(**validation)

    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
