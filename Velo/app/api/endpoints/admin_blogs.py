from fastapi import APIRouter, Depends, HTTPException, Request, status, Query, Response, Body
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import datetime
from fastapi import File, UploadFile, HTTPException, Path
from pydantic import BaseModel, Field
from botocore.exceptions import NoCredentialsError, ClientError
from datetime import timedelta
import uuid
import os
import cloudinary
import cloudinary.uploader
from typing import List, Optional, Any, Dict
from sqlalchemy import select, func, update
from sqlalchemy.orm import selectinload, joinedload

from ...database.db import get_session
from ...core.logging.dependencies import get_db_logger
from ...core.logging.database_logger import DatabaseLogger
from ...database.models import Blog, BlogStatus, User
from sqlalchemy import update
from ..schemas.blog import BlogCreate, BlogResponse, BlogListItem, BlogUpdate, PaginatedResponse
from ...core.auth.authentication import get_current_active_user
from ...main_tool.new_utils.exceptions import create_error_response
from ...main_tool.utils.logger import logger
from ...core.logging.error_codes import ErrorCode
# First, let's update the imports
from typing import List, Optional, Generic, TypeVar, Dict, Any
from datetime import datetime

# Add a generic response model for pagination
T = TypeVar('T')

cloudinary.config(
    cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME"),
    api_key=os.getenv("CLOUDINARY_API_KEY"),
    api_secret=os.getenv("CLOUDINARY_API_SECRET"),
    secure=True
)

router = APIRouter(prefix="/admin", tags=["Admin Blogs"])

@router.post("/v2/blogs/", response_model=BlogResponse, status_code=status.HTTP_201_CREATED)
async def create_blog(
    payload: BlogCreate,
    request: Request,
    session: AsyncSession = Depends(get_session),
    current_user = Depends(get_current_active_user),
    db_logger: DatabaseLogger = Depends(get_db_logger),
):
    try:
        admin_only(current_user)

        # Check for existing slug
        existing = await session.execute(
            select(Blog).where(Blog.slug == payload.slug)
        )
        if existing.scalar_one_or_none():
            await session.rollback()  # Ensure no transaction is left open
            return create_error_response(400, f"Slug already exists")
        author_name = payload.author_name
        if not author_name and current_user.first_name:
            author_name = f"{current_user.first_name}"
            if current_user.last_name:
                author_name += f" {current_user.last_name}"
        # Create new blog
        blog = Blog(
            title=payload.title,
            slug=payload.slug,
            content=payload.content,
            cover_image=payload.cover_image,
            seo_metadata=payload.seo_metadata,
            status=payload.status,
            is_featured=payload.is_featured,
            created_by=current_user.id,
            author_name=author_name,
            published_at=datetime.utcnow() if payload.status == BlogStatus.PUBLISHED else None,
        )

        session.add(blog)
        await session.commit()
        await session.refresh(blog)

        return blog
    except HTTPException as he:
        # Re-raise HTTP exceptions as they are
        raise he
    except Exception as e:
        # Log the error and return a 500 response
        await session.rollback()
        await db_logger.log_error(
            error_code=ErrorCode.INTERNAL_SERVER_ERROR.value,
            error_type="INTERNAL SERVER ERROR",
            error_message=f"Error while creating blog: {str(e)}",
            user_id=current_user.id if current_user else None,
            request=request,
            context={
                "Blog Title": payload.title,
                "endpoint": "/admin/v2/blogs/",
                "operation": "create_blog",
            },
        )
        return create_error_response(500, f"Error while creating blog: {str(e)}")

@router.put("/v2/blogs/{blog_id}/update/{status}")
async def update_status(
    blog_id: str,
    status: str = Path(..., description="The new status of the blog", regex="^(archived|draft|published)$"),
    session: AsyncSession = Depends(get_session),
    current_user = Depends(get_current_active_user)
):
    """
    Publish a draft or archived blog.
    """
    try:
        admin_only(current_user)
        
        # Get the blog
        result = await session.execute(select(Blog).where(Blog.id == blog_id))
        blog = result.scalar_one_or_none()
        
        if not blog:
            raise HTTPException(status_code=404, detail="Blog not found")
        

        
        # Update status to PUBLISHED and set published_at if not set
        blog.status = status

        if not blog.published_at and status=='published':
            blog.published_at = datetime.utcnow()
        if blog.published_at and status!='published':
            blog.published_at = None
        
        await session.commit()
        await session.refresh(blog)
        
        return {'status':'success', 'message':f'Status of blog is updated to {status}'}
    except Exception as e:
        await session.rollback()
        return create_error_response(500, f"Error while changing status of blog: {str(e)}")


