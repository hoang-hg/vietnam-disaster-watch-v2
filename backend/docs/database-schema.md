# Database Schema - Vietnam Disaster Watch

## Tổng Quan

Database sử dụng **PostgreSQL** với async SQLAlchemy ORM. Schema được quản lý bằng Alembic migrations.

## Entity Relationship Diagram

```
┌─────────────┐         ┌─────────────┐
│    User     │         │   Article   │
│─────────────│         │─────────────│
│ id (PK)     │         │ id (PK)     │
│ email       │◄────────┤ moderated_by│
│ password    │         │ event_id    │
│ role        │         │ ...         │
└─────────────┘         └──────┬──────┘
                                │
                                │ FK
                                ▼
                        ┌─────────────┐
                        │    Event    │
                        │─────────────│
                        │ id (PK)     │
                        │ key (UNIQUE)│
                        │ ...         │
                        └──────┬──────┘
                                │
                                │ 1:N
                                ▼
                        ┌─────────────┐
                        │Article (N)  │
                        └─────────────┘

┌─────────────┐         ┌─────────────┐
│    User     │         │   Event     │
│─────────────│         │─────────────│
│ id (PK)     │◄────────┤ id (PK)     │
└─────────────┘         └─────────────┘
        │                       │
        │                       │
        └───────────┬───────────┘
                    │
                    ▼
            ┌─────────────┐
            │ EventFollow │
            │─────────────│
            │ user_id (FK)│
            │ event_id(FK)│
            └─────────────┘
```

## Tables Chi Tiết

### 1. `users`

Người dùng hệ thống.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | INTEGER | PK, AUTO_INCREMENT | User ID |
| email | VARCHAR(255) | UNIQUE, NOT NULL, INDEX | Email đăng nhập |
| hashed_password | VARCHAR(255) | NOT NULL | Password đã hash |
| full_name | VARCHAR(255) | NULL | Tên đầy đủ |
| role | VARCHAR(20) | DEFAULT 'user', INDEX | Role: 'user' hoặc 'admin' |
| favorite_province | VARCHAR(64) | NULL | Tỉnh yêu thích |
| token_version | INTEGER | DEFAULT 1 | Version để invalidate tokens |
| created_at | TIMESTAMP | DEFAULT NOW() | Thời gian tạo |

**Indexes:**
- `idx_users_email`: Unique index trên email
- `idx_users_role`: Index trên role

### 2. `articles`

Tin tức thiên tai được crawl từ các nguồn.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | INTEGER | PK, AUTO_INCREMENT | Article ID |
| source | VARCHAR(64) | NOT NULL, INDEX | Nguồn tin (RSS feed name) |
| domain | VARCHAR(128) | NOT NULL, INDEX | Domain của website |
| title | TEXT | NOT NULL, INDEX | Tiêu đề bài viết |
| url | TEXT | NOT NULL | URL bài viết |
| canonical_url | TEXT | NULL, INDEX | Canonical URL (cho dedup) |
| published_at | TIMESTAMP | NOT NULL, INDEX | Thời gian publish |
| fetched_at | TIMESTAMP | DEFAULT NOW(), INDEX | Thời gian crawl |
| image_url | TEXT | NULL | URL hình ảnh |
| disaster_type | VARCHAR(32) | DEFAULT 'unknown', INDEX | Loại thiên tai |
| province | VARCHAR(64) | DEFAULT 'unknown', INDEX | Tỉnh/thành phố |
| commune | VARCHAR(128) | NULL, INDEX | Xã/phường |
| village | VARCHAR(128) | NULL, INDEX | Thôn/bản |
| route | VARCHAR(128) | NULL, INDEX | Tuyến đường |
| cause | TEXT | NULL | Nguyên nhân |
| characteristics | TEXT | NULL | Đặc điểm |
| location_description | TEXT | NULL | Mô tả địa điểm |
| landmark | VARCHAR(128) | NULL, INDEX | Địa danh |
| stage | VARCHAR(32) | DEFAULT 'INCIDENT', INDEX | Giai đoạn: INCIDENT, WARNING, RECOVERY |
| event_time | TIMESTAMP | NULL | Thời gian xảy ra sự kiện |
| deaths | INTEGER | NULL | Số người chết |
| missing | INTEGER | NULL | Số người mất tích |
| injured | INTEGER | NULL | Số người bị thương |
| damage_billion_vnd | FLOAT | NULL | Thiệt hại (tỷ VNĐ) |
| agency | VARCHAR(256) | NULL | Cơ quan báo cáo |
| summary | TEXT | NULL | Tóm tắt |
| full_text | TEXT | NULL | Nội dung đầy đủ |
| is_broken | BOOLEAN | DEFAULT FALSE, INDEX | URL có bị broken không |
| impact_details | JSONB | NULL | Chi tiết tác động (JSON) |
| event_id | INTEGER | FK(events.id), NULL, INDEX | Event liên kết |
| moderated_by | INTEGER | FK(users.id), NULL | Admin đã moderate |
| moderated_at | TIMESTAMP | NULL | Thời gian moderate |
| needs_verification | BOOLEAN | DEFAULT FALSE | Cần xác minh |
| status | VARCHAR(20) | DEFAULT 'pending', INDEX | Status: pending, approved, rejected |
| score | FLOAT | NULL | Điểm số từ NLP |
| news_hash | VARCHAR(64) | NULL, INDEX | Hash để deduplication |

