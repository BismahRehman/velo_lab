# response_utils.py
from fastapi import Response
import json

def create_error_response(status_code: int, message: str, data: any = None) -> Response:
    """
    Create a standardized error response
    
    Args:
        status_code: HTTP status code
        message: Error message
        data: Optional data to include in response
    
    Returns:
        FastAPI Response object with JSON content
    """
    return Response(
        status_code=status_code,
        content=json.dumps({
            "status": "error",
            "message": message,
            "data": data
        }),
        media_type="application/json"
    )