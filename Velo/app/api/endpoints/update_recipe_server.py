import re
from fastapi import APIRouter, Depends, Request, HTTPException
from starlette.requests import Request as StarletteRequest
from starlette.datastructures import URL
import time
import asyncio
from starlette.datastructures import Headers
from sqlalchemy.ext.asyncio import AsyncSession
from multiprocessing import Process, Queue
import json
from sqlalchemy import select
from ...database.db import get_session
from ...database.models import (
    Recipe,
    User
)
from .stop_recipe import (
    register_recipe_process,
    unregister_recipe_process,
    is_stop_requested,
    clear_stop_request,
)
from ...core.logging.dependencies import get_db_logger
from ...core.logging.database_logger import DatabaseLogger
from ...core.logging.error_codes import ErrorCode
from datetime import datetime

from typing import Dict, Any, List
from .update_recipe import update_recipe
from ...main_tool.new_utils.exceptions import create_error_response
from ...core.auth.authentication import get_current_active_user, get_current_user
from ...main_tool.utils.logger import logger
from ...services.posthog_service import posthog_service
from ...services.credit_service import CreditService
from ...main_tool.utils.run_ecs_task import run_ecs_task
from ...main_tool.utils.ecs_utils import ECSTaskManager
from ...main_tool.new_utils.redis_utils import set_recipe_state

router = APIRouter()


async def get_db_session():
    session = get_session()
    try:
        yield await session.__anext__()
    finally:
        await session.aclose()


def run_recipe_with_queue(recipe_id, payload, request_info, q):
    from ...core.logging.dependencies import get_db_logger
    from ...main_tool.new_utils.exceptions import create_error_response
    from ...core.auth.authentication import get_current_user, get_current_active_user

    class BackgroundUser:
        """A simplified user class for background processes"""

        def __init__(self, user_data):
            self.id = user_data.get('id')
            self.username = user_data.get('username')
            self.email = user_data.get('email')
            self.is_active = user_data.get('is_active', True)
            self.role = user_data.get('role')

    async def get_user_info(db, token):
        """Helper function to get user info in an async context"""
        try:
            user = await get_current_user(token, db)
            if user:
                active_user = await get_current_active_user(user)
                return {
                    'id': str(active_user.id),
                    'username': active_user.username,
                    'email': active_user.email,
                    'is_active': active_user.is_active,
                    'role': active_user.role
                }
        except Exception as e:
            print(f"Error getting user info: {str(e)}")
        return None

    async def async_wrapper():
        import asyncio
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        try:
            # Get a new database session
            session_gen = get_session()
            db = await session_gen.__anext__()
            try:
                # Get the logger instance
                db_logger = await get_db_logger(db=db)

                # Get user info
                token = request_info.get("token")
                user_data = await get_user_info(db, token) if token else None

                # Create a simple user object
                current_user = BackgroundUser(user_data) if user_data else None

                if not current_user:
                    raise Exception("Could not authenticate user in background process")

                # Call the async function with proper dependencies
                result = await update_recipe(
                    recipe_id=recipe_id,
                    payload=payload,
                    request=request_info,  # Pass the dict as is
                    db=db,
                    db_logger=db_logger,
                    current_user=current_user
                )
                q.put(result)
                return result
            except Exception as e:
                if db:
                    await db.rollback()
                q.put(e)
                raise e
            finally:
                if db:
                    await db.close()
                    await session_gen.aclose()
        except Exception as e:
            print(f"Error in async_wrapper: {str(e)}")
            raise

    # Run the async wrapper
    try:
        import asyncio
        return asyncio.run(async_wrapper())
    except Exception as e:
        print(f"Error running recipe: {str(e)}")
        raise



