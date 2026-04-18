from fastapi import APIRouter, Depends, Request, HTTPException, WebSocket
from fastapi import WebSocketDisconnect
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool
import asyncio
import json
from sqlalchemy.ext.asyncio import AsyncEngine
from ...database.db import get_session, async_engine
from ...database.models import Recipe, User
from ...core.auth.authentication import get_current_active_user, get_current_user
from ...core.logging.dependencies import get_db_logger
from ...core.logging.database_logger import DatabaseLogger
from ...core.logging.error_codes import ErrorCode
from ...main_tool.utils.logger import logger
from ...main_tool.new_utils.redis_utils import get_recipe_state, set_recipe_state  # same helper you already have

router = APIRouter()

@router.get("/api/v1/recipe_state/stream/{recipe_id}/{token}")
async def stream_recipe_state(
    recipe_id: str,
    token: str,
    request: Request,
    db: AsyncSession = Depends(get_session),
    db_logger: DatabaseLogger = Depends(get_db_logger),
):
    """
    Stream live state updates of a recipe via Server-Sent Events (SSE).
    Closes automatically when recipe completes or fails.
    """
    try:
        try:
            user = await get_current_user(token, db)
            if user:
                current_user = await get_current_active_user(user)
        except Exception as e:
            print(f"Error getting user info: {str(e)}")
            raise HTTPException(
                status_code=401,
                detail="Invalid token"
            )
        # Verify recipe ownership
        recipe = await db.execute(
            select(Recipe).where(
                Recipe.id == recipe_id,
                Recipe.created_by == current_user.id
            )
        )
        recipe = recipe.scalar_one_or_none()

        if not recipe:
            raise HTTPException(
                status_code=404,
                detail=f"Recipe {recipe_id} not found or access denied"
            )


        # Define generator for SSE stream
        async def event_generator():
            last_state = None
            while True:
                # Check if client disconnected
                if await request.is_disconnected():
                    break

                # Fetch current state from Redis (non-blocking)
                state = await run_in_threadpool(get_recipe_state, recipe_id)
                if not state:
                    yield f"data: {json.dumps({'state': 'unknown'})}\n\n"
                    await asyncio.sleep(3)
                    continue

                current_state = state.get("state", "unknown")
                payload = {
                    "recipe_id": recipe_id,
                    "recipe_name": recipe.name,
                    "state": current_state,
                    "timestamp": state.get("timestamp"),
                    "data": {k: v for k, v in state.items() if k not in ["state", "timestamp"]}
                }

                # Only send if changed

                yield f"data: {json.dumps(payload)}\n\n"
                await asyncio.sleep(0)
                last_state = current_state

                # Stop streaming when recipe completes or fails
                if current_state in ("completed", "failed", "stopped"):
                    break

                await asyncio.sleep(3)  # Adjust update frequency as needed

        headers = {
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "Content-Type": "text/event-stream",
            "Transfer-Encoding": "chunked",
        }

        return StreamingResponse(event_generator(), headers=headers, media_type="text/event-stream")


    except Exception as e:
        # Handle errors gracefully
        await db_logger.log_error(
            error_code=ErrorCode.INTERNAL_SERVER_ERROR.value,
            error_type="InternalError",
            error_message=f"Error streaming recipe state: {str(e)}",
            user_id=str(current_user.id),
            request=request,
            context={
                "recipe_id": recipe_id,
                "endpoint": f"/api/v1/recipe_state/stream/{recipe_id}/{token}",
                "operation": "recipe_state_stream",
            },
        )
        raise HTTPException(status_code=500, detail=f"Error streaming recipe state: {str(e)}")



