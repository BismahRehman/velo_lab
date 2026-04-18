from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from ...database.db import get_session
from ...database.models import User
import pandas as pd
import io
from datetime import datetime
import logging
from ...core.auth.authentication import get_current_active_user

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

router = APIRouter()

@router.get("/api/v2/export-users")
async def export_users(
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_active_user)
):
    """
    Export all users to CSV format.
    Only accessible by admin users.
    """
    try:
        # Check if current user is admin
        if current_user.role != "admin":
            raise HTTPException(status_code=403, detail="Only admin users can export user data")
        
        # Query all users
        query = select(User)
        result = await db.execute(query)
        users = result.scalars().all()
        
        if not users:
            raise HTTPException(status_code=404, detail="No users found")
        
        # Prepare user data for export
        users_data = []
        for user in users:
            user_data = {
                "id": user.id,
                "username": user.username,
                "email": user.email,
                "first_name": user.first_name if user.first_name else "",
                "last_name": user.last_name if user.last_name else "",
                "role": user.role.value if hasattr(user.role, 'value') else user.role,
            }
            users_data.append(user_data)
        
        # Convert to DataFrame and export to CSV
        df = pd.DataFrame(users_data)
        
        # Create in-memory buffer
        buffer = io.StringIO()
        df.to_csv(buffer, index=False)
        buffer.seek(0)
        
        # Generate filename with timestamp
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"users_export_{timestamp}.csv"
        
        # Return streaming response
        return StreamingResponse(
            iter([buffer.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename={filename}"}
        )
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Export failed: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Export failed: {str(e)}")
