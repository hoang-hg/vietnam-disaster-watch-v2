# Vietnam Disaster Watch - Backend API

API backend cho hệ thống theo dõi thiên tai tại Việt Nam, tự động thu thập và phân loại tin tức từ các nguồn RSS và báo điện tử.

## 🚀 Quick Start

```bash
# Install dependencies
uv sync

# Setup environment
cp .env.example .env
# Edit .env với database URL và các config cần thiết

# Run migrations
alembic upgrade head

# Start server
uv run uvicorn app.main:app --reload
```

API docs: http://localhost:8000/docs

## 📁 Cấu Trúc Dự Án

```
app/
├── api/v1/          # API endpoints (REST)
├── core/            # Core functionality (config, database, auth)
├── middleware/      # Middleware (error handling, logging)
├── models/          # Database models
├── repositories/    # Data access layer
├── schemas/         # Pydantic schemas
├── services/        # Business logic layer
├── tasks/           # Background tasks (crawler, monitoring)
└── utils/           # Utilities (NLP, caching, etc.)
```

## 🏗️ Kiến Trúc

Dự án sử dụng **Clean Architecture** với các layer:

- **API Layer**: FastAPI routers xử lý HTTP requests
- **Service Layer**: Business logic và orchestration
- **Repository Layer**: Data access abstraction
- **Model Layer**: Database models (SQLAlchemy)

Xem chi tiết tại [docs/system-design.md](docs/system-design.md)

## 🗄️ Database

PostgreSQL với async SQLAlchemy. Schema và relationships xem tại [docs/database-schema.md](docs/database-schema.md)

## 🔧 Development

```bash
# Format code
uv run ruff format .

# Lint code
uv run ruff check .

# Run pre-commit hooks
pre-commit run --all-files
```

## 📚 Documentation

- [System Design](docs/system-design.md) - Kiến trúc hệ thống
- [Database Schema](docs/database-schema.md) - Thiết kế database
- [API Docs](http://localhost:8000/docs) - Swagger UI