**Indexes:**
- `idx_articles_source`: Index trên source
- `idx_articles_disaster_type`: Index trên disaster_type
- `idx_articles_province`: Index trên province
- `idx_articles_status`: Index trên status
- `idx_articles_event_id`: Foreign key index
- `idx_articles_published_at`: Index trên published_at
- `idx_articles_canonical_url`: Index trên canonical_url
- `idx_articles_news_hash`: Index trên news_hash

**Relationships:**
- `event`: Many-to-One với `Event`
- `moderator`: Many-to-One với `User` (moderated_by)

### 3. `events`

Sự kiện thiên tai được cluster từ nhiều articles.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | INTEGER | PK, AUTO_INCREMENT | Event ID |
| key | VARCHAR(256) | UNIQUE, NOT NULL, INDEX | Clustering key (disaster_type|province|timestamp) |
| title | TEXT | NOT NULL, INDEX | Tiêu đề sự kiện |
| disaster_type | VARCHAR(32) | NOT NULL, INDEX | Loại thiên tai |
| province | VARCHAR(64) | NOT NULL, INDEX | Tỉnh/thành phố |
| commune | VARCHAR(128) | NULL, INDEX | Xã/phường |
| village | VARCHAR(128) | NULL, INDEX | Thôn/bản |
| route | VARCHAR(128) | NULL, INDEX | Tuyến đường |
| cause | TEXT | NULL | Nguyên nhân |
| characteristics | TEXT | NULL | Đặc điểm |
| location_description | TEXT | NULL | Mô tả địa điểm |
| landmark | VARCHAR(128) | NULL, INDEX | Địa danh |
| stage | VARCHAR(32) | DEFAULT 'INCIDENT', INDEX | Giai đoạn |
| started_at | TIMESTAMP | NOT NULL, INDEX | Thời gian bắt đầu |
| last_updated_at | TIMESTAMP | NOT NULL, INDEX | Thời gian cập nhật cuối |
| deaths | INTEGER | NULL | Tổng số người chết |
| missing | INTEGER | NULL | Tổng số người mất tích |
| injured | INTEGER | NULL | Tổng số người bị thương |
| damage_billion_vnd | FLOAT | NULL | Tổng thiệt hại |
| lat | FLOAT | NULL | Vĩ độ |
| lon | FLOAT | NULL | Kinh độ |
| details | JSONB | NULL | Chi tiết bổ sung (JSON) |
| confidence | FLOAT | DEFAULT 0.0 | Độ tin cậy |
| sources_count | INTEGER | DEFAULT 0 | Số lượng sources |
| is_approved | BOOLEAN | DEFAULT FALSE, INDEX | Đã được approve chưa |

**Indexes:**
- `idx_events_key`: Unique index trên key
- `idx_events_disaster_type`: Index trên disaster_type
- `idx_events_province`: Index trên province
- `idx_events_started_at`: Index trên started_at
- `idx_events_lat_lon`: Composite index trên (lat, lon) cho spatial queries
- `idx_events_is_approved`: Index trên is_approved

**Relationships:**
- `articles`: One-to-Many với `Article`

### 4. `crowdsourced_reports`

Báo cáo từ cộng đồng.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | INTEGER | PK, AUTO_INCREMENT | Report ID |
| user_id | INTEGER | FK(users.id), NULL | User tạo report |
| disaster_type | VARCHAR(32) | NOT NULL | Loại thiên tai |
| province | VARCHAR(64) | NOT NULL | Tỉnh/thành phố |
| ... | ... | ... | (tương tự Article) |
| event_id | INTEGER | FK(events.id), NULL | Event liên kết |
| status | VARCHAR(20) | DEFAULT 'pending' | Status: pending, approved, rejected |
| created_at | TIMESTAMP | DEFAULT NOW() | Thời gian tạo |

**Relationships:**
- `user`: Many-to-One với `User`
- `event`: Many-to-One với `Event`

### 5. `event_follows`

