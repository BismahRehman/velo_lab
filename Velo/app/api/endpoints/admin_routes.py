from fastapi import APIRouter, Depends, HTTPException, Response, Request
import requests
import json
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession
from io import BytesIO
import pandas as pd
import sys
import platform
import subprocess
from ...main_tool.utils.logger import logger
from sqlalchemy import inspect as sa_inspect
from ...database.db import get_session
from ...database.models import Recipe, User, ContactSubmission, BacktestResult
from ...core.auth.authentication import get_current_active_user
from ...core.logging.dependencies import get_db_logger
from ...core.logging.error_codes import ErrorCode
from ...core.logging.database_logger import DatabaseLogger
from .update_recipe_params import get_recipe_params  # adjust path if needed
from typing import Optional
from ...services.posthog_service import posthog_service


router = APIRouter(prefix="/admin", tags=["admin"])


# ---------- System Info Configuration ----------
RANDOM_STATE_CONFIG = {
    "gbm_random_seed": 42, "random_forest_random_seed": 42,
    "logistic_regression_random_seed": 42, "lightgbm_random_state": 42,
    "catboost_random_seed": 42, "pca_random_state": 42,
    "tensorflow_random_seed": 42
}

# SYSTEM_CONFIG = {}


# ---------- Get Installed Libraries ----------
def get_installed_libraries():
    """Get all installed Python packages using pip freeze"""
    try:
        result = subprocess.run(
            [sys.executable, "-m", "pip", "freeze"],
            capture_output=True,
            text=True,
            timeout=30
        )
        
        if result.returncode != 0:
            return {}
        
        libraries = {}
        for line in result.stdout.strip().split('\n'):
            if '==' in line:
                package, version = line.split('==', 1)
                libraries[package] = version
        
        return libraries
    except Exception as e:
        logger.error(f"Error getting installed libraries: {e}")
        return {}


# ---------- Helper: Get System Info DataFrames ----------
def get_system_info_dataframes():
    """Create DataFrames for system information sheets"""
    
    # Libraries sheet - get from pip freeze
    installed_libs = get_installed_libraries()
    df_libraries = pd.DataFrame([
        {"Library": lib, "Version": ver}
        for lib, ver in sorted(installed_libs.items())
    ])
    
    # Random states sheet
    df_random_states = pd.DataFrame([
        {"Setting": key.replace("_", " ").title(), "Value": val}
        for key, val in RANDOM_STATE_CONFIG.items()
    ])
    
    # System settings sheet
    system_settings_data = []
    
    # Add System variables

    # for var, val in SYSTEM_CONFIG.items():
    #     system_settings_data.append({"Setting": var, "Value": val})
    
    # Add platform information
    system_settings_data.append({"Setting": "Python Version", "Value": sys.version.split()[0]})
    system_settings_data.append({"Setting": "Operating System", "Value": platform.system()})
    system_settings_data.append({"Setting": "OS Release", "Value": platform.release()})
    system_settings_data.append({"Setting": "Machine Architecture", "Value": platform.machine()})
    
    df_system_settings = pd.DataFrame(system_settings_data)
    
    return df_libraries, df_random_states, df_system_settings


# ---------- Helper: Clean and Format Params for Excel ----------
def clean_recipe_params(api_response):
    """
    Clean and format recipe params for Excel export.
    - Removes 'status'
    - Capitalizes keys
    - Extracts model names
    - Stores hyperparameters
    """
    recipe_data = api_response.get("data", api_response)
    cleaned = {}

    for key, value in recipe_data.items():
        if key == "status":
            continue

        title_key = key.replace("_", " ").title()

        if key == "hyperparams" and isinstance(value, dict):
            # Extract model names from hyperparams keys
            model_names = list(value.keys())
            cleaned["Selected AI Models"] = ", ".join(model_names)

            # Store full hyperparameters
            cleaned["Hyperparameters"] = json.dumps(value, indent=2)

        elif isinstance(value, (dict, list)):
            cleaned[title_key] = json.dumps(value, indent=2)
        elif isinstance(value, bool):
            cleaned[title_key] = "TRUE" if value else "FALSE"
        elif value is None:
            cleaned[title_key] = ""
        else:
            cleaned[title_key] = str(value)

    return pd.DataFrame({
        "Parameter": list(cleaned.keys()),
        "Value": list(cleaned.values())
    })


