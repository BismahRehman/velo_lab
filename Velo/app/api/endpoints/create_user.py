from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from uuid import uuid4
from passlib.context import CryptContext
from datetime import datetime
from ...database.db import get_session
from ...database.models import User, UserSubscription, SubscriptionPlan, SubscriptionStatus
from ..schemas.users import UserCreate, UserResponse
from pydantic import ValidationError
from ...main_tool.new_utils.exceptions import create_error_response
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from ...services.stripe_service import StripeService
from ...main_tool.utils.logger import logger

router = APIRouter()
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")  # Password Hashing

@router.post("/api/v2/users", response_model=UserResponse)
async def create_user(user: UserCreate, db: AsyncSession = Depends(get_session)):
    try:
        # Check if the email or username already exists
        stmt = select(User).where(
            or_(
                User.email == user.email,
                User.username == user.username
            )
        )
        result = await db.execute(stmt)
        existing_user = result.scalar()
        
        if existing_user:
            if existing_user.email == user.email:
                return create_error_response(400, "Email already registered")
            else:
                return create_error_response(400, "Username not available")

        # Hash the password
        hashed_password = pwd_context.hash(user.password)

        # Create new user object
        new_user = User(
            id=str(uuid4()),
            username=user.username,
            email=user.email,
            password_hash=hashed_password,
            first_name=user.first_name,
            last_name=user.last_name,
            role=user.role,
            provider=user.provider,
            is_active=True,
            is_verified=False,
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow()
        )

        try:
            # Save to DB
            db.add(new_user)
            await db.flush()  # Flush to get the user ID
            
            # Activate free plan for the new user
            try:
                result = await StripeService.activate_free_plan(new_user, db)
                logger.info(f"Free plan activated for new user {new_user.id}")
            except Exception as e:
                # Log the error but don't fail user creation
                logger.error(f"Failed to activate free plan for user {new_user.id}: {str(e)}")
            
            await db.commit()
            await db.refresh(new_user)
            return new_user
            
        except IntegrityError as e:
            await db.rollback()
            error_str = str(e.orig)  # Access the original exception message
            if "users_username_key" in error_str:
                return create_error_response(400, "Username not available")
            elif "users_email_key" in error_str:
                return create_error_response(400, "Email already registered")
            raise e
    except ValidationError as e:
        # Get the first validation error message
        error = e.errors()[0]
        return create_error_response(400, error.get("msg", "Validation error"))
        
    except Exception as e:
        # Log the error here if needed
        return create_error_response(400, "Error creating user. Please try again.")
