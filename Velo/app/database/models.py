from datetime import datetime
from typing import Optional, Dict, Any, List
from sqlalchemy import (
    String,
    Boolean,
    DateTime,
    ForeignKey,
    Text,
    Date,
    Integer,
    Numeric,
    JSON,
    Column,
    Float,
    UniqueConstraint,
    func,
    Index,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .db_base import Base
import uuid
from sqlalchemy import Enum as SQLAlchemyEnum
from enum import Enum


def generate_uuid() -> str:
    return str(uuid.uuid4())


class UserRole(str, Enum):
    ADMIN = "admin"
    PREMIUM = "premium"
    TRIAL = "trial"
    NON_SUBSCRIBED = "non_subscribed"

# Enum for plan type
class PlanType(str, Enum):
    credits = "credits"
    subscription = "subscription"
    free = "free"


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=generate_uuid)
    username: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    email: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String, nullable=True)
    provider: Mapped[str] = mapped_column(String, nullable=True)
    first_name: Mapped[Optional[str]] = mapped_column(String)
    last_name: Mapped[Optional[str]] = mapped_column(String)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    role: Mapped[UserRole] = mapped_column(String, default=UserRole.NON_SUBSCRIBED)
    trial_ends_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    recipes = relationship("Recipe", back_populates="created_by_user")
    blacklisted_tokens = relationship("BlacklistedToken", back_populates="user")
    recipe_shares = relationship("RecipeShare", back_populates="user")
    activity_logs = relationship("UserActivityLog", foreign_keys="UserActivityLog.user_id")
    execution_logs = relationship("RecipeExecutionLog", foreign_keys="RecipeExecutionLog.user_id")
    error_logs = relationship("ErrorLog", foreign_keys="ErrorLog.user_id")
    resolved_errors = relationship("ErrorLog", foreign_keys="ErrorLog.resolved_by")
    subscriptions = relationship("UserSubscription", foreign_keys="UserSubscription.user_id")
    credit_balance = relationship("CreditBalance", foreign_keys="CreditBalance.user_id", uselist=False)
    credit_transactions = relationship("CreditTransaction", foreign_keys="CreditTransaction.user_id")
    payment_transactions = relationship("PaymentTransaction", foreign_keys="PaymentTransaction.user_id")


class SSOUser(Base):
    __tablename__ = "sso_users"

    id = Column(Integer, primary_key=True)
    username = Column(String, unique=True, index=True)
    email = Column(String, unique=True, index=True)
    provider = Column(String)  # 'google', 'github', etc.
    created_at = Column(DateTime, default=datetime.utcnow)
    last_login = Column(DateTime, nullable=True)
    is_active = Column(Boolean, default=True)

    def __repr__(self):
        return f"<User {self.username}>"


# class Stock(Base):
#     __tablename__ = "stocks"

#     id: Mapped[str] = mapped_column(String, primary_key=True, default=generate_uuid)
#     symbol: Mapped[str] = mapped_column(String, unique=True)
#     name: Mapped[str] = mapped_column(String)
#     description: Mapped[Optional[str]] = mapped_column(Text)
#     is_active: Mapped[bool] = mapped_column(Boolean, default=True)
#     created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

#     # Relationships
#     stock_configs = relationship("RecipeStockConfig", back_populates="primary_stock")


class RecipeFeatureConfig(Base):
    __tablename__ = "recipe_feature_config"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=generate_uuid)
    recipe_id: Mapped[str] = mapped_column(String, ForeignKey("recipes.id"))
    selected_features: Mapped[Dict[str, Any]] = mapped_column(JSON)
    indicator_comp: Mapped[Optional[str]] = mapped_column(String, nullable=True, default=None)
    agg_method: Mapped[Optional[str]] = mapped_column(String, nullable=True, default=None)
    # feature_parameters: Mapped[Dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    # Relationships
    recipe = relationship("Recipe", back_populates="feature_configs", foreign_keys=[recipe_id])


