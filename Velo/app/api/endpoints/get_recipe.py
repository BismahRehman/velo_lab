from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession
from ...database.db import get_session
from ...database.models import Recipe, BacktestResult, User, ActivityType
from ...core.logging.dependencies import get_db_logger
from ...core.logging.database_logger import DatabaseLogger
from ...core.logging.error_codes import ErrorCode
from ..schemas.recipe import RecipeResponseSchema
from sqlalchemy import select, func, text
from uuid import UUID
from ...main_tool.new_utils.exceptions import create_error_response
from ...core.auth.authentication import get_current_active_user, check_user_role

router = APIRouter()

# Constants for validation
VALID_SORT_FIELDS = {"last_edited_at", "created_at", "name"}
VALID_SORT_ORDERS = {"asc", "desc"}


async def _validate_pagination_params(page: int, limit: int) -> tuple[bool, str]:
    """Validate pagination parameters and return (is_valid, error_message)"""
    try:
        page = int(page)
        limit = int(limit)
    except (ValueError, TypeError):
        return False, "Page and limit must be valid integers"

    if page < 1:
        return False, "Page number must be greater than 0"

    if limit < 1:
        return False, "Limit must be greater than 0"

    return True, ""


async def _validate_sort_params(sort_by: str, sort_order: str) -> tuple[bool, str]:
    """Validate sort parameters and return (is_valid, error_message)"""
    if sort_by not in VALID_SORT_FIELDS:
        return (
            False,
            f"Invalid sort_by value. Must be one of: {', '.join(VALID_SORT_FIELDS)}",
        )

    if sort_order.lower() not in VALID_SORT_ORDERS:
        return (
            False,
            f"Invalid sort_order value. Must be one of: {', '.join(VALID_SORT_ORDERS)}",
        )

    return True, ""


async def _build_base_filters(created_by_id: str, search: str = None):
    """Build base filters for the query"""
    filters = [Recipe.created_by == created_by_id]
    if search:
        filters.append(Recipe.name.ilike(f"%{search}%"))
    return filters


async def _build_sort_expression(sort_by: str, sort_order: str):
    """Build sort expression for the query"""
    sort_field = getattr(Recipe, sort_by)
    return sort_field.asc() if sort_order.lower() == "asc" else sort_field.desc()


async def _build_pagination_links(
    page: int, limit: int, sort_by: str, sort_order: str, search: str, total_pages: int
) -> dict:
    """Build pagination links"""
    links = {}
    search_param = f"&search={search}" if search else ""
    base_url = f"/api/v2/recipes/my_recipes?page={{page}}&limit={limit}&sort_by={sort_by}&sort_order={sort_order}{search_param}"

    if page < total_pages:
        links["next_page"] = base_url.format(page=page + 1)
    if page > 1:
        links["previous_page"] = base_url.format(page=page - 1)

    return links


@router.get("/api/v2/recipes/my_recipes")
async def get_my_recipes(
    page: int = 1,
    limit: int = 6,
    search: str = None,
    sort_by: str = Query(
        "last_edited_at", description="Sort by field: 'last_edited_at' or 'name'"
    ),
    sort_order: str = Query("desc", description="Sort order: 'asc' or 'desc'"),
    request: Request = None,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
    db_logger: DatabaseLogger = Depends(get_db_logger),
):
    try:
        # Validate pagination parameters
        is_valid, error_msg = await _validate_pagination_params(page, limit)
        if not is_valid:
            return create_error_response(status_code=400, message=error_msg)

        # Validate sort parameters
        is_valid, error_msg = await _validate_sort_params(sort_by, sort_order)
        if not is_valid:
            return create_error_response(status_code=400, message=error_msg)

        created_by_id = current_user.id

        # Build filters and sort expression
        filters = await _build_base_filters(created_by_id, search)
        sort_expression = await _build_sort_expression(sort_by, sort_order)

        # Single optimized query using window function to get both data and count
        # This reduces database round trips from 2 to 1
        query = (
            select(
                Recipe.id,
                Recipe.name,
                Recipe.created_at,
                Recipe.last_edited_at,
                func.count().over().label("total_count"),
            )
            .where(*filters)
            .order_by(sort_expression)
            .offset((page - 1) * limit)
            .limit(limit)
        )

        result = await db.execute(query)
        rows = result.all()

        if not rows:
            return create_error_response(
                status_code=404,
                message="No recipes found. Try searching for something else.",
            )

        # Extract data from the first row (all rows have the same total_count)
        total_count = rows[0].total_count
        recipes = [
            {
                "id": row.id,
                "name": row.name,
                "created_at": row.created_at,
                "last_edited_at": row.last_edited_at,
            }
            for row in rows
        ]

        total_pages = (total_count + limit - 1) // limit  # Ceiling division

        # Validate page number after getting total count
        if page > total_pages:
            return create_error_response(
                status_code=400,
                message=f"Page number {page} exceeds total pages {total_pages}",
            )

        # Build response
        response = {
            "status": "success",
            "message": "Recipes retrieved successfully",
            "data": {
                "page": page,
                "limit": limit,
                "total_count": total_count,
                "total_pages": total_pages,
                "recipes": recipes,
            },
        }

        # Add pagination links
        response.update(
            await _build_pagination_links(
                page, limit, sort_by, sort_order, search, total_pages
            )
        )

        return response

    except Exception as e:
        return create_error_response(
            status_code=500, message=f"Failed to fetch recipes: {str(e)}"
        )
