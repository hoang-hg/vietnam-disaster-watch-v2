"""User repository - Data access layer for users."""

from typing import Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .base import BaseRepository
from ..models import User


class UserRepository(BaseRepository[User]):
    """Repository for User model."""

    def __init__(self, session: AsyncSession):
        super().__init__(User, session)

    async def get_by_email(self, email: str) -> Optional[User]:
        """Get user by email."""
        result = await self.session.execute(select(User).filter(User.email == email))
        return result.scalar_one_or_none()

    async def create_user(
        self,
        email: str,
        hashed_password: str,
        full_name: Optional[str] = None,
        role: str = "user",
        favorite_province: Optional[str] = None,
    ) -> User:
        """Create a new user."""
        user = User(
            email=email,
            hashed_password=hashed_password,
            full_name=full_name,
            role=role,
            favorite_province=favorite_province,
        )
        self.session.add(user)
        await self.session.flush()
        await self.session.refresh(user)
        return user

    async def update_password(self, user_id: int, new_hashed_password: str) -> Optional[User]:
        """Update user password and increment token version."""
        user = await self.get_by_id(user_id)
        if not user:
            return None

        user.hashed_password = new_hashed_password
        user.token_version += 1
        await self.session.flush()
        await self.session.refresh(user)
        return user

    async def update_preferences(
        self,
        user_id: int,
        favorite_province: Optional[str] = None,
    ) -> Optional[User]:
        """Update user preferences."""
        return await self.update(user_id, favorite_province=favorite_province)
