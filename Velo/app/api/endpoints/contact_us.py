from fastapi import APIRouter, BackgroundTasks, HTTPException, Depends, Request
from fastapi_mail import FastMail, MessageSchema, ConnectionConfig
from sqlalchemy.ext.asyncio import AsyncSession
from ...config import settings
from ..schemas.contact import ContactForm
from ...database.db import get_session
from ...database.models import ContactSubmission
from datetime import datetime

router = APIRouter(prefix="/api", tags=["contact"])

# Email configuration
conf = ConnectionConfig(
    MAIL_USERNAME=settings.MAIL_USERNAME,
    MAIL_PASSWORD=settings.MAIL_PASSWORD,
    MAIL_FROM=settings.MAIL_FROM,  # Use configured sender (set to noreply.velolab@gmail.com in .env)
    MAIL_PORT=settings.MAIL_PORT,
    MAIL_SERVER=settings.MAIL_SERVER,
    MAIL_STARTTLS=settings.MAIL_TLS,
    MAIL_SSL_TLS=settings.MAIL_SSL,
    VALIDATE_CERTS=True,
    USE_CREDENTIALS=True
)

fastmail = FastMail(conf)

async def send_contact_email(contact_data: ContactForm, submission_id: str, db: AsyncSession):
    """Send contact form email to the recipient and update database"""
    try:
        # Create email body with contact form details
        email_body = f"""
New Contact Form Submission

From: {contact_data.name}
Email: {contact_data.email}
Subject: {contact_data.subject}

Message:
{contact_data.message}

---
Submission ID: {submission_id}
Submitted at: {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')}
        """
        
        message = MessageSchema(
            subject=f"Contact Form: {contact_data.subject}",
            recipients=["hamad@velolab.io"],  # Recipient email as specified
            body=email_body,
            subtype="plain"
        )
        
        await fastmail.send_message(message)
        
        # Update the submission record to mark email as sent
        result = await db.get(ContactSubmission, submission_id)
        if result:
            result.email_sent = True
            result.email_sent_at = datetime.utcnow()
            await db.commit()
        
    except Exception as e:
        error_message = str(e)
        print(f"Error sending contact email: {error_message}")
        
        # Update the submission record with error
        try:
            result = await db.get(ContactSubmission, submission_id)
            if result:
                result.email_sent = False
                result.email_error = error_message[:500]  # Store first 500 chars of error
                await db.commit()
        except Exception as db_error:
            print(f"Error updating submission record: {str(db_error)}")


@router.post("/contact-us")
async def contact_us(
    contact_form: ContactForm,
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_session)
):
    """
    Contact Us endpoint
    
    Accepts contact form submissions and sends them via email.
    All submissions are stored in the database for record keeping.
    
    - **name**: Name of the person contacting (2-100 characters)
    - **email**: Email address of the person contacting
    - **subject**: Subject of the message (3-200 characters)
    - **message**: The message content (10-5000 characters)
    """
    try:
        # Extract client IP and user agent for tracking
        client_ip = request.client.host if request.client else None
        user_agent = request.headers.get("user-agent", None)
        
        # Create database record
        submission = ContactSubmission(
            name=contact_form.name,
            email=contact_form.email,
            subject=contact_form.subject,
            message=contact_form.message,
            ip_address=client_ip,
            user_agent=user_agent[:500] if user_agent else None,  # Limit to 500 chars
            email_sent=False  # Will be updated by background task
        )
        
        db.add(submission)
        await db.commit()
        await db.refresh(submission)
        
        # Send email in background to avoid blocking the response
        background_tasks.add_task(send_contact_email, contact_form, submission.id, db)
        
        return {
            "status": "success",
            "message": "Your message has been sent successfully. We'll get back to you soon!",
            "submission_id": submission.id
        }
        
    except Exception as e:
        # Log the error for debugging
        print(f"Error in contact-us endpoint: {str(e)}")
        await db.rollback()
        
        raise HTTPException(
            status_code=500,
            detail="Failed to process your message. Please try again later."
        )
