from pydantic import BaseModel, Field
from typing import Dict, List, Optional
from datetime import date

class DataPoints(BaseModel):
    total_days: int
    required_points: int
    initial: int = Field(..., description="Initial number of data points")
    after_indicators: int = Field(0, description="Points after indicator calculation")
    after_pred_horizon: int = Field(0, description="Points after prediction horizon")
    final_points: int = Field(0, description="Final points after all reductions")

class StockValidationRequest(BaseModel):
    tickers: List[str] = Field(..., description="List of stock symbols to validate")
    start_date: date = Field(..., description="Start date for analysis")
    end_date: date = Field(..., description="End date for analysis")
    pred_horizon: int = Field(..., description="Prediction horizon in days")
    in_sample: int = Field(..., description="Number of in-sample days")
    out_of_sample: int = Field(..., description="Number of out-sample days")
    indicators: Dict[str, List[int]] = Field(..., description="Dictionary of indicators and their parameters")

class ValidationResponse(BaseModel):
    is_valid: bool = Field(..., description="Whether parameters are valid")
    errors: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    market_days: Dict[str, int] = Field(..., description="Available market days per ticker")
    data_points: DataPoints
    recommendations: Optional[Dict[str, int]] = Field(None, description="Recommended values if invalid")