class Recipe(Base):
    __tablename__ = "recipes"
    __table_args__ = (
        # Composite unique constraint on name and created_by
        # This allows different users to have recipes with the same name
        UniqueConstraint("name", "created_by", name="uq_recipe_name_user"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True, default=generate_uuid)
    name: Mapped[str] = mapped_column(String)
    description: Mapped[Optional[str]] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(String, ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String)
    # feature_config_id: Mapped[Optional[str]] = mapped_column(String, ForeignKey("recipe_feature_config.id"))
    # normalization_id: Mapped[Optional[str]] = mapped_column(String, ForeignKey("recipe_normalization.id"))
    time_config_id: Mapped[Optional[str]] = mapped_column(String, ForeignKey("time_configurations.id"))
    # model_config_id: Mapped[Optional[str]] = mapped_column(String, ForeignKey("recipe_model_configs.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    last_edited_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    stock_list: Mapped[Optional[List[str]]] = mapped_column(JSON, default=list)
    normalization: Mapped[Optional[str]] = mapped_column(default="minmax")
    # S3 keys for large data fields (stored as strings in JSON fields)
    is_wf_pred_bt: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    os_wf_pred_bt: Mapped[Optional[str]] = mapped_column(String, nullable=True)

    # Relationships
    created_by_user = relationship("User", back_populates="recipes", foreign_keys=[created_by])
    # stock_configs = relationship("RecipeStockConfig", back_populates="recipe")
    feature_configs = relationship("RecipeFeatureConfig", back_populates="recipe",
                                   foreign_keys=[RecipeFeatureConfig.recipe_id])
    # feature_config = relationship("RecipeFeatureConfig", back_populates="recipe", foreign_keys=[feature_config_id])
    # normalization = relationship("RecipeNormalization", foreign_keys=[normalization_id], back_populates="recipes")
    time_config = relationship("TimeConfiguration", back_populates="recipes", foreign_keys=[time_config_id])
    model_configs = relationship("RecipeModelConfig", back_populates="recipe", cascade="all, delete-orphan",
                                 lazy="dynamic")
    backtest_results = relationship("BacktestResult", back_populates="recipe")
    shared_links = relationship("RecipeShare", back_populates="recipe")
    execution_logs = relationship("RecipeExecutionLog", foreign_keys="RecipeExecutionLog.recipe_id")
    error_logs = relationship("ErrorLog", foreign_keys="ErrorLog.recipe_id")
    history = relationship("RecipeHistory", back_populates="recipe", cascade="all, delete-orphan")


class Feature(Base):
    __tablename__ = "features"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=generate_uuid)
    name: Mapped[str] = mapped_column(String, unique=True)
    default_parameters: Mapped[Dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    # recipes = relationship("Recipe", back_populates="_config")


class TimeConfiguration(Base):
    __tablename__ = "time_configurations"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=generate_uuid)
    start_date: Mapped[datetime] = mapped_column(Date)
    end_date: Mapped[datetime] = mapped_column(Date)
    prediction_horizon: Mapped[int] = mapped_column(Integer)
    validation_type: Mapped[str] = mapped_column(String)  # 'walkforward' or 'split'
    train_days: Mapped[int] = mapped_column(Integer)
    test_days: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    # Relationships
    recipes = relationship("Recipe", back_populates="time_config")


