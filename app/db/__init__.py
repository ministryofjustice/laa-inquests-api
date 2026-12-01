from sqlalchemy.orm import sessionmaker
from sqlmodel import create_engine

from app.config import Config
from app.db.session import CustomSession

db_url = f"postgresql://{Config.DB_USER}:{Config.DB_PASSWORD}@{Config.DB_HOST}:{Config.DB_PORT}/{Config.DB_NAME}"


def db_connect_args() -> dict[str, str]:
    return {"sslmode": Config.DB_SSLMODE}


engine = create_engine(db_url, echo=Config.DB_LOGGING, connect_args=db_connect_args())


CustomSessionLocal = sessionmaker(
    autocommit=False, autoflush=False, bind=engine, class_=CustomSession
)


def get_session():
    with CustomSessionLocal() as db_session:
        yield db_session
