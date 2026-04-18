from pydantic import BaseModel, EmailStr, validator
from fastapi import HTTPException


class ContactForm(BaseModel):
    name: str
    email: EmailStr
    subject: str
    message: str

    @validator("name")
    def validate_name(cls, v):
        if not v or len(v.strip()) < 2:
            raise HTTPException(
                status_code=400, detail="Name must be at least 2 characters"
            )
        if len(v) > 100:
            raise HTTPException(
                status_code=400, detail="Name must not exceed 100 characters"
            )
        return v.strip()

    @validator("subject")
    def validate_subject(cls, v):
        if not v or len(v.strip()) < 3:
            raise HTTPException(
                status_code=400, detail="Subject must be at least 3 characters"
            )
        if len(v) > 200:
            raise HTTPException(
                status_code=400, detail="Subject must not exceed 200 characters"
            )
        return v.strip()

    @validator("message")
    def validate_message(cls, v):
        if not v or len(v.strip()) < 10:
            raise HTTPException(
                status_code=400, detail="Message must be at least 10 characters"
            )
        if len(v) > 5000:
            raise HTTPException(
                status_code=400, detail="Message must not exceed 5000 characters"
            )
        return v.strip()
