from fastapi import APIRouter, Depends, Query, HTTPException, status
from typing import List, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import or_, func, asc, desc, delete
from ...database.models import (
    User, Recipe, RecipeFeatureConfig, RecipeModelConfig, RecipeHistory,
    RecipeShare, RecipeExecutionLog, BacktestResult, BlacklistedToken,
    UserActivityLog, ErrorLog, CreditBalance, CreditTransaction,
    PaymentTransaction, UserSubscription, BacktestSnapshot, ModelConfigSnapshot,
    FeatureConfigSnapshot, TimeConfigSnapshot, RecipeSnapshot
)
from ...database.db import get_session
from ..schemas.users import PaginatedUserResponse, PaginationMeta
from ...core.auth.dependencies import require_admin
from ..endpoints.trial import check_expired_trials
from ...main_tool.new_utils.exceptions import create_error_response

router = APIRouter()


@router.get("/users", response_model=PaginatedUserResponse)
async def get_all_users(
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_admin),
    search: Optional[str] = Query(
        None, description="Search for users by username, email, first name, or last name"
    ),
    skip: int = Query(0, alias="page", description="Page number starting from 0"),
    limit: int = Query(2, alias="page_size", description="Number of items per page"),
    sort_by: str = Query("created_at", description="Field to sort by: 'created_at', 'name', 'email', 'role', or 'is_active'"),
    sort_order: str = Query("desc", description="Sort order: 'asc' or 'desc'")
):
    """
    Get all users from the database with pagination and sorting.
    Admins can search for users by username, email, first name, or last name.
    """
    # Validate sort parameters
    valid_sort_fields = {"created_at", "name", "email", "role", "is_active"}
    if sort_by not in valid_sort_fields:
        sort_by = "created_at"  # Default to created_at if invalid field provided
    
    # Determine sort order
    sort_func = desc if sort_order.lower() == "desc" else asc
    
    # Build base query
    base_query = select(User)
    count_query = select(func.count(User.id))
    
    # Apply sorting with secondary sort by created_at
    if sort_by == "name":
        base_query = base_query.order_by(
            sort_func(func.concat(User.first_name, " ", User.last_name)),
            sort_func(User.created_at)  # Secondary sort
        )
    else:
        sort_column = getattr(User, sort_by, User.created_at)
        base_query = base_query.order_by(
            sort_func(sort_column),
            sort_func(User.created_at)  # Secondary sort
        )

    if search:
        search_filter = or_(
            User.username.ilike(f"%{search}%"),
            User.email.ilike(f"%{search}%"),
            User.first_name.ilike(f"%{search}%"),
            User.last_name.ilike(f"%{search}%"),
        )
        base_query = base_query.filter(search_filter)
        count_query = count_query.filter(search_filter)

    # Get total count
    total_result = await session.execute(count_query)
    total_items = total_result.scalar()

    # Calculate pagination
    total_pages = (total_items + limit - 1) // limit  # Ceiling division
    offset = skip * limit

    # Check for expired trials
    await check_expired_trials(session)
    
    # Get paginated data
    query = base_query.offset(offset).limit(limit)
    result = await session.execute(query)
    users = result.scalars().all()

    # Build pagination metadata
    pagination = PaginationMeta(
        page=skip,
        page_size=limit,
        total_items=total_items,
        total_pages=total_pages,
        has_next=skip < total_pages - 1,
        has_previous=skip > 0,
    )

    return PaginatedUserResponse(data=users, pagination=pagination)


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(
    user_id: str,   # <-- FIX: user_id is a UUID string
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_admin)
):
    try:
        # 1. Check user exists
        result = await session.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found."
            )

        # -----------------------------
        # 2. Delete all related records
        # -----------------------------

        # Activity Logs
        await session.execute(delete(UserActivityLog).where(UserActivityLog.user_id == user_id))

        # Error Logs (both user_id & resolved_by)
        await session.execute(delete(ErrorLog).where(ErrorLog.user_id == user_id))
        await session.execute(delete(ErrorLog).where(ErrorLog.resolved_by == user_id))

        # Credit system
        await session.execute(delete(CreditTransaction).where(CreditTransaction.user_id == user_id))
        await session.execute(delete(CreditBalance).where(CreditBalance.user_id == user_id))

        # Payments
        await session.execute(delete(PaymentTransaction).where(PaymentTransaction.user_id == user_id))

        # Subscriptions
        await session.execute(delete(UserSubscription).where(UserSubscription.user_id == user_id))

        # Blacklisted tokens
        await session.execute(delete(BlacklistedToken).where(BlacklistedToken.user_id == user_id))

        # Recipe shares (shared by user)
        await session.execute(delete(RecipeShare).where(RecipeShare.created_by == user_id))
        rows = await session.execute(
        select(RecipeHistory).where(RecipeHistory.created_by == user_id)
        )
        rows = rows.scalars().all()

        # Update rows locally
        for row in rows:
            row.created_by = None
        # Recipes belonging to this user
        recipes = (await session.execute(
            select(Recipe.id).where(Recipe.created_by == user_id)
        )).scalars().all()

        if recipes:
            # Delete dependent recipe tables
            await session.execute(delete(RecipeFeatureConfig).where(RecipeFeatureConfig.recipe_id.in_(recipes)))
            await session.execute(delete(RecipeModelConfig).where(RecipeModelConfig.recipe_id.in_(recipes)))
            await session.execute(delete(RecipeShare).where(RecipeShare.recipe_id.in_(recipes)))
            await session.execute(delete(RecipeExecutionLog).where(RecipeExecutionLog.recipe_id.in_(recipes)))
            await session.execute(delete(BacktestResult).where(BacktestResult.recipe_id.in_(recipes)))
            history_ids = (await session.scalars(
                select(RecipeHistory.id).where(RecipeHistory.recipe_id.in_(recipes))
            )).all()
                            
            if history_ids:
                await session.execute(delete(BacktestSnapshot).where(BacktestSnapshot.history_id.in_(history_ids)))
                await session.execute(delete(ModelConfigSnapshot).where(ModelConfigSnapshot.history_id.in_(history_ids)))
                await session.execute(delete(FeatureConfigSnapshot).where(FeatureConfigSnapshot.history_id.in_(history_ids)))
                await session.execute(delete(TimeConfigSnapshot).where(TimeConfigSnapshot.history_id.in_(history_ids)))
                await session.execute(delete(RecipeSnapshot).where(RecipeSnapshot.history_id.in_(history_ids)))

                await session.execute(delete(RecipeHistory).where(RecipeHistory.id.in_(history_ids)))
            
            # Recipe execution logs (for this user)
            await session.execute(delete(RecipeExecutionLog).where(RecipeExecutionLog.user_id == user_id))
            # Finally delete the recipes
            await session.execute(delete(Recipe).where(Recipe.id.in_(recipes)))

        # ----------------------
        # 3. Delete the user
        # ----------------------
        await session.execute(delete(User).where(User.id == user_id))

        await session.commit()
        return None
    except Exception as e:
        await session.rollback()
        return create_error_response(status_code=500, message=f"Error deleting user: {str(e)}")