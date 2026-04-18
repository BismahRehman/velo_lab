from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Dict, Any
from ...database.db import get_session
from datetime import datetime
import pandas as pd

router = APIRouter()

def calculate_estimated_runtime(num_stocks: int, num_models: int, day_diff: int) -> Dict[str, Any]:
    """
    Calculate estimated runtime and return formatted response
    """
    base_time_per_combo = 2  # seconds
    horizon_factor = (day_diff / 50) * 0.5
    total_time = (num_stocks * num_models * (base_time_per_combo + horizon_factor))
    total_time *= 1.1  # Add 10% buffer
    estimated_runtime = round(total_time, 2)

    # Format human readable time
    if estimated_runtime < 60:
        time_description = f"{estimated_runtime} seconds"
    elif estimated_runtime < 3600:
        minutes = estimated_runtime / 60
        time_description = f"{round(minutes, 1)} minutes"
    else:
        hours = estimated_runtime / 3600
        time_description = f"{round(hours, 1)} hours"

    return {
        "estimated_runtime_seconds": estimated_runtime,
        "estimated_runtime": time_description,
        "details": {
            "num_stocks": num_stocks,
            "num_models": num_models,
            "day_diff": day_diff
        }
    }

@router.post("/estimate")
async def estimate_recipe_runtime(
    payload: Dict[str, Any],
    db: AsyncSession = Depends(get_session)
) -> Dict[str, Any]:
    """
    Estimate runtime for recipe creation/update based on configuration
    """
    try:
        # Extract parameters from payload
        stock_list = payload.get("stock_list", [])
        model_ids = payload.get("model_ids", [])
        time_config = payload.get("time_config", {})

        # Calculate prediction horizon from dates if provided
        start_date = time_config.get("start_date")
        end_date = time_config.get("end_date")
        
        if start_date and end_date:
            start_date = pd.to_datetime(start_date)
            end_date = pd.to_datetime(end_date)
            day_diff = (end_date - start_date).days
        else:
            day_diff = 30  # default

        # Calculate numbers
        num_stocks = len(stock_list) if stock_list else 0
        num_models = len(model_ids) if model_ids else 0

        # Validate inputs
        if num_stocks == 0:
            raise HTTPException(
                status_code=400,
                detail="At least one stock must be specified"
            )
        if num_models == 0:
            raise HTTPException(
                status_code=400,
                detail="At least one model must be specified"
            )

        # Get estimate
        estimate = calculate_estimated_runtime(num_stocks, num_models, day_diff)
        
        return {
            "status": "success",
            **estimate
        }

    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Error calculating estimate: {str(e)}"
        )