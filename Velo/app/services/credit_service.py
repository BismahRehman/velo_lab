"""
Credit service for managing user credits
"""
from typing import Optional, Dict, Any, Tuple
import math
from datetime import datetime
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from ..database.models import (
    User,
    CreditBalance,
    CreditTransaction,
    TransactionType,
    Recipe,
)
from ..main_tool.utils.logger import logger
from .posthog_service import posthog_service


# Credit consumption rate: 10 credits per minute
CREDITS_PER_MINUTE = 10


class CreditService:
    """Service for managing user credits"""

    @staticmethod
    async def get_balance(user_id: str, db: AsyncSession) -> CreditBalance:
        """Get or create credit balance for user"""
        try:
            balance_query = select(CreditBalance).where(CreditBalance.user_id == user_id)
            result = await db.execute(balance_query)
            credit_balance = result.scalar_one_or_none()

            if not credit_balance:
                # Create new credit balance
                credit_balance = CreditBalance(
                    user_id=user_id,
                    balance=0,
                    total_earned=0,
                    total_spent=0,
                )
                db.add(credit_balance)
                await db.flush()

            return credit_balance

        except Exception as e:
            logger.error(f"Error getting credit balance: {str(e)}")
            raise

    @staticmethod
    async def calculate_required_credits(p_norm: float) -> int:
        """
        Calculate required credits based on estimated execution time
        Formula: ceil(estimated_minutes) * CREDITS_PER_MINUTE
        """
        if p_norm < 25:
            w = 0.6
        elif p_norm < 50:
            w = 1
        elif p_norm < 75:
            w = 1.4
        else:
            w = 1.8
        return math.ceil(p_norm * w)

    @staticmethod
    async def estimate_recipe_execution_time(payload: Dict[str, Any], recipe_id: Optional[str] = None, db: Optional[AsyncSession] = None) -> float:
        """
        Estimate recipe execution time in minutes based on parameters.
        """
        try:
        
            # Get granularity from payload (default: 'day')
            granularity = payload.get("granularity", "day").lower()
            start_date = payload.get("start_date")
            end_date = payload.get("end_date")
            # Get time period from payload with validation
            time_value = (datetime.fromisoformat(end_date) - datetime.fromisoformat(start_date)).days + 1
            if time_value <= 0:
                time_value = 1.0
                
            # Convert to minutes if granularity is in minutes
            if granularity == "minute":
                days = time_value * (24 * 60)  # Convert minutes to days for calculation
            else:  # default to day granularity
                days = time_value

            # Extract main fields
            n_tickers = len(payload.get("tickers", []))
            n_features = sum(len(v) for v in payload.get("indicators", {}).values())
            models = payload.get("models_to_run", [])
            horizon = payload.get("pred_horizon", 1)


            
            

            # ----- Constants and Formulas -----
            B = 1.3
            T = 0.8 + 0.2 * n_tickers
            model_weights = {
                # Tree-based Boosting
                "xgboost": 1.2,
                "lightgbm": 1.2,
                "catboost": 1.2,

                # Random Forest & GBM category
                "random_forest": 1.1,
                "gbm": 1.1,

                # Linear & classical ML models
                "logistic_regression": 0.8,
                "svm": 0.8,
                "knn": 0.8,

                # Deep learning group
                "lstm": 1.6,
                "ann": 1.6,
                "dnn": 1.6,
                "cnn": 1.6,
                "rnn": 1.6,

            }

            M = sum(model_weights.get(m, 1.0) for m in models)
            F = 1 + 0.05 * n_features
            D = 1
            A = 1 / horizon
            p_pre, p_post = 0.6, 0.4
            R = 1 + 0.0005 * days * (p_pre + p_post * A)
            
            if granularity == "day":
                R = min(R, 6.0)
            else: R = min(R, 30.0)
            agg_factor = 1.0 if payload.get("aggregation_method") == "nth_row" else 1.3
            import math
            H = (1 + A) * agg_factor
            N = 1.0 if payload.get("norm_method") == "" or payload.get("norm_method") == "none" else 1.1
            if payload.get("enable_pca") == "Y":
                N += 0.1

            if payload.get("split_type") == "walkforward":
                IS = payload.get("in_sample", 120)
                OOS = payload.get("out_of_sample", 10)
                days_eff = days * A  # This is in days
                iterations = max(1, int((days_eff - IS) // OOS))

                V = 1 + 0.006 * IS + 0.01 * OOS + 0.004 * iterations
            elif payload.get("split_type") == "percent_split":
                IS = payload.get("is_pct", 0.7)
                OOS = payload.get("oos_pct", 0.3)
                p_train = days * IS
                p_test = days * OOS
                days_eff = days * A  # This is in days
                iterations = max(1, int((days_eff - IS) // OOS))

                V = 1 + 0.00002 * days * (p_train + 0.5 * p_test)
                V = min(V, 2.0)
            else:
                V = 1.0

            IC = 1.2 if payload.get("indicator_comp") == "all_rows" else 1.0
            if horizon == 1: IC = 1.2
            # Final Payload Raw
            payload_raw = B * T * M * F * D * R * H * N * V * IC
            print(payload_raw)

            # Normalize between 0–100 (with Pmin=5, Pmax=400)
            P_min, P_max = 5, 400
            payload_norm = 100 * (payload_raw - P_min) / (P_max - P_min)
            print(payload_norm)

            return payload_norm

        except Exception as e:
            print(f"Error estimating time: {e}")
            return 0.0


    @staticmethod
    async def check_credits(
        user_id: str,
        required_credits: int,
        db: AsyncSession
    ) -> Tuple[bool, int, str]:
        """
        Check if user has sufficient credits
        Returns: (has_sufficient_credits, current_balance, message)
        """
        try:
            credit_balance = await CreditService.get_balance(user_id, db)

            if credit_balance.balance >= required_credits:
                return True, credit_balance.balance, "Sufficient credits available"
            else:
                return False, credit_balance.balance, f"Insufficient credits. Required: {required_credits}, Available: {credit_balance.balance}"

        except Exception as e:
            logger.error(f"Error checking credits: {str(e)}")
            raise

    @staticmethod
    async def deduct_credits(
        user_id: str,
        amount: int,
        transaction_type: TransactionType,
        db: AsyncSession,
        recipe_id: Optional[str] = None,
        description: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None
    ) -> CreditTransaction:
        """
        Deduct credits from user balance
        Returns the created transaction
        """
        try:
            credit_balance = await CreditService.get_balance(user_id, db)

            if credit_balance.balance < amount:
                raise ValueError(f"Insufficient credits. Required: {amount}, Available: {credit_balance.balance}")

            # Update balance
            balance_before = credit_balance.balance
            credit_balance.balance -= amount
            credit_balance.total_spent += amount
            balance_after = credit_balance.balance

            # Create transaction record
            transaction = CreditTransaction(
                credit_balance_id=credit_balance.id,
                user_id=user_id,
                transaction_type=transaction_type,
                amount=-amount,  # Negative for deduction
                balance_before=balance_before,
                balance_after=balance_after,
                recipe_id=recipe_id,
                description=description or f"Credits deducted for {transaction_type.value}",
                extra_metadata=metadata,
            )
            db.add(transaction)
            await db.flush()

            logger.info(
                f"Deducted {amount} credits from user {user_id}. Balance: {balance_before} -> {balance_after}",
                extra={
                    "user_id": user_id,
                    "amount": amount,
                    "balance_before": balance_before,
                    "balance_after": balance_after,
                    "recipe_id": recipe_id,
                }
            )

            # Track credit usage in PostHog
            user = await db.get(User, user_id)
            if user and user.email:
                await posthog_service.track_credit_used(
                    email=str(user.email),
                    credits_amount=amount,
                    balance_before=balance_before,
                    balance_after=balance_after,
                    user_id=str(user_id),
                    recipe_id=recipe_id,
                    transaction_type=transaction_type.value,
                    # endpoint=request.url.path if hasattr(request, 'url') else None,
                    # current_url=str(request.url) if hasattr(request, 'url') else None
                )

            return transaction

        except Exception as e:
            logger.error(f"Error deducting credits: {str(e)}")
            raise

    @staticmethod
    async def refund_credits(
        user_id: str,
        amount: int,
        original_transaction_id: Optional[str] = None,
        db: AsyncSession = None,
        recipe_id: Optional[str] = None,
        description: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None
    ) -> CreditTransaction:
        """
        Refund credits to user (e.g., if recipe execution fails)
        """
        try:
            credit_balance = await CreditService.get_balance(user_id, db)

            # Update balance
            balance_before = credit_balance.balance
            credit_balance.balance += amount
            balance_after = credit_balance.balance

            # Create transaction record
            transaction = CreditTransaction(
                credit_balance_id=credit_balance.id,
                user_id=user_id,
                transaction_type=TransactionType.REFUND,
                amount=amount,  # Positive for refund
                balance_before=balance_before,
                balance_after=balance_after,
                recipe_id=recipe_id,
                description=description or f"Credits refunded: {amount}",
                extra_metadata={
                    **(metadata or {}),
                    "original_transaction_id": original_transaction_id,
                },
            )
            db.add(transaction)
            await db.flush()

            logger.info(
                f"Refunded {amount} credits to user {user_id}. Balance: {balance_before} -> {balance_after}",
                extra={
                    "user_id": user_id,
                    "amount": amount,
                    "balance_before": balance_before,
                    "balance_after": balance_after,
                }
            )

            # Track credit refund in PostHog
            user = await db.get(User, user_id)
            if user and user.email:
                await posthog_service.track_credit_refunded(
                    email=str(user.email),
                    credits_amount=amount,
                    user_id=str(user_id),
                    recipe_id=recipe_id,
                    reason=description or "refund",
                    new_balance=balance_after

                    # endpoint=request.url.path if hasattr(request, 'url') else None,
                    # current_url=str(request.url) if hasattr(request, 'url') else None
                )

            return transaction

        except Exception as e:
            logger.error(f"Error refunding credits: {str(e)}")
            raise

    @staticmethod
    async def get_transaction_history(
        user_id: str,
        db: AsyncSession,
        limit: int = 50,
        offset: int = 0
    ) -> list:
        """Get credit transaction history for user"""
        try:
            query = (
                select(CreditTransaction)
                .where(CreditTransaction.user_id == user_id)
                .order_by(CreditTransaction.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
            result = await db.execute(query)
            transactions = result.scalars().all()
            return list(transactions)

        except Exception as e:
            logger.error(f"Error getting transaction history: {str(e)}")
            raise
