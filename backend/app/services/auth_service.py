"""Authentication service - Business logic layer for authentication."""

from datetime import timedelta
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from ..core import auth
from ..core.config import settings
from ..models import User
from ..repositories.user_repository import UserRepository


class AuthService:
    """Service for authentication business logic."""

    def __init__(self, repository: UserRepository):
        """
        Initialize auth service.

        Args:
            repository: User repository instance
        """
        self.repository = repository

    async def register_user(
        self,
        email: str,
        password: str,
        full_name: Optional[str] = None,
        favorite_province: Optional[str] = None,
    ) -> User:
        """
        Register a new user.

        Args:
            email: User email
            password: Plain text password
            full_name: Optional full name
            favorite_province: Optional favorite province

        Returns:
            Created user

        Raises:
            ValueError: If user already exists
        """
        # Check if user exists
        existing_user = await self.repository.get_by_email(email)
        if existing_user:
            raise ValueError("Email này đã được đăng ký.")

        # Determine role
        role = "user"
        if email in settings.fixed_admin_emails:
            role = "admin"

        # Hash password
        hashed_password = auth.get_password_hash(password)

        # Create user
        user = await self.repository.create_user(
            email=email,
            hashed_password=hashed_password,
            full_name=full_name,
            role=role,
            favorite_province=favorite_province,
        )

        await self.repository.session.commit()
        return user

    async def authenticate_user(
        self,
        email: str,
        password: str,
    ) -> Optional[User]:
        """
        Authenticate a user.

        Args:
            email: User email
            password: Plain text password

        Returns:
            User if authenticated, None otherwise
        """
        user = await self.repository.get_by_email(email)
        if not user:
            return None

        if not auth.verify_password(password, user.hashed_password):
            return None

        return user

    async def create_access_token_for_user(self, user: User) -> str:
        """
        Create JWT access token for a user.

        Args:
            user: User instance

        Returns:
            JWT access token string
        """
        access_token_expires = timedelta(minutes=settings.access_token_expire_minutes)
        access_token = auth.create_access_token(
            data={"sub": user.email, "ver": user.token_version}, expires_delta=access_token_expires
        )
        return access_token

    async def change_password(
        self,
        user_id: int,
        current_password: str,
        new_password: str,
    ) -> bool:
        """
        Change user password.

        Args:
            user_id: User ID
            current_password: Current password
            new_password: New password

        Returns:
            True if successful

        Raises:
            ValueError: If current password is incorrect or new password same as old
        """
        user = await self.repository.get_by_id(user_id)
        if not user:
            raise ValueError("User not found")

        # Verify current password
        if not auth.verify_password(current_password, user.hashed_password):
            raise ValueError("Mật khẩu hiện tại không đúng.")

        # Check if new password is different
        if current_password == new_password:
            raise ValueError("Mật khẩu mới không được trùng với mật khẩu cũ.")

        # Update password
        hashed_password = auth.get_password_hash(new_password)
        await self.repository.update_password(user_id, hashed_password)
        await self.repository.session.commit()

        return True

    async def reset_password(
        self,
        email: str,
        new_password: str,
        admin_secret: str,
    ) -> bool:
        """
        Reset user password (admin only).

        Args:
            email: User email
            new_password: New password
            admin_secret: Admin secret key

        Returns:
            True if successful

        Raises:
            ValueError: If admin secret is invalid or user not found
        """
        # Verify admin secret
        if admin_secret != settings.admin_reset_secret:
            raise ValueError(
                "Chức năng tự đặt lại mật khẩu đang tạm khóa (chưa có Email SMTP). Vui lòng liên hệ Admin để cấp lại mật khẩu."
            )

        user = await self.repository.get_by_email(email)
        if not user:
            raise ValueError("Tài khoản với email này không tồn tại.")

        # Update password
        hashed_password = auth.get_password_hash(new_password)
        await self.repository.update_password(user.id, hashed_password)
        await self.repository.session.commit()

        return True

    async def update_user_preferences(
        self,
        user_id: int,
        favorite_province: Optional[str] = None,
    ) -> Optional[User]:
        """
        Update user preferences.

        Args:
            user_id: User ID
            favorite_province: Optional favorite province

        Returns:
            Updated user or None if not found
        """
        user = await self.repository.update_preferences(
            user_id=user_id,
            favorite_province=favorite_province,
        )
        if user:
            await self.repository.session.commit()
        return user