@router.patch("/v2/blogs/{blog_id}", response_model=BlogResponse)
async def update_blog(
    blog_id: str,
    blog_update: BlogUpdate = Body(...),
    session: AsyncSession = Depends(get_session),
    current_user = Depends(get_current_active_user)
):
    """
    Update specific fields of a blog. Only updates the fields provided in the request.
    """
    try:
        admin_only(current_user)
        
        # Get the blog
        result = await session.execute(select(Blog).where(Blog.id == blog_id))
        blog = result.scalar_one_or_none()
        
        if not blog:
            return HTTPException(status_code=404, detail="Blog not found")
        
        # Update only the fields that were provided in the request
        update_data = blog_update.dict(exclude_unset=True)

        # Check for slug uniqueness if slug is being updated
        if "slug" in update_data:
            existing_slug = await session.execute(
                select(Blog).where(Blog.slug == update_data["slug"], Blog.id != blog_id)
            )
            if existing_slug.scalar_one_or_none():
                return create_error_response(400, "Slug already exists for another blog")
        
        for field, value in update_data.items():
            setattr(blog, field, value)
        
        # Handle published_at logic based on status
        if "status" in update_data:
            if update_data["status"] == "published" and not blog.published_at:
                blog.published_at = datetime.utcnow()
            elif update_data["status"] != "published" and blog.published_at:
                blog.published_at = None

        blog.updated_at = datetime.utcnow()
        
        await session.commit()
        await session.refresh(blog)
        
        return blog
    except Exception as e:
        await session.rollback()
        return create_error_response(500, f"Error while updating blog: {str(e)}")


@router.post("/v2/upload-image")
async def upload_image(
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_session),
    current_user = Depends(get_current_active_user),
    ):
    try:
        admin_only(current_user)

        result = cloudinary.uploader.upload(
            file.file,
            folder="blogs",
            public_id=str(uuid.uuid4()),
            overwrite=True,
            resource_type="image"
        )

        return {
            "url": result["secure_url"],  # ✅ PUBLIC URL
            "public_id": result["public_id"]
        }

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

def admin_only(user):
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")


# Then update the list_blogs endpoint
@router.get("/v2/blogs/", response_model=PaginatedResponse[BlogListItem])
async def list_blogs(
    session: AsyncSession = Depends(get_session),
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=1000),
    status: Optional[str] = None,
    is_featured: Optional[bool] = None,
    sort_by: Optional[str] = Query("created_at", regex="^(title|slug|author|status|featured|published|views|created_at)$"),
    sort_order: Optional[str] = Query("desc", regex="^(asc|desc)$"),
):
    """
    Get a paginated list of all blogs with minimal fields including author's full name.
    """
    try:
        # Count total blogs (for pagination)
        count_query = select(func.count(Blog.id))
        if status:
            count_query = count_query.where(Blog.status == status)
        if is_featured is not None:
            count_query = count_query.where(Blog.is_featured == is_featured)
        
        total = (await session.execute(count_query)).scalar()
        pages = (total + limit - 1) // limit  # Ceiling division
        
        # Calculate offset
        offset = (page - 1) * limit
        
        # Get paginated blogs
        sort_field_map = {
        "title": Blog.title,
        "slug": Blog.slug,
        "author": func.coalesce(
            Blog.author_name,
            func.concat(User.first_name, ' ', User.last_name)
        ),
        "status": Blog.status,
        "featured": Blog.is_featured,
        "published": Blog.published_at,
        "views": Blog.view_count,
        "created_at": Blog.created_at,
        }
        sort_column = sort_field_map.get(sort_by, Blog.created_at)
        order_func = sort_column.asc() if sort_order == "asc" else sort_column.desc()

        query = select(
            Blog.id,
            Blog.title,
            Blog.slug,
            func.coalesce(
                Blog.author_name,
                func.concat(User.first_name, ' ', User.last_name)
            ).label("author_name"),
            Blog.published_at,
            Blog.status,
            Blog.is_featured,
            Blog.view_count,
            Blog.cover_image
        ).join(User, Blog.created_by == User.id)\
        .order_by(order_func)\
        .offset(offset).limit(limit)
        
        if status:
            query = query.where(Blog.status == status)
        if is_featured is not None:
            query = query.where(Blog.is_featured == is_featured)
        
        result = await session.execute(query)
        blogs = result.all()
        
        return {
            "items": [{
                "id": blog.id,
                "title": blog.title,
                "slug": blog.slug,
                "author_name": blog.author_name,
                "published_at": blog.published_at,
                "status": blog.status,
                "is_featured": blog.is_featured,
                "view_count": blog.view_count,
                "cover_image": blog.cover_image
            } for blog in blogs],
            "total": total,
            "page": page,
            "pages": pages,
            "limit": limit
        }
    except Exception as e:
        return create_error_response(500, f"Error while listing blogs: {str(e)}")

