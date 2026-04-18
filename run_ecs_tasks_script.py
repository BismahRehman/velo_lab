import os
import json
import asyncio
from fastapi import FastAPI
from Velo.app.database.db import get_session
from Velo.app.core.logging.dependencies import get_db_logger
from Velo.app.core.auth.authentication import get_current_user, get_current_active_user
from Velo.app.api.endpoints.start_recipe import new_run_recipe_start
from Velo.app.api.endpoints.update_recipe_server import new_update_recipe_start


async def main() -> None:
    """
    Entry point for the ECS task container.

    - Reads PAYLOAD, AUTH_TOKEN and REQUEST_INFO from environment variables
    - Opens its own DB session
    - Builds db_logger and current_user from the token
    - Calls run_recipe directly
    """

    payload_env = os.getenv("PAYLOAD") or os.getenv("payload")
    auth_token = os.getenv("AUTH_TOKEN") or os.getenv("auth_token")
    request_info_env = os.getenv("REQUEST_INFO") or os.getenv("request_info")
    run_type = os.getenv("RUN_TYPE") or os.getenv("run_type")
    recipe_id = os.getenv("RECIPE_ID") or os.getenv("recipe_id")
    
    

    if not payload_env:
        raise RuntimeError("PAYLOAD environment variable is required")

    payload = json.loads(payload_env)
    request_info = json.loads(request_info_env) if request_info_env else {}


    try:
        from fastapi import FastAPI, Request
    
        # app = FastAPI()
        
        
        # Create mock request with authorization header
        auth_header_value = None
        if auth_token:
            auth_header_value = (
                auth_token if auth_token.lower().startswith("bearer ")
                else f"Bearer {auth_token}"
            )

        headers = [
            (b'content-type', b'application/json'),
            (b'accept', b'application/json'),
        ]

        if auth_header_value:
            headers.append((b'authorization', auth_header_value.encode('latin-1')))

        request = Request(scope={
            'type': 'http',
            'headers': headers,
            'query_string': b'',
            'path': '/api/v2/recipes_run',
            'method': 'POST',
        })

        try:
            print(f"Payload: {payload}")
            print("Auth Token:", auth_token)
            print(f"Request Headers: {dict(request.headers)}")
            # Run the recipe
            if run_type == "start":
                result = await new_run_recipe_start(
                    payload=payload,
                    request=request
                )
            elif run_type == "update":
                
                result = await new_update_recipe_start(
                    recipe_id=recipe_id,
                    payload=payload,
                    request=request
                )
            
            print("\nRecipe execution result:")
            if isinstance(result, (dict, list)):
                print(json.dumps(result, indent=2, default=str))
            else:
                print(result)
        except Exception as e:
            print(f"Error running recipe: {str(e)}")

    except Exception as e:
        print("Error: ", str(e))



if __name__ == "__main__":
    asyncio.run(main())
