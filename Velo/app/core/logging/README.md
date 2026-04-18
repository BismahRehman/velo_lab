# Comprehensive Database Logging System

This module provides a robust, scalable database logging system for the FastAPI application, designed to capture user activities, recipe executions, errors, and system events with full observability and traceability.

## Features

- **User Activity Logging**: Track all user actions with timestamps, IP addresses, and metadata
- **Recipe Execution Logging**: Monitor recipe training, backtesting, and prediction workflows
- **Error Tracking**: Comprehensive error logging with stack traces, context, and resolution tracking
- **System Event Logging**: Monitor system performance, resource usage, and component health
- **Async Operations**: All logging operations are asynchronous for optimal performance
- **Dependency Injection**: Seamless integration with FastAPI's dependency injection system
- **Decorators**: Automatic logging for functions and API endpoints
- **Context Management**: Safe database session handling with automatic rollback on errors

## Architecture

### Database Models

The logging system uses four main database tables:

1. **`user_activity_logs`**: User actions and API requests
2. **`recipe_execution_logs`**: Recipe training and execution workflows
3. **`error_logs`**: Application errors and exceptions
4. **`system_logs`**: System-level events and metrics

### Core Components

- **`DatabaseLogger`**: Main logging service class
- **`ErrorCode`**: Standardized error codes with severity mapping
- **Decorators**: Automatic logging decorators for functions and endpoints
- **Dependencies**: FastAPI dependency injection for database logger

## Quick Start

### 1. Basic Usage

```python
from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession
from ...core.logging.dependencies import get_db_logger
from ...core.logging.database_logger import DatabaseLogger
from ...database.models import ActivityType

async def my_endpoint(
    request: Request,
    db_logger: DatabaseLogger = Depends(get_db_logger),
):
    # Log user activity
    await db_logger.log_user_activity(
        user_id="user_123",
        activity_type=ActivityType.RECIPE_CREATE,
        description="User created a new recipe",
        request=request,
    )
```

### 2. Recipe Execution Logging

```python
async def train_recipe(
    recipe_id: str,
    user_id: str,
    db_logger: DatabaseLogger,
    request: Request,
):
    # Start execution logging
    execution_log_id = await db_logger.start_recipe_execution(
        recipe_id=recipe_id,
        user_id=user_id,
        execution_type="training",
        input_parameters={"model_type": "LSTM"},
        request=request,
    )

    try:
        # Your training logic here
        result = await train_model()
        
        # Complete successfully
        await db_logger.complete_recipe_execution(
            execution_log_id=execution_log_id,
            status="completed",
            output_summary={"accuracy": 0.85},
        )
        
    except Exception as e:
        # Log error and mark as failed
        await db_logger.log_error(
            error_code=ErrorCode.MODEL_TRAINING_FAILED.value,
            error_type=type(e).__name__,
            error_message=str(e),
            user_id=user_id,
            recipe_id=recipe_id,
            execution_log_id=execution_log_id,
            request=request,
            exception=e,
        )
        
        await db_logger.complete_recipe_execution(
            execution_log_id=execution_log_id,
            status="failed",
            error_details={"error_type": type(e).__name__},
        )
        raise
```

### 3. Using Decorators

```python
from ...core.logging.decorators import log_recipe_execution, log_api_endpoint

@log_recipe_execution(execution_type="training")
async def train_model(recipe_id: str, db_logger: DatabaseLogger, current_user: User):
    # Decorator automatically handles execution logging
    # Your training logic here
    pass

@log_api_endpoint(ActivityType.RECIPE_CREATE)
async def create_recipe(recipe_data: dict, db_logger: DatabaseLogger, current_user: User):
    # Decorator automatically handles request/response logging
    # Your API logic here
    pass
```

## API Reference

### DatabaseLogger Class

#### User Activity Logging

```python
async def log_user_activity(
    self,
    user_id: Optional[str],
    activity_type: ActivityType,
    description: str,
    request: Optional[Request] = None,
    status_code: Optional[int] = None,
    execution_time: Optional[float] = None,
    log_metadata: Optional[Dict[str, Any]] = None,
) -> str
```

#### Recipe Execution Logging

```python
async def start_recipe_execution(
    self,
    recipe_id: str,
    user_id: str,
    execution_type: str,
    input_parameters: Optional[Dict[str, Any]] = None,
    request: Optional[Request] = None,
) -> str

async def complete_recipe_execution(
    self,
    execution_log_id: str,
    status: str = "completed",
    output_summary: Optional[Dict[str, Any]] = None,
    resource_usage: Optional[Dict[str, Any]] = None,
) -> None
```