class Model(Base):
    __tablename__ = "models"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=generate_uuid)
    name: Mapped[str] = mapped_column(String, unique=True)
    type: Mapped[str] = mapped_column(String)
    description: Mapped[Optional[str]] = mapped_column(Text)
    default_parameters: Mapped[Dict[str, Any]] = mapped_column(JSON)
    parameter_ranges: Mapped[Dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    # Relationships
    model_configs = relationship("RecipeModelConfig", back_populates="model")


class RecipeModelConfig(Base):
    __tablename__ = "recipe_model_configs"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=generate_uuid)
    recipe_id: Mapped[str] = mapped_column(String, ForeignKey("recipes.id"))
    model_id: Mapped[str] = mapped_column(String, ForeignKey("models.id"))
    parameters: Mapped[Dict[str, Any]] = mapped_column(JSON)
    pca_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    pca_varience_threshold: Mapped[Optional[float]] = mapped_column(default=None)
    pca_method: Mapped[Optional[str]] = mapped_column(default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    # Relationships
    model = relationship("Model", back_populates="model_configs")
    recipe = relationship("Recipe", back_populates="model_configs")


class BacktestType(Enum):
    FIXED = "fixed"
    COMPOUNDED = "compounded"


class StrategyType(Enum):
    LONG = "long"
    SHORT = "short"


class BacktestResult(Base):
    __tablename__ = "backtest_results"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=generate_uuid)
    recipe_id = Column(String, ForeignKey("recipes.id"))
    run_at = Column(DateTime, default=datetime.utcnow)

    # Store metrics in JSON fields
    metrics = Column(JSON)  # Store in-sample and out-of-sample metrics
    activity = Column(JSON)  # Store activity metrics for both buy-and-hold and model
    # S3 keys for large data fields (stored as strings)
    equity_curve = Column(String, nullable=True)  # S3 key for equity curve data
    return_scatter = Column(String, nullable=True)  # S3 key for return scatter data
    binned_return = Column(String, nullable=True)  # S3 key for binned return data
    summary = Column(JSON)
    feature_importance = Column(JSON)  # Store feature importance data

    # Store trading parameters per stock and model
    trading_parameters = Column(
        JSON)  # Structure: {"TICKER": {"MODEL": {"initial_investment": float, "trading_fee": float, "annual_risk_free_rate": float}}}

    initial_investment = Column(Integer)
    trading_fee = Column(Float)
    annual_risk_free_rate = Column(Float)

    backtest_type = Column(SQLAlchemyEnum(BacktestType), nullable=False)  # Ensure this field is not nullable
    strategy_type = Column(SQLAlchemyEnum(StrategyType), nullable=False)  # Ensure this field is not nullable

    # Latest Results
    latest_predictions = Column(JSON)  # Store latest day predictions
    latest_probabilities = Column(JSON)
    latest_date = Column(DateTime)

    # Performance Metrics
    total_runtime = Column(Float)

    # Relationships
    recipe = relationship("Recipe", back_populates="backtest_results")


class BlacklistedToken(Base):
    """Model for storing blacklisted/revoked tokens"""

    __tablename__ = "blacklisted_tokens"

    id = Column(String, primary_key=True, default=generate_uuid)
    token = Column(String, unique=True, nullable=False, index=True)
    token_type = Column(String, nullable=False)  # 'access' or 'refresh'
    blacklisted_at = Column(DateTime, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=False)
    user_id = Column(String, ForeignKey("users.id"), nullable=False)

    # Relationships
    user = relationship("User", back_populates="blacklisted_tokens")

    def __repr__(self):
        return f"<BlacklistedToken(token={self.token[:10]}..., type={self.token_type}, user_id={self.user_id})>"


class RecipeShare(Base):
    """Model for storing shared recipe tokens"""

    __tablename__ = "recipe_shares"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=generate_uuid)
    recipe_id: Mapped[str] = mapped_column(String, ForeignKey("recipes.id"), nullable=False)
    created_by: Mapped[str] = mapped_column(String, ForeignKey("users.id"), nullable=False)
    history_id: Mapped[str] = mapped_column(String, ForeignKey("recipe_history.id"))
    share_token: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    access_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    last_accessed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    is_community_recipe: Mapped[bool] = mapped_column(Boolean, default=False, nullable=True)
    # Relationships
    recipe = relationship("Recipe", back_populates="shared_links")
    user = relationship("User", back_populates="recipe_shares")
    recipe_history = relationship("RecipeHistory", foreign_keys=[history_id])

    def __repr__(self):
        return f"<RecipeShare(id={self.id}, recipe_id={self.recipe_id}, token={self.share_token[:10]}...)>"


# ==================== LOGGING MODELS ====================


class ActivityType(str, Enum):
    """Enum for different types of user activities"""

    LOGIN = "login"
    LOGOUT = "logout"
    RECIPE_CREATE = "recipe_create"
    RECIPE_UPDATE = "recipe_update"
    RECIPE_DELETE = "recipe_delete"
    RECIPE_VIEW = "recipe_view"
    RECIPE_EXECUTE = "recipe_execute"
    RECIPE_BACKTEST = "recipe_backtest"
    RECIPE_EXPORT = "recipe_export"
    RECIPE_DUPLICATE = "recipe_duplicate"
    USER_CREATE = "user_create"
    USER_UPDATE = "user_update"
    PASSWORD_RESET = "password_reset"
    API_ACCESS = "api_access"
    ERROR = "error"


