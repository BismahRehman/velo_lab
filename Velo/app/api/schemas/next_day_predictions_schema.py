"""Response models aligned with Next Day Prediction dashboard labels."""

from __future__ import annotations

from datetime import date as Date  # alias so field name `date` does not shadow the type
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class Direction(str, Enum):
    higher = "higher"
    lower = "lower"


class NextDayForecastCard(BaseModel):
    """
    Left column — matches UI: target date, direction, summary,
    Today's Close (date + price), AI confidence.
    """

    model_config = ConfigDict(populate_by_name=True)

    target_date: Date
    direction: Direction
    summary: str
    todays_close_date: Date = Field(
        description="Date of the bar used as reference (Today's Close)",
    )
    todays_close_price: float = Field(
        description="Close on todays_close_date (Today's Close)",
    )
    confidence: int = Field(
        ge=0,
        le=100,
        description="AI confidence % (same semantics as CONFIDENCE column)",
    )


class HistoricalPredictionRow(BaseModel):
    """
    Table row — field names match column headers:
    DATE, CLOSE PRICE, NEXT DAY PREDICTION, CONFIDENCE,
    NEXT DAY CLOSE PRICE, REAL MOVEMENT, RESULT.
    """

    model_config = ConfigDict(populate_by_name=True)

    date: Date = Field(description="DATE")
    close_price: float = Field(description="CLOSE PRICE")
    next_day_prediction: Direction = Field(description="NEXT DAY PREDICTION")
    confidence: int = Field(ge=0, le=100, description="CONFIDENCE")
    next_day_close_price: Optional[float] = Field(
        default=None,
        description="NEXT DAY CLOSE PRICE",
    )
    real_movement: Optional[Direction] = Field(
        default=None,
        description="REAL MOVEMENT",
    )
    result: Optional[bool] = Field(
        default=None,
        description="RESULT — true if prediction matched real movement",
    )


class NextDayPredictionsMeta(BaseModel):
    """Header + pagination (Ticker, AI Model, table footer)."""

    model_config = ConfigDict(populate_by_name=True)

    ticker: str
    ai_model: str = Field(description="AI Model (dropdown value)")
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total_rows: int
    total_pages: int


class NextDayPredictionsResponse(BaseModel):
    forecast: NextDayForecastCard
    history: List[HistoricalPredictionRow]
    meta: NextDayPredictionsMeta
