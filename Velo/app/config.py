from pydantic_settings import BaseSettings
from typing import Optional

class Settings(BaseSettings):
    # Database settings
    POSTGRES_HOST: str
    POSTGRES_USER: str
    POSTGRES_PORT: int
    POSTGRES_PASSWORD: str
    POSTGRES_DB: str
    SQLALCHEMY_DATABASE_URL: str
    
    # Token settings
    ACCESS_TOKEN_SECRET: str
    REFRESH_TOKEN_SECRET: str
    ALGORITHM: str
    ACCESS_TOKEN_EXPIRE_MINUTES: str
    REFRESH_TOKEN_EXPIRE_DAYS: str
    
    # SSO settings
    SECRET_KEY: str
    SESSION_COOKIE_NAME: str = "session_token"
    
    # Google SSO settings
    GOOGLE_CLIENT_ID: str 
    GOOGLE_CLIENT_SECRET: str
    GOOGLE_REDIRECT_URI: str
    FRONTEND_URL: str 

    # Mail settings
    MAIL_USERNAME: str
    MAIL_PASSWORD: str
    MAIL_FROM: str
    MAIL_PORT: int
    MAIL_SERVER: str
    MAIL_TLS: bool = True
    MAIL_SSL: bool = False

    #AWS
    S3_BUCKET_NAME: str
    AWS_REGION: str
    AWS_ACCESS_KEY_ID: str
    AWS_SECRET_ACCESS_KEY: str
    S3_BUCKET_BACKUP: str

    REDIS_HOST: str
    REDIS_PORT: int

    # Stripe settings
    STRIPE_SECRET_KEY: Optional[str] = None
    STRIPE_PUBLISHABLE_KEY: Optional[str] = None
    STRIPE_WEBHOOK_SECRET: Optional[str] = None
    STRIPE_PREMIUM_PLAN_PRICE_ID: Optional[str] = None
    STRIPE_CREDIT_PRICE_ID: Optional[str] = None

    # PostHog settings
    POSTHOG_API_KEY: Optional[str] = None
    POSTHOG_HOST: Optional[str] = "https://us.i.posthog.com"
    POSTHOG_PROJECT_ID: Optional[str] = None

    # ECS Task Variables
    PAYLOAD: Optional[str] = None
    AUTH_TOKEN: Optional[str] = None
    REQUEST_INFO: Optional[str] = None
    IS_ECS_TASK: Optional[str] = None
    RUN_TYPE: Optional[str] = None
    RECIPE_ID: Optional[str] = None

    # CLOUDINARY KEYS
    CLOUDINARY_URL: Optional[str] = None
    CLOUDINARY_CLOUD_NAME: Optional[str] = None
    CLOUDINARY_API_KEY: Optional[str] = None
    CLOUDINARY_API_SECRET: Optional[str] = None

    # Alpha Vantage API Key
    ALPHA_VANTAGE_API_KEY: Optional[str] = None

    class Config:
        env_file = ".env"
        case_sensitive = True

settings = Settings()
