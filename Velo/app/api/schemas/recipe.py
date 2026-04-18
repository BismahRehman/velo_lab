from pydantic import BaseModel, Field, ConfigDict
from typing import List, Optional, Dict, Any
from datetime import date
from datetime import datetime


class RecipeCreate(BaseModel):
    name: str
    description: Optional[str] = None
    stock_symbol: str
    start_date: date
    end_date: date
    prediction_horizon: int
    train_days: int
    test_days: int
    model_name:str
    normalization_method: str = "minmax"
    selected_features: List[str] = []

    # ✅ Allow extra fields without validation errors
    model_config = ConfigDict(extra="allow")


class RecipeResponseSchema(BaseModel):
    id: str = Field(..., description="Unique identifier of the recipe")
    name: str = Field(..., description="Name of the recipe")
    description: Optional[str] = Field(None, description="Detailed description of the recipe")
    stock_list: List[str]
    created_by: str = Field(..., description="User ID of the recipe creator")
    status: str = Field(..., description="Current status of the recipe")
    normalization: Optional[str] = Field(None, description="ID of the associated normalization configuration")
    created_at: datetime = Field(..., description="Timestamp when the recipe was created")
    last_edited_at: datetime = Field(..., description="Timestamp when the recipe was last edited")

    class Config:
        from_attributes = True


class RecipeUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    pred_horizon: Optional[int] = None
    in_sample: Optional[int] = None
    out_of_sample: Optional[int] = None
    normalization_method: Optional[str] = None
    selected_features: Optional[List[str]] = None
    models_to_run: Optional[List[str]] = None
    tickers: Optional[List[str]] = None
    indicators: Optional[Dict[str, Any]] = None
    aggregation_method: Optional[str] = None
    indicator_comp: Optional[str] = None
    initial_investment: Optional[float] = None
    annual_risk_free_rate: Optional[float] = None
    trading_fee: Optional[float] = None
    prob_threshold: Optional[float] = None
    enable_pca: Optional[str] = None
    pca_variance: Optional[float] = None
    pca_type: Optional[str] = None
    feature_importance_switch: Optional[str] = None
    hyperparams: Optional[Dict[str, Any]] = None

    model_config = ConfigDict(extra="allow")


class APIResponseSchema(BaseModel):
    status: str  
    message: str  
    data: Optional[RecipeResponseSchema] = None
    data: Optional[RecipeResponseSchema] = None
