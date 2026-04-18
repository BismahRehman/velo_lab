# Velo/app/api/middleware/logging_middleware.py

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from ...main_tool.utils.logger import logger
import time


class LoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        # Get user ID from request if available (handle session gracefully)
        user_id = None

        if request.url.path.startswith("/api/v2/payments/webhook"):
            return await call_next(request)
            
        try:
            if hasattr(request, "session") and request.session:
                user_id = request.session.get("user_id")
        except Exception:
            # Session not available or other error, continue without user_id
            pass

        # Log request
        await logger.log_request(request, user_id)

        start_time = time.time()

        try:
            response = await call_next(request)

            # Calculate processing time
            process_time = time.time() - start_time

            # Add processing time to response headers
            response.headers["X-Process-Time"] = f"{process_time:.3f}s"

            # Log response
            logger.info(
                "Request completed",
                extra={
                    "status_code": response.status_code,
                    "process_time": f"{process_time:.3f}s",
                },
            )

            return response

        except Exception as e:
            # Log error
            process_time = time.time() - start_time
            logger.error(
                "Request failed",
                exc_info=e,
                extra={"process_time": f"{process_time:.3f}s"},
            )
            raise
