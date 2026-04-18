from fastapi import APIRouter, Depends, BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from datetime import datetime, timedelta
from jose import jwt
from ....database.db import get_session
from ....database.models import User
from ...schemas.users import PasswordResetRequest, PasswordReset
from ....core.auth.authentication import get_password_hash, SECRET_KEY
from fastapi_mail import FastMail, MessageSchema, ConnectionConfig
from ....config import settings
from ....main_tool.new_utils.exceptions import create_error_response
import uuid

router = APIRouter(prefix="/auth", tags=["auth"])

# Store used tokens
used_reset_tokens = set()

# Email configuration
conf = ConnectionConfig(
    MAIL_USERNAME=settings.MAIL_USERNAME,
    MAIL_PASSWORD=settings.MAIL_PASSWORD,
    MAIL_FROM=settings.MAIL_FROM,  # Ensure MAIL_FROM aligns with authenticated Gmail/App password account
    MAIL_PORT=settings.MAIL_PORT,
    MAIL_SERVER=settings.MAIL_SERVER,
    MAIL_STARTTLS=settings.MAIL_TLS,
    MAIL_SSL_TLS=settings.MAIL_SSL,
    VALIDATE_CERTS=True,
    USE_CREDENTIALS=True
)

fastmail = FastMail(conf)

def create_password_reset_token(email: str) -> str:
    """Create a password reset token valid for 1 hour"""
    expire = datetime.utcnow() + timedelta(hours=1)
    to_encode = {
        "exp": int(expire.timestamp()) + (5 * 3600 + 30 * 60),  # Add IST offset
        "email": email,
        "type": "reset",
        "jti": str(uuid.uuid4())  # Add a unique identifier for the token
    }
    return jwt.encode(to_encode, SECRET_KEY, algorithm="HS256")

async def send_reset_email(email: str, token: str):
    """Send password reset email"""
    # Use localhost URL for testing if FRONTEND_URL is not set
    base_url = getattr(settings, 'FRONTEND_URL', 'http://localhost:8000')
    reset_url = f"{base_url}/auth/reset-password?token={token}"
    
    # For testing: also print the token
    print(f"\nTesting: Password Reset Token for {email}: {token}\n")
    print(f"Reset URL: {reset_url}\n")
    
    message = MessageSchema(
        subject="Password Reset Request",
        recipients=[email],
        body=f"""
        You have requested to reset your password.
        Please use the following link to reset your password:
        
        {reset_url}
        
        For testing, you can also use the token directly:
        {token}
        
        This link will expire in 1 hour and can only be used once.
        If you did not request this reset, please ignore this email.
        """,
        subtype="plain"
    )
    
    await fastmail.send_message(message)

@router.post("/forgot-password")
async def request_password_reset(
    request: PasswordResetRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_session)
):
    """Request a password reset"""
    try:
        # Find user by email
        result = await db.execute(
            select(User).where(User.email == request.email)
        )
        user = result.scalar_one_or_none()
        
        # Always return success to prevent email enumeration
        if not user:
            return {
                "message": "If the email exists, a password reset link will be sent"
            }
        
        # Create reset token
        token = create_password_reset_token(user.email)
        
        # Send email in background
        background_tasks.add_task(send_reset_email, user.email, token)
        
        return {
            "message": "If the email exists, a password reset link will be sent"
        }
    except Exception as e:
        return create_error_response(400, "Error processing request")

@router.post("/reset-password")
async def reset_password(
    reset_data: PasswordReset,
    db: AsyncSession = Depends(get_session)
):
    """Reset password using reset token"""
    try:
        # Check if token has been used
        if reset_data.token in used_reset_tokens:
            return create_error_response(400, "This reset token has already been used")

        # Verify token
        try:
            payload = jwt.decode(reset_data.token, SECRET_KEY, algorithms=["HS256"])
        except jwt.ExpiredSignatureError:
            return create_error_response(400, "Reset token has expired")
        except jwt.JWTError:
            return create_error_response(400, "Invalid reset token")
        
        # Check token type
        if payload.get("type") != "reset":
            return create_error_response(400, "Invalid token type")
        
        # Get user by email
        result = await db.execute(
            select(User).where(User.email == payload["email"])
        )
        user = result.scalar_one_or_none()
        
        if not user:
            return create_error_response(404, "User not found")
        
        # Update password
        user.password_hash = get_password_hash(reset_data.new_password)
        user.updated_at = datetime.utcnow()
        
        # Mark token as used
        used_reset_tokens.add(reset_data.token)
        
        await db.commit()
        
        return {
            "message": "Password has been reset successfully"
        }
        
    except Exception as e:
        return create_error_response(400, "Error resetting password")