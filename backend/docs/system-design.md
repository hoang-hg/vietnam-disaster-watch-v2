# System Design - Vietnam Disaster Watch Backend

## Tổng Quan

Hệ thống backend được xây dựng theo **Clean Architecture** với mục tiêu:
- Tách biệt rõ ràng giữa các layers
- Dễ test và maintain
- Hỗ trợ async operations cho performance
- Scalable và extensible

## Kiến Trúc Tổng Thể

```
┌─────────────────────────────────────────────────────────┐
│                    API Layer (FastAPI)                   │
│  ┌──────────┐  ┌──────────┐  ┌──────────┐            │
│  │ Articles │  │  Events  │  │  Users   │  ...        │
│  └──────────┘  └──────────┘  └──────────┘            │
└─────────────────────────────────────────────────────────┘
                          │
                          ▼
┌─────────────────────────────────────────────────────────┐
│                  Service Layer                           │
│  ┌──────────────┐  ┌──────────────┐                    │
│  │ArticleService│  │ EventService │  ...                │
│  └──────────────┘  └──────────────┘                    │
└─────────────────────────────────────────────────────────┘
                          │
                          ▼
┌─────────────────────────────────────────────────────────┐
│              Repository Layer                            │
│  ┌──────────────┐  ┌──────────────┐                    │
│  │ArticleRepo   │  │ EventRepo    │  ...                │
│  └──────────────┘  └──────────────┘                    │
└─────────────────────────────────────────────────────────┘
                          │
                          ▼
┌─────────────────────────────────────────────────────────┐
│                  Database Layer                         │
│              PostgreSQL (Async)                          │
└─────────────────────────────────────────────────────────┘
```

## Các Layer Chi Tiết

### 1. API Layer (`app/api/v1/`)

**Trách nhiệm:**
- Xử lý HTTP requests/responses
- Validation input (Pydantic schemas)
- Authentication & Authorization
- Rate limiting

**Cấu trúc:**
```
api/v1/
├── admin.py      # Admin endpoints
├── articles.py   # Article endpoints
├── auth.py       # Authentication endpoints
├── events.py     # Event endpoints
├── health.py     # Health check
├── stats.py      # Statistics endpoints
└── users.py      # User endpoints
```

**Pattern:**
- Mỗi router chỉ xử lý HTTP concerns
- Delegate business logic sang Service layer
- Sử dụng dependency injection cho services

### 2. Service Layer (`app/services/`)

**Trách nhiệm:**
- Business logic và rules
- Orchestration giữa các repositories
- Caching strategy
- Event notifications

**Các Services:**
- `ArticleService`: Quản lý articles (approve, reject, filter)
- `EventService`: Quản lý events (create, update, match)
- `UserService`: Quản lý users và preferences
- `EventMatcher`: Logic matching articles với events
- `AuthService`: Authentication logic
- `CrawlerService`: Crawler status management

**Pattern:**
- Services nhận Repository instances qua constructor
- Methods là async để hỗ trợ async database operations
- Business rules được encapsulate trong services

### 3. Repository Layer (`app/repositories/`)

**Trách nhiệm:**
- Data access abstraction
- CRUD operations
- Query optimization
- Transaction management

**Base Repository:**
```python
class BaseRepository(Generic[ModelType]):
    async def get(id: int) -> Optional[ModelType]
    async def create(data: dict) -> ModelType
    async def update(id: int, data: dict) -> ModelType
    async def delete(id: int) -> bool
    async def list(filters: dict) -> List[ModelType]
```

**Specific Repositories:**
- `ArticleRepository`: Article queries với filtering
- `EventRepository`: Event queries với spatial queries
- `UserRepository`: User management
- `NotificationRepository`: Notification management

**Pattern:**
- Generic base repository cho CRUD cơ bản
- Specific repositories extend với custom queries
- Tất cả operations là async

### 4. Model Layer (`app/models/`)

**Trách nhiệm:**
- Database schema definition
- Relationships
- Constraints và indexes