class LogLevel(str, Enum):
    """Enum for log levels"""

    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class UserActivityLog(Base):
    """Model for logging user activities and actions"""

    __tablename__ = "user_activity_logs"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=generate_uuid)
    user_id: Mapped[Optional[str]] = mapped_column(String, ForeignKey("users.id"), nullable=True)
    activity_type: Mapped[ActivityType] = mapped_column(SQLAlchemyEnum(ActivityType), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    ip_address: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    user_agent: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    endpoint: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    method: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    status_code: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    execution_time: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    log_metadata: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, nullable=False, index=True
    )

    # Relationships
    user = relationship("User", foreign_keys=[user_id], overlaps="activity_logs")

    # Indexes for performance
    __table_args__ = (
        Index("idx_user_activity_user_id", "user_id"),
        Index("idx_user_activity_type", "activity_type"),
        Index("idx_user_activity_created_at", "created_at"),
    )


class RecipeExecutionLog(Base):
    """Model for logging recipe execution details"""

    __tablename__ = "recipe_execution_logs"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=generate_uuid)
    recipe_id: Mapped[Optional[str]] = mapped_column(String, ForeignKey("recipes.id"), nullable=True)
    user_id: Mapped[Optional[str]] = mapped_column(String, ForeignKey("users.id"), nullable=True)
    execution_type: Mapped[str] = mapped_column(String, nullable=False)  # 'training', 'backtest', 'prediction'
    status: Mapped[str] = mapped_column(String, nullable=False)  # 'started', 'completed', 'failed','canceled'
    started_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    total_runtime: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    input_parameters: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    output_summary: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    error_details: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    resource_usage: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON, nullable=True
    )  # CPU, memory, etc.
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, nullable=False
    )

    # Relationships
    recipe = relationship("Recipe", foreign_keys=[recipe_id], overlaps="execution_logs")
    user = relationship("User", foreign_keys=[user_id], overlaps="execution_logs")

    # Indexes for performance
    __table_args__ = (
        Index("idx_recipe_exec_recipe_id", "recipe_id"),
        Index("idx_recipe_exec_user_id", "user_id"),
        Index("idx_recipe_exec_status", "status"),
        Index("idx_recipe_exec_type", "execution_type"),
        Index("idx_recipe_exec_started_at", "started_at"),
    )


class ErrorLog(Base):
    """Model for logging application errors and exceptions"""

    __tablename__ = "error_logs"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=generate_uuid)
    user_id: Mapped[Optional[str]] = mapped_column(String, ForeignKey("users.id"), nullable=True)
    recipe_id: Mapped[Optional[str]] = mapped_column(String, ForeignKey("recipes.id"), nullable=True)
    execution_log_id: Mapped[Optional[str]] = mapped_column(String, ForeignKey("recipe_execution_logs.id"),
                                                            nullable=True)
    error_code: Mapped[str] = mapped_column(String, nullable=False)
    error_type: Mapped[str] = mapped_column(String, nullable=False)  # Exception class name
    error_message: Mapped[str] = mapped_column(Text, nullable=False)
    stack_trace: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    severity: Mapped[LogLevel] = mapped_column(
        SQLAlchemyEnum(LogLevel), default=LogLevel.ERROR, nullable=False
    )
    request_details: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True,
                                                                      comment="Full request details including headers, body, and query params")
    context: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    endpoint: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    method: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    ip_address: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    user_agent: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    resolved: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    resolved_by: Mapped[Optional[str]] = mapped_column(String, ForeignKey("users.id"), nullable=True)
    resolution_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, nullable=False
    )

    # Relationships
    user = relationship("User", foreign_keys=[user_id], overlaps="error_logs")
    recipe = relationship("Recipe", foreign_keys=[recipe_id], overlaps="error_logs")
    execution_log = relationship("RecipeExecutionLog", foreign_keys=[execution_log_id])
    resolver = relationship(
        "User", foreign_keys=[resolved_by], overlaps="resolved_errors"
    )

    # Indexes for performance
    __table_args__ = (
        Index("idx_error_log_user_id", "user_id"),
        Index("idx_error_log_recipe_id", "recipe_id"),
        Index("idx_error_log_error_code", "error_code"),
        Index("idx_error_log_severity", "severity"),
        Index("idx_error_log_created_at", "created_at"),
        Index("idx_error_log_resolved", "resolved"),
    )


