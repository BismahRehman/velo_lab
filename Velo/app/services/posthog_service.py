"""
PostHog Analytics Integration Service

This module provides a comprehensive PostHog integration for tracking user events,
recipe operations, executions, payments, and errors in a non-blocking async manner.

Features:
- Async event tracking to prevent blocking FastAPI endpoints
- Consistent user identification using distinct_id
- Privacy-first approach (excludes sensitive data)
- Comprehensive event tracking for all business operations
"""

import os
import asyncio
import traceback
from pathlib import Path
from dotenv import load_dotenv

# Load environment variables from .env file
# Try to find .env in the project root
env_path = Path(__file__).resolve().parent.parent.parent.parent / ".env"
if env_path.exists():
    load_dotenv(env_path)
else:
    load_dotenv()  # Try to load from current directory or parent directories

from typing import Optional, Any, Dict, List
from datetime import datetime
from functools import wraps

try:
    from posthog import Posthog  # type: ignore
    POSTHOG_AVAILABLE = True
except ImportError:
    POSTHOG_AVAILABLE = False
    Posthog = None  # type: ignore
    print("Warning: PostHog SDK not installed. Run: pip install posthog")

from ..main_tool.utils.logger import logger


class PostHogService:
    """
    PostHog Analytics Service for tracking user events and system metrics.
    
    All tracking methods are async and non-blocking to ensure fast API response times.
    Uses a consistent distinct_id (user_id) for proper user journey tracking.
    """
    
    _instance = None
    _client: Optional[Any] = None
    _enabled: bool = False
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(PostHogService, cls).__new__(cls)
        return cls._instance
    
    def __init__(self):
        """Initialize PostHog client with environment variables"""
        if not hasattr(self, 'initialized'):
            self.initialized = True
            
            if not POSTHOG_AVAILABLE:
                logger.warning("PostHog SDK not available. Analytics disabled.")
                self._enabled = False
                return
            
            api_key = os.getenv("POSTHOG_API_KEY")
            host = os.getenv("POSTHOG_HOST", "https://us.i.posthog.com")
            
            if not api_key:
                logger.warning("POSTHOG_API_KEY not found in environment. Analytics disabled.")
                self._enabled = False
                return
            
            logger.info(f"Initializing PostHog with API key: {api_key[:10]}... and host: {host}")
            
            try:
                self._client = Posthog(
                    project_api_key=api_key,
                    host=host
                )
                self._enabled = True
                logger.info(f"PostHog initialized successfully. Host: {host}")
            except Exception as e:
                logger.error(f"Failed to initialize PostHog: {str(e)}")
                self._enabled = False
    
    @staticmethod
    def _sanitize_properties(properties: Dict[str, Any]) -> Dict[str, Any]:
        """
        Remove sensitive data from properties before sending to PostHog.
        
        Filters out: passwords, tokens, API keys, email addresses in certain contexts, etc.
        """
        if not properties:
            return {}
        
        sensitive_keys = [
            'password', 'token', 'secret', 'api_key', 'access_token',
            'refresh_token', 'authorization', 'stripe_secret', 'aws_secret'
        ]
        
        sanitized = {}
        for key, value in properties.items():
            # Skip sensitive keys
            if any(sensitive in key.lower() for sensitive in sensitive_keys):
                continue
            
            # Skip None values
            if value is None:
                continue
            
            # Convert datetime objects to ISO format strings
            if isinstance(value, datetime):
                sanitized[key] = value.isoformat()
            # Convert complex objects to strings
            elif isinstance(value, (dict, list)):
                # For dicts and lists, stringify to avoid nested complexity
                sanitized[key] = str(value)
            else:
                sanitized[key] = value
        
        return sanitized
    
    def _track_event(
        self,
        distinct_id: str,
        event: str,
        properties: Optional[Dict[str, Any]] = None
    ):
        """
        Internal method to track event (non-async, called from async wrapper).
        
        Args:
            distinct_id: Unique user identifier (typically user_id)
            event: Event name
            properties: Event properties (will be sanitized)
        """
        if not self._enabled or not self._client:
            logger.warning(f"PostHog tracking skipped (enabled={self._enabled}, client={self._client is not None})")
            return
        
        try:
            sanitized_props = self._sanitize_properties(properties or {})
            
            # Add timestamp
            sanitized_props['timestamp'] = datetime.utcnow().isoformat()
            
            self._client.capture(
                distinct_id=str(distinct_id),
                event=event,
                properties=sanitized_props
            )
            logger.info(f"PostHog event tracked: {event} for user {distinct_id}")
        except Exception as e:
            # Never let analytics failure break the application
            logger.error(f"PostHog tracking error for event '{event}': {str(e)}", exc_info=True)
    
    async def track(
        self,
        distinct_id: str,
        event: str,
        properties: Optional[Dict[str, Any]] = None,
        force_sync: bool = False
    ):
        """
        Async event tracking wrapper.
        
        By default schedules tracking in a background task to avoid blocking.
        For events occurring at the very end of a background process (e.g. completion
        events just before process termination), set force_sync=True to ensure the
        event is flushed before the loop shuts down.
        
        Args:
            distinct_id: Unique user identifier (typically email now)
            event: Event name
            properties: Event properties dictionary
            force_sync: If True, run tracking synchronously (threaded) and await completion.
        """
        if not self._enabled:
            return
        
        if force_sync:
            # Ensure the event is sent before process shuts down
            await asyncio.to_thread(self._track_event, distinct_id, event, properties)
        else:
            # Run in background to avoid blocking
            asyncio.create_task(
                asyncio.to_thread(self._track_event, distinct_id, event, properties)
            )
    
    # ==================== RECIPE EVENTS ====================
    
    async def track_recipe_created(
        self,
        user_id: str,
        email: str,
        recipe_id: str,
        name: str,
        endpoint: Optional[str] = None,
        current_url: Optional[str] = None,
        screen_name: Optional[str] = None,
        ):
        """Track when a user creates a new recipe"""
        props = {
            "recipe_id": recipe_id,
            "name": name
        }
        if endpoint:
            props["endpoint"] = endpoint
        if current_url or endpoint:
            props["$current_url"] = current_url or endpoint
        if screen_name:
            props["$screen_name"] = screen_name
        await self.track(
            distinct_id=email,
            event="recipe_created",
            properties=props
        )
    
    async def track_recipe_updated(
        self,
        email: str,
        recipe_id: str,
        updated_fields: List[str],
        user_id: Optional[str] = None,
        endpoint: Optional[str] = None,
        current_url: Optional[str] = None,
        screen_name: Optional[str] = None,
        **kwargs
    ):
        """Track when a user updates an existing recipe"""
        properties = {
            "recipe_id": recipe_id,
            "updated_fields": updated_fields,
            "user_id": user_id,
        }
        properties.update(kwargs)
        if endpoint:
            properties["endpoint"] = endpoint
        if current_url or endpoint:
            properties["$current_url"] = current_url or endpoint
        if screen_name:
            properties["$screen_name"] = screen_name
        
        await self.track(
            distinct_id=email,
            event="recipe_updated",
            properties=properties
        )
    
    async def track_recipe_deleted(
        self,
        email: str,
        recipe_id: str,
        recipe_name: Optional[str] = None,
        user_id: Optional[str] = None,
        endpoint: Optional[str] = None,
        current_url: Optional[str] = None,
        screen_name: Optional[str] = None
    ):
        """Track when a user deletes a recipe"""
        props = {
            "recipe_id": recipe_id,
            "recipe_name": recipe_name,
            "user_id": user_id,
        }
        if endpoint:
            props["endpoint"] = endpoint
        if current_url or endpoint:
            props["$current_url"] = current_url or endpoint
        if screen_name:
            props["$screen_name"] = screen_name
        await self.track(
            distinct_id=email,
            event="recipe_deleted",
            properties=props
        )
    
    async def track_recipe_duplicated(
        self,
        email: str,
        original_recipe_id: str,
        new_recipe_id: str,
        user_id: Optional[str] = None,
        source: Optional[str] = None,
        endpoint: Optional[str] = None,
        current_url: Optional[str] = None,
        screen_name: Optional[str] = None
    ):
        """Track when a user duplicates a recipe
        
        Args:
            source: Source of duplication - 'own_recipe', 'shared_recipe', or 'community_recipe'
        """
        props = {
            "original_recipe_id": original_recipe_id,
            "new_recipe_id": new_recipe_id,
            "user_id": user_id,
            "source": source,
        }
        if endpoint:
            props["endpoint"] = endpoint
        if current_url or endpoint:
            props["$current_url"] = current_url or endpoint
        if screen_name:
            props["$screen_name"] = screen_name
        await self.track(
            distinct_id=email,
            event="recipe_duplicated",
            properties=props
        )
    
    async def track_recipe_shared(
        self,
        email: str,
        recipe_id: str,
        share_method: str,
        user_id: Optional[str] = None,
        endpoint: Optional[str] = None,
        current_url: Optional[str] = None,
        screen_name: Optional[str] = None  
    ):
        """Track when a user shares a recipe"""
        props = {
            "recipe_id": recipe_id,
            "share_method": share_method,
            "user_id": user_id,
        }
        if endpoint:
            props["endpoint"] = endpoint
        if current_url or endpoint:
            props["$current_url"] = current_url or endpoint
        if screen_name:
            props["$screen_name"] = screen_name
        await self.track(
            distinct_id=email,
            event="recipe_shared",
            properties=props
        )
    
    async def track_recipe_exported(
        self,
        email: str,
        recipe_id: str,
        export_format: str,
        user_id: Optional[str] = None,
        endpoint: Optional[str] = None,
        current_url: Optional[str] = None,
        screen_name: Optional[str] = None
    ):
        """Track when a user exports a recipe"""
        props = {
            "recipe_id": recipe_id,
            "export_format": export_format,
            "user_id": user_id,
        }
        if endpoint:
            props["endpoint"] = endpoint
        if current_url or endpoint:
            props["$current_url"] = current_url or endpoint
        if screen_name:
            props["$screen_name"] = screen_name
        await self.track(
            distinct_id=email,
            event="recipe_exported",
            properties=props
        )
    
    # ==================== EXECUTION EVENTS ====================
    
    async def track_recipe_execution_started(
        self,
        email: str,
        recipe_id: str,
        required_credits: int,
        user_id: Optional[str] = None,
        estimated_time_minutes: Optional[float] = None,
        endpoint: Optional[str] = None,
        current_url: Optional[str] = None,
        screen_name: Optional[str] = None
    ):
        """Track when a recipe execution begins"""
        props = {
            "recipe_id": recipe_id,
            "required_credits": required_credits,
            "user_id": user_id,
            "estimated_time_minutes": estimated_time_minutes,
        }
        if endpoint:
            props["endpoint"] = endpoint
        if current_url or endpoint:
            props["$current_url"] = current_url or endpoint
        if screen_name:
            props["$screen_name"] = screen_name
        await self.track(
            distinct_id=email,
            event="recipe_execution_started",
            properties=props
        )
    
    async def track_recipe_execution_progress(
        self,
        email: str,
        recipe_id: str,
        progress_percentage: float,
        user_id: Optional[str] = None,
        current_step: Optional[str] = None,
        endpoint: Optional[str] = None,
        current_url: Optional[str] = None,
        screen_name: Optional[str] = None
    ):
        """Track recipe execution progress updates"""
        props = {
            "recipe_id": recipe_id,
            "progress_percentage": progress_percentage,
            "user_id": user_id,
            "current_step": current_step,
        }
        if endpoint:
            props["endpoint"] = endpoint
        if current_url or endpoint:
            props["$current_url"] = current_url or endpoint
        if screen_name:
            props["$screen_name"] = screen_name
        await self.track(
            distinct_id=email,
            event="recipe_execution_progress",
            properties=props
        )
    
    async def track_recipe_execution_completed(
        self,
        email: str,
        recipe_id: str,
        execution_time_seconds: float,
        payload: Dict[str, Any],
        user_id: Optional[str] = None,
        endpoint: Optional[str] = None,
        current_url: Optional[str] = None,
        screen_name: Optional[str] = None
    ):
        """Track successful recipe execution completion"""
        # Create a compact summary to avoid oversized events
        try:
            models = payload.get("models_to_run")
            tickers = payload.get("tickers")
            indicators = payload.get("indicators", {}) or {}
            indicators_total = 0
            try:
                indicators_total = sum(len(v) for v in indicators.values()) if isinstance(indicators, dict) else 0
            except Exception:
                indicators_total = 0

            properties = {
                "recipe_id": recipe_id,
                "execution_time_seconds": float(execution_time_seconds) if execution_time_seconds is not None else None,
                "models_to_run": models if isinstance(models, list) else None,
                "tickers": tickers if isinstance(tickers, list) else None,
                "start_date": payload.get("start_date"),
                "end_date": payload.get("end_date"),
                "pred_horizon": payload.get("pred_horizon"),
                "normalization_method": payload.get("normalization_method"),
                "backtest_type": payload.get("backtest_type"),
                "strategy_type": payload.get("strategy_type"),
                "split_type": payload.get("split_type", "walkforward"),
                "prob_threshold": payload.get("prob_threshold"),
                "indicators_total": indicators_total,
            }
            if endpoint:
                properties["endpoint"] = endpoint
            if current_url or endpoint:
                properties["$current_url"] = current_url or endpoint
            if screen_name:
                properties["$screen_name"] = screen_name
        except Exception:
            # Fallback minimal properties if summarization fails
            properties = {
                "recipe_id": recipe_id,
                "execution_time_seconds": float(execution_time_seconds) if execution_time_seconds is not None else None,
            }

        await self.track(
            distinct_id=email,
            event="recipe_execution_completed",
            properties=properties,
            force_sync=True  # ensure completion event is flushed before process exits
        )
    
    async def track_recipe_execution_failed(
        self,
        email: str,
        recipe_id: str,
        error_type: str,
        error_message: str,
        user_id: Optional[str] = None,
        execution_time_seconds: Optional[float] = None,
        credits_refunded: Optional[int] = None,
        endpoint: Optional[str] = None,
        current_url: Optional[str] = None,
        screen_name: Optional[str] = None
    ):
        """Track failed recipe execution"""
        props = {
            "recipe_id": recipe_id,
            "error_type": error_type,
            "error_message": error_message[:500],  # Limit message length
            "user_id": user_id,
            "execution_time_seconds": execution_time_seconds,
            "credits_refunded": credits_refunded,
        }
        if endpoint:
            props["endpoint"] = endpoint
        if current_url or endpoint:
            props["$current_url"] = current_url or endpoint
        if screen_name:
            props["$screen_name"] = screen_name
        await self.track(
            distinct_id=email,
            event="recipe_execution_failed",
            properties=props
        )
    
    async def track_recipe_stopped(
        self,
        email: str,
        recipe_id: str,
        user_id: Optional[str] = None,
        endpoint: Optional[str] = None,
        current_url: Optional[str] = None,
        screen_name: Optional[str] = None,
    ):
        """Track when a user manually stops a running recipe"""
        props = {
            "recipe_id": recipe_id,
            "user_id": user_id,
        }
        if endpoint:
            props["endpoint"] = endpoint
        if current_url or endpoint:
            props["$current_url"] = current_url or endpoint
        if screen_name:
            props["$screen_name"] = screen_name
        await self.track(
            distinct_id=email,
            event="recipe_stopped",
            properties=props
        )
    
    # ==================== CREDIT EVENTS ====================
    
    async def track_credit_used(
        self,
        email: str,
        credits_amount: int,
        balance_before: Optional[int] = None,
        balance_after: Optional[int] = None,
        user_id: Optional[str] = None,
        recipe_id: Optional[str] = None,
        transaction_type: str = "recipe_execution",
        endpoint: Optional[str] = None,
        current_url: Optional[str] = None,
        screen_name: Optional[str] = None
    ):
        """Track credit consumption"""
        props = {
            "credits_amount": credits_amount,
            "balance_before": balance_before,
            "balance_after": balance_after,
            "user_id": user_id,
            "recipe_id": recipe_id,
            "transaction_type": transaction_type,
        }
        if endpoint:
            props["endpoint"] = endpoint
        if current_url or endpoint:
            props["$current_url"] = current_url or endpoint
        if screen_name:
            props["$screen_name"] = screen_name
        await self.track(
            distinct_id=email,
            event="credit_used",
            properties=props
        )
    
    async def track_credit_refunded(
        self,
        email: str,
        credits_amount: int,
        user_id: Optional[str] = None,
        recipe_id: Optional[str] = None,
        reason: str = "execution_stopped",
        new_balance: Optional[int] = None,
        endpoint: Optional[str] = None,
        current_url: Optional[str] = None,
        screen_name: Optional[str] = None
    ):
        """Track credit refunds"""
        props = {
            "credits_amount": credits_amount,
            "user_id": user_id,
            "recipe_id": recipe_id,
            "reason": reason,
            "new_balance": new_balance,
        }
        if endpoint:
            props["endpoint"] = endpoint
        if current_url or endpoint:
            props["$current_url"] = current_url or endpoint
        if screen_name:
            props["$screen_name"] = screen_name
        await self.track(
            distinct_id=email,
            event="credit_refunded",
            properties=props
        )
    
    async def track_credit_purchased(
        self,
        email: str,
        credits_amount: int,
        amount_usd: float,
        user_id: Optional[str] = None,
        payment_method: str = "stripe",
        new_balance: Optional[int] = None,
        endpoint: Optional[str] = None,
        current_url: Optional[str] = None,
        screen_name: Optional[str] = None
    ):
        """Track credit purchases"""
        props = {
            "credits_amount": credits_amount,
            "amount_usd": amount_usd,
            "user_id": user_id,
            "payment_method": payment_method,
            "new_balance": new_balance,
        }
        if endpoint:
            props["endpoint"] = endpoint
        if current_url or endpoint:
            props["$current_url"] = current_url or endpoint
        if screen_name:
            props["$screen_name"] = screen_name
        await self.track(
            distinct_id=email,
            event="credit_purchased",
            properties=props
        )
    
    # ==================== SUBSCRIPTION EVENTS ====================
    
    async def track_subscription_created(
        self,
        email: str,
        plan_name: str,
        plan_price: float,
        billing_cycle: str,  # "monthly", "yearly"
        user_id: Optional[str] = None,
        stripe_subscription_id: Optional[str] = None,
        endpoint: Optional[str] = None,
        current_url: Optional[str] = None,
        screen_name: Optional[str] = None
    ):
        """Track new subscription creation"""
        props = {
            "plan_name": plan_name,
            "plan_price": plan_price,
            "billing_cycle": billing_cycle,
            "user_id": user_id,
            "stripe_subscription_id": stripe_subscription_id,
        }
        if endpoint:
            props["endpoint"] = endpoint
        if current_url or endpoint:
            props["$current_url"] = current_url or endpoint
        if screen_name:
            props["$screen_name"] = screen_name
        await self.track(
            distinct_id=email,
            event="subscription_created",
            properties=props
        )
    
    async def track_subscription_updated(
        self,
        email: str,
        old_plan: Optional[str] = None,
        new_plan: Optional[str] = None,
        status: Optional[str] = None,
        user_id: Optional[str] = None,
        stripe_subscription_id: Optional[str] = None,
        endpoint: Optional[str] = None,
        current_url: Optional[str] = None,
        screen_name: Optional[str] = None
    ):
        """Track subscription updates (plan changes, status changes)"""
        props = {
            "old_plan": old_plan,
            "new_plan": new_plan,
            "status": status,
            "user_id": user_id,
            "stripe_subscription_id": stripe_subscription_id,
        }
        if endpoint:
            props["endpoint"] = endpoint
        if current_url or endpoint:
            props["$current_url"] = current_url or endpoint
        if screen_name:
            props["$screen_name"] = screen_name
        await self.track(
            distinct_id=email,
            event="subscription_updated",
            properties=props
        )
    
    async def track_subscription_cancelled(
        self,
        email: str,
        plan_name: str,
        cancellation_reason: Optional[str] = None,
        user_id: Optional[str] = None,
        stripe_subscription_id: Optional[str] = None,
        endpoint: Optional[str] = None,
        current_url: Optional[str] = None,
        screen_name: Optional[str] = None
    ):
        """Track subscription cancellations"""
        props = {
            "plan_name": plan_name,
            "cancellation_reason": cancellation_reason,
            "user_id": user_id,
            "stripe_subscription_id": stripe_subscription_id,
        }
        if endpoint:
            props["endpoint"] = endpoint
        if current_url or endpoint:
            props["$current_url"] = current_url or endpoint
        if screen_name:
            props["$screen_name"] = screen_name
        await self.track(
            distinct_id=email,
            event="subscription_cancelled",
            properties=props
        )
    
    async def track_trial_started(
        self,
        email: str,
        trial_days: int,
        plan_name: str,
        user_id: Optional[str] = None,
        endpoint: Optional[str] = None,
        current_url: Optional[str] = None,
        screen_name: Optional[str] = None
    ):
        """Track when a user starts a trial"""
        props = {
            "trial_days": trial_days,
            "plan_name": plan_name,
            "user_id": user_id,
        }
        if endpoint:
            props["endpoint"] = endpoint
        if current_url or endpoint:
            props["$current_url"] = current_url or endpoint
        if screen_name:
            props["$screen_name"] = screen_name
        await self.track(
            distinct_id=email,
            event="trial_started",
            properties=props
        )
    
    async def track_trial_ended(
        self,
        email: str,
        converted_to_paid: bool,
        plan_name: str,
        user_id: Optional[str] = None,
        endpoint: Optional[str] = None,
        current_url: Optional[str] = None,
        screen_name: Optional[str] = None
    ):
        """Track when a trial ends"""
        props = {
            "converted_to_paid": converted_to_paid,
            "plan_name": plan_name,
            "user_id": user_id,
        }
        if endpoint:
            props["endpoint"] = endpoint
        if current_url or endpoint:
            props["$current_url"] = current_url or endpoint
        if screen_name:
            props["$screen_name"] = screen_name
        await self.track(
            distinct_id=email,
            event="trial_ended",
            properties=props
        )
    
    # ==================== MODEL & BACKTEST EVENTS ====================
    
    async def track_model_trained(
        self,
        email: str,
        recipe_id: str,
        model_type: str,
        ticker: str,
        training_time_seconds: float,
        user_id: Optional[str] = None,
        in_sample_accuracy: Optional[float] = None,
        out_of_sample_accuracy: Optional[float] = None,
        fit_status: Optional[str] = None,  # "healthy", "overfitting", "underfitting"
        endpoint: Optional[str] = None,
        current_url: Optional[str] = None,
        screen_name: Optional[str] = None
    ):
        """Track individual model training"""
        props = {
            "recipe_id": recipe_id,
            "model_type": model_type,
            "ticker": ticker,
            "training_time_seconds": training_time_seconds,
            "user_id": user_id,
            "in_sample_accuracy": in_sample_accuracy,
            "out_of_sample_accuracy": out_of_sample_accuracy,
            "fit_status": fit_status,
        }
        if endpoint:
            props["endpoint"] = endpoint
        if current_url or endpoint:
            props["$current_url"] = current_url or endpoint
        if screen_name:
            props["$screen_name"] = screen_name
        await self.track(
            distinct_id=email,
            event="model_trained",
            properties=props
        )
    
    async def track_backtest_completed(
        self,
        email: str,
        recipe_id: str,
        backtest_type: str,
        initial_investment: float,
        trading_fee: float,
        prob_threshold: float,
        annual_risk_free_rate: float,
        strategy_type: str,
        user_id: Optional[str] = None,
        endpoint: Optional[str] = None,
        current_url: Optional[str] = None,
        screen_name: Optional[str] = None
    ):
        """Track successful backtest completion"""
        props = {
            "recipe_id": recipe_id,
            "backtest_type": backtest_type,
            "initial_investment": initial_investment,
            "trading_fee": trading_fee,
            "prob_threshold": prob_threshold,
            "annual_risk_free_rate": annual_risk_free_rate,
            "strategy_type": strategy_type,
            "user_id": user_id,
        }
        if endpoint:
            props["endpoint"] = endpoint
        if current_url or endpoint:
            props["$current_url"] = current_url or endpoint
        if screen_name:
            props["$screen_name"] = screen_name
        await self.track(
            distinct_id=email,
            event="backtest_completed",
            properties=props
        )
    
    async def track_backtest_failed(
        self,
        email: str,
        recipe_id: str,
        backtest_type: str,
        error_message: str,
        user_id: Optional[str] = None,
        endpoint: Optional[str] = None,
        current_url: Optional[str] = None,
        screen_name: Optional[str] = None
    ):
        """Track backtest failures"""
        props = {
            "recipe_id": recipe_id,
            "backtest_type": backtest_type,
            "error_message": error_message[:500],
            "user_id": user_id,
        }
        if endpoint:
            props["endpoint"] = endpoint
        if current_url or endpoint:
            props["$current_url"] = current_url or endpoint
        if screen_name:
            props["$screen_name"] = screen_name
        await self.track(
            distinct_id=email,
            event="backtest_failed",
            properties=props
        )
    
    # ==================== ERROR TRACKING ====================
    
    async def track_error_occurred(
        self,
        user_id: Optional[str],
        error_code: str,
        error_message: str,
        error_type: str,
        email: Optional[str] = None,
        endpoint: Optional[str] = None,
        recipe_id: Optional[str] = None,
        stack_trace: Optional[str] = None,
        request_method: Optional[str] = None,
        status_code: Optional[int] = None,
        current_url: Optional[str] = None,
        screen_name: Optional[str] = None
    ):
        """
        Track backend errors for debugging and monitoring.
        
        Args:
            user_id: User ID if available (can be None for unauthenticated errors)
            error_code: Application error code
            error_message: Error message
            error_type: Type/class of error
            email: User email if available (preferred over user_id for distinct_id)
            endpoint: API endpoint where error occurred
            recipe_id: Related recipe ID if applicable
            stack_trace: Stack trace (will be truncated)
            request_method: HTTP method (GET, POST, etc.)
            status_code: HTTP status code
        """
        # Prefer email as distinct_id, fallback to user_id, then "anonymous"
        distinct_id = email if email else (user_id if user_id else "anonymous")
        
        props = {
            "error_code": error_code,
            "error_message": error_message[:500],
            "error_type": error_type,
            "user_id": user_id,
            "endpoint": endpoint,
            "recipe_id": recipe_id,
            "stack_trace": stack_trace[:1000] if stack_trace else None,
            "request_method": request_method,
            "status_code": status_code,
            "is_authenticated": user_id is not None,
        }
        if current_url or endpoint:
            props["$current_url"] = current_url or endpoint
        if screen_name:
            props["$screen_name"] = screen_name
        await self.track(
            distinct_id=distinct_id,
            event="error_occurred",
            properties=props
        )
    
    # ==================== USER EVENTS ====================
    
    async def track_user_signed_up(
        self,
        email: str,
        signup_method: str,  # "email", "google", etc.
        username: Optional[str] = None,
        user_id: Optional[str] = None,
        endpoint: Optional[str] = None,
        current_url: Optional[str] = None,
        screen_name: Optional[str] = None
    ):
        """Track new user signups"""
        props = {
            "signup_method": signup_method,
            "username": username,
            "user_id": user_id,
        }
        if endpoint:
            props["endpoint"] = endpoint
        if current_url or endpoint:
            props["$current_url"] = current_url or endpoint
        if screen_name:
            props["$screen_name"] = screen_name
        await self.track(
            distinct_id=email,
            event="user_signed_up",
            properties=props
        )
    
    async def track_user_logged_in(
        self,
        email: str,
        login_method: str,  # "email", "google", etc.
        user_id: Optional[str] = None,
        endpoint: Optional[str] = None,
        current_url: Optional[str] = None,
        screen_name: Optional[str] = None
    ):
        """Track user logins"""
        props = {
            "login_method": login_method,
            "user_id": user_id,
        }
        if endpoint:
            props["endpoint"] = endpoint
        if current_url or endpoint:
            props["$current_url"] = current_url or endpoint
        if screen_name:
            props["$screen_name"] = screen_name
        await self.track(
            distinct_id=email,
            event="user_logged_in",
            properties=props
        )
    
    async def track_user_logged_out(
        self,
        email: str,
        user_id: Optional[str] = None,
        endpoint: Optional[str] = None,
        current_url: Optional[str] = None,
        screen_name: Optional[str] = None
    ):
        """Track user logouts"""
        props: Dict[str, Any] = {
            "user_id": user_id,
        }
        if endpoint:
            props["endpoint"] = endpoint
        if current_url or endpoint:
            props["$current_url"] = current_url or endpoint
        if screen_name:
            props["$screen_name"] = screen_name
        await self.track(
            distinct_id=email,
            event="user_logged_out",
            properties=props
        )
    
    # ==================== FEATURE USAGE ====================
    
    async def track_feature_used(
        self,
        email: str,
        feature_name: str,
        user_id: Optional[str] = None,
        endpoint: Optional[str] = None,
        current_url: Optional[str] = None,
        screen_name: Optional[str] = None,
        **kwargs
    ):
        """Track general feature usage"""
        props: Dict[str, Any] = {
            "feature_name": feature_name,
            "user_id": user_id,
            **kwargs
        }
        if endpoint:
            props["endpoint"] = endpoint
        if current_url or endpoint:
            props["$current_url"] = current_url or endpoint
        if screen_name:
            props["$screen_name"] = screen_name
        await self.track(
            distinct_id=email,
            event="feature_used",
            properties=props
        )
    
    def flush(self):
        """Manually flush all pending events to PostHog"""
        if self._enabled and self._client:
            try:
                self._client.flush()
                logger.debug("PostHog events flushed")
            except Exception as e:
                logger.error(f"Error flushing PostHog events: {str(e)}")
    
    def shutdown(self):
        """Gracefully shutdown PostHog client"""
        self.flush()
        if self._enabled and self._client:
            try:
                self._client.shutdown()
                logger.info("PostHog client shutdown successfully")
            except Exception as e:
                logger.error(f"Error shutting down PostHog: {str(e)}")


# Global singleton instance
posthog_service = PostHogService()


# Decorator for automatic error tracking
def track_errors(endpoint: str):
    """
    Decorator to automatically track errors in FastAPI routes.
    
    Usage:
        @track_errors("/api/recipes")
        async def create_recipe(...):
            ...
    """
    def decorator(func):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            try:
                return await func(*args, **kwargs)
            except Exception as e:
                # Try to extract user_id and email from kwargs
                user_id = None
                user_email = None
                if 'current_user' in kwargs:
                    user_id = getattr(kwargs['current_user'], 'id', None)
                    user_email = getattr(kwargs['current_user'], 'email', None)
                
                # Track the error
                await posthog_service.track_error_occurred(
                    user_id=str(user_id) if user_id else None,
                    error_code=type(e).__name__,
                    error_message=str(e),
                    error_type=type(e).__name__,
                    email=str(user_email) if user_email else None,
                    endpoint=endpoint,
                    stack_trace=traceback.format_exc()
                )
                
                # Re-raise the exception
                raise
        return wrapper
    return decorator
