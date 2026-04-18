"""Next-day direction predictions for dashboard (ticker + model scoped)."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.auth.authentication import get_current_active_user
from ...database.db import get_session
from ...database.models import Recipe, User
from ...services.next_day_prediction_service import (
    build_next_day_predictions_response,
    load_oos_prediction_dataframe,
)
from ..schemas.next_day_predictions_schema import NextDayPredictionsResponse

router = APIRouter(tags=["predictions"])


@router.get(
    "/api/v2/recipes/{recipe_id}/next-day-predictions",
    response_model=NextDayPredictionsResponse,
)
async def get_next_day_predictions(
    recipe_id: str,
    ticker: str = Query(..., min_length=1, max_length=16, description="Symbol, e.g. MSFT"),
    model_type: str = Query(
        ...,
        min_length=1,
        max_length=64,
        description="Model name as stored on predictions (e.g. XGBoost)",
    ),
    page: int = Query(1, ge=1),
    page_size: int = Query(30, ge=1, le=100),
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    """
    Returns the latest forward prediction plus paginated historical OOS rows
    (realized next-day move vs prediction). Data is derived from the recipe's
    out-of-sample walk-forward prediction set (post-training).
    """
    res = await db.execute(select(Recipe).where(Recipe.id == recipe_id))
    recipe = res.scalar_one_or_none()
    if not recipe:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recipe not found")
    if recipe.created_by != current_user.id and getattr(current_user, "role", None) != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not allowed to access this recipe")

    df = await load_oos_prediction_dataframe(recipe.os_wf_pred_bt)
    if df is None or df.empty:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No out-of-sample prediction data; train the recipe first.",
        )

    payload = build_next_day_predictions_response(
        df,
        ticker=ticker,
        model_type=model_type,
        page=page,
        page_size=page_size,
    )
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No prediction rows for this ticker and model_type.",
        )
    return payload
