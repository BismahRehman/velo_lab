"""
PostHog Integration - Quick Reference Examples

This file demonstrates how to use PostHog tracking throughout the VeloLab backend.
"""

from Velo.app.services.posthog_service import posthog_service
from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import datetime

# ============================================================================
# RECIPE EVENTS
# ============================================================================

async def example_recipe_created(user_id: str, recipe_id: str):
    """Track when a user creates a new recipe"""
    await posthog_service.track_recipe_created(
        user_id=user_id,
        recipe_id=recipe_id,
        num_stocks=10,
        num_models=3,
        models=["xgboost", "lstm", "svm"],
        num_features=15,
        prediction_horizon=5,
        start_date="2024-01-01",
        end_date="2024-12-31",
        estimated_credits=100
    )


async def example_recipe_updated(user_id: str, recipe_id: str):
    """Track when a user updates a recipe"""
    await posthog_service.track_recipe_updated(
        user_id=user_id,
        recipe_id=recipe_id,
        updated_fields=["models", "tickers", "start_date"],
        num_models=5,
        num_stocks=15
    )


async def example_recipe_deleted(user_id: str, recipe_id: str):
    """Track when a user deletes a recipe"""
    await posthog_service.track_recipe_deleted(
        user_id=user_id,
        recipe_id=recipe_id,
        recipe_name="My Trading Strategy"
    )


# ============================================================================
# EXECUTION EVENTS
# ============================================================================

async def example_execution_flow(user_id: str, recipe_id: str):
    """Complete execution flow with tracking"""
    
    # 1. Track start
    await posthog_service.track_recipe_execution_started(
        user_id=user_id,
        recipe_id=recipe_id,
        estimated_credits=150,
        estimated_time_minutes=30.5
    )
    
    try:
        # 2. Track progress (optional, for long-running executions)
        for progress in [25, 50, 75]:
            # ... perform work ...
            await posthog_service.track_recipe_execution_progress(
                user_id=user_id,
                recipe_id=recipe_id,
                progress_percentage=progress,
                current_step=f"training_batch_{progress}"
            )
        
        # 3. Track completion
        await posthog_service.track_recipe_execution_completed(
            user_id=user_id,
            recipe_id=recipe_id,
            execution_time_seconds=1845.3,
            credits_used=150,
            num_models_trained=30,
            metrics={
                "avg_accuracy": 0.85,
                "best_model": "xgboost",
                "total_return": 0.35
            }
        )
        
    except Exception as e:
        # 4. Track failure
        await posthog_service.track_recipe_execution_failed(
            user_id=user_id,
            recipe_id=recipe_id,
            error_type=type(e).__name__,
            error_message=str(e),
            execution_time_seconds=120.5,
            credits_refunded=150
        )
        raise


async def example_recipe_stopped(user_id: str, recipe_id: str):
    """Track when user manually stops a running recipe"""
    await posthog_service.track_recipe_stopped(
        user_id=user_id,
        recipe_id=recipe_id,
        execution_time_seconds=600,
        credits_refunded=75
    )


# ============================================================================
# CREDIT EVENTS
# ============================================================================

async def example_credit_usage(user_id: str, recipe_id: str):
    """Track credit consumption"""
    await posthog_service.track_credit_used(
        user_id=user_id,
        credits_amount=150,
        recipe_id=recipe_id,
        transaction_type="recipe_execution",
        remaining_balance=850
    )


async def example_credit_refund(user_id: str, recipe_id: str):
    """Track credit refund"""
    await posthog_service.track_credit_refunded(
        user_id=user_id,
        credits_amount=150,
        recipe_id=recipe_id,
        reason="execution_stopped",
        new_balance=1000
    )


async def example_credit_purchase(user_id: str):
    """Track credit purchase"""
    await posthog_service.track_credit_purchased(
        user_id=user_id,
        credits_amount=500,
        amount_usd=50.00,
        payment_method="stripe",
        new_balance=1500
    )


# ============================================================================
# SUBSCRIPTION EVENTS
# ============================================================================

