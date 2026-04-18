from pydantic import BaseModel
from typing import List, Optional, Dict, Any
from .recipe import RecipeResponseSchema
from .feature_schema import FeatureConfigResponseSchema
from .time_configuration_schema import TimeConfigurationResponseSchema


class BacktestResultResponseSchema(BaseModel):
    recipe: RecipeResponseSchema
    backtest_result: Optional[Dict[str, Any]]  # Adjust based on actual fields in BacktestResult
    feature_configs: List[FeatureConfigResponseSchema]
    time_config: Optional[TimeConfigurationResponseSchema]



class BacktestResponse(BaseModel):
    status: str
    message: str
    data: Optional[Dict[str, Any]] = None