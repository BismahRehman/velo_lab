from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_
from pydantic import BaseModel, Field
from typing import Optional, Literal, Dict, Any
import stripe
import os
from datetime import datetime
import uuid
from ...database.db import get_session  # adjust import
from ...database.models import SubscriptionPlan, SubscriptionStatus
from ...database.models import CurrentPlan, PlanType, PaymentTransaction, SubscriptionPlan, UserSubscription, PaymentStatus
from ...core.auth.authentication import check_user_role, get_current_active_user
from ...database.models import User
from ...main_tool.utils.logger import logger
from ...main_tool.new_utils.exceptions import create_error_response


router = APIRouter(prefix="", tags=["plan"])

stripe.api_key = os.getenv("STRIPE_SECRET_KEY")

class CreatePlanRequest(BaseModel):
    plan: PlanType
    free_plan_credits: Optional[int] = 100
    credits_per_dollar: Optional[float] = 10
    subscription_price: Optional[float] = 20
    subscription_credits: Optional[int] = 500
    price_id: Optional[str] = None
    product_id: Optional[str] = None

@router.post("/create/plan")
async def create_plan(payload: CreatePlanRequest, 
db: AsyncSession = Depends(get_session),
current_user: User = Depends(get_current_active_user)):
    try:
        # Check if user is admin
        if current_user.role != "admin":
            return create_error_response(
                status_code=403,
                message="Admin access required",
            )

        
        # 1️⃣ Check if plan of this type already exists
        result = await db.execute(select(CurrentPlan).where(CurrentPlan.plan == payload.plan))
        existing_plan = result.scalar_one_or_none()

        if existing_plan:
            return create_error_response(
                status_code=400,
                message=f"A plan with type '{payload.plan.value}' already exists."
            )

        # 2️⃣ Create new plan
        plan_id = str(uuid.uuid4())
        new_plan = CurrentPlan(
            id=plan_id,
            plan=payload.plan,
            free_plan_credits=payload.free_plan_credits,
            credits_per_dollar=payload.credits_per_dollar,
            subscription_price=payload.subscription_price,
            subscription_credits=payload.subscription_credits,
            price_id=payload.price_id,
            product_id=payload.product_id,
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow()
        )

        db.add(new_plan)
        await db.commit()
        await db.refresh(new_plan)

        return {
            "message": "Plan created successfully",
            "data": {
                "id": new_plan.id,
                "plan": new_plan.plan.value,
                "subscription_price": new_plan.subscription_price,
                "subscription_credits": new_plan.subscription_credits,
                "free_plan_credits": new_plan.free_plan_credits,
                "credits_per_dollar": new_plan.credits_per_dollar,
                "price_id": new_plan.price_id,
                "product_id": new_plan.product_id
            }
        }
    except Exception as e:
        return create_error_response(
            status_code=500,
            message=str(e),
        )

class UpdateFreePlanRequest(BaseModel):
    free_plan_credits: int = Field(..., gt=0, description="New number of free credits")


# PUT: Update Free Plan Credits
@router.put("/free/update")
async def update_free_plan(
    payload: UpdateFreePlanRequest,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user)
):
    try:
        # Check if user is admin
        if current_user.role != "admin":
            return create_error_response(
                status_code=403,
                message="Admin access required",
            )
    except Exception as e:
        return create_error_response(
            status_code=403,
            message=str(e),
        )
    try:
        # Fetch the free plan record
        result = await db.execute(select(CurrentPlan).where(CurrentPlan.plan == PlanType.free))
        plan = result.scalar_one_or_none()

        if not plan:
            return create_error_response(
                status_code=404,
                message="Free plan not found",
            )

        # Update only the credits
        plan.free_plan_credits = payload.free_plan_credits
        plan.updated_at = datetime.utcnow()

        # Save changes
        await db.commit()
        await db.refresh(plan)

        return {
            "message": "Free plan updated successfully",
            "plan": plan.plan.value,
            "free_plan_credits": plan.free_plan_credits,
            "last_updated_at": plan.updated_at
        }
    except Exception as e:
        return create_error_response(
            status_code=500,
            message=str(e),
        )

class UpdateCreditsPlanRequest(BaseModel):
    credits_per_dollar: float = Field(..., gt=0, description="New credits per dollar rate")