class SystemLog(Base):
    """Model for logging system-level events and metrics"""

    __tablename__ = "system_logs"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=generate_uuid)
    log_level: Mapped[LogLevel] = mapped_column(SQLAlchemyEnum(LogLevel), nullable=False)
    component: Mapped[str] = mapped_column(String, nullable=False)  # 'database', 'api', 'ml_engine', etc.
    message: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    metrics: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, nullable=False
    )

    # Indexes for performance
    __table_args__ = (
        Index("idx_system_log_level", "log_level"),
        Index("idx_system_log_component", "component"),
        Index("idx_system_log_created_at", "created_at"),
    )


# Recipe History Models
class RecipeHistory(Base):
    """Main recipe history tracking table"""
    __tablename__ = "recipe_history"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=generate_uuid)
    recipe_id: Mapped[str] = mapped_column(String, ForeignKey("recipes.id"), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_by: Mapped[str] = mapped_column(String, ForeignKey("users.id"), nullable=False)
    change_type: Mapped[str] = mapped_column(String, nullable=False)  # 'create', 'update', 'backtest'
    change_description: Mapped[Optional[str]] = mapped_column(Text)

    # Relationships
    recipe = relationship("Recipe", foreign_keys=[recipe_id])
    created_by_user = relationship("User", foreign_keys=[created_by])
    recipe_snapshot = relationship("RecipeSnapshot", back_populates="history", uselist=False,
                                   cascade="all, delete-orphan")
    time_config_snapshot = relationship("TimeConfigSnapshot", back_populates="history", uselist=False,
                                        cascade="all, delete-orphan")
    feature_config_snapshots = relationship("FeatureConfigSnapshot", back_populates="history",
                                            cascade="all, delete-orphan")
    model_config_snapshots = relationship("ModelConfigSnapshot", back_populates="history", cascade="all, delete-orphan")
    backtest_snapshots = relationship("BacktestSnapshot", back_populates="history", cascade="all, delete-orphan")


class RecipeSnapshot(Base):
    """Snapshot of recipe data (excluding large fields)"""
    __tablename__ = "recipe_snapshots"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=generate_uuid)
    history_id: Mapped[str] = mapped_column(String, ForeignKey("recipe_history.id"), nullable=False)
    name: Mapped[str] = mapped_column(String)
    description: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String)
    stock_list: Mapped[Optional[List[str]]] = mapped_column(JSON, default=list)
    normalization: Mapped[Optional[str]] = mapped_column(String, default="minmax")
    created_at: Mapped[datetime] = mapped_column(DateTime)
    last_edited_at: Mapped[datetime] = mapped_column(DateTime)

    # S3 keys for large data fields (stored as strings)
    is_wf_pred_bt: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    os_wf_pred_bt: Mapped[Optional[str]] = mapped_column(String, nullable=True)

    # Relationships
    history = relationship("RecipeHistory", back_populates="recipe_snapshot")


class TimeConfigSnapshot(Base):
    """Snapshot of time configuration data"""
    __tablename__ = "time_config_snapshots"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=generate_uuid)
    history_id: Mapped[str] = mapped_column(String, ForeignKey("recipe_history.id"), nullable=False)
    start_date: Mapped[datetime] = mapped_column(Date)
    end_date: Mapped[datetime] = mapped_column(Date)
    prediction_horizon: Mapped[int] = mapped_column(Integer)
    validation_type: Mapped[str] = mapped_column(String)  # 'walkforward' or 'split'
    train_days: Mapped[int] = mapped_column(Integer)
    test_days: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime)

    # Relationships
    history = relationship("RecipeHistory", back_populates="time_config_snapshot")


class FeatureConfigSnapshot(Base):
    """Snapshot of feature configuration data"""
    __tablename__ = "feature_config_snapshots"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=generate_uuid)
    history_id: Mapped[str] = mapped_column(String, ForeignKey("recipe_history.id"), nullable=False)
    selected_features: Mapped[Dict[str, Any]] = mapped_column(JSON)
    indicator_comp: Mapped[Optional[str]] = mapped_column(String, nullable=True, default=None)
    agg_method: Mapped[Optional[str]] = mapped_column(String, nullable=True, default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime)

    # Relationships
    history = relationship("RecipeHistory", back_populates="feature_config_snapshots")


