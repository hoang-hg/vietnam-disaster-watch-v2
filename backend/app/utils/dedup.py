"""
Deduplication strategies for articles.
Helps identify duplicate articles from different sources.
"""

from datetime import datetime, timedelta
from difflib import SequenceMatcher
import hashlib
import logging
import re
from typing import Optional
from urllib.parse import parse_qs, urlparse

from sqlalchemy.orm import Session, defer

from ..models import Article

logger = logging.getLogger(__name__)


def normalize_url(url: str) -> str:
    """Normalize URL for comparison (remove tracking params, fragment, etc)."""
    try:
        parsed = urlparse(url)

        # Remove common tracking parameters
        params = parse_qs(parsed.query)
        tracking_params = {
            "utm_source",
            "utm_medium",
            "utm_campaign",
            "utm_content",
            "utm_term",
            "fbclid",
            "gclid",
            "msclkid",
            "ref",
            "source",
            "share",
            "oc",
        }
        cleaned_params = {k: v for k, v in params.items() if k.lower() not in tracking_params}

        # Reconstruct clean URL
        clean_query = (
            "&".join(f"{k}={'&'.join(v)}" for k, v in sorted(cleaned_params.items()))
            if cleaned_params
            else ""
        )

        normalized = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"

        # [OPTIMIZATION] Strip common suffixes and trailing slashes
        for suffix in ["/index.html", "/index.php", "/index.htm", "/default.aspx", "/index.aspx"]:
            if normalized.endswith(suffix):
                normalized = normalized[: -len(suffix)]

        if normalized.endswith("/"):
            normalized = normalized[:-1]

        if clean_query:
            normalized += f"?{clean_query}"

        return normalized.lower()
    except Exception:
        return url.lower()


def normalize_title(title: str) -> str:
    """Normalize title for similarity comparison."""
    # Remove special chars, convert to lowercase, collapse whitespace
    normalized = re.sub(r"[^\w\s]", "", title).lower()
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized


def title_similarity(title1: str, title2: str) -> float:
    """Calculate title similarity score (0..1)."""
    norm1 = normalize_title(title1)
    norm2 = normalize_title(title2)

    if not norm1 or not norm2:
        return 0.0

    # Use SequenceMatcher to compare
    matcher = SequenceMatcher(None, norm1, norm2)
    return matcher.ratio()


def find_duplicate_article(
    db: Session,
    domain: str,
    url: str,
    title: str,
    published_at: datetime,
    time_window_hours: int = 24,
) -> Optional[Article]:
    """
    Find potential duplicate article from a different source.

    Strategy:
    1. Check if exact same URL (normalized) in DB → definite duplicate
    2. Check if same/similar title + same domain + similar publish time → likely duplicate
    3. Check if similar title + different domain + similar publish time → potential duplicate

    Returns: Article if found (representing the original), None otherwise
    """

    try:
        norm_url = normalize_url(url)

        # Strategy 0: GLOBAL Check for exact URL match (ignoring time window)
        # This prevents UniqueConstraint violations for re-scraped old articles.
        # NOTE: Querying 'url' (Text) is performant because of the compound index 'uq_article_url' (domain, url).
        exact_match = (
            db.query(Article)
            .filter(
                Article.domain == domain,
                Article.url == url,  # Check raw URL first
            )
            .first()
        )

        if not exact_match:
            # Try matching raw input against normalized stored URLs (if any) or just exact match
            # Note: For performance, we check exact URL first.
            # For deeper check, we look at norm_url in Strategy 1.
            pass

        if exact_match:
            return exact_match

        # Candidates in time window
        candidates = (
            db.query(Article)
            .filter(
                Article.domain == domain,  # [OPTIMIZATION] Dedup is per-source
                Article.published_at >= published_at - timedelta(hours=time_window_hours),
                Article.published_at <= published_at + timedelta(hours=2),
            )
            .options(defer(Article.full_text), defer(Article.impact_details))
            .all()
        )

        # Strategy 1: exact normalized URL match against stored url or canonical_url
        for article in candidates:
            try:
                art_norm = normalize_url(article.canonical_url or article.url)
            except Exception:
                art_norm = normalize_url(article.url)
            if art_norm == norm_url:
                return article

        # Strategy 2: Exact title + domain + similar time
        for article in candidates:
            if article.domain == domain and article.title == title:
                return article

        # Strategy 3: Highly similar title (Fuzzy Match)
        # We only apply this within the SAME domain to catch title updates/re-posts.
        # Different domains are handled by the Event Matcher (gom nhóm sự kiện).
        threshold = 0.8  # Higher threshold for same-domain fuzzy match
        for candidate in candidates:
            if candidate.domain == domain:
                similarity = title_similarity(title, candidate.title)
                if similarity >= threshold:
                    return candidate

        return None
    except Exception as e:
        logger.warning(f"dedup check failed: {e}")
        return None


def get_article_hash(title: str, domain: str, url: str | None = None) -> str:
    """Create a hash for article dedup logging. Includes normalized url if provided."""
    parts = [domain, normalize_title(title)]
    if url:
        try:
            parts.append(normalize_url(url))
        except Exception:
            parts.append(url)
    key = "#".join(parts)
    return hashlib.md5(key.encode()).hexdigest()[:12]
