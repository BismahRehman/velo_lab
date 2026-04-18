from pydantic import BaseModel, Field
from datetime import datetime
from enum import Enum
from typing import List, Optional, Generic, TypeVar, Dict, Any
from pydantic.generics import GenericModel


class BlogStatus(str, Enum):
    draft = "draft"
    published = "published"
    archived = "archived"


class BlogCreate(BaseModel):
    title: str = Field(..., max_length=255)
    slug: str = Field(..., max_length=255)
    content: Dict[str, Any]
    cover_image: Optional[str] = Field(None, max_length=512, description="URL or path to the blog's cover image")
    seo_metadata: Optional[Dict[str, Any]] = None
    is_featured: bool = True
    status: BlogStatus = BlogStatus.published
    author_name: Optional[str] = Field(None, max_length=100, description="Optional author display name. If not provided, will use the user's full name.")


class BlogResponse(BaseModel):
    id: str
    title: str
    slug: str
    content: Dict[str, Any]
    cover_image: Optional[str] = None
    status: BlogStatus
    is_featured: bool
    view_count: int
    seo_metadata: Optional[Dict[str, Any]]
    created_at: datetime
    updated_at: datetime
    published_at: Optional[datetime]
    created_by: Optional[str] = None
    author_name: Optional[str] = Field(None, description="Author's display name, falls back to user's full name if not set")

    class Config:
        from_attributes = True

T = TypeVar('T')

class PaginatedResponse(GenericModel, Generic[T]):
    items: List[T]
    total: int
    page: int
    pages: int
    limit: int


class BlogUpdate(BaseModel):
    title: Optional[str] = None
    slug: Optional[str] = None
    content: Optional[Dict[str, Any]] = None
    cover_image: Optional[str] = None
    is_featured: Optional[bool] = None
    seo_metadata: Optional[Dict[str, Any]] = None
    author_name: Optional[str] = Field(None, max_length=100, description="Optional author display name. If not provided, will use the user's full name.")
    status: Optional[str] = Field(
        default=None,
        description="Status of the blog",
        pattern="^(archived|published|draft)$"
    )

# Response model for blog list
class BlogListItem(BaseModel):
    id: str
    title: str
    slug: str
    author_name: str
    published_at: Optional[datetime]
    status: str
    is_featured: bool
    view_count: int
    cover_image: Optional[str] = None

    class Config:
        from_attributes = True