class ModelConfigSnapshot(Base):
    """Snapshot of model configuration data"""
    __tablename__ = "model_config_snapshots"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=generate_uuid)
    history_id: Mapped[str] = mapped_column(String, ForeignKey("recipe_history.id"), nullable=False)
    model_id: Mapped[str] = mapped_column(String)
    model_name: Mapped[str] = mapped_column(String)  # Store model name for reference
    parameters: Mapped[Dict[str, Any]] = mapped_column(JSON)
    pca_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    pca_varience_threshold: Mapped[Optional[float]] = mapped_column(Float, default=None)
    pca_method: Mapped[Optional[str]] = mapped_column(String, default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime)

    # Relationships
    history = relationship("RecipeHistory", back_populates="model_config_snapshots")


class BacktestSnapshot(Base):
    """Snapshot of backtest result data (excluding large fields)"""
    __tablename__ = "backtest_snapshots"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=generate_uuid)
    history_id: Mapped[str] = mapped_column(String, ForeignKey("recipe_history.id"), nullable=False)
    run_at: Mapped[datetime] = mapped_column(DateTime)
    metrics: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON)
    activity: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON)
    summary: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON)
    feature_importance: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON)
    trading_parameters: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON)
    initial_investment: Mapped[Optional[int]] = mapped_column(Integer)
    trading_fee: Mapped[Optional[float]] = mapped_column(Float)
    annual_risk_free_rate: Mapped[Optional[float]] = mapped_column(Float)
    backtest_type = Column(SQLAlchemyEnum(BacktestType), nullable=False)  # Ensure this field is not nullable
    strategy_type = Column(SQLAlchemyEnum(StrategyType), nullable=False)
    latest_predictions: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON)
    latest_probabilities: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON)
    latest_date: Mapped[Optional[datetime]] = mapped_column(DateTime)
    total_runtime: Mapped[Optional[float]] = mapped_column(Float)

    # S3 keys for large data fields (stored as strings)
    equity_curve: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    return_scatter: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    binned_return: Mapped[Optional[str]] = mapped_column(String, nullable=True)

    # Relationships
    history = relationship("RecipeHistory", back_populates="backtest_snapshots")


# ==================== PAYMENT AND SUBSCRIPTION MODELS ====================

class SubscriptionPlan(str, Enum):
    """Enum for subscription plan types"""
    FREE = "free"
    PREMIUM = "premium"


class SubscriptionStatus(str, Enum):
    """Enum for subscription status"""
    ACTIVE = "active"
    INACTIVE = "inactive"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class PaymentStatus(str, Enum):
    """Enum for payment status"""
    PENDING = "pending"
    COMPLETED = "completed"
    FAILED = "failed"
    REFUNDED = "refunded"
    CANCELLED = "cancelled"


class TransactionType(str, Enum):
    """Enum for credit transaction types"""
    SUBSCRIPTION_GRANT = "subscription_grant"  # Credits from subscription
    MANUAL_PURCHASE = "manual_purchase"  # Credits from manual purchase
    RECIPE_RUN = "recipe_run"  # Credits deducted for recipe run
    RECIPE_UPDATE = "recipe_update"  # Credits deducted for recipe update
    REFUND = "refund"  # Credits refunded
    ADMIN_ADJUSTMENT = "admin_adjustment"  # Admin manual adjustment


class UserSubscription(Base):
    """Model for tracking user subscriptions"""
    __tablename__ = "user_subscriptions"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=generate_uuid)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id"), nullable=False, index=True)
    plan_type: Mapped[SubscriptionPlan] = mapped_column(SQLAlchemyEnum(SubscriptionPlan, values_callable=lambda x: [e.value for e in x]), nullable=False)
    status: Mapped[SubscriptionStatus] = mapped_column(SQLAlchemyEnum(SubscriptionStatus, values_callable=lambda x: [e.value for e in x]), nullable=False, default=SubscriptionStatus.INACTIVE)
    
    # Stripe related fields
    stripe_subscription_id: Mapped[Optional[str]] = mapped_column(String, nullable=True, unique=True, index=True)
    stripe_customer_id: Mapped[Optional[str]] = mapped_column(String, nullable=True, index=True)
    stripe_price_id: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    
    # Subscription dates
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    trial_ends_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)  # When the trial period ends
    
    # Metadata
    credits_granted: Mapped[int] = mapped_column(Integer, default=0)  # Credits granted with this subscription
    is_free_plan_activated: Mapped[bool] = mapped_column(Boolean, default=False)  # Track if free plan was activated
    
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    user = relationship("User", foreign_keys=[user_id])
    payments = relationship("PaymentTransaction", back_populates="subscription", foreign_keys="PaymentTransaction.subscription_id")

    # Indexes for performance
    __table_args__ = (
        Index("idx_user_subscription_user_id", "user_id"),
        Index("idx_user_subscription_status", "status"),
        Index("idx_user_subscription_stripe_sub", "stripe_subscription_id"),
    )