# ---------- Helper: Safe user id extraction (no IO) ----------
def get_user_id_safe(user: Optional[User]) -> Optional[str]:
    """Safely extract the primary key from a possibly-detached SQLAlchemy instance.
    Avoids triggering lazy loads that can cause MissingGreenlet in async contexts.
    """
    try:
        if user is None:
            return None
        state = sa_inspect(user)
        # Primary key tuple if available without IO
        if state.identity and len(state.identity) > 0:
            return str(state.identity[0])
        # Fallback to instance dict if populated
        return str(getattr(user, "id", None))
    except Exception:
        return None


# ---------- Main Route ----------
@router.get("/recipes/{recipe_id}/download-oos-data")
async def download_recipe_oos_data(
    recipe_id: str,
    request: Request,
    timestamp: str = None,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
    db_logger: DatabaseLogger = Depends(get_db_logger)
):
    """
    Download OOS data (from S3) and recipe params into one Excel file along with system info.
    - data: OOS prediction data
    - params: Recipe parameters and configuration
    - libraries: Python library versions
    - random_states: Random seed configurations (all set to 42)
    - system_settings: System variables and platform information
    """
    safe_user_id = get_user_id_safe(current_user)

    # Fetch recipe
    result = await db.execute(select(Recipe).where(Recipe.id == recipe_id))
    recipe = result.scalar_one_or_none()

    if not recipe:
        raise HTTPException(status_code=404, detail="Recipe not found")

    try:
        oos_data = recipe.os_wf_pred_bt
        if not oos_data:
            raise HTTPException(status_code=404, detail=f"No oos data found for recipe {recipe_id}")

        if isinstance(oos_data, str):
            try:
                # if it's a URL, fetch it
                if oos_data.startswith("http"):
                    response = requests.get(oos_data)
                    response.raise_for_status()
                    oos_data = response.json()
                else:
                    # if it's JSON text, parse directly
                    oos_data = json.loads(oos_data)
            except Exception as fetch_err:
                raise HTTPException(status_code=500, detail=f"Failed to load OOS data: {str(fetch_err)}")

        # Convert OOS data → DataFrame
        df_data = pd.DataFrame(oos_data)

        # Fetch recipe params (second sheet)
        try:
            params_response = await get_recipe_params(
                recipe_id=recipe_id,
                request=request,
                db=db,
                current_user=current_user,
                db_logger=db_logger
            )
            df_params = clean_recipe_params(params_response)
        except Exception as e:
            df_params = pd.DataFrame({"Parameter": ["Error"], "Value": [str(e)]})

        # Get system info dataframes
        df_libraries, df_random_states, df_system_settings = get_system_info_dataframes()

        # ---------------------------
        # Process backtest/equity_curve
        # ---------------------------
        # We'll build a metrics_map: { ticker: { "buy_and_hold": {...}, "models": {model_name: {...}} } }
        metrics_map = {}
        result = await db.execute(select(BacktestResult).where(BacktestResult.recipe_id == recipe_id))
        backtest = result.scalars().first()

        if backtest and backtest.equity_curve:
            try:
                # Parse equity curve JSON (could be URL or raw JSON text)
                equity_data = backtest.equity_curve
                if isinstance(equity_data, str) and equity_data.startswith("http"):
                    resp = requests.get(equity_data)
                    resp.raise_for_status()
                    equity_data = resp.json()
                elif isinstance(equity_data, str):
                    # raw JSON text stored in DB
                    equity_data = json.loads(equity_data)

                # Build metrics_map in a robust way
                if isinstance(equity_data, dict):
                    for ticker_key, ticker_val in equity_data.items():
                        if not isinstance(ticker_val, dict):
                            continue
                        ticker_entry = {"buy_and_hold": None, "models": {}}

                        models_block = ticker_val.get("models", {})
                        # If 'models' is missing but metrics exist at top-level, handle defensively
                        if not isinstance(models_block, dict):
                            models_block = {}

                        for model_name, model_obj in models_block.items():
                            if not isinstance(model_obj, dict):
                                continue
                            metrics = model_obj.get("metrics", {})
                            if not isinstance(metrics, dict):
                                continue

                            # buy_and_hold might be under metrics['buy_and_hold']
                            bh = metrics.get("buy_and_hold")
                            mdl = metrics.get("model") or metrics.get("model_metrics") or metrics.get("model_metric") or metrics.get("metrics")
                            # prefer structured keys; if none, attempt to use metrics itself
                            if not bh and isinstance(metrics.get("buy_and_hold"), dict):
                                bh = metrics.get("buy_and_hold")

                            # store what we can
                            if bh and isinstance(bh, dict):
                                ticker_entry["buy_and_hold"] = {
                                    "annual_return": bh.get("annual_return"),
                                    "compounded_annual_growth_rate": bh.get("compounded_annual_growth_rate"),
                                    "ending_value": bh.get("ending_value"),
                                    "sharp_ratio": bh.get("sharp_ratio")
                                }
                            if mdl and isinstance(mdl, dict):
                                ticker_entry["models"][model_name] = {
                                    "annual_return": mdl.get("annual_return"),
                                    "compounded_annual_growth_rate": mdl.get("compounded_annual_growth_rate"),
                                    "ending_value": mdl.get("ending_value"),
                                    "sharp_ratio": mdl.get("sharp_ratio")
                                }

                        # if buy_and_hold not found inside each model, attempt to find a top-level buy_and_hold (defensive)
                        # some JSONs may structure buy_and_hold in the model or at ticker level; we attempt both.
                        # If none of the models had buy_and_hold, try to pull it from the first model's metrics.buy_and_hold
                        if ticker_entry["buy_and_hold"] is None:
                            # iterate models to find first buy_and_hold
                            for m in models_block.values():
                                if not isinstance(m, dict):
                                    continue
                                m_metrics = m.get("metrics", {})
                                bh_candidate = m_metrics.get("buy_and_hold")
                                if isinstance(bh_candidate, dict):
                                    ticker_entry["buy_and_hold"] = {
                                        "annual_return": bh_candidate.get("annual_return"),
                                        "compounded_annual_growth_rate": bh_candidate.get("compounded_annual_growth_rate"),
                                        "ending_value": bh_candidate.get("ending_value"),
                                        "sharp_ratio": bh_candidate.get("sharp_ratio")
                                    }
                                    break

                        metrics_map[ticker_key] = ticker_entry

            except Exception as e:
                # don't break the entire export for backtest parsing issues; log and continue
                print(f"[download_recipe_oos_data] Error parsing backtest.equity_curve: {str(e)}")
                metrics_map = {}

        # ---------------------------
        # Add row-dependent columns
        # ---------------------------
        # Column names requested by the user:
        bh_ann_col = "BH_Annualized_Return"
        bh_cum_col = "BH_Cumulative_Return"
        mdl_ann_col = "Model_Annualized_Return"
        mdl_cum_col = "Model_Cumulative_Return"

        # Ensure backward-compatible fields also exist
        if bh_ann_col not in df_data.columns:
            df_data[bh_ann_col] = None
        if bh_cum_col not in df_data.columns:
            df_data[bh_cum_col] = None
        if mdl_ann_col not in df_data.columns:
            df_data[mdl_ann_col] = None
        if mdl_cum_col not in df_data.columns:
            df_data[mdl_cum_col] = None

        # Find ticker & model identifier columns in df_data (case-insensitive)
        ticker_col = None
        model_col = None
        for c in df_data.columns:
            lc = c.lower()
            if lc == "ticker":
                ticker_col = c
            if lc in ("model", "model_name", "modelname"):
                model_col = c

        # if ticker_col not found, try fuzzy match (common names)
        if ticker_col is None:
            for c in df_data.columns:
                if "ticker" in c.lower():
                    ticker_col = c
                    break

        # if model_col not found, try fuzzy match
        if model_col is None:
            for c in df_data.columns:
                if "model" in c.lower():
                    model_col = c
                    break

        # If still not found, create safe placeholder columns (so we don't crash). This means we can't map model-specific metrics.
        if ticker_col is None:
            # no ticker column -> create one with blank values (mapping will fail but code won't crash)
            df_data["Ticker"] = None
            ticker_col = "Ticker"

        if model_col is None:
            # Add a model column if it doesn't exist (some exports use 'Model' or 'model')
            df_data["Model"] = None
            model_col = "Model"

        # Normalize ticker/model strings when reading
        def _safe_str(x):
            try:
                if pd.isna(x):
                    return ""
                return str(x).strip()
            except Exception:
                return ""

        # Now iterate and fill per-row metrics (vectorized-ish using apply)
        def _lookup_metrics(row):
            t = _safe_str(row.get(ticker_col, ""))
            m = _safe_str(row.get(model_col, ""))

            # default values if not found
            bh_ann = None
            bh_cum = None
            mdl_ann = None
            mdl_cum = None

            if not t:
                # no ticker present
                return pd.Series([bh_ann, bh_cum, mdl_ann, mdl_cum])

            # exact lookup in metrics_map using the ticker key; keys in JSON are exactly tickers like 'TSLA', 'AMZN'
            ticker_metrics = metrics_map.get(t) or metrics_map.get(t.upper()) or metrics_map.get(t.lower())

            if ticker_metrics:
                bh = ticker_metrics.get("buy_and_hold")
                if isinstance(bh, dict):
                    bh_ann = bh.get("annual_return")
                    bh_cum = bh.get("compounded_annual_growth_rate")

                # If model name is present, try to pick model metrics
                if m:
                    # Model name in JSON likely equals 'logistic_regression', 'svm', etc.
                    model_metrics_for_ticker = ticker_metrics.get("models", {}) or {}
                    # direct match
                    mdl = model_metrics_for_ticker.get(m)
                    if mdl is None:
                        # attempt common variants: sometimes Model column contains 'logistic_regression (model)' or 'logistic_regression (buy_and_hold)'
                        # strip parentheses and variants
                        m_key_guess = m.split("(")[0].strip()
                        mdl = model_metrics_for_ticker.get(m_key_guess)
                    if mdl is None:
                        # lower/upper fallback
                        mdl = model_metrics_for_ticker.get(m.lower()) or model_metrics_for_ticker.get(m.upper())
                    if isinstance(mdl, dict):
                        mdl_ann = mdl.get("annual_return")
                        mdl_cum = mdl.get("compounded_annual_growth_rate")
                else:
                    # No model on row; in that case we can optionally set the "model" fields to None or attempt to pick a default model
                    mdl_ann = None
                    mdl_cum = None
            else:
                # ticker not found in equity metrics
                # leave as None (or you could log)
                # print(f"[download_recipe_oos_data] ticker '{t}' not found in backtest equity data")
                pass

            return pd.Series([bh_ann, bh_cum, mdl_ann, mdl_cum])

        # Apply lookup across dataframe
        try:
            df_newcols = df_data.apply(_lookup_metrics, axis=1)
            df_data[bh_ann_col] = df_newcols.iloc[:, 0]
            df_data[bh_cum_col] = df_newcols.iloc[:, 1]
            df_data[mdl_ann_col] = df_newcols.iloc[:, 2]
            df_data[mdl_cum_col] = df_newcols.iloc[:, 3]


        except Exception as e:
            print(f"[download_recipe_oos_data] Error while assigning BH/Model metrics per row: {str(e)}")

        # ---------------------------
        # Combine all into Excel with multiple sheets
        # ---------------------------
        output = BytesIO()
        with pd.ExcelWriter(output, engine="openpyxl") as writer:
            df_data.to_excel(writer, index=False, sheet_name="data")
            df_params.to_excel(writer, index=False, sheet_name="params")

            # System info sheets
            df_libraries.to_excel(writer, index=False, sheet_name="libraries")
            df_random_states.to_excel(writer, index=False, sheet_name="random_states")
            df_system_settings.to_excel(writer, index=False, sheet_name="system_settings")

            # Auto-adjust column widths for all sheets
            for sheet_name in writer.sheets:
                ws = writer.sheets[sheet_name]
                for column_cells in ws.columns:
                    max_length = 0
                    col_letter = column_cells[0].column_letter
                    for cell in column_cells:
                        try:
                            max_length = max(max_length, len(str(cell.value)))
                        except Exception:
                            pass
                    ws.column_dimensions[col_letter].width = max_length + 2

        output.seek(0)
        safe_recipe_name = "".join(c if c.isalnum() or c in (' ', '-', '_') else '_' for c in recipe.name).strip()
        safe_recipe_name = "_".join(safe_recipe_name.split())
        filename = f"{safe_recipe_name}.xlsx"

        # Track recipe data export in PostHog
        await posthog_service.track_recipe_exported(
            email=current_user.email,
            recipe_id=recipe_id,
            export_format="xlsx",
            user_id=safe_user_id,
            endpoint="/admin/recipes/{recipe_id}/download-oos-data",
            current_url=str(request.url) if request else None,
            screen_name="Admin Recipe OOS Data Export"
        )

        return Response(
            content=output.getvalue(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename={filename}"}
        )

    except Exception as e:
        await db.rollback()
        # Track error in PostHog for admin OOS export
        try:
            await posthog_service.track_error_occurred(
                user_id=safe_user_id,
                email=str(current_user.email) if current_user else None,
                error_code=ErrorCode.INTERNAL_SERVER_ERROR.value,
                error_type=type(e).__name__,
                error_message=f"Error downloading recipe data: {str(e)}",
                recipe_id=recipe_id,
                endpoint=request.url.path if hasattr(request, 'url') else "/admin/recipes/{recipe_id}/download-oos-data",
                current_url=str(request.url) if hasattr(request, 'url') else None,
                status_code=500,
                request_method=request.method if hasattr(request, 'method') else "GET"
            )
        except Exception:
            # Do not block response if analytics fails
            pass
        await db_logger.log_error(
            error_code=ErrorCode.INTERNAL_SERVER_ERROR.value,
            error_type="InternalError",
            error_message=f"Error downloading recipe data: {str(e)}",
            user_id=safe_user_id,
            request=request,
            context={
                "recipe_id": recipe_id,
                "endpoint": "/recipes/{recipe_id}/download-oos-data",
                "operation": "download_recipe_oos_data",
            },
        )
        await db.commit()
        raise HTTPException(
            status_code=500,
            detail=f"Error downloading recipe data: {str(e)}"
        )
    finally:
        if db:
            await db.close()

# ==================== Contact Submissions Endpoints ====================

@router.get("/contact-submissions")
async def get_contact_submissions(
    skip: int = 0,
    limit: int = 50,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user)
):
    """
    Get all contact submissions (Admin only).
    
    - **skip**: Number of records to skip (pagination)
    - **limit**: Maximum number of records to return
    - **is_read**: Filter by read status (optional)
    - **is_responded**: Filter by responded status (optional)
    """
    # Check if user is admin
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    
    try:
        # Build query
        query = select(ContactSubmission).order_by(desc(ContactSubmission.created_at))
        
        # # Apply filters
        # if is_read is not None:
        #     query = query.where(ContactSubmission.is_read == is_read)
        # if is_responded is not None:
        #     query = query.where(ContactSubmission.is_responded == is_responded)
        
        # Apply pagination
        query = query.offset(skip).limit(limit)
        
        # Execute query
        result = await db.execute(query)
        submissions = result.scalars().all()
        
        # Get total count
        count_query = select(ContactSubmission)
        # if is_read is not None:
        #     count_query = count_query.where(ContactSubmission.is_read == is_read)
        # if is_responded is not None:
        #     count_query = count_query.where(ContactSubmission.is_responded == is_responded)
        
        from sqlalchemy import func
        count_result = await db.execute(
            select(func.count()).select_from(count_query.subquery())
        )
        total = count_result.scalar()
        
        return {
            "status": "success",
            "data": {
                "submissions": [
                    {
                        "id": s.id,
                        "name": s.name,
                        "email": s.email,
                        "subject": s.subject,
                        "message": s.message,
                        "email_sent": s.email_sent,
                        "email_sent_at": s.email_sent_at.isoformat() if s.email_sent_at else None,
                        "email_error": s.email_error,
                        "ip_address": s.ip_address,
                        "created_at": s.created_at.isoformat() if s.created_at else None,
                    }
                    for s in submissions
                ],
                "total": total,
                "skip": skip,
                "limit": limit
            }
        }
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Error fetching contact submissions: {str(e)}"
        )


