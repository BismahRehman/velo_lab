from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from datetime import datetime
from multiprocessing import Process
import asyncio
import signal
import os
import json
import psutil
import threading
from threading import Lock
import logging

from typing import Dict, Any, List, Set, Optional
from concurrent.futures import ProcessPoolExecutor
from ...database.db import get_session
from ...database.models import Recipe, RecipeExecutionLog, User, ActivityType
from ..schemas.recipe import APIResponseSchema
from ...core.auth.authentication import get_current_active_user
from ...main_tool.utils.logger import logger
from ...core.logging.dependencies import get_db_logger
from ...core.logging.database_logger import DatabaseLogger
from ...core.logging.error_codes import ErrorCode
from ...main_tool.new_utils.redis_utils import get_recipe_state, set_recipe_state
from ...services.posthog_service import posthog_service
from ...main_tool.utils.ecs_utils import ECSTaskManager

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

router = APIRouter()

# Global dictionary to track running processes for each recipe
RUNNING_PROCESSES: Dict[str, Any] = {}

PROCESS_LOCK = threading.Lock()
EXECUTION_FILE = "execution.json"
_file_lock = Lock()

# In stop_recipe.py
from enum import Enum
from dataclasses import dataclass
from typing import Dict, Optional, Any


class RecipeState(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    TERMINATED = "terminated"


@dataclass
class RecipeProcess:
    process: Process
    pid: int
    state: RecipeState = RecipeState.PENDING
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None


# Update the running processes dictionary
RUNNING_PROCESSES: Dict[str, RecipeProcess] = {}
# Track stop requests for each recipe
STOP_REQUESTS: Dict[str, bool] = {}


def register_recipe_process(recipe_id: str, process: Process) -> None:
    """Register a running recipe process"""
    with PROCESS_LOCK:
        RUNNING_PROCESSES[recipe_id] = RecipeProcess(
            process=process,
            pid=process.pid,
            state=RecipeState.RUNNING
        )
        # Initialize stop request flag
        STOP_REQUESTS[recipe_id] = False


def update_recipe_state(
        recipe_id: str,
        state: RecipeState,
        result: Optional[Dict[str, Any]] = None,
        error: Optional[str] = None
) -> None:
    """Update the state and result of a recipe process"""
    with PROCESS_LOCK:
        if recipe_id in RUNNING_PROCESSES:
            RUNNING_PROCESSES[recipe_id].state = state
            if result is not None:
                RUNNING_PROCESSES[recipe_id].result = result
            if error is not None:
                RUNNING_PROCESSES[recipe_id].error = error


def get_recipe_status(recipe_id: str) -> Optional[Dict[str, Any]]:
    """Get the status of a recipe process"""
    with PROCESS_LOCK:
        process_data = RUNNING_PROCESSES.get(recipe_id)
        if not process_data:
            return None

        return {
            "recipe_id": recipe_id,
            "state": process_data.state.value,
            "pid": process_data.pid,
            "result": process_data.result,
            "error": process_data.error,
            "alive": process_data.process.is_alive() if process_data.process else False
        }


def register_recipe_process(recipe_id: str, process):
    """Register a running recipe process along with its result queue"""
    with PROCESS_LOCK:
        RUNNING_PROCESSES[recipe_id] = {
            "process": process,
            "pid": process.pid,

        }


def unregister_recipe_process(recipe_id: str):
    """Unregister recipe process after completion or stop"""
    with PROCESS_LOCK:
        if recipe_id in RUNNING_PROCESSES:
            del RUNNING_PROCESSES[recipe_id]
        if recipe_id in STOP_REQUESTS:
            del STOP_REQUESTS[recipe_id]


def is_stop_requested(recipe_id: str) -> bool:
    """
    Check if a stop has been requested for the given recipe.
    
    Args:
        recipe_id: The ID of the recipe to check
        
    Returns:
        bool: True if a stop has been requested, False otherwise
    """
    with PROCESS_LOCK:
        return STOP_REQUESTS.get(recipe_id, False)


def clear_stop_request(recipe_id: str) -> None:
    """
    Clear the stop request flag for a recipe.
    
    Args:
        recipe_id: The ID of the recipe to clear the stop request for
    """
    with PROCESS_LOCK:
        if recipe_id in STOP_REQUESTS:
            STOP_REQUESTS[recipe_id] = False


def get_registered_process(recipe_id: str):
    """Retrieve the process and its result queue for a running recipe"""
    with PROCESS_LOCK:
        entry = RUNNING_PROCESSES.get(recipe_id)
        if entry:
            return entry["process"], entry["pid"]
        return None, None


def get_running_recipes() -> List[str]:
    """
    Get list of recipe IDs that currently have running processes
    """
    with PROCESS_LOCK:
        print("RUNNING_PROCESSES", RUNNING_PROCESSES)
        return list(RUNNING_PROCESSES.keys())

def kill_process_tree(pid: int):
    try:
        parent = psutil.Process(pid)
        for child in parent.children(recursive=True):
            try:
                child.kill()
            except Exception:
                pass
        parent.kill()
    except Exception:
        pass


@router.post("/api/v2/recipes/{recipe_id}/stop", status_code=200)
async def stop_recipe(
        recipe_id: str,
        request: Request,
        db: AsyncSession = Depends(get_session),
        current_user: User = Depends(get_current_active_user),
        db_logger: DatabaseLogger = Depends(get_db_logger),
):
    """
    Stop a running recipe process or ECS task.
    """
    # Check if this is an ECS task first
    is_ecs_task = False
    try:
        is_ecs_task = ECSTaskManager.stop_ecs_task(recipe_id)
    except Exception as e:
        logger.error(f"Error stopping ECS task for recipe {recipe_id}: {str(e)}")
        # Continue to check for local process even if ECS task stop fails
    
    # Set stop request flag for local processes
    with PROCESS_LOCK:
        STOP_REQUESTS[recipe_id] = True
    
    # Get the process and its PID for local processes
    process, pid = get_registered_process(recipe_id)

    # If neither ECS task nor local process is found
    if not is_ecs_task and (not process or not process.is_alive()):
        await db_logger.log_error(
            error_code=ErrorCode.PROCESS_NOT_FOUND.value,
            error_type="NotFoundError",
            error_message=f"No running process or ECS task found for recipe ID {recipe_id}",
            user_id=str(current_user.id),
            request=request,
            context={
                "recipe_id": recipe_id,
                "endpoint": f"/api/v2/recipes/{recipe_id}/stop",
                "operation": "stop_recipe",
            },
        )

        raise HTTPException(
            status_code=404,
            detail=f"No running process or ECS task found for recipe ID {recipe_id}"
        )

    try:
        # Only try to kill local process if it exists and is alive
        if process and process.is_alive():
            kill_process_tree(pid)
            # Force kill if still alive
            if process.is_alive():
                process.kill()
                process.join()

        # Clean up ECS task tracking if it was an ECS task
        if is_ecs_task:
            ECSTaskManager.cleanup_ecs_task(recipe_id)

        latest_execution = await db.execute(
            select(RecipeExecutionLog)
            .where(RecipeExecutionLog.recipe_id == recipe_id)
            .order_by(RecipeExecutionLog.started_at.desc())
            .limit(1)
        )
        execution_log = latest_execution.scalar_one_or_none()

        if execution_log:
            await db_logger.complete_recipe_execution(
                execution_log_id=execution_log.id,
                status="terminated",
                output_summary={
                    "status": "terminated",
                    "stopped_by": str(current_user.id),
                    "stopped_at": datetime.utcnow().isoformat(),
                    "message": "Recipe execution was manually stopped by user"
                }
            )

            set_recipe_state(
                recipe_id, 
                "stopped", 
                {"message": "Recipe execution was manually stopped by user", "timestamp": datetime.utcnow().isoformat()},
                model=""
                )
            await db.commit()

        # Track recipe stop in PostHog
        await posthog_service.track_recipe_stopped(
            email=str(current_user.email),
            recipe_id=recipe_id,
            user_id=str(current_user.id),
            endpoint=request.url.path if hasattr(request, 'url') else None,
            current_url=str(request.url) if hasattr(request, 'url') else None
        )

        return {
            "success": True,
            "message": f"Successfully stopped recipe {recipe_id}",
            "recipe_id": recipe_id
        }

    except Exception as e:
        await db_logger.log_error(
            error_code=ErrorCode.INTERNAL_SERVER_ERROR.value,
            error_type="InternalError",
            error_message=f"Error stopping process: {str(e)}",
            user_id=str(current_user.id),
            request=request,
            context={
                "recipe_id": recipe_id,
                "endpoint": f"/api/v2/recipes/{recipe_id}/stop",
                "operation": "stop_recipe",
            },
        )

        await db.commit()

        raise HTTPException(
            status_code=500,
            detail=f"Error stopping process: {str(e)}"
        )


@router.get("/api/v2/recipes/running", response_model=List[Dict[str, Any]])
async def list_running_recipes(
        request: Request,
        db: AsyncSession = Depends(get_session),
        current_user: User = Depends(get_current_active_user),
        db_logger: DatabaseLogger = Depends(get_db_logger),

):
    """
    List all currently running recipe processes for the current user.
    """
    try:
        # First get all recipe IDs created by the current user
        user_recipes = await db.execute(
            select(Recipe.id).where(Recipe.created_by == current_user.id)
        )
        user_recipe_ids = {str(recipe[0]) for recipe in user_recipes.all()}

        # Filter running recipes to only include those created by the current user
        running_recipes = []
        for recipe_id in get_running_recipes():
            # Only process recipes that belong to the current user
            if recipe_id not in user_recipe_ids:
                continue

            process, pid = get_registered_process(recipe_id)
            if process and process.is_alive():
                running_recipes.append({
                    "recipe_id": recipe_id,
                    "pid": pid,
                    "alive": process.is_alive()
                })

        return running_recipes
    except Exception as e:
        await db_logger.log_error(
            error_code=ErrorCode.INTERNAL_SERVER_ERROR.value,
            error_type="InternalError",
            error_message=f"Error fetching running recipes: {str(e)}",
            user_id=str(current_user.id),
            request=request,
            context={
                "recipe_id": recipe_id,
                "endpoint": f"/api/v2/recipes/running",
                "operation": "list_running_recipes",
            },
        )
        raise HTTPException(
            status_code=500,
            detail=f"Error listing running recipes: {str(e)}"
        )


@router.post("/api/v1/test-write")
async def test_write():
    """Writes a line to test.txt when called."""
    with open("test.txt", "a") as f:
        f.write(f"I am called at {datetime.now()}\n")
    return {"message": "File written successfully"}
