import json
from typing import Optional, Dict, Any
from fastapi import HTTPException
import logging
from datetime import datetime
from ..utils.redis_client import get_redis_client

logger = logging.getLogger(__name__)


def set_recipe_state(
        recipe_id: str,
        state: Optional[str] = None,
        additional_data: Optional[Dict[str, Any]] = None,
        model: Optional[str] = None
) -> bool:
    """
    Set the state of a recipe in Redis with support for partial updates.

    Args:
        recipe_id: The ID of the recipe
        state: The state to set (e.g., 'starting', 'processing', 'completed', 'failed')
        additional_data: Optional additional data to store with the state
        model: Optional model name to update (preserves other state data)

    Behavior:
        - If only 'model' is provided: Updates model while preserving existing state and data
        - If 'state' and/or 'additional_data' are provided: Updates those while preserving existing model
        - If all parameters provided: Updates everything

    Returns:
        bool: True if the state was set successfully, False otherwise
    """
    try:
        redis_client = get_redis_client()

        # Get existing state data
        existing_state = get_recipe_state(recipe_id)

        # Initialize state data with defaults or existing values
        if existing_state:
            state_data = existing_state.copy()
        else:
            state_data = {
                'state': 'unknown',
                'timestamp': str(datetime.utcnow()),
                'model': None
            }

        # Update timestamp always
        state_data['timestamp'] = str(datetime.utcnow())

        # Update state if provided
        if state is not None:
            state_data['state'] = state

        # Update model if provided
        if model is not None:
            state_data['model'] = model

        # Merge additional_data if provided
        if additional_data is not None:
            state_data.update(additional_data)

        return redis_client.set(
            f"recipe:{recipe_id}:state",
            json.dumps(state_data),
            ex=86400  # 24 hours expiration
        )
    except Exception as e:
        logger.error(f"Error setting recipe state in Redis: {str(e)}", exc_info=True)
        return False


def get_recipe_state(recipe_id: str) -> Optional[Dict[str, Any]]:
    """
    Get the current state of a recipe from Redis.

    Args:
        recipe_id: The ID of the recipe

    Returns:
        Optional[Dict[str, Any]]: The state data if found, None otherwise
    """
    try:
        redis_client = get_redis_client()
        state_data = redis_client.get(f"recipe:{recipe_id}:state")
        if state_data:
            return json.loads(state_data)
        return None
    except Exception as e:
        logger.error(f"Error getting recipe state from Redis: {str(e)}", exc_info=True)
        return {"error": str(e)}


def delete_recipe_state(recipe_id: str) -> bool:
    """
    Delete the state of a recipe from Redis.

    Args:
        recipe_id: The ID of the recipe

    Returns:
        bool: True if the state was deleted successfully, False otherwise
    """
    try:
        redis_client = get_redis_client()
        return bool(redis_client.delete(f"recipe:{recipe_id}:state") > 0)
    except Exception as e:
        logger.error(f"Error deleting recipe state from Redis: {str(e)}", exc_info=True)
        return {"error": str(e)}