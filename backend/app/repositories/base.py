"""Base repository for Clean Architecture - Data Access Layer."""

from typing import Generic, TypeVar, Optional, List, Type, Any, Dict
from sqlalchemy import select, update, delete
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

# Generic type variables for repository pattern
ModelType = TypeVar("ModelType")


class BaseRepository(Generic[ModelType]):
    """
    Base repository with common CRUD operations.

    Generic types:
        ModelType: SQLAlchemy model class

    Note: CreateSchemaType and UpdateSchemaType can be used in type hints
    for better IDE support, but are not required as generic parameters.
    """

    def __init__(self, model: Type[ModelType], session: AsyncSession):
        """
        Initialize repository.

        Args:
            model: SQLAlchemy model class
            session: Async database session
        """
        self.model = model
        self.session = session

    async def get(self, id: int) -> Optional[ModelType]:
        """
        Get entity by ID.

        Args:
            id: Entity ID

        Returns:
            Entity instance or None if not found
        """
        result = await self.session.execute(select(self.model).filter(self.model.id == id))
        return result.scalar_one_or_none()

    async def get_by_id(self, id: int) -> Optional[ModelType]:
        """Alias for get() method."""
        return await self.get(id)

    async def get_multi(
        self, skip: int = 0, limit: int = 100, order_by: Optional[str] = None
    ) -> List[ModelType]:
        """
        Get multiple entities with pagination.

        Args:
            skip: Number of records to skip
            limit: Maximum number of records to return
            order_by: Attribute name to order by (descending)

        Returns:
            List of entity instances
        """
        stmt = select(self.model)

        if order_by:
            # Simple ordering by attribute name
            if hasattr(self.model, order_by):
                order_attr = getattr(self.model, order_by)
                stmt = stmt.order_by(order_attr.desc())

        stmt = stmt.offset(skip).limit(limit)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_all(
        self, skip: int = 0, limit: int = 100, order_by: Optional[str] = None
    ) -> List[ModelType]:
        """Alias for get_multi() method."""
        return await self.get_multi(skip, limit, order_by)

    async def create(self, **kwargs: Any) -> ModelType:
        """
        Create a new entity.

        Args:
            **kwargs: Entity attributes

        Returns:
            Created entity instance
        """
        instance = self.model(**kwargs)
        self.session.add(instance)
        await self.session.flush()
        await self.session.refresh(instance)
        return instance

    async def update(self, id: int, **kwargs: Any) -> Optional[ModelType]:
        """
        Update an entity by ID.

        Args:
            id: Entity ID
            **kwargs: Attributes to update (None values are ignored)

        Returns:
            Updated entity instance or None if not found
        """
        # Remove None values
        update_data = {k: v for k, v in kwargs.items() if v is not None}

        if not update_data:
            return await self.get(id)

        stmt = (
            update(self.model)
            .filter(self.model.id == id)
            .values(**update_data)
            .execution_options(synchronize_session="fetch")
        )
        await self.session.execute(stmt)
        await self.session.flush()

        return await self.get(id)

    async def delete(self, id: int) -> bool:
        """
        Delete an entity by ID.

        Args:
            id: Entity ID

        Returns:
            True if deleted, False if not found
        """
        instance = await self.get(id)
        if not instance:
            return False

        await self.session.delete(instance)
        await self.session.flush()
        return True

    async def count(self, **filters: Any) -> int:
        """
        Count entities matching filters.

        Args:
            **filters: Filter conditions (attribute=value)

        Returns:
            Number of matching entities
        """
        from sqlalchemy import func

        stmt = select(func.count(self.model.id))

        for key, value in filters.items():
            if hasattr(self.model, key):
                stmt = stmt.filter(getattr(self.model, key) == value)

        result = await self.session.execute(stmt)
        return result.scalar() or 0

    async def exists(self, **filters: Any) -> bool:
        """
        Check if entity exists matching filters.

        Args:
            **filters: Filter conditions (attribute=value)

        Returns:
            True if at least one entity matches, False otherwise
        """
        stmt = select(self.model)

        for key, value in filters.items():
            if hasattr(self.model, key):
                stmt = stmt.filter(getattr(self.model, key) == value)

        stmt = stmt.limit(1)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none() is not None