# PUT: Update Credits Plan
@router.put("/credits/update")
async def update_credits_plan(
    payload: UpdateCreditsPlanRequest,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user)
):
    try:
        # Check if user is admin
        if current_user.role != "admin":
            return create_error_response(
                status_code=403,
                message="Admin access required",
            )
    except Exception as e:
        return create_error_response(
            status_code=403,
            message=str(e),
        )
    try:
        # Fetch the credits plan record
        result = await db.execute(select(CurrentPlan).where(CurrentPlan.plan == PlanType.credits))
        plan = result.scalar_one_or_none()

        if not plan:
            return create_error_response(
                status_code=404,
                message="Credits plan not found",
            )

        # Update only the credits_per_dollar value
        plan.credits_per_dollar = payload.credits_per_dollar
        plan.updated_at = datetime.utcnow()

        # Commit changes
        await db.commit()
        await db.refresh(plan)

        return {
            "message": "Credits plan updated successfully",
            "plan": plan.plan.value,
            "credits_per_dollar": plan.credits_per_dollar,
            "last_updated_at": plan.updated_at
        }
    except Exception as e:
        return create_error_response(
            status_code=500,
            message=str(e),
        )




class UpdateSubscriptionPlanRequest(BaseModel):
    subscription_price: Optional[float] = Field(None, gt=0, description="New subscription price in USD")
    subscription_credits: Optional[int] = Field(None, gt=0, description="New number of credits included in subscription")

# PUT: Update Subscription Plan + Stripe Integration
@router.put("/subscription/update")
async def update_subscription_plan(
    payload: UpdateSubscriptionPlanRequest,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user)
):
    try:
        # Check if user is admin
        if current_user.role != "admin":
            return create_error_response(
                status_code=403,
                message="Admin access required",
            )
    except Exception as e:
        return create_error_response(
            status_code=403,
            message=str(e),
        )

    try:
        if not payload.subscription_credits and not payload.subscription_price:
            return create_error_response(
                status_code=400,
                message="No valid update parameters provided",
            )
        # Fetch the current subscription plan
        result = await db.execute(select(CurrentPlan).where(CurrentPlan.plan == PlanType.subscription))
        plan = result.scalar_one_or_none()

        if not plan:
            raise create_error_response(status_code=404, message="Subscription plan not found")

        if not plan.product_id:
            raise create_error_response(status_code=400, message="No Stripe product_id found for subscription plan")


        if payload.subscription_credits and not payload.subscription_price:
            plan.subscription_credits = payload.subscription_credits
            await db.commit()
            await db.refresh(plan)
            return {
                "message": "Subscription plan updated successfully",
                "plan": plan.plan.value,
                "subscription_price": plan.subscription_price,
                "subscription_credits": plan.subscription_credits,
                "last_updated_at": plan.updated_at
            }

        
        # 🔹 1. Create new price in Stripe (same product)
        try:
            new_price = stripe.Price.create(
                unit_amount=int(payload.subscription_price * 100),  # Convert to cents
                currency="usd",
                recurring={"interval": "month"},
                product=plan.product_id,
            )
        except Exception as e:
            return create_error_response(status_code=500, message=f"Stripe error: {str(e)}")

        # 🔹 2. Update DB with new plan details
        if payload.subscription_credits:
            plan.subscription_credits = payload.subscription_credits
        if payload.subscription_price:
            plan.subscription_price = payload.subscription_price
        plan.price_id = new_price.id
        plan.updated_at = datetime.utcnow()
        await db.commit()
        await db.refresh(plan)

        # 🔹 3. Update all active subscriptions in Stripe (and DB)
        # Fetch all users with active subscriptions linked to old price_id
        
        sub_result = await db.execute(
            select(UserSubscription).where(
                and_(
                    UserSubscription.plan_type == SubscriptionPlan.PREMIUM,
                    UserSubscription.status == SubscriptionStatus.ACTIVE
                )
            )
        )

        subscriptions = sub_result.scalars().all()

        for sub in subscriptions:
            if sub.stripe_subscription_id:
                try:
                    stripe.Subscription.modify(
                        sub.stripe_subscription_id,
                        cancel_at_period_end=False,
                        proration_behavior="none",
                        items=[{
                            "id": stripe.Subscription.retrieve(sub.stripe_subscription_id)["items"]["data"][0]["id"],
                            "price": new_price.id,
                        }],
                        billing_cycle_anchor="unchanged",
                    )
                    logger.info(f"Updated subscription {sub.id}")
                except Exception as e:
                    logger.warning(f"Failed to update subscription {sub.id}: {e}")

        # # Optionally log a payment transaction entry
        # transaction = PaymentTransaction(
        #     user_id="system",
        #     payment_type="subscription",
        #     amount=payload.subscription_price,
        #     status=PaymentStatus.SUCCESS,
        #     description="Admin updated subscription plan price",
        #     extra_metadata={"new_price_id": new_price.id, "product_id": plan.product_id},
        # )
        # db.add(transaction)
        # await db.commit()

        return {
            "message": "Subscription plan updated successfully",
            "plan": plan.plan.value,
            "subscription_price": plan.subscription_price,
            "subscription_credits": plan.subscription_credits,
            "last_updated_at": plan.updated_at
        }
    except Exception as e:
        return create_error_response(
            status_code=500,
            message=str(e),
        )