@router.patch("/api/v2/recipes/{recipe_id}")
async def update_recipe_start(
        recipe_id: str,
        payload: Dict[str, Any],
        request: Request,
        db: AsyncSession = Depends(get_session),
        current_user: User = Depends(get_current_active_user),
        db_logger: DatabaseLogger = Depends(get_db_logger),
):
    try:
        set_recipe_state(
            recipe_id,
            "starting",
            {"message": "Initializing recipe execution", "timestamp": datetime.utcnow().isoformat(), "progress":"0%"},
            model="",
            
        )

        estimated_minutes = await CreditService.estimate_recipe_execution_time(
            payload=payload,
            recipe_id=recipe_id,
            db=db
        )
        required_credits = await CreditService.calculate_required_credits(estimated_minutes)

        if required_credits <= 10:
            result = await new_update_recipe_start(
                recipe_id=recipe_id,
                payload=payload,
                request=request,
                db=db,
                current_user=current_user,
                db_logger=db_logger,
            )
            return result
        else:
            # Extract bearer token so it can be passed as a simple string env var
            auth_header = request.headers.get("Authorization")
            token = None
            if auth_header and auth_header.startswith("Bearer "):
                token = auth_header.split(" ")[1]

            # Serialize payload and a minimal request representation – env vars must be strings
            payload_str = json.dumps(payload)
            request_info = {
                "client_host": request.client.host if request.client else None,
                "headers": dict(request.headers),
                "method": request.method,
                "url": str(request.url),
                "token": token,
            }
            request_info_str = json.dumps(request_info)
            logger.info(f"Token: {token}")
            
            # Get the appropriate ECS task definition based on required credits and split type
            split_type = payload.get("split_type", "walkforward")
            task_definition, cluster_name = ECSTaskManager.get_ecs_task_definition(required_credits, split_type)
            
            # If no task definition (credits <= 10), run locally
            if not task_definition:
                # This is a simplified version - you might want to implement local execution logic here
                raise HTTPException(
                    status_code=400,
                    detail="Local execution not implemented for update_recipe_start"
                )
            
            # Default values for subnets and security groups
            subnets = ['subnet-0541c80dad77b2022']
            security_groups = ['sg-00cf460d58bdd7d55']
            container_name = f"velolab-compute-{cluster_name.split('-')[-1].upper()}-container"
            
            run_ecs_task(
                cluster=cluster_name,
                task_definition=task_definition,
                region_name='us-east-1',
                subnets=subnets,
                security_groups=security_groups,
                container_name=container_name,
                recipe_id=recipe_id,
                environment_variables={
                    "PAYLOAD": payload_str,
                    "AUTH_TOKEN": token or "",
                    "REQUEST_INFO": request_info_str,
                    "RUN_TYPE": "update",
                    "RECIPE_ID": recipe_id,
                }
            )
            return {
                "message": "Recipe started successfully on ecs",
                "recipe_id": recipe_id,
                "credits": required_credits,
            }

    
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Error running recipe: {str(e)}"
        )
    finally:
        if db: 
            await db.close()



async def new_update_recipe_start(
        recipe_id: str,
        payload: Dict[str, Any],
        request: Request,
        db: AsyncSession = Depends(get_session),
        current_user: User = Depends(get_current_active_user),
        db_logger: DatabaseLogger = Depends(get_db_logger),
):
    try:
        db_logger = await get_db_logger(db=db)
        auth_header = request.headers.get("Authorization")
        token = None
        if auth_header and auth_header.startswith("Bearer "):
            token = auth_header.split(" ")[1]

        request_info = {
            "client_host": request.client.host if request.client else None,
            "headers": dict(request.headers),
            "method": request.method,
            "url": str(request.url),
            "token": token
        }

        q = Queue()
        # Create background process
        # Set initial state
        set_recipe_state(
            recipe_id,
            "starting",
            {"message": "Initializing recipe execution", "timestamp": datetime.utcnow().isoformat(), "progress":"0%"},
            model=""
        )

        process = Process(target=run_recipe_with_queue, args=(recipe_id, payload, request_info, q))
        process.start()

        register_recipe_process(recipe_id, process)

        await asyncio.sleep(0.5)
        result = await wait_for_queue(q, recipe_id=recipe_id, timeout=3000)

        if result:
            unregister_recipe_process(recipe_id)
            return result
        else:
            return {"status": "running", "message": "Recipe is running in background"}
    except Exception as e:
        await db.rollback()
        await db_logger.log_error(
            error_code=ErrorCode.INTERNAL_SERVER_ERROR.value,
            error_type="InternalError",
            error_message=f"Error running recipe: {str(e)}",
            user_id=str(current_user.id),
            request=request,
            context={
                "recipe_id": recipe_id,
                "endpoint": "/api/v2/recipes_run",
                "operation": "run_recipe_start",
            },
        )
        await db.commit()
        raise HTTPException(
            status_code=500,
            detail=f"Error running recipe: {str(e)}"
        )

async def wait_for_queue(q, recipe_id: str, timeout: float = 300.0):
    """
    Non-blocking wait for process result with support for stop requests.
    
    Args:
        q: The queue to wait on
        recipe_id: ID of the recipe being processed
        timeout: Maximum time to wait in seconds (default: 300s = 5 minutes)
    
    Returns:
        The result from the queue if available, or None if timed out or stopped
    """
    start_time = asyncio.get_event_loop().time()
    check_interval = 0.5  # Check for stop requests every 500ms
    
    while True:
        # Check if stop was requested
        if is_stop_requested(recipe_id):
            clear_stop_request(recipe_id)
            return {"status": "stopped", "message": "Recipe execution was stopped by user"}
            
        # Check if we've exceeded the timeout
        elapsed = asyncio.get_event_loop().time() - start_time
        if elapsed >= timeout:
            return {"status": "timeout", "message": "Recipe execution timed out"}
            
        # Try to get a result without blocking
        try:
            result = q.get_nowait()
            return result
        except:
            # No result yet, wait for a bit before checking again
            await asyncio.sleep(min(check_interval, timeout - elapsed))
