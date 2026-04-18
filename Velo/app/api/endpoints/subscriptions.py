"""
API endpoints for subscription management
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi import Body
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from typing import Dict, Any, Optional
from ...database.db import get_session
from ...database.models import User, UserSubscription, SubscriptionPlan, SubscriptionStatus, PlanType, CreditTransaction
from ...database.models import TransactionType
from ...core.auth.authentication import get_current_active_user
from ...services.stripe_service import StripeService
from ...services.credit_service import CreditService
from pydantic import BaseModel, Field
from typing import Optional
from ...services.posthog_service import posthog_service
from ...main_tool.utils.logger import logger
from pydantic import BaseModel
from datetime import datetime
from ...main_tool.new_utils.exceptions import create_error_response

router = APIRouter()


class CreditCalculationResponse(BaseModel):
    status: str
    required_credits: int
    data: Dict[str, Any]


@router.post("/api/v2/subscriptions/free/activate")
async def activate_free_plan(
    request: Request,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    """
    Activate free plan for user (can only be done once)
    Grants 100 credits
    """
    try:
        result = await StripeService.activate_free_plan(current_user, db)
        # PostHog tracking
        try:
            await posthog_service.track_subscription_created(
                email=current_user.email,
                plan_name="free",
                plan_price=0.0,
                billing_cycle="one_time",
                user_id=current_user.id,
                endpoint=request.url.path if hasattr(request, 'url') else None,
                current_url=str(request.url) if hasattr(request, 'url') else None
            )
            await posthog_service.track_feature_used(
                email=current_user.email,
                feature_name="free_plan_activated",
                user_id=current_user.id,
                credits_granted=result.get("credits_granted"),
                endpoint=request.url.path if hasattr(request, 'url') else None,
                current_url=str(request.url) if hasattr(request, 'url') else None
            )
        except Exception:
            pass
        return {
            "status": "success",
            "message": result["message"],
            "data": {
                "subscription_id": result["subscription_id"],
                "credits_granted": result["credits_granted"],
            },
        }
    except ValueError as e:
        return create_error_response(status_code=400, message=str(e))
    except Exception as e:
        logger.error(f"Error activating free plan: {str(e)}")
        return create_error_response(status_code=500, message="Failed to activate free plan")


@router.post("/api/v2/subscriptions/premium/create-checkout")
async def create_premium_checkout(
    request: Request,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    """
    Create Stripe checkout session for premium subscription
    Returns checkout URL
    """
    try:
        result = await StripeService.create_premium_subscription(current_user, db)
        try:
            await posthog_service.track_feature_used(
                email=current_user.email,
                feature_name="premium_checkout_started",
                user_id=current_user.id,
                plan_name="premium",
                endpoint=request.url.path if hasattr(request, 'url') else None,
                current_url=str(request.url) if hasattr(request, 'url') else None
            )
        except Exception:
            pass
        return {
            "status": "success",
            "message": "Checkout session created",
            "data": result,
        }
    except ValueError as e:
        return create_error_response(status_code=400, message=str(e))
    except Exception as e:
        logger.error(f"Error creating premium checkout: {str(e)}")
        return create_error_response(status_code=500, message="Failed to create checkout session")


@router.post("/api/v2/subscriptions/calculate-credits", response_model=CreditCalculationResponse)
async def calculate_credits(
    request: Request,
    payload: Dict[str, Any] = Body(...),
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    """
    Calculate the number of credits required for a recipe execution
    based on the provided parameters.
    
    Request body should contain recipe execution parameters.
    Returns the estimated execution time and required credits.
    """
    try:
        # Convert Pydantic model to dict for estimation
        
        # Estimate execution time using the recipe parameters
        estimated_time = await CreditService.estimate_recipe_execution_time(payload)
        
        # Calculate required credits based on estimated time
        required_credits = await CreditService.calculate_required_credits(estimated_time)
        
        # Get current user's credit balance
        credit_balance = await CreditService.get_balance(current_user.id, db)
        
        sufficient_credits = credit_balance.balance >= required_credits
        if current_user.role == "admin":
            sufficient_credits = True
        
        # Track credit calculation
        try:
            await posthog_service.track_feature_used(
                email=current_user.email,
                feature_name="credits_calculated",
                user_id=current_user.id,
                required_credits=required_credits,
                estimated_execution_time=estimated_time,
                sufficient_credits=sufficient_credits,
                current_balance=credit_balance.balance,
                endpoint=request.url.path if hasattr(request, 'url') else None,
                current_url=str(request.url) if hasattr(request, 'url') else None
            )
        except Exception:
            pass
        
        return {
            "status": "success",
            "required_credits": required_credits,
            "data": {
                "estimated_execution_time": estimated_time,
                "user_has_sufficient_credits": sufficient_credits,
                "current_balance": credit_balance.balance
            }
        }
        
    except Exception as e:
        logger.error(f"Error calculating required credits: {str(e)}")
        return create_error_response(
            status_code=400,
            message=f"Failed to calculate required credits: {str(e)}"
        )


@router.get("/api/v2/subscriptions/status")
async def get_subscription_status(
    request: Request,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    """Get current subscription status and credit balance"""
    try:
        # Get active subscriptions
        subscription_query = select(UserSubscription).where(
            UserSubscription.user_id == current_user.id,
            UserSubscription.status == "active"  # Use string literal directly
        ).order_by(UserSubscription.created_at.desc())
        result = await db.execute(subscription_query)
        active_subscriptions = result.scalars().all()

        # Get credit balance
        credit_balance = await CreditService.get_balance(current_user.id, db)

        # Check if free plan was activated
        free_plan_query = select(UserSubscription).where(
            UserSubscription.user_id == current_user.id,
            UserSubscription.is_free_plan_activated == True
        )
        free_result = await db.execute(free_plan_query)
        free_plan_activated = free_result.scalar_one_or_none() is not None

        subscriptions_data = []
        for sub in active_subscriptions:
            subscriptions_data.append({
                "id": sub.id,
                "plan_type": sub.plan_type.value,
                "status": sub.status.value,
                "started_at": sub.started_at.isoformat() if sub.started_at else None,
                "expires_at": sub.expires_at.isoformat() if sub.expires_at else None,
                "credits_granted": sub.credits_granted,
            })
        # Track viewing subscription status
        try:
            await posthog_service.track_feature_used(
                email=current_user.email,
                feature_name="subscription_status_viewed",
                user_id=current_user.id,
                active_subscription_count=len(active_subscriptions),
                free_plan_activated=free_plan_activated,
                endpoint=request.url.path if hasattr(request, 'url') else None,
                current_url=str(request.url) if hasattr(request, 'url') else None
            )
        except Exception:
            pass
        return {
            "status": "success",
            "data": {
                "subscriptions": subscriptions_data,
                "credit_balance": {
                    "balance": credit_balance.balance,
                    "total_earned": credit_balance.total_earned,
                    "total_spent": credit_balance.total_spent,
                },
                "free_plan_activated": free_plan_activated,
            },
        }

    except Exception as e:
        logger.error(f"Error getting subscription status: {str(e)}")
        return create_error_response(status_code=500, message="Failed to get subscription status")


@router.get("/api/v2/subscriptions/credits/balance")
async def get_credit_balance(
    request: Request,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    """Get current credit balance"""
    try:
        credit_balance = await CreditService.get_balance(current_user.id, db)
        try:
            await posthog_service.track_feature_used(
                email=current_user.email,
                feature_name="credit_balance_viewed",
                user_id=current_user.id,
                balance=credit_balance.balance,
                endpoint=request.url.path if hasattr(request, 'url') else None,
                current_url=str(request.url) if hasattr(request, 'url') else None
            )
        except Exception:
            pass
        return {
            "status": "success",
            "data": {
                "balance": credit_balance.balance,
                "total_earned": credit_balance.total_earned,
                "total_spent": credit_balance.total_spent,
            },
        }
    except Exception as e:
        logger.error(f"Error getting credit balance: {str(e)}")
        return create_error_response(status_code=500, message="Failed to get credit balance")


@router.get("/api/v2/subscriptions/user/{user_id}/balance")
async def get_user_balance(
    user_id: str,
    request: Request,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    """
    Get balance for a specific user.
    - Users can only view their own balance
    - Admins can view any user's balance
    """
    try:
        # Check if user is requesting their own balance or is admin
        if str(current_user.id) != user_id and current_user.role != "admin":
            return create_error_response(
                status_code=403,
                message="You don't have permission to view this user's balance"
            )

        # Get the credit balance
        credit_balance = await CreditService.get_balance(user_id, db)
        

        return {
            "status": "success",
            "data": {
                "user_id": user_id,
                "balance": credit_balance.balance,
                "total_earned": credit_balance.total_earned,
                "total_spent": credit_balance.total_spent,
                "last_updated": credit_balance.updated_at.isoformat() if credit_balance.updated_at else None
            }
        }

    except Exception as e:
        logger.error(f"Error getting user balance: {str(e)}", exc_info=True)
        return create_error_response(
            status_code=500,
            message=f"Failed to get user balance: {str(e)}"
        )


class GrantCreditsRequest(BaseModel):
    amount: int = Field(..., gt=0, description="Number of credits to grant (must be positive)")
    description: Optional[str] = Field(None, description="Optional description for the transaction")


@router.post("/api/v2/admin/{user_id}/grant-credits")
async def grant_user_credits(
    user_id: str,
    request_data: GrantCreditsRequest,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    """
    Grant credits to a specific user (Admin only)
    """
    try:
        # Check if current user is admin
        if current_user.role != "admin":
            return create_error_response(
                status_code=403,
                message="Only administrators can grant credits"
            )

        # Check if target user exists
        user_query = select(User).where(User.id == user_id)
        result = await db.execute(user_query)
        target_user = result.scalar_one_or_none()
        
        if not target_user:
            return create_error_response(
                status_code=404,
                message=f"User with ID {user_id} not found"
            )

        # Grant credits
        try:
            await StripeService._grant_credits(
                user_id=user_id,
                amount=request_data.amount,
                transaction_type=TransactionType.ADMIN_ADJUSTMENT,
                db=db,
                description=request_data.description,
                metadata={
                    "admin_action": True,
                    "reason": request_data.description,
                    "timestamp": datetime.utcnow().isoformat()
                }
            )
            await db.commit()
            
            # Get updated balance
            credit_balance = await CreditService.get_balance(user_id, db)
            
            # Log the action
            logger.info(
                f"Admin {current_user.id} granted {request_data.amount} credits to user {user_id}",
                extra={
                    "admin_id": current_user.id,
                    "target_user_id": user_id,
                    "amount": request_data.amount,
                    "new_balance": credit_balance.balance,
                }
            )
            
            return {
                "status": "success",
                "message": f"Successfully granted {request_data.amount} credits to user {user_id}",
                "data": {
                    "user_id": user_id,
                    "amount_granted": request_data.amount,
                    "new_balance": credit_balance.balance,
                    "granted_at": datetime.utcnow().isoformat(),
                    "granted_by": str(current_user.id)
                }
            }
            
        except ValueError as e:
            await db.rollback()
            logger.error(f"Error granting credits: {str(e)}", exc_info=True)
            return create_error_response(status_code=400, message=str(e))
            
    except Exception as e:
        await db.rollback()
        logger.error(f"Error in grant_user_credits: {str(e)}", exc_info=True)
        return create_error_response(
            status_code=500,
            message=f"Failed to grant credits: {str(e)}"
        )


@router.get("/api/v2/subscriptions/credits/transactions")
async def get_credit_transactions(
    request: Request,
    limit: int = 50,
    offset: int = 0,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    """Get credit transaction history"""
    try:
        transactions = await CreditService.get_transaction_history(
            current_user.id, db, limit=limit, offset=offset
        )

        transactions_data = []
        for txn in transactions:
            transactions_data.append({
                "id": txn.id,
                "transaction_type": txn.transaction_type.value,
                "amount": txn.amount,
                "balance_before": txn.balance_before,
                "balance_after": txn.balance_after,
                "description": txn.description,
                "recipe_id": txn.recipe_id,
                "created_at": txn.created_at.isoformat(),
            })
        try:
            await posthog_service.track_feature_used(
                email=current_user.email,
                feature_name="credit_transactions_viewed",
                user_id=current_user.id,
                transactions_count=len(transactions_data),
                endpoint=request.url.path if hasattr(request, 'url') else None,
                current_url=str(request.url) if hasattr(request, 'url') else None
            )
        except Exception:
            pass

        return {
            "status": "success",
            "data": {
                "transactions": transactions_data,
                "count": len(transactions_data),
            },
        }

    except Exception as e:
        logger.error(f"Error getting credit transactions: {str(e)}")
        return create_error_response(status_code=500, message="Failed to get credit transactions")


@router.post("/api/v2/cancel/subscription")
async def cancel_subscription(
    request: Request,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    """
    Cancel the user's active premium subscription immediately
    """
    try:
        subscription_query = select(UserSubscription).where(
            UserSubscription.user_id == current_user.id,
            UserSubscription.status == SubscriptionStatus.ACTIVE,
            UserSubscription.plan_type == SubscriptionPlan.PREMIUM
        )
        result = await db.execute(subscription_query)
        subscription = result.scalar_one_or_none()
        
        if not subscription:
            return create_error_response(
                status_code=400,
                message="No active premium subscription found. Please activate a premium plan first."
            )
        
        # Cancel subscription via Stripe service
        subscription = await StripeService.cancel_subscription(current_user, db)
        
        # Update user's role to non_subscribed
        if current_user.role == "premium":
            current_user.role = "non_subscribed"
            db.add(current_user)
            await db.commit()
        
        # Track cancellation
        try:
            await posthog_service.track_subscription_cancelled(
                email=current_user.email,
                plan_name=subscription.plan_type.value,
                cancellation_reason="user_cancelled",
                user_id=current_user.id,
                endpoint=request.url.path if hasattr(request, 'url') else None,
                current_url=str(request.url) if hasattr(request, 'url') else None
            )
        except Exception:
            pass
        return {
            "status": "success",
            "message": "Subscription has been cancelled successfully",
            "cancelled_at" : datetime.utcnow().isoformat(),
            "new_role" : current_user.role
            }
    except ValueError as e:
        return create_error_response(status_code=400, message=str(e))
    except Exception as e:
        logger.error(f"Error cancelling subscription: {str(e)}")
        return create_error_response(status_code=500, message="Failed to cancel subscription")