@router.get("/api/v1/recipe_state/{recipe_id}")
async def get_recipe_state_endpoint(
    recipe_id: str,
    request: Request,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
    db_logger: DatabaseLogger = Depends(get_db_logger),
):
    """
    Get the current state of a recipe from Redis.
    
    Args:
        recipe_id: The ID of the recipe to get state for
        
    Returns:
        dict: The recipe state with timestamp and status information
        
    Raises:
        HTTPException: 404 if recipe not found or not owned by user
    """
    try:
        # First verify the recipe exists and belongs to the current user
        recipe = await db.execute(
            select(Recipe).where(
                Recipe.id == recipe_id,
                Recipe.created_by == current_user.id
            )
        )
        recipe = recipe.scalar_one_or_none()
        
        if not recipe:
            raise HTTPException(
                status_code=404,
                detail=f"Recipe {recipe_id} not found or access denied"
            )
            
        # Get the state from Redis
        state = await run_in_threadpool(get_recipe_state, recipe_id)
        if not state:
            raise HTTPException(
                status_code=404,
                detail=f"No state information available for recipe {recipe_id}"
            )
            
        return {
            "status": "success",
            "recipe_id": recipe_id,
            "recipe_name": recipe.name,
            "state": state.get("state", "unknown"),
            "timestamp": state.get("timestamp"),
            "data": {k: v for k, v in state.items() if k not in ["state", "timestamp"]}
        }
    except Exception as e:
        logger.error(
            f"Error getting state for recipe {recipe_id}",
            exc_info=True,
            extra={"recipe_id": recipe_id, "error": str(e)}
        )

        await db_logger.log_error(
        error_code=ErrorCode.INTERNAL_SERVER_ERROR.value,
        error_type="InternalError",
        error_message=f"Error getting state of recipe: {str(e)}",
        user_id=str(current_user.id),
        request=request,
        context={
            "recipe_id": recipe_id,
            "endpoint": f"/api/v2/recipe_state/{recipe_id}",
            "operation": "recipe_state",
        },
    )
        raise HTTPException(
            status_code=500,
            detail=f"Error getting recipe state: {str(e)}"
        )



@router.websocket("/api/v1/recipe_state/ws/{recipe_id}/{token}")
async def websocket_recipe_state(
    websocket: WebSocket,
    recipe_id: str,
    token: str,
    db: AsyncSession = Depends(get_session),
    db_logger: DatabaseLogger = Depends(get_db_logger),
):
    """
    Stream live state updates of a recipe via WebSocket.
    Closes automatically when recipe completes or fails.
    """
    await websocket.accept()
    current_user = None

    try:
        # Authenticate user
        try:
            user = await get_current_user(token, db)
            if user:
                current_user = await get_current_active_user(user)
        except Exception as e:
            await websocket.send_json({"error": "Invalid token"})
            await websocket.close(code=4401)
            return

        # Verify recipe ownership
        recipe = await db.execute(
            select(Recipe).where(
                Recipe.id == recipe_id,
                Recipe.created_by == current_user.id
            )
        )
        recipe = recipe.scalar_one_or_none()
        await db.close()

        if not recipe:
            await websocket.send_json({
                "error": f"Recipe {recipe_id} not found or access denied"
            })
            await websocket.close(code=4404)
            return

        # Start streaming updates
        last_state = None
        while True:
            try:
                # Fetch current state from Redis
                state = await run_in_threadpool(get_recipe_state, recipe_id)
                if not state:
                    await websocket.send_json({"state": "unknown"})
                    await asyncio.sleep(3)
                    continue

                current_state = state.get("state", "unknown")
                payload = {
                    "recipe_id": recipe_id,
                    "recipe_name": recipe.name,
                    "state": current_state,
                    "timestamp": state.get("timestamp"),
                    "data": {k: v for k, v in state.items() if k not in ["state", "timestamp"]},
                }

                await websocket.send_json(payload)
                last_state = current_state

                # Stop when recipe completes or fails
                if current_state in ("completed", "failed", "stopped"):
                    set_recipe_state(recipe_id, state="closed")
                    break

                await asyncio.sleep(3)

            except WebSocketDisconnect:
                set_recipe_state(recipe_id, state="closed")
                print(f"Client disconnected from recipe {recipe_id}")
                
                break
            except Exception as e:
                set_recipe_state(recipe_id, state="closed")
                print(f"Error in websocket stream: {e}")
                await websocket.send_json({"error": str(e)})
                break

    except Exception as e:
        if current_user:
            await db_logger.log_error(
                error_code=ErrorCode.INTERNAL_SERVER_ERROR.value,
                error_type="InternalError",
                error_message=f"Error streaming recipe state: {str(e)}",
                user_id=str(current_user.id),
                request=None,
                context={
                    "recipe_id": recipe_id,
                    "endpoint": f"/api/v1/recipe_state/ws/{recipe_id}/{token}",
                    "operation": "recipe_state_stream_ws",
                },
            )
        await websocket.send_json({"error": f"Internal server error: {str(e)}"})
        if websocket.client_state.value == 1:  # CONNECTED
            await websocket.close(code=1011)

    finally:
        if db:
            await db.close()
        set_recipe_state(recipe_id, state="closed")
        # Make sure you only close if it's still open
        if websocket.client_state.value == 1:  # CONNECTED
            await websocket.close(code=1011)


@router.post("/api/v1/close_all_sessions")
async def close_all_db_sessions():
    """
    Force close all active database connections in the pool.
    Use only for maintenance or recovery from pool exhaustion.
    """
    try:
        # Dispose of all current connections
        await async_engine.dispose()

        return {
            "status": "success",
            "message": "All database sessions and connections have been closed and pool reset.",
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}

