"""Authentication and authorization utilities - Async version."""

from datetime import datetime, timedelta, timezone
import logging
from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from passlib.context import CryptContext
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import User as UserModel
from .database import get_db
from .config import settings as app_settings

logger = logging.getLogger(__name__)

# Password hashing - Explicitly configured for security
pwd_context = CryptContext(schemes=["pbkdf2_sha256"], deprecated="auto")

oauth2_scheme_optional = OAuth2PasswordBearer(tokenUrl="api/auth/login", auto_error=False)


def verify_password(plain_password, hashed_password):
    """Verify a password against a hash."""
    return pwd_context.verify(plain_password, hashed_password)


def get_password_hash(password):
    """Hash a password."""
    return pwd_context.hash(password)


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    """Create a JWT access token."""
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=15)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, app_settings.secret_key, algorithm=app_settings.algorithm)
    return encoded_jwt


async def get_current_user(
    request: Request,
    token: Optional[str] = Depends(oauth2_scheme_optional),
    db: AsyncSession = Depends(get_db),
) -> UserModel:
    """
    Get current authenticated user from JWT token.

    Raises HTTPException if token is invalid or user not found.
    """
    # Fallback to query param if header is missing (common for window.open downloads)
    if not token:
        token = request.query_params.get("token_query")

    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Phiên làm việc đã hết hạn hoặc không hợp lệ. Vui lòng đăng nhập lại.",
        headers={"WWW-Authenticate": "Bearer"},
    )

    # Delegate to optional checker effectively, but raise if none
    user = await get_current_user_optional(token, db)
    if not user:
        raise credentials_exception
    return user


def get_current_admin(current_user: UserModel = Depends(get_current_user)):
    """Require admin role for the current user."""
    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Bạn không có quyền thực hiện hành động này.",
        )
    return current_user


async def get_current_user_optional(
    token: Optional[str] = Depends(oauth2_scheme_optional), db: AsyncSession = Depends(get_db)
) -> Optional[UserModel]:
    """
    Get current user from JWT token if valid, otherwise return None.

    This is useful for optional authentication endpoints.
    """
    if not token:
        return None
    try:
        payload = jwt.decode(token, app_settings.secret_key, algorithms=[app_settings.algorithm])
        email: str = payload.get("sub")
        ver: int = payload.get("ver")
        if email is None:
            return None
    except JWTError:
        return None

    # Use async query
    result = await db.execute(select(UserModel).filter(UserModel.email == email))
    user = result.scalar_one_or_none()
    if not user:
        return None

    # Security: Invalidate token if token_version has changed (e.g. password changed)
    if ver is not None and user.token_version != ver:
        logger.warning(
            f"[AUTH] Token version mismatch for {email}: expected {user.token_version}, got {ver}"
        )
        return None

    return user
