from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy.orm import Session
from typing import List, Dict, Any
from pydantic import BaseModel
from ...database.db import get_session
from ...database.models import Model  


router = APIRouter()

class ModelData(BaseModel):
    model_name: str
    model_type: str
    description: str
    default_parameters: Dict[str, Any]
    parameter_ranges: Dict[str, Any]

class ModelsRequest(BaseModel):
    models: List[ModelData]

@router.post("/fill_models")
async def fill_models(data: ModelsRequest, db: Session = Depends(get_session)):
    for model in data.models:
        new_model = Model(
            name=model.model_name,
            type=model.model_type,
            description=model.description,
            default_parameters=model.default_parameters,
            parameter_ranges=model.parameter_ranges
        )
        db.add(new_model)
    
    await db.commit()
    await db.refresh(new_model)
    return {"message": "Models filled successfully"}