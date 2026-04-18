"""
Stripe payment service for handling subscriptions and credit purchases
"""
import stripe
import os
from typing import Optional, Dict, Any
from datetime import datetime, timedelta
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, cast, String
from sqlalchemy.orm import joinedload
from ..database.models import (
    User,
    UserSubscription,
    PaymentTransaction,
    CreditBalance,
    CreditTransaction,
    SubscriptionPlan,
    SubscriptionStatus,
    PaymentStatus,
    TransactionType,
)
from ..main_tool.utils.logger import logger
from ..config import settings
from .posthog_service import posthog_service

# Initialize Stripe
stripe.api_key = os.getenv("STRIPE_SECRET_KEY")
STRIPE_WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET")

# Import database models
from sqlalchemy import select
from ..database.models import PlanType, CurrentPlan
from sqlalchemy.ext.asyncio import AsyncSession



CREDIT_PRICE_ID = os.getenv("STRIPE_CREDIT_PRICE_ID", "price_credits")  # $1 = 10 credits
# PREMIUM_PLAN_PRICE_ID = os.getenv("STRIPE_PREMIUM_PLAN_PRICE_ID", "price_premium_plan")
# # Subscription configuration
# FREE_PLAN_CREDITS = 100
# PREMIUM_PLAN_PRICE = 20.00  # $20
# PREMIUM_PLAN_CREDITS = 500
# MANUAL_CREDIT_AMOUNT = 10  # 10 credits per $1


def _get_frontend_url() -> str:
    """Get and format frontend URL, ensuring it has protocol"""
    url = settings.FRONTEND_URL.strip()
    # Remove trailing slash
    url = url.rstrip('/')
    # Add https:// if no protocol is specified
    if not url.startswith(('http://', 'https://')):
        url = f"https://{url}"
    return url


