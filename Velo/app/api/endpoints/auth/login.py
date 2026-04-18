from fastapi import APIRouter, Body, Depends, HTTPException, Response, Form, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session
from sqlalchemy.future import select
from datetime import timedelta, datetime
from ....core.auth.authentication import (
    create_access_token,
    create_refresh_token,
    get_current_user,
    verify_password,
    oauth2_scheme,
    is_token_blacklisted,
    get_token_from_request,
    SECRET_KEY
)
from ....database.db import get_session
from ....database.models import User, BlacklistedToken, ActivityType
from ....api.endpoints.trial import check_expired_trials
from ....core.logging.dependencies import get_db_logger
from ....core.logging.database_logger import DatabaseLogger
from ....core.logging.error_codes import ErrorCode
from jose import JWTError, jwt
from pydantic import BaseModel, EmailStr
from ....main_tool.new_utils.exceptions import create_error_response
from ....services.posthog_service import posthog_service

router = APIRouter(prefix="/auth",tags=["auth"])

class LoginRequest(BaseModel):
    email: EmailStr
    password: str

class RefreshTokenRequest(BaseModel):
    refresh_token: str

class LogoutRequest(BaseModel):
    refresh_token: str

@router.post("/login")
async def login_for_access_token(
    login_data: LoginRequest,
    request: Request,
    db: Session = Depends(get_session),
    db_logger: DatabaseLogger = Depends(get_db_logger)
):
    try:
        # Find user by email
        result = await db.execute(select(User).filter(User.email == login_data.email))
        user = result.scalars().first()
        
        if not user or not verify_password(login_data.password, user.password_hash):
            # Log failed login attempt
            await db_logger.log_user_activity(
                user_id=None,  # No user ID for failed login
                activity_type=ActivityType.LOGIN,
                description=f"Failed login attempt for email: {login_data.email}",
                request=request,
                status_code=400,
                log_metadata={
                    "email": login_data.email,
                    "reason": "invalid_credentials",
                    "ip_address": request.client.host if request.client else None,
                },
            )
            
            # Log as error
            await db_logger.log_error(
                error_code=ErrorCode.AUTH_INVALID_CREDENTIALS.value,
                error_type="AuthenticationError",
                error_message="Invalid email or password provided",
                request=request,
                context={
                    "email": login_data.email,
                    "endpoint": "/auth/login",
                },
            )

            # Track error in PostHog
            await posthog_service.track_error_occurred(
                user_id=None,
                email=str(login_data.email),
                error_code=ErrorCode.AUTH_INVALID_CREDENTIALS.value,
                error_type="AuthenticationError",
                error_message="Invalid email or password provided",
                endpoint="/auth/login",
                current_url=str(request.url) if request else None,
                status_code=400,
                request_method=request.method if hasattr(request, "method") else "POST"
            )
            
            return create_error_response(400, "Incorrect email or password")

        # Create access token with unique identifier
        access_token, access_exp = create_access_token(user.username, user.provider)
        
        # Create refresh token with unique identifier
        refresh_token, refresh_exp = create_refresh_token(user.username, user.provider)

        # Log successful login
        await db_logger.log_user_activity(
            user_id=str(user.id),
            activity_type=ActivityType.LOGIN,
            description=f"User successfully logged in: {user.email}",
            request=request,
            status_code=200,
            log_metadata={
                "email": user.email,
                "username": user.username,
                "role": user.role,
                "provider": user.provider,
                "ip_address": request.client.host if request.client else None,
            },
        )

        # Track login in PostHog
        await posthog_service.track_user_logged_in(
            email=user.email,
            login_method=user.provider or "email",
            user_id=str(user.id),
            endpoint="/auth/login",
            current_url=str(request.url) if request else None,
            screen_name="Login"
        )

        return {
            "status": "success",
            "message": "Successfully logged in",
            "data": {
                "access_token": access_token,
                "refresh_token": refresh_token,
                "token_type": "bearer",
                "access_expires": access_exp.isoformat(),
                "refresh_expires": refresh_exp.isoformat(),
                "user": {
                    "username": user.username,
                    "email": user.email,
                    "role": user.role
                }
            }
        }
    except Exception as e:
        # Log login error
        await db_logger.log_error(
            error_code=ErrorCode.AUTH_INVALID_CREDENTIALS.value,
            error_type=type(e).__name__,
            error_message=str(e),
            request=request,
            exception=e,
            context={
                "endpoint": "/auth/login",
                "email": login_data.email if login_data else None,
            },
        )
        # Track error in PostHog
        import traceback
        error_trace = traceback.format_exc()
        await posthog_service.track_error_occurred(
            user_id=None,
            email=str(login_data.email) if login_data else None,
            error_code=ErrorCode.AUTH_INVALID_CREDENTIALS.value,
            error_type=type(e).__name__,
            error_message=str(e),
            endpoint="/auth/login",
            current_url=str(request.url) if request else None,
            status_code=400,
            request_method=request.method if hasattr(request, "method") else "POST",
            stack_trace=error_trace
        )
        
        return create_error_response(400, "Login failed. Please try again.")