# Helper function
async def get_plan_by_type(plan_type: PlanType, db: AsyncSession):
    result = await db.execute(select(CurrentPlan).where(CurrentPlan.plan == plan_type))
    return result.scalar_one_or_none()


# GET: Free Plan (returns only free credits)
@router.get("/free")
async def get_free_plan(db: AsyncSession = Depends(get_session)):
    plan = await get_plan_by_type(PlanType.free, db)
    if not plan:
        return create_error_response(
            status_code=404,
            message="Free plan not found",
        )
    return {
        "plan": plan.plan.value,
        "free_plan_credits": plan.free_plan_credits,
        "description": plan.description,
        "last_updated_at": plan.updated_at
    }


# GET: Subscription Plan (returns price and credits)
@router.get("/subscription")
async def get_subscription_plan(db: AsyncSession = Depends(get_session)):
    plan = await get_plan_by_type(PlanType.subscription, db)
    if not plan:
        return create_error_response(
            status_code=404,
            message="Subscription plan not found",
        )
    return {
        "plan": plan.plan.value,
        "subscription_price": plan.subscription_price,
        "subscription_credits": plan.subscription_credits,
        "description": plan.description,
        "last_updated_at": plan.updated_at
    }


# GET: Credits Plan (returns credits per dollar)
@router.get("/credits")
async def get_credits_plan(db: AsyncSession = Depends(get_session)):
    plan = await get_plan_by_type(PlanType.credits, db)
    if not plan:
        return create_error_response(
            status_code=404,
            message="Credits plan not found",
        )
    return {
        "plan": plan.plan.value,
        "credits_per_dollar": plan.credits_per_dollar,
        "last_updated_at": plan.updated_at
    }


# GET: All Plans Combined
@router.get("/all")
async def get_all_plans(db: AsyncSession = Depends(get_session)):
    try:
        result = await db.execute(select(CurrentPlan))
        plans = result.scalars().all()

        if not plans:
            return create_error_response(
                status_code=404,
                message="No plans found",
            )

        return {
            "free_plan": next(({
                "free_plan_credits": p.free_plan_credits,
                "description": p.description,
                "last_updated_at": p.updated_at
            } for p in plans if p.plan == PlanType.free), None),

            "subscription_plan": next(({
                "subscription_price": p.subscription_price,
                "subscription_credits": p.subscription_credits,
                "description": p.description,
                "last_updated_at": p.updated_at
            } for p in plans if p.plan == PlanType.subscription), None),

            "credits_plan": next(({
                "credits_per_dollar": p.credits_per_dollar,
                "last_updated_at": p.updated_at
            } for p in plans if p.plan == PlanType.credits), None)
        }
    except Exception as e:
        return create_error_response(
            status_code=500,
            message=str(e),
        )


class UpdatePlanDescriptionRequest(BaseModel):
    plan_type: Literal["free", "subscription"]
    description: Optional[Dict[str, Any]] = Field(
        None, description="JSON description for the plan"
    )

@router.put("/plan/update-description")
async def update_plan_description(
    payload: UpdatePlanDescriptionRequest,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user)
):
    try:
        # Check admin access
        if current_user.role != "admin":
            return create_error_response(
                status_code=403,
                message="Admin access required",
            )
        
        if not payload.description:
            return create_error_response(
                status_code=400,
                message="No description provided"
            )

        # Validate plan type
        try:
            plan_enum = PlanType(payload.plan_type)
        except ValueError:
            return create_error_response(
                status_code=400,
                message="Invalid plan_type. Must be 'subscription' or 'free'."
            )

        # Fetch current plan
        result = await db.execute(select(CurrentPlan).where(CurrentPlan.plan == plan_enum))
        plan = result.scalar_one_or_none()
        if not plan:
            return create_error_response(
                status_code=404,
                message=f"{payload.plan_type.capitalize()} plan not found"
            )

        # Update description
        plan.description = payload.description
        plan.updated_at = datetime.utcnow()
        await db.commit()
        await db.refresh(plan)

        return {
            "message": f"{payload.plan_type.capitalize()} plan description updated successfully",
            "plan": plan.plan.value,
            "description": plan.description,
            "last_updated_at": plan.updated_at
        }

    except Exception as e:
        return create_error_response(
            status_code=500,
            message=str(e)
        )