#### Error Logging

```python
async def log_error(
    self,
    error_code: str,
    error_type: str,
    error_message: str,
    user_id: Optional[str] = None,
    recipe_id: Optional[str] = None,
    execution_log_id: Optional[str] = None,
    severity: LogLevel = LogLevel.ERROR,
    context: Optional[Dict[str, Any]] = None,
    request: Optional[Request] = None,
    exception: Optional[Exception] = None,
) -> str
```

#### System Event Logging

```python
async def log_system_event(
    self,
    component: str,
    message: str,
    log_level: LogLevel = LogLevel.INFO,
    details: Optional[Dict[str, Any]] = None,
    metrics: Optional[Dict[str, Any]] = None,
) -> str
```

### Error Codes

The system includes standardized error codes with severity mapping:

```python
from ...core.logging.error_codes import ErrorCode, get_error_severity

# Authentication errors
ErrorCode.AUTH_INVALID_CREDENTIALS
ErrorCode.AUTH_TOKEN_EXPIRED

# Recipe errors
ErrorCode.RECIPE_NOT_FOUND
ErrorCode.RECIPE_VALIDATION_FAILED

# Execution errors
ErrorCode.MODEL_TRAINING_FAILED
ErrorCode.BACKTEST_EXECUTION_FAILED

# Database errors
ErrorCode.DATABASE_CONNECTION_FAILED
ErrorCode.DATABASE_QUERY_FAILED

# Get severity level
severity = get_error_severity(ErrorCode.MODEL_TRAINING_FAILED)
```

### Decorators

#### Function Execution Logging

```python
from ...core.logging.decorators import log_function_execution

@log_function_execution(
    activity_type=ActivityType.RECIPE_EXECUTE,
    description="Train ML model",
    log_parameters=True,
    log_performance=True,
)
async def train_model(parameters: dict, db_logger: DatabaseLogger):
    # Automatic logging of function start, completion, and errors
    pass
```

#### Recipe Execution Logging

```python
from ...core.logging.decorators import log_recipe_execution

@log_recipe_execution(execution_type="training")
async def train_recipe(recipe_id: str, db_logger: DatabaseLogger, current_user: User):
    # Automatic execution logging with start/completion tracking
    pass
```

#### API Endpoint Logging

```python
from ...core.logging.decorators import log_api_endpoint

@log_api_endpoint(ActivityType.RECIPE_CREATE)
async def create_recipe(recipe_data: dict, db_logger: DatabaseLogger, current_user: User):
    # Automatic request/response logging
    pass
```

## Database Schema

### User Activity Logs

```sql
CREATE TABLE user_activity_logs (
    id VARCHAR PRIMARY KEY,
    user_id VARCHAR REFERENCES users(id),
    activity_type activitytype NOT NULL,
    description TEXT NOT NULL,
    ip_address VARCHAR,
    user_agent TEXT,
    request_id VARCHAR,
    endpoint VARCHAR,
    method VARCHAR,
    status_code INTEGER,
    execution_time FLOAT,
    log_metadata JSON,
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);
```

### Recipe Execution Logs

```sql
CREATE TABLE recipe_execution_logs (
    id VARCHAR PRIMARY KEY,
    recipe_id VARCHAR REFERENCES recipes(id) NOT NULL,
    user_id VARCHAR REFERENCES users(id) NOT NULL,
    execution_type VARCHAR NOT NULL,
    status VARCHAR NOT NULL,
    started_at TIMESTAMP NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMP,
    total_runtime FLOAT,
    input_parameters JSON,
    output_summary JSON,
    error_details JSON,
    resource_usage JSON,
    request_id VARCHAR,
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);
```

### Error Logs

```sql
CREATE TABLE error_logs (
    id VARCHAR PRIMARY KEY,
    user_id VARCHAR REFERENCES users(id),
    recipe_id VARCHAR REFERENCES recipes(id),
    execution_log_id VARCHAR REFERENCES recipe_execution_logs(id),
    error_code VARCHAR NOT NULL,
    error_type VARCHAR NOT NULL,
    error_message TEXT NOT NULL,
    stack_trace TEXT,
    severity loglevel NOT NULL DEFAULT 'error',
    context JSON,
    request_id VARCHAR,
    endpoint VARCHAR,
    method VARCHAR,
    ip_address VARCHAR,
    user_agent TEXT,
    resolved BOOLEAN NOT NULL DEFAULT FALSE,
    resolved_at TIMESTAMP,
    resolved_by VARCHAR REFERENCES users(id),
    resolution_notes TEXT,
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);
```

### System Logs

