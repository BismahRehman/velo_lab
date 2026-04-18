import secrets
from fastapi import FastAPI, Depends, Request
import uvicorn
import secrets
from contextlib import asynccontextmanager
from .database.db import init_db, get_session
from starlette.middleware.sessions import SessionMiddleware
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi import HTTPException
from fastapi import status
import threading
import os

# main.py
import multiprocessing

try:
    multiprocessing.set_start_method("spawn", force=True)
except Exception as e:
    print("Multiprocessing spawn failed", str(e))  # already set

from .scheduler import start_scheduler
from .main_tool.utils.logger import logger
from scripts.tickers_scheduler import (
    shutdown_tickers_scheduler,
    start_tickers_scheduler,
)
# from .api.endpoints.recipe import router as recipe_router
from .api.endpoints.recipe_new import router as recipe_new_router
from .api.endpoints.start_recipe import router as start_recipe_router
from .api.endpoints.get_recipe import router as get_recipe_router
from .api.endpoints.create_user import router as create_user_router
from .api.endpoints.model_parameters import router as get_model_params_router
from .api.endpoints.config import router as config_params_router
from .api.endpoints.recipe_operations import router as recipe_operations_router
from .main_tool.new_utils.error_classes import APIError
from .api.endpoints.post_models import router as post_models_router
from .api.endpoints.get_backtest_results import router as get_backtest_result_router
from .api.endpoints.update_recipe_server import router as update_recipe_router
from .api.endpoints.update_recipe_params import router as update_recipe_params_router
from .api.endpoints.export_recipe import router as export_recipe_router
from .api.endpoints.export_user import router as export_user_router
from .api.endpoints.duplicate_recipe import router as duplicate_recipe_router
from .api.endpoints.recipe_estimate import router as recipe_estimate_router
from .api.endpoints.feature_validation import router as feature_validation_router
from .api.endpoints.hyperparameters_ranges import (
    router as hyperparameters_ranges_router,
)
from .api.endpoints.admin_routes import router as admin_router
from .api.endpoints.admin_blogs import router as admin_blogs
from .api.endpoints.run_backtest import router as run_backtest_router  # New import
from .api.endpoints.recipe_history import router as recipe_history_router
from .api.endpoints.logs import router as logs_router  # New import for logs endpoint
from .api.endpoints.share_recipe import router as share_recipe_router  # Recipe sharing
from .api.endpoints.strategy_library_routes import router as strategy_library_router
from .api.endpoints.auth import google
from .api.endpoints.auth import login
from .api.endpoints.auth import reset_password
from .api.endpoints.auth import user_update
from .core.auth.authentication import get_current_user
from .main_tool.utils.redis_client import get_redis_client
from .main_tool.new_utils.kill_process import cleanup_running_recipes
from .api.endpoints.users import router as users_router
from .api.endpoints.stop_recipe import router as stop_recipe_router
from .api.endpoints.recipe_state import router as recipe_state_router
from .api.endpoints.update_recipe_name import router as update_recipe_name_router
from .api.endpoints.subscriptions import router as subscriptions_router
from .api.endpoints.payments import router as payments_router
from .api.endpoints.contact_us import router as contact_us_router
from .api.endpoints.plan_update import router as plan_update_router
from .api.endpoints.export_code import router as export_code_router
from .api.endpoints.trial import router as trial_router
from .api.endpoints.next_day_predictions import router as next_day_predictions_router
from .api.middleware.logging_middleware import LoggingMiddleware
from .services.posthog_service import posthog_service
import traceback
import atexit
import asyncio


#
from fastapi.middleware.cors import CORSMiddleware


@asynccontextmanager
async def life_span(app: FastAPI):
    print("Server Started")
    await init_db()

    threading.Thread(target=start_scheduler, daemon=True).start()
    print("🚀 Scheduler thread launched")

    start_tickers_scheduler()
    print("🚀 Tickers AsyncIOScheduler started on app event loop")

    yield

    shutdown_tickers_scheduler()

    # Shutdown: flush and close PostHog client
    print("Shutting down PostHog...")
    posthog_service.shutdown()
    print("Server Stopped")




version = "v1"
app = FastAPI(lifespan=life_span)