@router.post("/token")
async def oauth2_login_for_access_token(
    username: str = Form(..., description="User's email address (use email instead of username)"),
    password: str = Form(..., description="User's password"),
    grant_type: str = Form(default="password", description="OAuth2 grant type"),
    db: Session = Depends(get_session)
):
    """
    OAuth2 compatible token endpoint for Swagger UI authentication.
    
    **Important**: The 'username' field should contain your **email address**, not a username.
    
    This endpoint accepts form-encoded data as required by OAuth2PasswordBearer.
    Use this endpoint for Swagger UI authentication.
    
    **Example**:
    - username: your-email@example.com
    - password: your-password
    """
    try:
        # Find user by email (username field in OAuth2 is actually email in our case)
        result = await db.execute(select(User).filter(User.email == username))
        user = result.scalars().first()
        
        if not user or not verify_password(password, user.password_hash):
            # Track invalid credentials in PostHog
            await posthog_service.track_error_occurred(
                user_id=None,
                email=str(username),
                error_code=ErrorCode.AUTH_INVALID_CREDENTIALS.value,
                error_type="AuthenticationError",
                error_message="Incorrect email or password",
                endpoint="/auth/token",
                current_url=None,
                status_code=401,
                request_method="POST"
            )
            raise HTTPException(
                status_code=401,
                detail="Incorrect email or password",
                headers={"WWW-Authenticate": "Bearer"},
            )

        # Create access token with unique identifier
        access_token, access_exp = create_access_token(user.username, user.provider)
        
        # Create refresh token with unique identifier
        refresh_token, refresh_exp = create_refresh_token(user.username, user.provider)

        # Return OAuth2 standard response format
        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "bearer",
            "expires_in": int((access_exp - datetime.utcnow()).total_seconds())
        }
    except HTTPException:
        raise
    except Exception as e:
        # Track oauth login error
        await posthog_service.track_error_occurred(
            user_id=None,
            email=str(username) if username else None,
            error_code="OAUTH_LOGIN_ERROR",
            error_type=type(e).__name__,
            error_message=str(e),
            endpoint="/auth/token",
            current_url=None,
            status_code=401,
            request_method="POST"
        )
        raise HTTPException(
            status_code=401,
            detail="Authentication failed",
            headers={"WWW-Authenticate": "Bearer"},
        )

@router.post("/refresh")
async def refresh_token(
    token_request: RefreshTokenRequest,
    db: Session = Depends(get_session)
):
    """Refresh access token using a valid refresh token"""
    try:
        # First check if refresh token is blacklisted
        if await is_token_blacklisted(token_request.refresh_token, db):
            raise HTTPException(
                status_code=401,
                detail="Refresh token has been revoked"
            )

        # Verify refresh token
        try:
            payload = jwt.decode(
                token_request.refresh_token, 
                SECRET_KEY, 
                algorithms=["HS256"]
            )
        except jwt.ExpiredSignatureError:
            raise HTTPException(status_code=401, detail="Refresh token has expired")
        except jwt.JWTError:
            raise HTTPException(status_code=401, detail="Invalid refresh token")
        
        # Verify it's a refresh token
        if payload.get("type") != "refresh":
            raise HTTPException(status_code=401, detail="Invalid token type")
            
        # Check if token has jti
        if not payload.get("jti"):
            raise HTTPException(status_code=401, detail="Invalid token format")

        username = payload.get("username")
        provider = payload.get("provider")
        
        if not username:
            raise HTTPException(status_code=401, detail="Invalid token")

        # Get user from database
        result = await db.execute(
            select(User).where(User.username == username)
        )
        user = result.scalar_one_or_none()
        
        if not user:
            raise HTTPException(status_code=401, detail="User not found")

        # Create new access token with unique identifier
        access_token, access_exp = create_access_token(username, provider)
        
        # Create new refresh token with unique identifier
        refresh_token, refresh_exp = create_refresh_token(username, provider)
        
        # Check if token is already blacklisted
        existing_blacklist = await db.execute(
            select(BlacklistedToken).where(BlacklistedToken.token == token_request.refresh_token)
        )
        
        # Only blacklist if not already blacklisted
        if not existing_blacklist.scalar_one_or_none():
            # Blacklist the old refresh token
            old_token_blacklist = BlacklistedToken(
                token=token_request.refresh_token,
                token_type="refresh",
                expires_at=datetime.fromtimestamp(payload.get("exp")) if payload.get("exp") else datetime.utcnow() + timedelta(days=7),
                user_id=user.id
            )
            db.add(old_token_blacklist)
            await db.commit()

        return {
            "status": "success",
            "message": "Token refreshed successfully",
            "data": {
                "access_token": access_token,
                "refresh_token": refresh_token,
                "token_type": "bearer",
                "access_expires": access_exp.isoformat(),
                "refresh_expires": refresh_exp.isoformat()
            }
        }

    except Exception as e:
        await db.rollback()
        # Track refresh token error
        await posthog_service.track_error_occurred(
            user_id=None,
            email=None,
            error_code="REFRESH_TOKEN_ERROR",
            error_type=type(e).__name__,
            error_message=str(e),
            endpoint="/auth/refresh",
            current_url=None,
            status_code=401,
            request_method="POST"
        )
        raise HTTPException(status_code=401, detail=str(e))