```sql
CREATE TABLE system_logs (
    id VARCHAR PRIMARY KEY,
    log_level loglevel NOT NULL,
    component VARCHAR NOT NULL,
    message TEXT NOT NULL,
    details JSON,
    metrics JSON,
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);
```

## Performance Considerations

### Indexing

The system includes comprehensive indexing for optimal query performance:

- User activity logs: `user_id`, `activity_type`, `created_at`, `request_id`
- Recipe execution logs: `recipe_id`, `user_id`, `status`, `execution_type`, `started_at`
- Error logs: `user_id`, `recipe_id`, `error_code`, `severity`, `created_at`, `resolved`, `request_id`
- System logs: `log_level`, `component`, `created_at`

### Async Operations

All logging operations are asynchronous and designed to minimize impact on application performance:

```python
# Non-blocking logging
await db_logger.log_user_activity(...)

# Batch operations for multiple logs
for activity in activities:
    await db_logger.log_user_activity(...)
```

### Transaction Safety

The logging system is designed to be transaction-safe:

- Failed logging operations don't affect main application logic
- Database rollbacks are handled automatically
- Context managers ensure proper session cleanup

## Monitoring and Alerting

### Error Monitoring

```python
# Get unresolved errors
unresolved_errors = await db_logger.get_error_logs(
    resolved=False,
    severity=LogLevel.CRITICAL,
    limit=100
)

# Monitor error trends
recent_errors = await db_logger.get_error_logs(
    start_date=datetime.utcnow() - timedelta(hours=24),
    limit=1000
)
```

### Performance Monitoring

```python
# Monitor execution times
execution_logs = await db_logger.get_recipe_execution_logs(
    status="completed",
    limit=100
)

# Calculate average execution time
avg_time = sum(log.total_runtime for log in execution_logs) / len(execution_logs)
```

### User Activity Monitoring

```python
# Track user engagement
user_activities = await db_logger.get_user_activity_logs(
    user_id="user_123",
    activity_type=ActivityType.RECIPE_CREATE,
    limit=50
)
```

## Best Practices

### 1. Error Handling

Always wrap logging operations in try-catch blocks to prevent logging failures from affecting main application logic:

```python
try:
    await db_logger.log_user_activity(...)
except Exception as e:
    # Log to file logger as fallback
    logger.error(f"Failed to log user activity: {str(e)}")
```

### 2. Context Information

Provide rich context information for better debugging:

```python
await db_logger.log_error(
    error_code=ErrorCode.MODEL_TRAINING_FAILED.value,
    error_type=type(e).__name__,
    error_message=str(e),
    context={
        "function": "train_model",
        "parameters": model_params,
        "data_shape": data.shape,
        "model_type": "LSTM",
    },
    exception=e,
)
```

### 3. Performance Monitoring

Log performance metrics for system monitoring:

```python
await db_logger.complete_recipe_execution(
    execution_log_id=execution_log_id,
    status="completed",
    resource_usage={
        "cpu_usage": psutil.cpu_percent(),
        "memory_usage": psutil.virtual_memory().percent,
        "execution_time": execution_time,
    },
)
```

### 4. Error Resolution

Implement error resolution workflows:

```python
# Resolve errors when fixed
await db_logger.resolve_error(
    error_log_id=error_log_id,
    resolved_by=current_user.id,
    resolution_notes="Fixed parameter validation logic",
)
```

## Migration

To apply the logging system to your database:

```bash
# Run the migration
alembic upgrade head

# Verify tables were created
psql -d your_database -c "\dt" | grep -E "(user_activity_logs|recipe_execution_logs|error_logs|system_logs)"
```

## Integration Examples

See `examples.py` for comprehensive integration examples including:

- Basic user activity logging
- Complete recipe execution workflows
- Error handling and resolution
- Decorator usage
- API endpoint integration
- System monitoring
- Batch operations
- Context manager usage

## Troubleshooting

### Common Issues

1. **Migration Errors**: Ensure all dependencies are installed and database is accessible
2. **Performance Issues**: Check database indexes and consider log retention policies
3. **Memory Usage**: Monitor log table sizes and implement cleanup procedures
4. **Async Issues**: Ensure proper async/await usage in all logging calls

### Debug Mode

Enable debug logging to troubleshoot issues:

```python
import logging
logging.getLogger("velo.core.logging").setLevel(logging.DEBUG)
```

## Contributing

When adding new logging features:

1. Update error codes in `error_codes.py`
2. Add new activity types to `ActivityType` enum
3. Update database models if needed
4. Add comprehensive tests
5. Update documentation

## License

This logging system is part of the Velo application and follows the same licensing terms.
