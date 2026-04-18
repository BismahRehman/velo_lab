"""Build next-day prediction dashboard payloads from OOS walk-forward backtest frames."""

from __future__ import annotations

import json
import math
from datetime import date, datetime
from typing import Any

import pandas as pd

from ..api.schemas.next_day_predictions_schema import (
    Direction,
    HistoricalPredictionRow,
    NextDayForecastCard,
    NextDayPredictionsMeta,
    NextDayPredictionsResponse,
)


def _direction_from_prediction(pred: int | float) -> Direction:
    return Direction.higher if int(pred) == 1 else Direction.lower


def _confidence_pct(prediction: int | float, prob: float) -> int:
    """Confidence in the *discrete* predicted class (0–100)."""
    p = float(prob)
    if math.isnan(p):
        return 0
    p = min(1.0, max(0.0, p))
    conf = p if int(prediction) == 1 else (1.0 - p)
    return int(round(100 * conf))


def _to_date(val: Any) -> date:
    """Calendar date for display; prefer YYYY-MM-DD from ISO strings to avoid tz shifting."""
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    s = str(val).strip()
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        try:
            return date.fromisoformat(s[:10])
        except ValueError:
            pass
    return pd.Timestamp(val).date()


def build_next_day_predictions_response(
    df: pd.DataFrame,
    *,
    ticker: str,
    model_type: str,
    page: int,
    page_size: int,
) -> NextDayPredictionsResponse | None:
    """
    Returns None if no rows for (ticker, model).
    Expects columns: Date, Ticker, Model, Close, Prediction, Prediction_Prob, Up_or_Down_Shifted.
    History lists every OOS row like the export; the final row has no following session, so
    next-day outcome fields are null.
    """
    required = {"Date", "Ticker", "Model", "Close", "Prediction", "Prediction_Prob"}
    if df.empty or not required.issubset(set(df.columns)):
        return None

    t = ticker.strip().upper()
    m = model_type.strip()
    sub = df[
        (df["Ticker"].astype(str).str.upper() == t)
        & (df["Model"].astype(str).str.lower() == m.lower())
    ].copy()
    if sub.empty:
        return None

    sub["Date"] = pd.to_datetime(sub["Date"], errors="coerce")
    sub = sub.dropna(subset=["Date"])
    # Chronological order first; Iteration only breaks ties on the same calendar day.
    sort_cols: list[str] = ["Date"]
    if "Iteration" in sub.columns:
        sort_cols.append("Iteration")
    sub = sub.sort_values(sort_cols, ascending=True).reset_index(drop=True)

    sub["next_close"] = sub["Close"].astype(float).shift(-1)
    last = sub.iloc[-1]
    ref_dt = _to_date(last["Date"])

    # Next session after last OOS bar (calendar-aware enough for UI)
    target_dt = (pd.Timestamp(ref_dt) + pd.offsets.BDay(1)).date()
    pred_last = int(last["Prediction"])
    prob_last = float(last["Prediction_Prob"])
    dir_last = _direction_from_prediction(pred_last)
    summary = (
        "Expected close price will be higher than today."
        if dir_last == Direction.higher
        else "Expected close price will be lower than today."
    )
    forecast = NextDayForecastCard(
        target_date=target_dt,
        direction=dir_last,
        summary=summary,
        todays_close_date=ref_dt,
        todays_close_price=float(last["Close"]),
        confidence=_confidence_pct(pred_last, prob_last),
    )

    # All OOS bars (matches export); last bar has no following row — leave outcome fields empty.
    rows: list[HistoricalPredictionRow] = []
    for _, row in sub.iterrows():
        nc = row["next_close"]
        pred = int(row["Prediction"])
        pred_dir = _direction_from_prediction(pred)
        if pd.isna(nc):
            rows.append(
                HistoricalPredictionRow(
                    date=_to_date(row["Date"]),
                    close_price=float(row["Close"]),
                    next_day_prediction=pred_dir,
                    confidence=_confidence_pct(pred, float(row["Prediction_Prob"])),
                    next_day_close_price=None,
                    real_movement=None,
                    result=None,
                )
            )
            continue
        uds = row["Up_or_Down_Shifted"]
        if pd.isna(uds):
            actual = None
            correct = None
        else:
            actual = _direction_from_prediction(int(uds))
            correct = pred == int(uds)
        rows.append(
            HistoricalPredictionRow(
                date=_to_date(row["Date"]),
                close_price=float(row["Close"]),
                next_day_prediction=pred_dir,
                confidence=_confidence_pct(pred, float(row["Prediction_Prob"])),
                next_day_close_price=float(nc),
                real_movement=actual,
                result=correct,
            )
        )

    rows.reverse()
    total = len(rows)
    total_pages = max(1, (total + page_size - 1) // page_size)
    page = min(page, total_pages)
    start = (page - 1) * page_size
    slice_rows = rows[start : start + page_size]

    return NextDayPredictionsResponse(
        forecast=forecast,
        history=slice_rows,
        meta=NextDayPredictionsMeta(
            ticker=t,
            ai_model=sub["Model"].iloc[-1],
            page=page,
            page_size=page_size,
            total_rows=total,
            total_pages=total_pages,
        ),
    )


async def load_oos_prediction_dataframe(os_wf_field: Any) -> pd.DataFrame | None:
    """Resolve recipe.os_wf_pred_bt from S3 URL, JSON string, or list of records."""
    if os_wf_field is None:
        return None

    from .s3_service import s3_service

    raw: Any
    if isinstance(os_wf_field, str):
        if os_wf_field.startswith("https://"):
            raw = await s3_service.download_large_data(os_wf_field)
            if not raw:
                return None
        else:
            try:
                raw = json.loads(os_wf_field)
            except json.JSONDecodeError:
                return None
    else:
        raw = os_wf_field

    if not raw:
        return None
    try:
        return pd.DataFrame(raw)
    except Exception:
        return None
