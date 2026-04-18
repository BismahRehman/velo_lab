"""
API endpoints for payment processing
"""
from fastapi import APIRouter, Depends, HTTPException, Request, Header
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional
import stripe
import os
import json
from ...database.db import get_session
from ...database.models import User
from ...core.auth.authentication import get_current_active_user
from ...services.stripe_service import StripeService
from ...main_tool.utils.logger import logger
from ...main_tool.new_utils.exceptions import create_error_response
from pydantic import BaseModel

router = APIRouter()

STRIPE_WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET")


class CreditPurchaseRequest(BaseModel):
    amount_usd: float  # Amount in USD (minimum $1.00)


@router.post("/api/v2/payments/credits/create-checkout")
async def create_credit_purchase_checkout(
    purchase_request: CreditPurchaseRequest,
    request: Request,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    """
    Create Stripe checkout session for manual credit purchase
    $1 = 10 credits
    """
    try:
        if purchase_request.amount_usd < 1.00:
            return create_error_response(
                status_code=400,
                message="Minimum purchase amount is $1.00"
            )

        result = await StripeService.create_credit_purchase(
            current_user, purchase_request.amount_usd, db
        )

        return {
            "status": "success",
            "message": "Checkout session created",
            "data": result,
        }

    except ValueError as e:
        return create_error_response(status_code=400, message=str(e))
    except Exception as e:
        logger.error(f"Error creating credit purchase checkout: {str(e)}")
        return create_error_response(
            status_code=500,
            message="Failed to create checkout session"
        )


@router.post("/api/v2/payments/webhook")
async def stripe_webhook(
    request: Request,
    db: AsyncSession = Depends(get_session),
    stripe_signature: Optional[str] = Header(None, alias="stripe-signature"),
):
    """
    Handle Stripe webhook events
    This endpoint should be publicly accessible (no auth required)
    """
    try:
        body = await request.body()
        event = None

        if not stripe_signature:
            logger.error("Missing Stripe signature header")
            raise HTTPException(status_code=400, detail="Missing signature")

        try:
            event = stripe.Webhook.construct_event(
                body, stripe_signature, STRIPE_WEBHOOK_SECRET
            )
        except ValueError as e:
            logger.error(f"Invalid payload: {str(e)}")
            raise HTTPException(status_code=400, detail="Invalid payload")
        except stripe.error.SignatureVerificationError as e:
            logger.error(f"Invalid signature: {str(e)}")
            raise HTTPException(status_code=400, detail="Invalid signature")

        # Handle the event
        await StripeService.handle_webhook(event, db)

        return {"status": "success", "message": "Webhook processed"}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error processing webhook: {str(e)}")
        raise HTTPException(status_code=500, detail="Webhook processing failed")


@router.get("/api/v2/payments/checkout/{session_id}/status")
async def get_checkout_status(
    session_id: str,
    request: Request,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    """Get checkout session status"""
    try:
        session = stripe.checkout.Session.retrieve(session_id)

        # Verify this session belongs to the current user
        if session.get("customer"):
            # Get user's Stripe customer ID
            from ...services.stripe_service import StripeService
            customer_id = await StripeService.create_or_get_customer(current_user, db)
            if session["customer"] != customer_id:
                return create_error_response(
                    status_code=403,
                    message="This checkout session does not belong to you"
                )

        return {
            "status": "success",
            "data": {
                "session_id": session.id,
                "payment_status": session.get("payment_status"),
                "status": session.get("status"),
                "amount_total": session.get("amount_total"),
                "currency": session.get("currency"),
            },
        }

    except stripe.error.StripeError as e:
        logger.error(f"Stripe error: {str(e)}")
        return create_error_response(
            status_code=400,
            message=f"Stripe error: {str(e)}"
        )
    except Exception as e:
        logger.error(f"Error getting checkout status: {str(e)}")
        return create_error_response(
            status_code=500,
            message="Failed to get checkout status"
        )