async def example_subscription_created(user_id: str):
    """Track new subscription"""
    await posthog_service.track_subscription_created(
        user_id=user_id,
        plan_name="Premium",
        plan_price=20.00,
        billing_cycle="monthly",
        stripe_subscription_id="sub_1234567890"
    )


async def example_subscription_updated(user_id: str):
    """Track subscription changes"""
    await posthog_service.track_subscription_updated(
        user_id=user_id,
        old_plan="Free",
        new_plan="Premium",
        status="active",
        stripe_subscription_id="sub_1234567890"
    )


async def example_subscription_cancelled(user_id: str):
    """Track subscription cancellation"""
    await posthog_service.track_subscription_cancelled(
        user_id=user_id,
        plan_name="Premium",
        cancellation_reason="user_request",
        stripe_subscription_id="sub_1234567890"
    )


async def example_trial_flow(user_id: str):
    """Track trial start and end"""
    # Start trial
    await posthog_service.track_trial_started(
        user_id=user_id,
        trial_days=14,
        plan_name="Premium"
    )
    
    # ... 14 days later ...
    
    # End trial
    await posthog_service.track_trial_ended(
        user_id=user_id,
        converted_to_paid=True,
        plan_name="Premium"
    )


# ============================================================================
# MODEL & BACKTEST EVENTS
# ============================================================================

async def example_model_trained(user_id: str, recipe_id: str):
    """Track individual model training"""
    await posthog_service.track_model_trained(
        user_id=user_id,
        recipe_id=recipe_id,
        model_type="xgboost",
        ticker="AAPL",
        training_time_seconds=45.2,
        in_sample_accuracy=0.82,
        out_of_sample_accuracy=0.78,
        fit_status="healthy"  # or "overfitting", "underfitting"
    )


async def example_backtest_completed(user_id: str, recipe_id: str):
    """Track successful backtest"""
    await posthog_service.track_backtest_completed(
        user_id=user_id,
        recipe_id=recipe_id,
        backtest_type="fixed",
        total_return=0.35,
        sharpe_ratio=1.8,
        max_drawdown=-0.12
    )


async def example_backtest_failed(user_id: str, recipe_id: str):
    """Track failed backtest"""
    await posthog_service.track_backtest_failed(
        user_id=user_id,
        recipe_id=recipe_id,
        backtest_type="walk_forward",
        error_message="Insufficient data for backtest period"
    )


# ============================================================================
# ERROR TRACKING
# ============================================================================

async def example_error_tracking(user_id: str, recipe_id: str):
    """Track errors with full context"""
    import traceback
    
    try:
        # Some operation that might fail
        raise ValueError("Invalid parameter value")
    except Exception as e:
        await posthog_service.track_error_occurred(
            user_id=user_id,
            error_code="RECIPE_VALIDATION_001",
            error_message=str(e),
            error_type=type(e).__name__,
            endpoint="/api/v2/recipes/create",
            recipe_id=recipe_id,
            stack_trace=traceback.format_exc(),
            request_method="POST",
            status_code=400
        )


# ============================================================================
# USER EVENTS
# ============================================================================

async def example_user_lifecycle():
    """Track user lifecycle events"""
    user_id = "user_123"
    
    # Sign up
    await posthog_service.track_user_signed_up(
        user_id=user_id,
        signup_method="google",
        username="john_doe"
    )
    
    # Log in
    await posthog_service.track_user_logged_in(
        user_id=user_id,
        login_method="email"
    )
    
    # Log out
    await posthog_service.track_user_logged_out(
        user_id=user_id
    )


# ============================================================================
# FEATURE USAGE
# ============================================================================

