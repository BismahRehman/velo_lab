from fastapi import Depends, HTTPException, status
from ...database.models import User, UserRole
from .authentication import get_current_active_user

def require_admin(current_user: User = Depends(get_current_active_user)):
    """
    Dependency to ensure the user is an admin.
    """
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The user does not have sufficient privileges.",
        )
    return current_user
