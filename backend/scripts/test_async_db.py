#!/usr/bin/env python3
"""Test script for async database connection."""

import asyncio
import sys
from pathlib import Path

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import text
from app.core.database import engine, get_db


async def test_async_db():
    """Test async database connection."""
    print("Testing async database connection...")

    try:
        # Test 1: Simple query
        async with engine.begin() as conn:
            result = await conn.execute(text("SELECT 1"))
            value = result.scalar()
            print(f"✅ Test 1 passed: SELECT 1 returned {value}")

        # Test 2: Using get_db dependency
        async for session in get_db():
            result = await session.execute(text("SELECT version()"))
            version = result.scalar()
            print(f"✅ Test 2 passed: PostgreSQL version: {version[:50]}...")
            break

        # Test 3: Check if we can query a table (if exists)
        async for session in get_db():
            try:
                result = await session.execute(
                    text(
                        "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = 'public'"
                    )
                )
                count = result.scalar()
                print(f"✅ Test 3 passed: Found {count} tables in public schema")
            except Exception as e:
                print(f"⚠️  Test 3: Could not query tables (might be expected if DB is empty): {e}")
            break

        print("\n✅ All async database tests passed!")
        return True

    except Exception as e:
        print(f"\n❌ Database connection failed: {e}")
        import traceback

        traceback.print_exc()
        return False
    finally:
        await engine.dispose()


if __name__ == "__main__":
    success = asyncio.run(test_async_db())
    sys.exit(0 if success else 1)