@router.post("/logout")
async def logout(
    logout_data: LogoutRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
    token: str = Depends(get_token_from_request),
    db_logger: DatabaseLogger = Depends(get_db_logger)
):
    """Logout user by blacklisting their tokens"""
    try:
        # Check if refresh token is already blacklisted
        existing_blacklist = await db.execute(
            select(BlacklistedToken).where(BlacklistedToken.token == logout_data.refresh_token)
        )
        
        # Only blacklist if not already blacklisted
        if not existing_blacklist.scalar_one_or_none():
            # Verify and decode refresh token to get expiration
            try:
                payload = jwt.decode(
                    logout_data.refresh_token,
                    SECRET_KEY,
                    algorithms=["HS256"]
                )
                exp = payload.get("exp")
            except (jwt.JWTError, jwt.ExpiredSignatureError):
                exp = None  # If token is invalid or expired, use default expiration

            # Blacklist refresh token
            refresh_blacklist = BlacklistedToken(
                token=logout_data.refresh_token,
                token_type="refresh",
                expires_at=datetime.fromtimestamp(exp) if exp else datetime.utcnow() + timedelta(days=7),
                user_id=current_user.id
            )
            db.add(refresh_blacklist)

        # Also blacklist the current access token
        try:
            payload = jwt.decode(
                token,
                SECRET_KEY,
                algorithms=["HS256"]
            )
            exp = payload.get("exp")
        except (jwt.JWTError, jwt.ExpiredSignatureError):
            exp = None

        access_blacklist = BlacklistedToken(
            token=token,
            token_type="access",
            expires_at=datetime.fromtimestamp(exp) if exp else datetime.utcnow() + timedelta(hours=1),
            user_id=current_user.id
        )
        db.add(access_blacklist)
        await db.commit()

        # Log successful logout
        await db_logger.log_user_activity(
            user_id=str(current_user.id),
            activity_type=ActivityType.LOGOUT,
            description=f"User successfully logged out: {current_user.email}",
            request=request,
            status_code=200,
            log_metadata={
                "email": current_user.email,
                "username": current_user.username,
                "ip_address": request.client.host if request.client else None,
            },
        )

        # Track logout in PostHog
        await posthog_service.track_user_logged_out(
            email=current_user.email,
            user_id=str(current_user.id),
            endpoint="/auth/logout",
            current_url=str(request.url) if request else None,
            screen_name="Logout"
        )

        return {
            "status": "success",
            "message": "Successfully logged out"
        }

    except Exception as e:
        await db.rollback()
        
        # Log logout error
        await db_logger.log_error(
            error_code=ErrorCode.AUTH_TOKEN_INVALID.value,
            error_type=type(e).__name__,
            error_message=str(e),
            user_id=str(current_user.id),
            request=request,
            exception=e,
            context={
                "endpoint": "/auth/logout",
                "user_email": current_user.email,
            },
        )
        
        # Track logout error in PostHog
        await posthog_service.track_error_occurred(
            user_id=str(current_user.id) if current_user else None,
            email=str(current_user.email) if current_user else None,
            error_code=ErrorCode.AUTH_TOKEN_INVALID.value,
            error_type=type(e).__name__,
            error_message=str(e),
            endpoint="/auth/logout",
            current_url=str(request.url) if request else None,
            status_code=400,
            request_method=request.method if hasattr(request, "method") else "POST"
        )
        
        raise HTTPException(status_code=400, detail=str(e))

@router.get("/users/me")
async def read_users_me(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_session)
):
    """
    Get the current logged-in user's details.
    Also checks for and updates any expired trials.
    """
    # Check for expired trials
    await check_expired_trials(db)
    
    # Refresh the user data to get any updates from the trial check
    await db.refresh(current_user)
    return current_user