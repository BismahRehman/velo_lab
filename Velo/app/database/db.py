from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from ..config import settings
from .db_base import Base


async_engine = create_async_engine(url=settings.SQLALCHEMY_DATABASE_URL, echo=True)

# Modify Velo/app/database/db.py
async def init_db():
    try:
        print("Starting database initialization...")
        # async with async_engine.begin() as conn:
        #     await conn.run_sync(Base.metadata.create_all)
        print("Database connection established")
    except Exception as e:
        print(f"Error connecting to database : {e}")

async def get_session():
    async_session = sessionmaker(
        bind=async_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
        autocommit=False,
    )
    async with async_session() as session:
        yield session
