"""Auth service layer: password hashing, JWT, user CRUD."""

from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.modules.auth.models import User
from app.modules.auth.schemas import UserRegister

settings = get_settings()
_password_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    """Use Argon2id so even the longest accepted UTF-8 passwords fit."""
    return _password_hasher.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Read existing bcrypt records without modifying them during login."""
    try:
        if hashed_password.startswith(("$2a$", "$2b$", "$2y$")):
            # Only legacy passlib records use bcrypt's historical byte limit.
            # New passwords are never truncated or written in this format.
            if "\x00" in plain_password:
                return False
            return bcrypt.checkpw(plain_password.encode("utf-8")[:72], hashed_password.encode("ascii"))
        if not hashed_password.startswith("$argon2id$"):
            return False
        return _password_hasher.verify(hashed_password, plain_password)
    except (VerificationError, InvalidHashError, ValueError):
        return False


def create_access_token(data: dict) -> str:
    """Create a JWT access token with expiration."""
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + timedelta(
        minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES
    )
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_access_token(token: str) -> dict | None:
    """Decode and verify a JWT token. Returns payload or None."""
    try:
        payload = jwt.decode(
            token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM]
        )
        return payload
    except (jwt.InvalidTokenError, TypeError, ValueError):
        return None


def get_user_by_username(db: Session, username: str) -> User | None:
    """Find a user by username."""
    return db.query(User).filter(User.username == username).first()


def get_user_by_id(db: Session, user_id: int) -> User | None:
    """Find a user by ID."""
    return db.query(User).filter(User.id == user_id).first()


def create_user(db: Session, user_data: UserRegister) -> User:
    """Create a new user with hashed password."""
    new_user = User(
        username=user_data.username,
        email=user_data.email,
        password_hash=hash_password(user_data.password),
        display_name=user_data.display_name or user_data.username,
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    return new_user


def authenticate_user(db: Session, username: str, password: str) -> User | None:
    """Authenticate a user by username and password."""
    user = get_user_by_username(db, username)
    if not user:
        return None
    if not verify_password(password, str(user.password_hash)):
        return None
    return user