class CreditBalance(Base):
    """Model for tracking user credit balances"""
    __tablename__ = "credit_balances"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=generate_uuid)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id"), nullable=False, unique=True, index=True)
    balance: Mapped[int] = mapped_column(Integer, default=0, nullable=False)  # Current credit balance
    total_earned: Mapped[int] = mapped_column(Integer, default=0, nullable=False)  # Total credits ever earned
    total_spent: Mapped[int] = mapped_column(Integer, default=0, nullable=False)  # Total credits ever spent
    
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    user = relationship("User", foreign_keys=[user_id], uselist=False)
    transactions = relationship("CreditTransaction", back_populates="credit_balance", foreign_keys="CreditTransaction.credit_balance_id")

    # Indexes for performance
    __table_args__ = (
        Index("idx_credit_balance_user_id", "user_id"),
    )


class CreditTransaction(Base):
    """Model for tracking individual credit transactions"""
    __tablename__ = "credit_transactions"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=generate_uuid)
    credit_balance_id: Mapped[str] = mapped_column(String, ForeignKey("credit_balances.id"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id"), nullable=False, index=True)
    
    transaction_type: Mapped[TransactionType] = mapped_column(SQLAlchemyEnum(TransactionType, values_callable=lambda x: [e.value for e in x]), nullable=False)
    amount: Mapped[int] = mapped_column(Integer, nullable=False)  # Positive for credits added, negative for credits deducted
    balance_before: Mapped[int] = mapped_column(Integer, nullable=False)  # Balance before transaction
    balance_after: Mapped[int] = mapped_column(Integer, nullable=False)  # Balance after transaction
    
    # Reference fields
    recipe_id: Mapped[Optional[str]] = mapped_column(String, ForeignKey("recipes.id"), nullable=True)
    payment_id: Mapped[Optional[str]] = mapped_column(String, ForeignKey("payment_transactions.id"), nullable=True)
    subscription_id: Mapped[Optional[str]] = mapped_column(String, ForeignKey("user_subscriptions.id"), nullable=True)
    
    # Metadata
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    extra_metadata: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)  # Additional transaction metadata
    
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False, index=True)

    # Relationships
    credit_balance = relationship("CreditBalance", foreign_keys=[credit_balance_id])
    user = relationship("User", foreign_keys=[user_id])
    recipe = relationship("Recipe", foreign_keys=[recipe_id])
    payment = relationship("PaymentTransaction", foreign_keys=[payment_id])

    # Indexes for performance
    __table_args__ = (
        Index("idx_credit_transaction_user_id", "user_id"),
        Index("idx_credit_transaction_type", "transaction_type"),
        Index("idx_credit_transaction_created_at", "created_at"),
        Index("idx_credit_transaction_recipe_id", "recipe_id"),
    )


class PaymentTransaction(Base):
    """Model for tracking payment transactions"""
    __tablename__ = "payment_transactions"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=generate_uuid)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id"), nullable=False, index=True)
    subscription_id: Mapped[Optional[str]] = mapped_column(String, ForeignKey("user_subscriptions.id"), nullable=True)
    
    # Stripe related fields
    stripe_payment_intent_id: Mapped[Optional[str]] = mapped_column(String, nullable=True, unique=True, index=True)
    stripe_charge_id: Mapped[Optional[str]] = mapped_column(String, nullable=True, index=True)
    stripe_customer_id: Mapped[Optional[str]] = mapped_column(String, nullable=True, index=True)
    
    # Payment details
    amount: Mapped[float] = mapped_column(Numeric(10, 2), nullable=False)  # Amount in USD
    currency: Mapped[str] = mapped_column(String, default="usd", nullable=False)
    status: Mapped[PaymentStatus] = mapped_column(SQLAlchemyEnum(PaymentStatus, values_callable=lambda x: [e.value for e in x]), nullable=False, default=PaymentStatus.PENDING)
    
    # Payment type
    payment_type: Mapped[str] = mapped_column(String, nullable=False)  # 'subscription' or 'credits'
    credits_purchased: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)  # Credits purchased (for manual purchases)
    
    # Metadata
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    extra_metadata: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)  # Additional payment metadata
    
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    # Relationships
    user = relationship("User", foreign_keys=[user_id])
    subscription = relationship("UserSubscription", foreign_keys=[subscription_id])
    credit_transactions = relationship("CreditTransaction", back_populates="payment", foreign_keys="CreditTransaction.payment_id")

    # Indexes for performance
    __table_args__ = (
        Index("idx_payment_transaction_user_id", "user_id"),
        Index("idx_payment_transaction_status", "status"),
        Index("idx_payment_transaction_stripe_pi", "stripe_payment_intent_id"),
        Index("idx_payment_transaction_created_at", "created_at"),
    )