@router.get("/v2/blogs/{blog_id}", response_model=BlogResponse)
async def get_blog(
    blog_id: str,
    session: AsyncSession = Depends(get_session),
):
    """
    Get a single blog by ID with all its data.
    Increments the view_count by 1 on each view.
    """
    try:
        # Using joinedload to fetch the author data in the same query
        query = select(Blog).options(joinedload(Blog.author)).where(Blog.id == blog_id)
        result = await session.execute(query)
        blog = result.scalar_one_or_none()
        
        if not blog:
            raise HTTPException(status_code=404, detail="Blog not found")
            
        # Increment view_count
        blog.view_count += 1
        await session.commit()
        await session.refresh(blog)

        blog_dict = blog.__dict__
        blog_dict["author_name"] = (
            blog.author_name 
            if blog.author_name 
            else f"{blog.author.first_name} {blog.author.last_name}" 
            if blog.author
            else None
        )
        
        return blog_dict
        
    except Exception as e:
        await session.rollback()
        return create_error_response(500, f"Error while fetching blog: {str(e)}")


@router.delete("/v2/blogs/{blog_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_blog(
    blog_id: str,
    session: AsyncSession = Depends(get_session),
    current_user = Depends(get_current_active_user),
):
    """
    Delete a blog by its ID.
    """
    try:
        admin_only(current_user)
        
        # First check if blog exists
        result = await session.execute(select(Blog).where(Blog.id == blog_id))
        blog = result.scalar_one_or_none()
        
        if not blog:
            raise HTTPException(status_code=404, detail="Blog not found")
        
        try:
            await session.delete(blog)
            await session.commit()
        except Exception as e:
            await session.rollback()
            raise HTTPException(status_code=500, detail=f"Error deleting blog: {str(e)}")
        
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except Exception as e:
        await session.rollback()
        return create_error_response(500, f"Error while deleting blog: {str(e)}")


@router.put("/v2/blogs/{blog_id}/feature/{feature}")
async def feature_blog(
    blog_id: str,
    feature: bool,
    session: AsyncSession = Depends(get_session),
    current_user = Depends(get_current_active_user)
):
    """
    Feature a blog if it's not already featured. If it's already featured, return the blog as is.
    Only admins can feature blogs.
    """
    try:
        # Check if user is admin
        admin_only(current_user)

        # Get the blog
        result = await session.execute(
            select(Blog).where(Blog.id == blog_id)
        )
        blog = result.scalar_one_or_none()
        
        if not blog:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Blog not found"
            )

        # If already featured, just return the blog
        blog.is_featured = feature
        blog.updated_at = datetime.utcnow()
        session.add(blog)
        await session.commit()
        await session.refresh(blog)

        if feature == True:
            return {'status': 'success', 'message':'Blog has been featured successfully'}
        else:
            return {'status': 'success', 'message':'Blog has been unfeatured successfully'}
    except Exception as e:
        await session.rollback()
        return create_error_response(500, f"Error while featuring blog: {str(e)}")


def generate_presigned_url(key: str, expires_in_days: int = 3) -> str:
    """
    Generate a presigned URL for an S3 object.

    :param key: S3 object key (path in bucket)
    :param expires_in_days: How long the URL is valid (default 3 days)
    :return: Presigned URL string
    """
    try:
        # AWS expects expiration in seconds
        expires_in_seconds = expires_in_days * 24 * 60 * 60
        url = s3_client.generate_presigned_url(
            'get_object',
            Params={'Bucket': AWS_BUCKET_NAME, 'Key': key},
            ExpiresIn=expires_in_seconds
        )
        return url
    except ClientError as e:
        raise HTTPException(status_code=500, detail=f"Failed to generate URL: {str(e)}")




#  @router.post("/upload-image/")
async def upload_image(file: UploadFile = File(...)):
    try:
        logger.info(message = f"Secret Key: {AWS_ACCESS_KEY_ID} \n Access Key {AWS_SECRET_ACCESS_KEY}")
        # Generate unique filename
        file_extension = file.filename.split(".")[-1]
        key = f"blogs/{uuid.uuid4()}.{file_extension}"

        # Upload to S3
        s3_client.upload_fileobj(
            file.file,
            AWS_BUCKET_NAME,
            key,
            ExtraArgs={"ContentType": file.content_type}
        )

        # Construct public URL
        url = f"https://{AWS_BUCKET_NAME}.s3.{AWS_REGION}.amazonaws.com/{key}"
        return {"url": url}

    except NoCredentialsError:
        raise HTTPException(status_code=500, detail="AWS credentials not found")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