async def example_feature_tracking(user_id: str):
    """Track feature usage for analytics"""
    
    # Track PCA feature usage
    await posthog_service.track_feature_used(
        user_id=user_id,
        feature_name="pca_dimensionality_reduction",
        pca_variance=0.95,
        pca_type="kernel"
    )
    
    # Track strategy library browsing
    await posthog_service.track_feature_used(
        user_id=user_id,
        feature_name="strategy_library_browsed",
        category="machine_learning",
        items_viewed=5
    )
    
    # Track export feature
    await posthog_service.track_feature_used(
        user_id=user_id,
        feature_name="recipe_exported",
        export_format="json"
    )


# ============================================================================
# FASTAPI ROUTE INTEGRATION EXAMPLES
# ============================================================================

router = APIRouter()

@router.post("/api/v2/recipes")
async def create_recipe_with_tracking(
    request: Request,
    recipe_data: dict,
    current_user = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Example: Create recipe with PostHog tracking"""
    
    # Create recipe in database
    recipe = Recipe(**recipe_data)
    db.add(recipe)
    await db.commit()
    await db.refresh(recipe)
    
    # Track in PostHog
    await posthog_service.track_recipe_created(
        user_id=str(current_user.id),
        recipe_id=str(recipe.id),
        num_stocks=len(recipe_data.get("tickers", [])),
        num_models=len(recipe_data.get("models", [])),
        models=recipe_data.get("models", []),
        num_features=len(recipe_data.get("features", [])),
        prediction_horizon=recipe_data.get("pred_horizon", 1),
        start_date=recipe_data.get("start_date", ""),
        end_date=recipe_data.get("end_date", ""),
        estimated_credits=recipe_data.get("estimated_credits", 0)
    )
    
    return {"status": "success", "recipe": recipe}


@router.delete("/api/v2/recipes/{recipe_id}")
async def delete_recipe_with_tracking(
    recipe_id: str,
    current_user = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Example: Delete recipe with PostHog tracking"""
    
    # Get recipe
    recipe = await db.get(Recipe, recipe_id)
    if not recipe:
        raise HTTPException(status_code=404, detail="Recipe not found")
    
    # Delete from database
    recipe_name = recipe.name
    await db.delete(recipe)
    await db.commit()
    
    # Track in PostHog
    await posthog_service.track_recipe_deleted(
        user_id=str(current_user.id),
        recipe_id=recipe_id,
        recipe_name=recipe_name
    )
    
    return {"status": "success", "message": "Recipe deleted"}


# ============================================================================
# ERROR DECORATOR EXAMPLE
# ============================================================================

from Velo.app.services.posthog_service import track_errors

@track_errors("/api/recipes/execute")
async def execute_recipe_with_auto_error_tracking(
    recipe_id: str,
    current_user = Depends(get_current_user)
):
    """
    Any unhandled exception will be automatically tracked in PostHog
    with full context including user_id, endpoint, and stack trace
    """
    # Your code here
    # If an exception occurs, it will be tracked automatically
    pass


# ============================================================================
# TESTING HELPERS
# ============================================================================

async def test_posthog_integration():
    """Test PostHog integration is working"""
    test_user_id = "test_user_123"
    test_recipe_id = "test_recipe_456"
    
    print("Testing PostHog integration...")
    
    # Test recipe tracking
    await posthog_service.track_recipe_created(
        user_id=test_user_id,
        recipe_id=test_recipe_id,
        num_stocks=5,
        num_models=2,
        models=["xgboost", "lstm"],
        num_features=10,
        prediction_horizon=3,
        start_date="2024-01-01",
        end_date="2024-12-31",
        estimated_credits=50
    )
    
    # Test execution tracking
    await posthog_service.track_recipe_execution_started(
        user_id=test_user_id,
        recipe_id=test_recipe_id,
        estimated_credits=50,
        estimated_time_minutes=15
    )
    
    await posthog_service.track_recipe_execution_completed(
        user_id=test_user_id,
        recipe_id=test_recipe_id,
        execution_time_seconds=900,
        credits_used=50,
        num_models_trained=10
    )
    
    print("✅ PostHog events sent successfully!")
    print("Check your PostHog dashboard: https://us.i.posthog.com")


if __name__ == "__main__":
    import asyncio
    asyncio.run(test_posthog_integration())
