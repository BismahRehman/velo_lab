from fastapi import Request, HTTPException
from fastapi.responses import JSONResponse
from ..auth.authentication import get_current_user
from typing import List

class AuthMiddleware:
    def __init__(self, public_paths: List[str] = None):
        self.public_paths = public_paths or [
            "/docs",
            "/redoc",
            "/openapi.json",
            "/auth/login/google",
            "/auth/google/callback",
            "/health"
        ]

    async def __call__(self, request: Request, call_next):
        # Skip authentication for public paths
        if any(request.url.path.startswith(path) for path in self.public_paths):
            return await call_next(request)

        try:
            # Get current user
            user = await get_current_user(request)
            if not user:
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Not authenticated"}
                )

            # Add user to request state
            request.state.user = user
            return await call_next(request)

        except Exception as e:
            return JSONResponse(
                status_code=500,
                content={"detail": f"Authentication error: {str(e)}"}
            )