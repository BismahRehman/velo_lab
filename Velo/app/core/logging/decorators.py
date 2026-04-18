"""
Decorators for automatic logging and error handling.
Provides decorators to automatically log function execution, errors, and performance metrics.
"""

import asyncio
import functools
import time
import traceback
from typing import Callable, Optional

from fastapi import Request

from .database_logger import DatabaseLogger, ActivityType
from ...main_tool.utils.logger import logger


def log_function_execution(
    activity_type: ActivityType,
    description: Optional[str] = None,
    log_parameters: bool = True,
    log_result: bool = False,
    log_performance: bool = True,
):
    """
    Decorator to automatically log function execution with error handling.
    
    Args:
        activity_type: Type of activity being performed
        description: Custom description (defaults to function name)
        log_parameters: Whether to log function parameters
        log_result: Whether to log function result
        log_performance: Whether to log execution time
    """
    def decorator(func: Callable) -> Callable:
        @functools.wraps(func)
        async def async_wrapper(*args, **kwargs):
            # Extract database logger and request from dependencies if available
            db_logger = None
            request = None
            user_id = None
            
            # Try to find database logger in kwargs
            for key, value in kwargs.items():
                if isinstance(value, DatabaseLogger):
                    db_logger = value
                elif isinstance(value, Request):
                    request = value
                elif key == "current_user" and hasattr(value, "id"):
                    user_id = str(value.id)
            
            # Try to find in args
            for arg in args:
                if isinstance(arg, DatabaseLogger):
                    db_logger = arg
                elif isinstance(arg, Request):
                    request = arg
                elif hasattr(arg, "id"):  # User object
                    user_id = str(arg.id)
            
            start_time = time.time()
            func_description = description or f"Executing {func.__name__}"
            
            # Log function start
            if db_logger:
                try:
                    await db_logger.log_user_activity(
                        user_id=user_id,
                        activity_type=activity_type,
                        description=f"Started: {func_description}",
                        request=request,
                        log_metadata={
                            "function_name": func.__name__,
                            "parameters": {k: str(v) for k, v in kwargs.items()} if log_parameters else None,
                        },
                    )
                except Exception as e:
                    logger.warning(f"Failed to log function start: {str(e)}")
            
            try:
                # Execute the function
                result = await func(*args, **kwargs)
                
                # Calculate execution time
                execution_time = time.time() - start_time
                
                # Log successful completion
                if db_logger:
                    try:
                        await db_logger.log_user_activity(
                            user_id=user_id,
                            activity_type=activity_type,
                            description=f"Completed: {func_description}",
                            request=request,
                            execution_time=execution_time if log_performance else None,
                            log_metadata={
                                "function_name": func.__name__,
                                "execution_time": execution_time,
                                "result_type": type(result).__name__ if log_result else None,
                                "success": True,
                            },
                        )
                    except Exception as e:
                        logger.warning(f"Failed to log function completion: {str(e)}")
                
                return result
                
            except Exception as e:
                # Calculate execution time
                execution_time = time.time() - start_time
                
                # Log error
                if db_logger:
                    try:
                        await db_logger.log_error(
                            error_code=f"FUNCTION_ERROR_{func.__name__.upper()}",
                            error_type=type(e).__name__,
                            error_message=str(e),
                            user_id=user_id,
                            request=request,
                            exception=e,
                            context={
                                "function_name": func.__name__,
                                "execution_time": execution_time,
                                "parameters": {k: str(v) for k, v in kwargs.items()} if log_parameters else None,
                            },
                        )
                    except Exception as log_error:
                        logger.error(f"Failed to log function error: {str(log_error)}")
                
                # Re-raise the original exception
                raise
        
        @functools.wraps(func)
        def sync_wrapper(*args, **kwargs):
            # For synchronous functions, we can't use async logging
            # Just log to file logger
            start_time = time.time()
            func_description = description or f"Executing {func.__name__}"
            
            logger.info(f"Started: {func_description}", extra={
                "function_name": func.__name__,
                "activity_type": activity_type.value,
            })
            
            try:
                result = func(*args, **kwargs)
                execution_time = time.time() - start_time
                
                logger.info(f"Completed: {func_description}", extra={
                    "function_name": func.__name__,
                    "execution_time": execution_time,
                    "success": True,
                })
                
                return result
                
            except Exception as e:
                execution_time = time.time() - start_time
                
                logger.error(f"Failed: {func_description}", exc_info=True, extra={
                    "function_name": func.__name__,
                    "execution_time": execution_time,
                    "error": str(e),
                })
                
                raise
        
        # Return appropriate wrapper based on function type
        if asyncio.iscoroutinefunction(func):
            return async_wrapper
        else:
            return sync_wrapper
    
    return decorator


