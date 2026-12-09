from collections.abc import Generator
import os
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import DATABASE_URL as LOCAL_DATABASE_URL, PROJECT_ROOT

if "VERCEL" in os.environ:
    database_file = Path("/tmp/saferoute.db")
    DATABASE_URL = "sqlite:////tmp/saferoute.db"
else:
    database_file = PROJECT_ROOT / "saferoute.db"
    DATABASE_URL = LOCAL_DATABASE_URL

os.makedirs(str(database_file.parent), exist_ok=True)


class Base(DeclarativeBase):
    pass


engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False},
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
