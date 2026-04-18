from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi_sso.sso.google import GoogleSSO
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from datetime import datetime
from ....core.auth.authentication import (
    create_access_token,
    SESSION_COOKIE_NAME,
    FRONTEND_URL,
)
from ....database.db import get_session
from .login import create_refresh_token
from ....database.models import User, UserSubscription, SubscriptionPlan, SubscriptionStatus
from ....services.stripe_service import StripeService
from ....main_tool.utils.logger import logger
from pathlib import Path
from dotenv import load_dotenv
import os
from ....config import settings
import uuid
from ....services.stripe_service import StripeService
from ....services.posthog_service import posthog_service

from fastapi.responses import JSONResponse

# Load environment variables
# env_path = Path(__file__).parent.parent.parent.parent.parent.parent / '.env'
router = APIRouter(prefix="/api/auth", tags=["auth"])

google_sso = GoogleSSO(
    # client_id=settings.GOOGLE_CLIENT_ID,
    # client_secret=settings.GOOGLE_CLIENT_SECRET,
    client_id=settings.GOOGLE_CLIENT_ID,
    client_secret=settings.GOOGLE_CLIENT_SECRET,
    redirect_uri="http://127.0.0.1:8000/api/auth/google/callback",
    allow_insecure_http=True,
)


@router.get("/login/google")
async def google_login():
    """Initiates Google SSO login process"""
    try:
        return await google_sso.get_login_redirect()



    except Exception as e:
        raise HTTPException(
            status_code=500, detail=f"Failed to initiate Google login: {str(e)}"
        )


async def generate_unique_username(base_username: str, db: AsyncSession) -> str:
    """Generate a unique username by appending a number if necessary"""
    username = base_username
    counter = 1

    while True:
        # Check if username exists
        result = await db.execute(select(User).where(User.username == username))
        if not result.scalars().first():
            return username

        # If username exists, append counter
        username = f"{base_username}_{counter}"
        counter += 1


@router.get("/google/callback")
async def google_callback(request: Request, db: AsyncSession = Depends(get_session)):
    """Handles the Google SSO callback"""
    try:
        print(f"Callback URL: {request.url}")  # Debug: print the full URL
        user = await google_sso.verify_and_process(request)
        if not user or not user.email:
            raise HTTPException(
                status_code=400, detail="Failed to get user info from Google"
            )
        stmt = select(User).where(User.email == user.email)
        print(f"USER: {user}")  # Debug: print the full URL

        result = await db.execute(stmt)
        db_user = result.scalars().first()

        if not db_user:
            temp = user.email.split("@")[0]
            # Generate base username from display name or email
            base_username = user.display_name or user.email.split("@")[0]

            # Get a unique username
            username = await generate_unique_username(base_username, db)
            name = base_username.split()
            if len(name) >= 2:
                first, last = name[0], name[1]
            else:
                first = name[0]
                last = ""
            # Create new user
            db_user = User(
                email=user.email,
                username=username,
                provider="google",
                password_hash="",
                role="non_subscribed",
                is_active=True,
                first_name=first,
                last_name=last,
                is_verified=True,
                created_at=datetime.utcnow(),
                updated_at=datetime.utcnow(),
            )
            try:
                db.add(db_user)
                await db.flush()  # Flush to get the user ID

                # Activate free plan for the new user
                try:
                    result = await StripeService.activate_free_plan(db_user, db)
                    logger.info(f"Free plan activated for new user {db_user.id}")
                except Exception as e:
                    # Log the error but don't fail user creation
                    logger.info(f"Failed to activate free plan for user {db_user.id}: {str(e)}")

                await db.commit()
                await db.refresh(db_user)

            except Exception as e:
                await db.rollback()
                raise HTTPException(
                    status_code=500, detail=f"Failed to create user: {str(e)}"
                )
        print(f"db_user: {db_user}")

        # Create access and refresh tokens
        access_token, access_exp = create_access_token(
            username=db_user.username, provider="google"
        )
        refresh_token, refresh_exp = create_refresh_token(
            username=db_user.username, provider="google"
        )

        # Track login in PostHog
        await posthog_service.track_user_logged_in(
            user_id=str(db_user.id),
            email=str(db_user.email),
            login_method="google",
            endpoint="/auth/google/callback",
            current_url=str(request.url) if request else None,
            screen_name="Google OAuth Callback"
        )

        recipes_url = f"https://velolab.io/recipes/my_recipes?accessToken={access_token}&refreshToken={refresh_token}"
        print("recipes_url", recipes_url)
        response = RedirectResponse(
            url=recipes_url,
            status_code=303,  # Using 303 to ensure redirect happens with GET
            headers={"Authorization": f"Bearer {access_token}"},
        )
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=access_token,
            domain=".velolab.io",  # Use subdomain wildcard for better compatibility
            httponly=True,
            secure=True,
            samesite="lax",
            max_age=3600,  # 1 hour
            path="/",  # Explicitly set path
        )

        response.set_cookie(
            key="refresh_token",
            value=refresh_token,
            domain=".velolab.io",  # Use subdomain wildcard for better compatibility
            httponly=True,
            secure=True,
            samesite="lax",
            max_age=7 * 24 * 3600,  # 7 days
            path="/",  # Explicitly set path
        )
        print("response", response)

        return response

    except Exception as e:
        raise HTTPException(
            status_code=500, detail=f"Failed to process Google callback: {str(e)}"
        )