**Models:**
- `Article`: Tin tức thiên tai
- `Event`: Sự kiện thiên tai (clustered từ articles)
- `User`: Người dùng
- `CrowdsourcedReport`: Báo cáo từ cộng đồng
- `Notification`: Thông báo
- `EventFollow`: Theo dõi events
- `Blacklist`: Blacklist URLs
- `CrawlerStatus`: Trạng thái crawler
- `RescueHotline`: Hotline cứu hộ
- `AiFeedback`: Feedback cho AI

## Background Tasks (`app/tasks/`)

### Crawler Task (`tasks/crawler.py`)

**Chức năng:**
- Crawl RSS feeds từ các nguồn tin
- Parse và extract thông tin thiên tai
- NLP processing để phân loại
- Deduplication
- Auto-approve hoặc pending dựa trên scoring

**Schedule:**
- Tier 1 sources: Mỗi 90 phút
- Tier 2 sources: Mỗi 180 phút
- Full crawl: Mỗi 360 phút

### Source Monitor (`tasks/source_monitor.py`)

**Chức năng:**
- Monitor health của các RSS sources
- Check connectivity và response time
- Log status vào `source_status.json`

**Schedule:** Mỗi 720 phút (12 giờ)

## Core Components (`app/core/`)

### Database (`core/database.py`)
- Async SQLAlchemy engine
- Session management
- Connection pooling

### Authentication (`core/auth.py`)
- JWT token generation/validation
- Password hashing
- User authentication

### Configuration (`core/config.py`)
- Pydantic Settings
- Environment variables
- Default values

### Exceptions (`core/exceptions.py`)
- Custom exception classes
- Standardized error responses

### Sources (`core/sources.py`)
- Source definitions
- Disaster keywords và patterns
- NLP rules

### Broadcast (`core/broadcast.py`)
- Server-Sent Events (SSE)
- Real-time updates
- Event broadcasting

### WebSocket (`core/ws.py`)
- WebSocket connection management
- Real-time messaging

## Middleware (`app/middleware/`)

### Error Handler (`middleware/error_handler.py`)
- Global exception handling
- Standardized error responses
- Request ID tracking

### Logging (`middleware/logging_middleware.py`)
- Request/response logging
- Request ID generation
- Performance tracking

### Rate Limiter (`middleware/limiter.py`)
- Rate limiting với slowapi
- IP-based limiting

## Utilities (`app/utils/`)

### NLP (`utils/nlp.py`)
- Vietnamese text processing
- Disaster keyword matching
- Province normalization
- Scoring algorithms

### Cache (`utils/cache.py`)
- Redis caching với memory fallback
- Cache invalidation
- Distributed locking

### Deduplication (`utils/dedup.py`)
- Article deduplication
- URL normalization
- Hash-based matching

### HTML Scraper (`utils/html_scraper.py`)
- Fallback scraping khi không có RSS
- Metadata extraction
- Content parsing

## Data Flow

### Article Processing Flow

```
RSS Feed → Crawler → NLP Processing → Scoring → 
  ├─ Auto-approve (high score) → Event Matching → Notification
  └─ Pending (low score) → Admin Review
```

### Event Matching Flow

```
New Article → EventMatcher Service → 
  ├─ Find existing event (same disaster_type + province + time)
  └─ Create new event → Broadcast → Notifications
```

### API Request Flow

```
HTTP Request → Middleware → Router → Service → Repository → Database
                                                      ↓
HTTP Response ← Middleware ← Router ← Service ← Repository ← Database
```

## Caching Strategy

- **Articles**: Cache latest articles với filters
- **Stats**: Cache statistics với TTL
- **Events**: Cache event details
- **Invalidation**: On create/update/delete operations

## Error Handling

- Custom exceptions cho các error types
- Global exception handler
- Standardized error response format
- Request ID cho tracing

## Security

- JWT authentication
- Password hashing (pbkdf2_sha256)
- Token versioning (invalidate on password change)
- Rate limiting
- Input validation (Pydantic)

## Performance Optimizations

- Async operations (asyncpg)
- Connection pooling
- Query optimization với indexes
- Caching strategy
- Keyset pagination
- Batch operations

## Scalability

- Stateless API design
- Horizontal scaling support
- Redis for shared cache
- Background tasks với APScheduler
- Database connection pooling