@router.get("/contact-submissions/{submission_id}")
async def get_contact_submission(
    submission_id: str,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user)
):
    """
    Get a specific contact submission by ID (Admin only).
    """
    # Check if user is admin
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    
    try:
        submission = await db.get(ContactSubmission, submission_id)
        
        if not submission:
            raise HTTPException(status_code=404, detail="Contact submission not found")
        
        return {
            "status": "success",
            "data": {
                "id": submission.id,
                "name": submission.name,
                "email": submission.email,
                "subject": submission.subject,
                "message": submission.message,
                "email_sent": submission.email_sent,
                "email_sent_at": submission.email_sent_at.isoformat() if submission.email_sent_at else None,
                "email_error": submission.email_error,
                "ip_address": submission.ip_address,
                "user_agent": submission.user_agent,
                "created_at": submission.created_at.isoformat() if submission.created_at else None,
                "updated_at": submission.updated_at.isoformat() if submission.updated_at else None,
            }
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Error fetching contact submission: {str(e)}"
        )


@router.delete("/contact-submissions/{submission_id}")
async def delete_contact_submission(
    submission_id: str,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user)
):
    """
    Delete a contact submission (Admin only).
    """
    # Check if user is admin
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    
    try:
        submission = await db.get(ContactSubmission, submission_id)
        
        if not submission:
            raise HTTPException(status_code=404, detail="Contact submission not found")
        
        await db.delete(submission)
        await db.commit()
        
        return {
            "status": "success",
            "message": "Contact submission deleted successfully"
        }
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        raise HTTPException(
            status_code=500,
            detail=f"Error deleting contact submission: {str(e)}"
        )