class StripeService:
    """Service for handling Stripe payments and subscriptions"""

    @staticmethod
    async def create_or_get_customer(user: User, db: AsyncSession) -> str:
        """Create or retrieve Stripe customer ID for user"""
        try:
            # Check if user already has a subscription with Stripe customer ID
            subscription_query = select(UserSubscription).where(
                UserSubscription.user_id == user.id,
                UserSubscription.stripe_customer_id.isnot(None)
            ).order_by(UserSubscription.created_at.desc())
            result = await db.execute(subscription_query)
            existing_subscription = result.scalars().all()

            if existing_subscription:
                for subscription in existing_subscription:
                    if subscription.stripe_customer_id:
                        return subscription.stripe_customer_id

            # Create new Stripe customer
            customer = stripe.Customer.create(
                email=user.email,
                name=f"{user.first_name or ''} {user.last_name or ''}".strip() or user.username,
                metadata={
                    "user_id": user.id,
                    "username": user.username,
                }
            )

            logger.info(f"Created Stripe customer for user {user.id}: {customer.id}")
            return customer.id

        except Exception as e:
            logger.error(f"Error creating Stripe customer: {str(e)}")
            raise

    @staticmethod
    async def activate_free_plan(user: User, db: AsyncSession) -> Dict[str, Any]:
        """
        Activate free plan for user (can only be done once)
        Grants 100 credits
        """
        try:
            # Check if user already activated free plan
            # Cast enum column to string to compare with string literal
            existing_subscription_query = select(UserSubscription).where(
                UserSubscription.user_id == user.id,
                UserSubscription.is_free_plan_activated == True
            )
            result = await db.execute(existing_subscription_query)
            existing_free = result.scalar_one_or_none()

            if existing_free:
                raise ValueError("Free plan has already been activated for this user")

            # Get free plan credits from database
            result = await db.execute(select(CurrentPlan.free_plan_credits).where(CurrentPlan.plan == PlanType.free))
            FREE_PLAN_CREDITS = int(result.scalar_one_or_none() or 100)

            # Create free subscription
            free_subscription = UserSubscription(
                user_id=user.id,
                plan_type=SubscriptionPlan.FREE,
                status=SubscriptionStatus.ACTIVE,
                started_at=datetime.utcnow(),
                credits_granted=FREE_PLAN_CREDITS,
                is_free_plan_activated=True,
            )
            db.add(free_subscription)
            await db.flush()

            # Grant credits
            await StripeService._grant_credits(
                user_id=user.id,
                amount=FREE_PLAN_CREDITS,
                transaction_type=TransactionType.SUBSCRIPTION_GRANT,
                subscription_id=free_subscription.id,
                description=f"Free plan activation - {FREE_PLAN_CREDITS} credits",
                db=db
            )

            await db.commit()
            logger.info(f"Activated free plan for user {user.id}")

            return {
                "status": "success",
                "message": "Free plan activated successfully",
                "credits_granted": FREE_PLAN_CREDITS,
                "subscription_id": free_subscription.id,
            }

        except Exception as e:
            await db.rollback()
            logger.error(f"Error activating free plan: {str(e)}")
            raise

    @staticmethod
    async def create_premium_subscription(user: User, db: AsyncSession) -> Dict[str, Any]:
        """
        Create premium subscription checkout session
        Returns checkout session URL
        """
        try:
            # Check if user already has active premium subscription
            active_premium_query = select(UserSubscription).where(
                UserSubscription.user_id == user.id,
                UserSubscription.plan_type == "premium",  # Use string literal directly
                UserSubscription.status == "active"  # Use string literal directly
            )
            result = await db.execute(active_premium_query)
            existing_premium = result.scalar_one_or_none()

            if existing_premium:
                raise ValueError("User already has an active premium subscription")

            # Get or create Stripe customer
            customer_id = await StripeService.create_or_get_customer(user, db)
            
            # Get premium plan credits and price from database
            result = await db.execute(select(CurrentPlan.subscription_credits).where(CurrentPlan.plan == PlanType.subscription))
            PREMIUM_PLAN_CREDITS = int(result.scalar_one_or_none())
            result = await db.execute(select(CurrentPlan.subscription_price).where(CurrentPlan.plan == PlanType.subscription))
            PREMIUM_PLAN_PRICE = float(result.scalar_one_or_none())


            checkout_session = stripe.checkout.Session.create(
                customer=customer_id,
                payment_method_types=["card"],
                line_items=[{
                    "price_data": {
                    "currency": "usd",
                    "product_data": {
                        "name": "Premium Plan",
                        "description": f"Premium subscription with {PREMIUM_PLAN_CREDITS} credits",
                    },
                    "recurring": {
                        "interval": "month",  # or "year" for annual billing
                    },
                    "unit_amount": int(PREMIUM_PLAN_PRICE * 100),  # Convert to cents
                },
                "quantity": 1,
                }],
                mode="subscription",
                success_url=f"{_get_frontend_url()}/payment/success?session_id={{CHECKOUT_SESSION_ID}}",
                cancel_url=f"{_get_frontend_url()}/payment/cancel",
                metadata={
                    "user_id": user.id,
                    "plan_type": "premium",
                    "credits": str(PREMIUM_PLAN_CREDITS)
                }
            )
            logger.info(f"Created premium checkout session for user {user.id}: {checkout_session.id}")

            return {
                "checkout_session_id": checkout_session.id,
                "checkout_url": checkout_session.url,
                "amount": PREMIUM_PLAN_PRICE,
                "credits": PREMIUM_PLAN_CREDITS,
            }

        except Exception as e:
            logger.error(f"Error creating premium subscription: {str(e)}")
            raise

    @staticmethod
    async def create_credit_purchase(user: User, amount_usd: float, db: AsyncSession) -> Dict[str, Any]:
        """
        Create checkout session for manual credit purchase
        $1 = 10 credits
        """
        try:
            if amount_usd < 1.00:
                raise ValueError("Minimum purchase amount is $1.00")
            
            # Get manual credit amount from database
            result = await db.execute(select(CurrentPlan.credits_per_dollar).where(CurrentPlan.plan == PlanType.credits))
            MANUAL_CREDIT_AMOUNT = int(result.scalar_one_or_none() or 10)  # Default to 10 credits per $1
            logger.info(f"Manual credit amount: {MANUAL_CREDIT_AMOUNT}")
            credits_to_purchase = int(amount_usd * MANUAL_CREDIT_AMOUNT)

            # Get or create Stripe customer
            customer_id = await StripeService.create_or_get_customer(user, db)

            # Create checkout session
            checkout_session = stripe.checkout.Session.create(
                customer=customer_id,
                payment_method_types=["card"],
                line_items=[{
                    "price_data": {
                        "currency": "usd",
                        "product_data": {
                            "name": "Credits Purchase",
                            "description": f"{credits_to_purchase} credits",
                        },
                        "unit_amount": int(amount_usd * 100),  # Convert to cents
                    },
                    "quantity": 1,
                }],
                mode="payment",
                success_url=f"{_get_frontend_url()}/payment/success?session_id={{CHECKOUT_SESSION_ID}}",
                cancel_url=f"{_get_frontend_url()}/payment/cancel",
                metadata={
                    "user_id": user.id,
                    "payment_type": "credits",
                    "credits": str(credits_to_purchase),
                    "amount_usd": str(amount_usd),
                }
            )

            logger.info(f"Created credit purchase checkout session for user {user.id}: {checkout_session.id}")

            return {
                "checkout_session_id": checkout_session.id,
                "checkout_url": checkout_session.url,
                "amount": amount_usd,
                "credits": credits_to_purchase,
            }

        except Exception as e:
            logger.error(f"Error creating credit purchase: {str(e)}")
            raise

    @staticmethod
    async def handle_webhook(event: Dict[str, Any], db: AsyncSession) -> None:
        """Handle Stripe webhook events"""
        try:
            event_type = event.get("type")
            data = event.get("data", {}).get("object", {})

            logger.info(f"Processing Stripe webhook: {event_type}")

            if event_type == "checkout.session.completed":
                await StripeService._handle_checkout_completed(data, db)
            elif event_type == "payment_intent.succeeded":
                await StripeService._handle_payment_succeeded(data, db)
            elif event_type == "payment_intent.payment_failed":
                await StripeService._handle_payment_failed(data, db)
            elif event_type == "customer.subscription.updated":
                await StripeService._handle_subscription_updated(data, db)
            elif event_type == "customer.subscription.deleted":
                await StripeService._handle_subscription_deleted(data, db)
            elif event_type == "invoice.payment_succeeded":
                await StripeService._handle_invoice_payment_succeeded(data, db)
            elif event_type == "invoice.payment_failed":
                await StripeService._handle_invoice_payment_failed(data, db)

            logger.info(f"Successfully processed Stripe webhook: {event_type}")

        except Exception as e:
            logger.error(f"Error handling Stripe webhook {event_type}: {str(e)}", exc_info=True)
            raise

    @staticmethod
    async def _get_or_create_subscription(
        user_id: str,
        customer_id: str,
        subscription_data: Optional[Dict[str, Any]] = None,
        db: Optional[AsyncSession] = None
    ) -> UserSubscription:
        """Helper to get or create a user subscription"""
        if subscription_data:
            # Try to find existing subscription by Stripe subscription ID
            result = await db.execute(
                select(UserSubscription)
                .where(UserSubscription.stripe_subscription_id == subscription_data.get('id'))
            )
            subscription = result.scalar_one_or_none()
            
            if subscription:
                return subscription

        # Try to find by customer ID
        result = await db.execute(
            select(UserSubscription)
            .where(UserSubscription.stripe_customer_id == customer_id)
            .order_by(UserSubscription.created_at.desc())
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def _update_subscription_from_stripe(
        subscription: UserSubscription,
        stripe_subscription: Dict[str, Any],
        db: AsyncSession
    ) -> None:
        """Update subscription from Stripe data"""
        subscription.status = stripe_subscription.get('status')
        subscription.plan_type = SubscriptionPlan.PREMIUM
        
        # Update timestamps
        current_time = datetime.utcnow()
        if stripe_subscription.get('current_period_end'):
            subscription.expires_at = datetime.fromtimestamp(stripe_subscription['current_period_end'])
        stripe_status = stripe_subscription.get('status')
        if stripe_status == "trialing":
            subscription.status = SubscriptionStatus.ACTIVE
        else:
            subscription.status = SubscriptionStatus(stripe_status)
        # If this is a new subscription or reactivation
        if stripe_subscription.get('status') == 'active' and not subscription.started_at:
            subscription.started_at = current_time
            subscription.cancelled_at = None




        # If subscription was cancelled
        if stripe_subscription.get('cancel_at_period_end'):
            subscription.status = SubscriptionStatus.CANCELLED
            subscription.cancelled_at = current_time
        
        await db.flush()

    @staticmethod
    async def _handle_subscription_updated(subscription_data: Dict[str, Any], db: AsyncSession) -> None:
        """Handle subscription updated event from Stripe"""
        try:
            stripe_subscription_id = subscription_data.get('id')
            customer_id = subscription_data.get('customer')
            
            if not stripe_subscription_id or not customer_id:
                logger.warning(f"Missing subscription or customer ID in subscription.updated event: {subscription_data}")
                return

            # Find the subscription in our database
            result = await db.execute(
                select(UserSubscription)
                .where(UserSubscription.stripe_subscription_id == stripe_subscription_id)
            )
            subscription = result.scalar_one_or_none()

            if not subscription:
                logger.warning(f"Subscription {stripe_subscription_id} not found in database")
                return

            # Update subscription status and details
            await StripeService._update_subscription_from_stripe(subscription, subscription_data, db)
            logger.info(f"Updated subscription {stripe_subscription_id} from webhook")
            
            # Track subscription update in PostHog
            user = await db.get(User, subscription.user_id)
            if user and user.email:
                await posthog_service.track_subscription_updated(
                    email=str(user.email),
                    status=subscription.status.value if subscription.status else None,
                    user_id=str(subscription.user_id),
                    stripe_subscription_id=stripe_subscription_id
                )
            
            await db.commit()
            
        except Exception as e:
            logger.error(f"Error handling subscription.updated webhook: {str(e)}", exc_info=True)
            await db.rollback()
            raise

    @staticmethod
    async def _handle_subscription_deleted(subscription_data: Dict[str, Any], db: AsyncSession) -> None:
        """Handle subscription deleted/cancelled event from Stripe"""
        try:
            stripe_subscription_id = subscription_data.get('id')
            
            if not stripe_subscription_id:
                logger.warning("No subscription ID in subscription.deleted event")
                return

            # Find and update the subscription in our database
            result = await db.execute(
                select(UserSubscription)
                .where(UserSubscription.stripe_subscription_id == stripe_subscription_id)
                .options(joinedload(UserSubscription.user))  # Eager load the user relationship
            )
            subscription = result.scalar_one_or_none()

            if subscription:
                # Update subscription status
                subscription.status = SubscriptionStatus.CANCELLED
                subscription.cancelled_at = datetime.utcnow()
                subscription.plan_type = PlanType.free
                
                # Update user role to non_subscribed if they're not an admin
                if subscription.user and subscription.user.role != "admin":
                    subscription.user.role = "non_subscribed"
                
                # Track subscription cancellation in PostHog
                user = await db.get(User, subscription.user_id)
                if user and user.email:
                    await posthog_service.track_subscription_cancelled(
                        email=str(user.email),
                        plan_name="Premium",
                        user_id=str(subscription.user_id),
                        stripe_subscription_id=stripe_subscription_id
                    )
                    
                await db.commit()
                logger.info(f"Marked subscription {stripe_subscription_id} as cancelled and updated user role")
            else:
                logger.warning(f"Subscription {stripe_subscription_id} not found in database")
                
        except Exception as e:
            logger.error(f"Error handling subscription.deleted webhook: {str(e)}", exc_info=True)
            await db.rollback()
            raise
            await db.rollback()
            raise

    @staticmethod
    async def _handle_invoice_payment_succeeded(invoice_data: Dict[str, Any], db: AsyncSession) -> None:
        """Handle successful subscription payment"""
        try:
            subscription_id = invoice_data.get('subscription')

            
            if not subscription_id:
                # If not found, look inside parent.subscription_details
                subscription_id = (
                    invoice_data
                    .get("parent", {})
                    .get("subscription_details", {})
                    .get("subscription")
                )
                

            if not subscription_id:
                return

            
                
            # Get the subscription from Stripe to ensure we have the latest data
            try:
                stripe_subscription = stripe.Subscription.retrieve(subscription_id)
            except stripe.error.StripeError as e:
                logger.error(f"Error retrieving subscription {subscription_id}: {str(e)}")
                return
                
            # Find the subscription in our database
            result = await db.execute(
                select(UserSubscription)
                .where(UserSubscription.stripe_subscription_id == subscription_id)
            )
            subscription = result.scalar_one_or_none()
            
            if not subscription:
                logger.warning(f"Subscription {subscription_id} not found in database")
                return
                
            # Update subscription with latest data from Stripe
            await StripeService._update_subscription_from_stripe(subscription, stripe_subscription, db)
            
            # Log the payment
            payment = PaymentTransaction(
                user_id=subscription.user_id,
                subscription_id=subscription.id,
                stripe_customer_id=stripe_subscription.get('customer'),
                amount=invoice_data.get('amount_paid', 0) / 100,  # Convert from cents
                currency=invoice_data.get('currency', 'usd'),
                status=PaymentStatus.COMPLETED,
                payment_type='subscription_renewal',
                description=f"Subscription renewal - {subscription.plan_type}",
                extra_metadata={
                    'invoice_id': invoice_data.get('id'),
                    'billing_reason': invoice_data.get('billing_reason')
                }
            )
            db.add(payment)
            logger.info("Payment Transaction added")

            result = await db.execute(select(CurrentPlan.subscription_credits).where(CurrentPlan.plan == PlanType.subscription))
            PREMIUM_PLAN_CREDITS = int(result.scalar_one_or_none())

            # Add credits for the renewal period if needed
            if subscription.plan_type == SubscriptionPlan.PREMIUM:
                await StripeService._grant_credits(
                    user_id=subscription.user_id,
                    amount=PREMIUM_PLAN_CREDITS,
                    transaction_type=TransactionType.SUBSCRIPTION_GRANT,
                    subscription_id=subscription.id,
                    description=f"Premium subscription renewal - {PREMIUM_PLAN_CREDITS} credits",
                    db=db
                )
                logger.info(f"Credits Granted to user {subscription.user_id}")
            
            await db.commit()
            logger.info(f"Processed successful payment for subscription {subscription_id}")
            
        except Exception as e:
            logger.error(f"Error handling invoice.payment_succeeded: {str(e)}", exc_info=True)
            await db.rollback()
            raise

    @staticmethod
    async def _handle_invoice_payment_failed(invoice_data: Dict[str, Any], db: AsyncSession) -> None:
        """Handle failed subscription payment"""
        try:
            subscription_id = invoice_data.get('subscription')
            if not subscription_id:
                return
                
            # Log the failed payment
            result = await db.execute(
                select(UserSubscription)
                .where(UserSubscription.stripe_subscription_id == subscription_id)
            )
            subscription = result.scalar_one_or_none()
            
            if subscription:
                payment = PaymentTransaction(
                    user_id=subscription.user_id,
                    subscription_id=subscription.id,
                    stripe_customer_id=invoice_data.get('customer'),
                    amount=invoice_data.get('amount_due', 0) / 100,  # Convert from cents
                    currency=invoice_data.get('currency', 'usd'),
                    status=PaymentStatus.FAILED,
                    payment_type='subscription_renewal',
                    description=f"Failed payment - {invoice_data.get('billing_reason', 'subscription')}",
                    extra_metadata={
                        'invoice_id': invoice_data.get('id'),
                        'attempt': invoice_data.get('attempt_count'),
                        'next_payment_attempt': invoice_data.get('next_payment_attempt')
                    }
                )
                db.add(payment)
                await db.commit()
                logger.warning(f"Recorded failed payment for subscription {subscription_id}")
                
        except Exception as e:
            logger.error(f"Error handling invoice.payment_failed: {str(e)}", exc_info=True)
            await db.rollback()
            raise

    @staticmethod
    async def _handle_checkout_completed(session_data: Dict[str, Any], db: AsyncSession) -> None:
        """Handle successful checkout session"""
        try:
            session_id = session_data.get("id")
            customer_id = session_data.get("customer")
            metadata = session_data.get("metadata", {})
            user_id = metadata.get("user_id")
            payment_intent_id = session_data.get("payment_intent")
            subscription_id = session_data.get("subscription")  # Will be present for subscription checkouts

            if not user_id:
                logger.error(f"No user_id in checkout session metadata: {session_id}")
                return

            # Get user
            user_query = select(User).where(User.id == user_id)
            result = await db.execute(user_query)
            user = result.scalar_one_or_none()

            if not user:
                logger.error(f"User not found: {user_id}")
                return

            # Check payment type and get subscription details if this is a subscription
            payment_type = metadata.get("payment_type", "subscription")
            plan_type = metadata.get("plan_type")
            
            # For subscription checkouts, get the subscription details from Stripe
            stripe_subscription = None
            if subscription_id:
                try:
                    stripe_subscription = stripe.Subscription.retrieve(subscription_id)
                    # Update the subscription in our database
                    result = await db.execute(
                        select(UserSubscription)
                        .where(UserSubscription.stripe_subscription_id == subscription_id)
                    )
                    subscription = result.scalar_one_or_none()
                    
                    if subscription:
                        await StripeService._update_subscription_from_stripe(subscription, stripe_subscription, db)
                except stripe.error.StripeError as e:
                    logger.error(f"Error retrieving subscription {subscription_id}: {str(e)}")
                    # Continue with the rest of the checkout processing
            result = await db.execute(select(CurrentPlan.subscription_price).where(CurrentPlan.plan == PlanType.subscription))
            PREMIUM_PLAN_PRICE = float(result.scalar_one_or_none() or 20.00)
            result = await db.execute(select(CurrentPlan.subscription_credits).where(CurrentPlan.plan == PlanType.subscription))
            PREMIUM_PLAN_CREDITS = int(result.scalar_one_or_none() or 500)

            if payment_type == "credits":
                # Manual credit purchase
                credits = int(metadata.get("credits", 0))
                amount_usd = float(metadata.get("amount_usd", 0))

                # Create payment transaction
                payment = PaymentTransaction(
                    user_id=user.id,
                    stripe_payment_intent_id=payment_intent_id,
                    stripe_customer_id=customer_id,
                    amount=amount_usd,
                    currency="usd",
                    status=PaymentStatus.COMPLETED,
                    payment_type="credits",
                    credits_purchased=credits,
                    completed_at=datetime.utcnow(),
                    description=f"Manual credit purchase: {credits} credits",
                )
                db.add(payment)
                await db.flush()

                # Grant credits
                await StripeService._grant_credits(
                    user_id=user.id,
                    amount=credits,
                    transaction_type=TransactionType.MANUAL_PURCHASE,
                    payment_id=payment.id,
                    description=f"Purchased {credits} credits for ${amount_usd}",
                    db=db
                )
            
            elif plan_type == "premium":
                # Premium subscription
                credits = int(metadata.get("credits", PREMIUM_PLAN_CREDITS))
                trial_days = int(metadata.get("trial_days", 0))
                


                # Check if user has an existing subscription to update
                existing_sub = select(UserSubscription).where(
                    UserSubscription.user_id == user.id,
                    UserSubscription.status.in_([SubscriptionStatus.ACTIVE])
                )

                existing_sub = await db.execute(existing_sub)
                existing_sub = existing_sub.scalar_one_or_none()
                
                if existing_sub:
                    # Update existing subscription
                    existing_sub.plan_type = SubscriptionPlan.PREMIUM
                    existing_sub.status = SubscriptionStatus.ACTIVE
                    existing_sub.stripe_customer_id = customer_id
                    existing_sub.credits_granted += credits
                    if stripe_subscription:
                        existing_sub.stripe_subscription_id = stripe_subscription.id
                        existing_sub.stripe_price_id = getattr(stripe_subscription.plan, 'id', None) if hasattr(stripe_subscription, 'plan') else None
                        trial_end = getattr(stripe_subscription, 'trial_end', None)
                        if trial_end:
                            existing_sub.trial_ends_at = datetime.fromtimestamp(trial_end)
                        current_period_end = getattr(stripe_subscription, 'current_period_end', None)
                        if current_period_end:
                            existing_sub.expires_at = datetime.fromtimestamp(current_period_end) 
                    
                    # If this was a cancelled subscription that's being reactivated
                    if existing_sub.status == SubscriptionStatus.CANCELLED:
                        existing_sub.status = SubscriptionStatus.ACTIVE
                        existing_sub.cancelled_at = None
                        
                    subscription = existing_sub
                else:
                    # Create new premium subscription
                    subscription = UserSubscription(
                        user_id=user_id,
                        plan_type=SubscriptionPlan.PREMIUM,
                        status=SubscriptionStatus.ACTIVE,
                        stripe_customer_id=customer_id,
                        started_at=datetime.utcnow(),
                        credits_granted=credits,
                    )
                    
                    if stripe_subscription:
                        subscription.stripe_subscription_id = stripe_subscription.id
                        subscription.stripe_price_id = getattr(stripe_subscription.plan, 'id', None) if hasattr(stripe_subscription, 'plan') else None
                        trial_end = getattr(stripe_subscription, 'trial_end', None)
                        if trial_end:
                            subscription.trial_ends_at = datetime.fromtimestamp(trial_end)
                        current_period_end = getattr(stripe_subscription, 'current_period_end', None)
                        if current_period_end:
                            subscription.expires_at = datetime.fromtimestamp(current_period_end) 
                    
                    db.add(subscription)
                
                await db.flush()
                if subscription.trial_ends_at and subscription.trial_ends_at > datetime.utcnow():
                    is_trial = True
                else:
                    is_trial = False
                # Get the subscription ID from the checkout session

                result = await db.execute(select(CurrentPlan.subscription_price).where(CurrentPlan.plan == PlanType.subscription))
                PREMIUM_PLAN_PRICE = float(result.scalar_one_or_none())
                # Only create a payment transaction if this is not a trial or if the trial has ended
                if not is_trial:
                    payment = PaymentTransaction(
                        user_id=user.id,
                        subscription_id=subscription.id,
                        stripe_payment_intent_id=payment_intent_id,
                        stripe_customer_id=customer_id,
                        amount=PREMIUM_PLAN_PRICE,
                        currency="usd",
                        status=PaymentStatus.COMPLETED,
                        payment_type="subscription",
                        completed_at=datetime.utcnow(),
                        description="Premium plan subscription" + (" (trial)" if is_trial else ""),
                        extra_metadata={
                            'checkout_session_id': session_id,
                            'stripe_subscription_id': subscription.stripe_subscription_id,
                            'subscription_id': subscription.id,
                            'plan_type': 'premium',
                            'is_trial': is_trial,
                            'trial_ends_at': subscription.trial_ends_at.isoformat() if hasattr(subscription, 'trial_ends_at') and subscription.trial_ends_at else None
                        }
                    )
                    db.add(payment)
                    await db.flush()
                # Grant credits for trial or paid subscription
                await StripeService._grant_credits(
                    user_id=user.id,
                    amount=credits,
                    transaction_type=TransactionType.SUBSCRIPTION_GRANT,
                    subscription_id=subscription.id,
                    payment_id=payment.id if not is_trial else None,
                    description=f"Premium subscription - {credits} credits" + (" (trial)" if is_trial else ""),
                    db=db
                )

                # Update user role
                if user.role != "admin":
                    user.role = "premium"

                # Track subscription creation in PostHog
                await posthog_service.track_subscription_created(
                    email=str(user.email),
                    plan_name="Premium",
                    plan_price=PREMIUM_PLAN_PRICE,
                    billing_cycle="monthly",
                    user_id=str(user.id),
                    stripe_subscription_id=subscription.stripe_subscription_id
                )

                # Track trial if applicable
                if is_trial and subscription.trial_ends_at:
                    trial_days = (subscription.trial_ends_at - datetime.utcnow()).days
                    await posthog_service.track_trial_started(
                        email=str(user.email),
                        trial_days=trial_days,
                        plan_name="Premium",
                        user_id=str(user.id)
                    )

            await db.commit()
            logger.info(f"Processed checkout completion for user {user_id}")

        except Exception as e:
            await db.rollback()
            logger.error(f"Error handling checkout completion: {str(e)}")
            raise

    @staticmethod
    async def _handle_payment_succeeded(payment_intent_data: Dict[str, Any], db: AsyncSession) -> None:
        """Handle successful payment"""
        # Payment is already handled in checkout.session.completed
        pass

    @staticmethod
    async def _handle_payment_failed(payment_intent_data: Dict[str, Any], db: AsyncSession) -> None:
        """Handle failed payment"""
        try:
            payment_intent_id = payment_intent_data.get("id")
            metadata = payment_intent_data.get("metadata", {})
            user_id = metadata.get("user_id")

            if not user_id:
                return

            # Update payment transaction status
            payment_query = select(PaymentTransaction).where(
                PaymentTransaction.stripe_payment_intent_id == payment_intent_id
            )
            result = await db.execute(payment_query)
            payment = result.scalar_one_or_none()

            if payment:
                payment.status = PaymentStatus.FAILED
                await db.commit()

        except Exception as e:
            logger.error(f"Error handling payment failure: {str(e)}")

    @staticmethod
    async def cancel_subscription(user: User, db: AsyncSession) -> UserSubscription:
        """
        Cancel a user's active subscription immediately
        """
        try:
            # Get the user's active subscription
            subscription_query = select(UserSubscription).where(
                UserSubscription.user_id == user.id,
                UserSubscription.status == SubscriptionStatus.ACTIVE,
                UserSubscription.plan_type == SubscriptionPlan.PREMIUM
            )
            result = await db.execute(subscription_query)
            subscription = result.scalar_one_or_none()

            if not subscription:
                raise ValueError("No active premium subscription found")

            if not subscription.stripe_subscription_id:
                raise ValueError("Subscription is not associated with a Stripe subscription")

            # Cancel subscription in Stripe
            stripe.Subscription.delete(subscription.stripe_subscription_id)

            # Update subscription status
            # subscription.status = SubscriptionStatus.CANCELLED
            # subscription.cancelled_at = datetime.utcnow()
            
            # Set expiration to end of current billing period or now if not available
            subscription.expires_at = datetime.utcnow()
            
            await db.commit()
            await db.refresh(subscription)
            
            logger.info(f"Cancelled subscription {subscription.id} for user {user.id}")
            
            return subscription
            
        except stripe.error.StripeError as e:
            logger.error(f"Stripe error cancelling subscription: {str(e)}")
            raise ValueError(f"Failed to cancel subscription: {str(e)}")
        except Exception as e:
            logger.error(f"Error cancelling subscription: {str(e)}")
            raise

    @staticmethod
    async def _grant_credits(
        user_id: str,
        amount: int,
        transaction_type: TransactionType,
        db: AsyncSession,
        subscription_id: Optional[str] = None,
        payment_id: Optional[str] = None,
        description: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None
    ) -> None:
        """Grant credits to user"""
        try:
            # Get or create credit balance
            balance_query = select(CreditBalance).where(CreditBalance.user_id == user_id)
            result = await db.execute(balance_query)
            credit_balance = result.scalar_one_or_none()

            if not credit_balance:
                credit_balance = CreditBalance(
                    user_id=user_id,
                    balance=0,
                    total_earned=0,
                    total_spent=0,
                )
                db.add(credit_balance)
                await db.flush()

            # Update balance
            balance_before = credit_balance.balance
            credit_balance.balance += amount
            credit_balance.total_earned += amount
            balance_after = credit_balance.balance

            # Create transaction record
            transaction = CreditTransaction(
                credit_balance_id=credit_balance.id,
                user_id=user_id,
                transaction_type=transaction_type,
                amount=amount,
                balance_before=balance_before,
                balance_after=balance_after,
                subscription_id=subscription_id,
                payment_id=payment_id,
                description=description,
                extra_metadata=metadata,
            )
            db.add(transaction)

            logger.info(f"Granted {amount} credits to user {user_id}. New balance: {balance_after}")

            # Track credit purchase in PostHog
            if transaction_type == TransactionType.MANUAL_PURCHASE:
                amount_usd = metadata.get("amount_usd", 0) if metadata else 0
                user = await db.get(User, user_id)
                if user and user.email:
                    await posthog_service.track_credit_purchased(
                        email=str(user.email),
                        credits_amount=amount,
                        amount_usd=amount_usd,
                        user_id=str(user_id),
                        payment_method="stripe",
                        new_balance=balance_after
                    )

        except Exception as e:
            logger.error(f"Error granting credits: {str(e)}")
            raise