def log_recipe_execution(
    execution_type: str,
    description: Optional[str] = None,
):
    """
    Decorator specifically for recipe execution functions.
    Automatically logs recipe execution start, completion, and errors.
    
    Args:
        execution_type: Type of recipe execution ('training', 'backtest', 'prediction')
        description: Custom description
    """
    def decorator(func: Callable) -> Callable:
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            # Extract required parameters
            db_logger = None
            recipe_id = None
            user_id = None
            request = None
            
            # Find parameters in kwargs
            for key, value in kwargs.items():
                if isinstance(value, DatabaseLogger):
                    db_logger = value
                elif isinstance(value, Request):
                    request = value
                elif key == "recipe_id":
                    recipe_id = str(value)
                elif key == "current_user" and hasattr(value, "id"):
                    user_id = str(value.id)
            
            # Find parameters in args (assuming recipe_id is first arg after self)
            if len(args) > 0 and isinstance(args[0], str):
                recipe_id = str(args[0])
            
            execution_log_id = None
            
            # Start execution logging
            if db_logger and recipe_id and user_id:
                try:
                    execution_log_id = await db_logger.start_recipe_execution(
                        recipe_id=recipe_id,
                        user_id=user_id,
                        execution_type=execution_type,
                        input_parameters=kwargs if kwargs else None,
                        request=request,
                    )
                except Exception as e:
                    logger.warning(f"Failed to start recipe execution logging: {str(e)}")
            
            try:
                # Execute the function
                result = await func(*args, **kwargs)
                
                # Complete execution logging
                if db_logger and execution_log_id:
                    try:
                        await db_logger.complete_recipe_execution(
                            execution_log_id=execution_log_id,
                            status="completed",
                            output_summary={
                                "success": True,
                                "result_type": type(result).__name__,
                                "description": description or f"Recipe {execution_type} completed successfully",
                            },
                        )
                    except Exception as e:
                        logger.warning(f"Failed to complete recipe execution logging: {str(e)}")
                
                return result
                
            except Exception as e:
                # Log execution failure
                if db_logger and execution_log_id:
                    try:
                        await db_logger.complete_recipe_execution(
                            execution_log_id=execution_log_id,
                            status="failed",
                            error_details={
                                "error_type": type(e).__name__,
                                "error_message": str(e),
                                "stack_trace": traceback.format_exc(),
                            },
                        )
                        
                        # Also log as error
                        await db_logger.log_error(
                            error_code=f"RECIPE_EXECUTION_ERROR_{execution_type.upper()}",
                            error_type=type(e).__name__,
                            error_message=str(e),
                            user_id=user_id,
                            recipe_id=recipe_id,
                            execution_log_id=execution_log_id,
                            request=request,
                            exception=e,
                            context={
                                "execution_type": execution_type,
                                "function_name": func.__name__,
                            },
                        )
                    except Exception as log_error:
                        logger.error(f"Failed to log recipe execution error: {str(log_error)}")
                
                # Re-raise the original exception
                raise
        
        return wrapper
    
    return decorator


def log_api_endpoint(
    activity_type: ActivityType,
    description: Optional[str] = None,
):
    """
    Decorator for API endpoints to automatically log requests and responses.
    
    Args:
        activity_type: Type of activity
        description: Custom description
    """
    def decorator(func: Callable) -> Callable:
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            # Extract request and user information
            request = None
            user_id = None
            db_logger = None
            
            for key, value in kwargs.items():
                if isinstance(value, Request):
                    request = value
                elif isinstance(value, DatabaseLogger):
                    db_logger = value
                elif key == "current_user" and hasattr(value, "id"):
                    user_id = str(value.id)
            
            if request and request.method == "GET":
                # Skip logging for GET requests
                return await func(*args, **kwargs)
            
            start_time = time.time()
            endpoint_description = description or f"API endpoint: {func.__name__}"
            
            # Log request start
            if db_logger:
                try:
                    await db_logger.log_user_activity(
                        user_id=user_id,
                        activity_type=activity_type,
                        description=f"Request: {endpoint_description}",
                        request=request,
                        log_metadata={
                            "endpoint": func.__name__,
                            "parameters": {k: str(v) for k, v in kwargs.items()},
                        },
                    )
                except Exception as e:
                    logger.warning(f"Failed to log API request: {str(e)}")
            
            try:
                # Execute the endpoint
                result = await func(*args, **kwargs)
                
                execution_time = time.time() - start_time
                
                # Log successful response
                if db_logger:
                    try:
                        await db_logger.log_user_activity(
                            user_id=user_id,
                            activity_type=activity_type,
                            description=f"Response: {endpoint_description}",
                            request=request,
                            execution_time=execution_time,
                            status_code=200,  # Assuming success
                            log_metadata={
                                "endpoint": func.__name__,
                                "execution_time": execution_time,
                                "success": True,
                            },
                        )
                    except Exception as e:
                        logger.warning(f"Failed to log API response: {str(e)}")
                
                return result
                
            except Exception as e:
                execution_time = time.time() - start_time
                
                # Log error response
                if db_logger:
                    try:
                        await db_logger.log_error(
                            error_code=f"API_ERROR_{func.__name__.upper()}",
                            error_type=type(e).__name__,
                            error_message=str(e),
                            user_id=user_id,
                            request=request,
                            exception=e,
                            context={
                                "endpoint": func.__name__,
                                "execution_time": execution_time,
                                "parameters": {k: str(v) for k, v in kwargs.items()},
                            },
                        )
                    except Exception as log_error:
                        logger.error(f"Failed to log API error: {str(log_error)}")
                
                # Re-raise the original exception
                raise
        
        return wrapper
    
    return decorator


# Import asyncio for coroutine detection
import asyncio