Người dùng theo dõi events.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| user_id | INTEGER | FK(users.id), PK | User ID |
| event_id | INTEGER | FK(events.id), PK | Event ID |
| created_at | TIMESTAMP | DEFAULT NOW() | Thời gian follow |

**Composite Primary Key:** (user_id, event_id)

### 6. `notifications`

Thông báo cho người dùng.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | INTEGER | PK, AUTO_INCREMENT | Notification ID |
| user_id | INTEGER | FK(users.id), NOT NULL, INDEX | User nhận notification |
| event_id | INTEGER | FK(events.id), NULL | Event liên quan |
| article_id | INTEGER | FK(articles.id), NULL | Article liên quan |
| type | VARCHAR(32) | NOT NULL | Loại notification |
| title | VARCHAR(255) | NOT NULL | Tiêu đề |
| message | TEXT | NULL | Nội dung |
| is_read | BOOLEAN | DEFAULT FALSE, INDEX | Đã đọc chưa |
| created_at | TIMESTAMP | DEFAULT NOW(), INDEX | Thời gian tạo |

**Indexes:**
- `idx_notifications_user_id`: Index trên user_id
- `idx_notifications_is_read`: Index trên is_read
- `idx_notifications_created_at`: Index trên created_at

### 7. `blacklist`

URLs bị blacklist (spam, rejected).

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | INTEGER | PK, AUTO_INCREMENT | Blacklist ID |
| news_hash | VARCHAR(64) | UNIQUE, NOT NULL, INDEX | Hash của URL |
| reason | TEXT | NULL | Lý do blacklist |
| created_at | TIMESTAMP | DEFAULT NOW() | Thời gian tạo |

### 8. `crawler_status`

Trạng thái crawler cho mỗi source.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | INTEGER | PK, AUTO_INCREMENT | Status ID |
| source_name | VARCHAR(64) | UNIQUE, NOT NULL, INDEX | Tên source |
| last_crawl_at | TIMESTAMP | NULL | Lần crawl cuối |
| last_success_at | TIMESTAMP | NULL | Lần thành công cuối |
| last_error | TEXT | NULL | Lỗi cuối cùng |
| articles_count | INTEGER | DEFAULT 0 | Số articles đã crawl |
| status | VARCHAR(20) | DEFAULT 'active' | Status: active, paused, error |

### 9. `rescue_hotlines`

Hotline cứu hộ các tỉnh.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | INTEGER | PK, AUTO_INCREMENT | Hotline ID |
| province | VARCHAR(64) | NOT NULL, INDEX | Tỉnh/thành phố |
| phone | VARCHAR(20) | NOT NULL | Số điện thoại |
| description | TEXT | NULL | Mô tả |
| updated_at | TIMESTAMP | DEFAULT NOW() | Thời gian cập nhật |

### 10. `ai_feedback`

Feedback cho AI để cải thiện scoring.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | INTEGER | PK, AUTO_INCREMENT | Feedback ID |
| article_id | INTEGER | FK(articles.id), NULL | Article liên quan |
| user_id | INTEGER | FK(users.id), NULL | User feedback |
| feedback_type | VARCHAR(32) | NOT NULL | Loại feedback |
| details | JSONB | NULL | Chi tiết (JSON) |
| created_at | TIMESTAMP | DEFAULT NOW() | Thời gian tạo |

## Relationships Summary

- **User** → **Article** (1:N via `moderated_by`)
- **User** → **CrowdsourcedReport** (1:N)
- **User** → **EventFollow** (1:N)
- **User** → **Notification** (1:N)
- **Event** → **Article** (1:N)
- **Event** → **CrowdsourcedReport** (1:N)
- **Event** → **EventFollow** (1:N)

## Indexes Strategy

### Performance Indexes
- Foreign keys: Tất cả FK đều có index
- Filtering columns: `disaster_type`, `province`, `status`, `stage`
- Time-based queries: `published_at`, `started_at`, `created_at`
- Spatial queries: Composite index `(lat, lon)` cho events và reports

### Unique Constraints
- `users.email`: Unique
- `events.key`: Unique clustering key
- `blacklist.news_hash`: Unique
- `event_follows(user_id, event_id)`: Composite unique

## Migration Management

Migrations được quản lý bằng **Alembic**:
- Location: `alembic/versions/`
- Command: `alembic upgrade head`
- Auto-generate: `alembic revision --autogenerate -m "description"`

## Data Types

- **Timestamps**: `TIMESTAMP` (UTC)
- **JSON**: `JSONB` (PostgreSQL) cho flexible data
- **Text**: `TEXT` cho nội dung dài, `VARCHAR(n)` cho strings có độ dài giới hạn
- **Booleans**: `BOOLEAN` với DEFAULT FALSE
- **Floats**: `FLOAT` cho số thực (damage, coordinates, scores)
