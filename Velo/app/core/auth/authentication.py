from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer, APIKeyCookie
from jose import JWTError, jwt
from sqlalchemy.orm import Session
from sqlalchemy.future import select
from ...database.db import get_session
from ...database.models import User, BlacklistedToken
from pathlib import Path
from dotenv import load_dotenv
import os
from passlib.context import CryptContext
from typing import List, Optional, Tuple
from datetime import datetime, timedelta
import uuid
import traceback

# Load environment variables
env_path = Path(__file__).parents[3] / '.env'
load_dotenv(env_path)

SECRET_KEY = os.getenv("SECRET_KEY", "your-secret-key-here")
SESSION_COOKIE_NAME = os.getenv("SESSION_COOKIE_NAME", "session_token")
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "30"))
REFRESH_TOKEN_EXPIRE_DAYS = int(os.getenv("REFRESH_TOKEN_EXPIRE_DAYS", "30"))
FRONTEND_URL = os.getenv("FRONTEND_URL", "https://velo.canvaux.com")

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/token", auto_error=False)
cookie_scheme = APIKeyCookie(name=SESSION_COOKIE_NAME, auto_error=False)

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

class AuthenticationError(Exception):
    pass

def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)

def get_password_hash(password: str) -> str:
    return pwd_context.hash(password)

def create_access_token(username: str, provider: str) -> Tuple[str, datetime]:
    """Create an access token with expiration time and unique identifier"""
    expires_delta = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    expire = datetime.utcnow() + expires_delta
    
    # Ensure we use UTC timestamp for token expiration
    to_encode = {
        "username": username,
        "provider": provider,
        "exp": int(expire.timestamp()) + (5 * 3600 + 30 * 60),  # Add IST offset
        "jti": str(uuid.uuid4()),  # Add unique identifier
        "type": "access"  # Explicitly mark as access token
    }
    token = jwt.encode(to_encode, SECRET_KEY, algorithm="HS256")
    return token, expire

def create_refresh_token(username: str, provider: str) -> Tuple[str, datetime]:
    """Create a refresh token with expiration time and unique identifier"""
    expires_delta = timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)
    expire = datetime.utcnow() + expires_delta
    
    # Ensure we use UTC timestamp for token expiration
    to_encode = {
        "username": username,
        "provider": provider,
        "exp": int(expire.timestamp()) + (5 * 3600 + 30 * 60),  # Add IST offset
        "jti": str(uuid.uuid4()),  # Add unique identifier
        "type": "refresh"  # Explicitly mark as refresh token
    }
    token = jwt.encode(to_encode, SECRET_KEY, algorithm="HS256")
    return token, expire

async def get_token_from_request(
    request: Request,
    token: str = Depends(oauth2_scheme),
    cookie_token: str = Depends(cookie_scheme)
) -> Optional[str]:
    """Get token from either Authorization header or cookie"""
    if token:
        return token
    elif cookie_token:
        return cookie_token
    else:
        authorization = request.headers.get("Authorization")
        if authorization and authorization.startswith("Bearer "):
            return authorization.replace("Bearer ", "")
    return None

async def is_token_blacklisted(token: str, db: Session) -> bool:
    """Check if a token is blacklisted"""
    result = await db.execute(
        select(BlacklistedToken).where(BlacklistedToken.token == token)
    )
    return result.scalar_one_or_none() is not None

async def get_current_user(
    token: str = Depends(get_token_from_request),
    db: Session = Depends(get_session)
) -> User:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if not token:
        raise credentials_exception
    print("Token (get_current_user): ", token)
    try:
        # Check if token is blacklisted
        if await is_token_blacklisted(token, db):
            print("Blacklisted token")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token has been revoked",
                headers={"WWW-Authenticate": "Bearer"},
            )

        # Verify token
        try:
            print("1234567890")
            print("secret_key_env (get_current_user): ", os.getenv("SECRET_KEY", "your-secret-key-here"))
            SECRET_KEY = os.getenv("SECRET_KEY", "your-secret-key-here")
            print("SECRET_KEY (get_current_user): ", SECRET_KEY)
            payload = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        except jwt.ExpiredSignatureError:
            print("Expired Sign error token")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token has expired",
                headers={"WWW-Authenticate": "Bearer"},
            )
        except jwt.JWTError as e:
            print("could not valodate token")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"Could not validate token: {str(e)}",
                headers={"WWW-Authenticate": "Bearer"},
            )

        # Check token type
        if payload.get("type") != "access":
            print("invalid token type - expected access token")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token type - expected access token",
                headers={"WWW-Authenticate": "Bearer"},
            )

        username: str = payload.get("username")
        if username is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Username missing from token",
                headers={"WWW-Authenticate": "Bearer"},
            )

        result = await db.execute(
            select(User).where(User.username == username)
        )
        user = result.scalars().first()
        if user is None:
            print("User not found")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User not found",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return user
    except HTTPException:
        # Let already-constructed HTTPExceptions bubble up unchanged
        raise
    except Exception as e:
        # Log full traceback plus a concise summary of the last frame
        print("Auth failed with unexpected error. Full traceback:")
        traceback.print_exc()

        tb = traceback.extract_tb(e.__traceback__)
        if tb:
            last_frame = tb[-1]
            print(
                "Auth failed summary: "
                f"error={repr(e)}, "
                f"file={last_frame.filename}, "
                f"line={last_frame.lineno}, "
                f"function={last_frame.name}, "
                f"code={last_frame.line}"
            )
        else:
            print(f"Auth failed summary: error={repr(e)} (no traceback available)")

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Authentication failed: {str(e)}",
            headers={"WWW-Authenticate": "Bearer"},
        )

async def get_current_active_user(
    current_user: User = Depends(get_current_user),
) -> User:
    if not current_user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user")
    return current_user

def check_user_role(allowed_roles: List[str]):
    async def role_checker(current_user: User = Depends(get_current_active_user)):
        if current_user.role not in allowed_roles:
            raise HTTPException(
                status_code=403,
                detail=f"Operation not permitted. Required roles: {allowed_roles}"
            )
        return current_user
    return role_checker

def verify_user_access(recipe_user_id: str, current_user: User):
    """Verify if user has access to modify a recipe"""
    if current_user.role != "admin" and recipe_user_id != current_user.id:
        raise HTTPException(
            status_code=403,
            detail="You don't have permission to modify this recipe"
        )
    return True

# Example usage of role-based protection:
# @router.get("/admin", dependencies=[Depends(check_user_role(["admin"]))])