class ContactSubmission(Base):
    """Model for storing contact form submissions"""
    __tablename__ = "contact_submissions"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=generate_uuid)
    
    # Contact information
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    subject: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    
    # Email delivery status
    email_sent: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    email_sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    email_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    
    # Metadata
    ip_address: Mapped[Optional[str]] = mapped_column(String(45), nullable=True)  # IPv6 max length
    user_agent: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    
    # Timestamps
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Indexes for performance
    __table_args__ = (
        Index("idx_contact_submission_email", "email"),
        Index("idx_contact_submission_created_at", "created_at"),
    )


class CurrentPlan(Base):
    __tablename__ = "current_plans"

    id = Column(String, primary_key=True)                  # Unique ID for the plan
    plan: Mapped[PlanType] = mapped_column(SQLAlchemyEnum(PlanType), nullable=False)          # Enum: "credits", "subscription", "free"
    free_plan_credits = Column(Integer, default=100)         # Credits given in free plan
    credits_per_dollar = Column(Float, default=10)          # Conversion rate for paid credits
    subscription_price = Column(Float, default=20)        # Subscription price in USD
    subscription_credits = Column(Integer, default=500)      # Credits included in subscription
    price_id = Column(String, nullable=True)  # Stripe price ID
    product_id = Column(String, nullable=True)  # Stripe product ID
    description = Column(JSON, nullable=True) 
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class BlogStatus(str, Enum):
    DRAFT = "draft"
    PUBLISHED = "published"
    ARCHIVED = "archived"


class Blog(Base):
    __tablename__ = "blogs"

    id: Mapped[str] = mapped_column(
        String, primary_key=True, default=generate_uuid
    )

    # Author
    created_by: Mapped[str] = mapped_column(
        String, ForeignKey("users.id"), nullable=False, index=True
    )
    author_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, comment="Author's display name")

    # Core content
    title: Mapped[str] = mapped_column(String(255), nullable=False, index=True)

    # JSON structure:
    # {
    #   "heading": str,
    #   "subheading": str,
    #   "description": str,
    #   "image": str (url or s3 key),
    #   "sections": [
    #       {"heading": "...", "content": "...", "image": "..."}
    #   ]
    # }
    content: Mapped[Dict[str, Any]] = mapped_column(JSON, nullable=False)

    # Metadata
    status: Mapped[BlogStatus] = mapped_column(
        SQLAlchemyEnum(BlogStatus),
        default=BlogStatus.DRAFT,
        nullable=False,
        index=True
    )
    
    cover_image: Mapped[Optional[str]] = mapped_column(String(512), nullable=True, comment="URL or path to the blog's cover image")

    slug: Mapped[str] = mapped_column(
        String(255), unique=True, nullable=False, index=True
    )

    is_featured: Mapped[bool] = mapped_column(Boolean, default=False)

    view_count: Mapped[int] = mapped_column(Integer, default=0)

    # SEO (optional but very useful)
    seo_metadata: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    # example:
    # {
    #   "meta_title": "...",
    #   "meta_description": "...",
    #   "keywords": ["ai", "trading", "stocks"]
    # }

    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    # Relationships
    author = relationship("User", foreign_keys=[created_by])

    # Indexes
    __table_args__ = (
        Index("idx_blog_created_by", "created_by"),
        Index("idx_blog_status", "status"),
        Index("idx_blog_published_at", "published_at"),
    )
