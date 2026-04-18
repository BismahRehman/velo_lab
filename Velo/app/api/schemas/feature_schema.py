from pydantic import BaseModel
from typing import List, Optional, Dict, Any


class FeatureConfigResponseSchema(BaseModel):
    id: str
    recipe_id: str
    selected_features: Dict[str, Any]
    created_at: str