# Global exception handlers for error tracking
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Global exception handler to track all errors in PostHog"""
    
    # Extract user_id if available
    user_id = None
    user_email = None
    try:
        if hasattr(request.state, "user"):
            user_id = str(request.state.user.id)
            user_email = str(request.state.user.email) if hasattr(request.state.user, "email") else None
    except Exception:
        pass
    
    # Track error in PostHog
    try:
        await posthog_service.track_error_occurred(
            user_id=user_id,
            error_code=type(exc).__name__,
            error_message=str(exc),
            error_type=type(exc).__name__,
            email=user_email,
            endpoint=str(request.url.path),
            stack_trace=traceback.format_exc(),
            request_method=request.method,
            status_code=500
        )
    except Exception as e:
        logger.error(f"Failed to track error in PostHog: {str(e)}")
    
    # Return error response
    return JSONResponse(
        status_code=500,
        content={
            "status": "error",
            "message": "Internal server error",
            "detail": str(exc)
        }
    )

@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    """HTTP exception handler to track HTTP errors in PostHog"""
    
    # Extract user_id if available
    user_id = None
    user_email = None
    try:
        if hasattr(request.state, "user"):
            user_id = str(request.state.user.id)
            user_email = str(request.state.user.email) if hasattr(request.state.user, "email") else None
    except Exception:
        pass
    
    # Track 4xx and 5xx errors
    if exc.status_code >= 400:
        try:
            await posthog_service.track_error_occurred(
                user_id=user_id,
                error_code=f"HTTP_{exc.status_code}",
                error_message=str(exc.detail),
                error_type="HTTPException",
                email=user_email,
                endpoint=str(request.url.path),
                request_method=request.method,
                status_code=exc.status_code
            )
        except Exception as e:
            logger.error(f"Failed to track HTTP error in PostHog: {str(e)}")
    
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail},
    )

# Add logging middleware with processing time header (must be added first)
app.add_middleware(LoggingMiddleware)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Add session middleware with secure configuration (must be added last)
app.add_middleware(
    SessionMiddleware,
    secret_key=os.getenv("SECRET_KEY", secrets.token_hex(32)),
    session_cookie=os.getenv("SESSION_COOKIE_NAME", "session_token"),
    max_age=86400,  # 24 hours
    same_site="lax",  # Protect against CSRF
    https_only=True,  # Only send cookie over HTTPS
)

# Allow frontend to make API requests
origins = [
    "*",  # React frontend URL
]


# Include the SSO router
app.include_router(google.router)
app.include_router(login.router)
app.include_router(reset_password.router)
app.include_router(user_update.router)


# Example protected route
@app.get("/protected")
async def protected_route(current_user=Depends(get_current_user)):
    if not current_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated"
        )
    return {"message": "This is a protected route", "user": current_user.username}


@app.on_event("startup")
async def startup_event():
    # Test the Redis connection
    redis_client = get_redis_client()
    try:
        await redis_client.ping()
        logger.info("✅ Redis connected successfully")
    except Exception as e:
        logger.error(f"❌ Could not connect to Redis: {e}")
        raise

@app.on_event("shutdown")
async def shutdown_event():
    try:
        cleanup_running_recipes()
        redis_client = get_redis_client()
        await redis_client.close()
        print("Redis connection closed")
    except Exception as e:
        print(f"❌ Error cleaning up app: {e}")


@atexit.register
async def on_exit():
    try:
        cleanup_running_recipes()
    except Exception as e:
        print(f"Error during cleanup: {e}")



# app.include_router(recipe_router)
app.include_router(admin_blogs)
app.include_router(recipe_new_router)
app.include_router(get_recipe_router)
app.include_router(create_user_router)
app.include_router(users_router)
app.include_router(get_model_params_router)
app.include_router(config_params_router)
app.include_router(recipe_operations_router)
app.include_router(post_models_router)
app.include_router(get_backtest_result_router)
app.include_router(update_recipe_router)
app.include_router(update_recipe_params_router)
app.include_router(export_recipe_router)
app.include_router(export_user_router)
app.include_router(duplicate_recipe_router)
app.include_router(hyperparameters_ranges_router)
app.include_router(recipe_estimate_router)
app.include_router(feature_validation_router)
app.include_router(admin_router)
app.include_router(start_recipe_router)
app.include_router(run_backtest_router)  # New router
app.include_router(logs_router)  # New logs router
app.include_router(stop_recipe_router)
app.include_router(recipe_state_router)
app.include_router(recipe_history_router)
app.include_router(share_recipe_router)  # Recipe sharing router
app.include_router(update_recipe_name_router)  # Update recipe name router
app.include_router(subscriptions_router)  # Subscriptions and credits router
app.include_router(payments_router)  # Payment processing router
app.include_router(contact_us_router)  # Contact us router
app.include_router(strategy_library_router)
app.include_router(plan_update_router)  # Plan update router
app.include_router(export_code_router)
app.include_router(trial_router, tags=["trial"])
app.include_router(next_day_predictions_router)


@app.get("/")
def health_check():
    return {"Message": "Hello world"}

if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)