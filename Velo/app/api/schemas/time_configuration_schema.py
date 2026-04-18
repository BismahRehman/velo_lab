from pydantic import BaseModel
from typing import List, Optional, Dict, Any


class TimeConfigurationResponseSchema(BaseModel):
    id: str
    start_date: str
    end_date: str
    prediction_horizon: int
    train_days: int
    test_days: int
    created_at: str
    validation_type: str