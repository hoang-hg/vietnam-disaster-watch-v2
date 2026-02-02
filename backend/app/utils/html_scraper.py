# -*- coding: utf-8 -*-
"""
HTML scraper module for Vietnamese news websites without RSS feeds.

This module provides fallback scraping capabilities when RSS feeds are unavailable.
It extracts articles from news listing pages with disaster keyword filtering.
"""

import asyncio
from datetime import datetime, timezone
import logging
import random
import re
import time
from typing import List, Optional

import httpx

from ..core.config import settings

logger = logging.getLogger(__name__)

try:
    from bs4 import BeautifulSoup

    _HAS_BS4 = True
except ImportError:
    _HAS_BS4 = False

try:
    from playwright.async_api import async_playwright

    _HAS_PLAYWRIGHT = True
except ImportError:
    _HAS_PLAYWRIGHT = False

# Standardized Disaster Groups and Negative Patterns are handled via nlp module calls directly
# to avoid circular imports and stale references.


def extract_metadata(soup: BeautifulSoup) -> dict:
    """
    Extracts high-quality metadata from SEO Meta Tags (OpenGraph, Twitter).
    """
    meta_data = {
        "image": None,
        "description": None,
        "title": None,
        "published_time": None,
        "canonical": None,
    }

    if not soup:
        return meta_data

    # 1. Image Priority: og:image -> twitter:image -> schema:image
    img_selectors = [
        {"property": "og:image"},
        {"property": "og:image:url"},
        {"property": "og:image:secure_url"},
        {"name": "twitter:image"},
        {"name": "twitter:image:src"},
        {"itemprop": "image"},
    ]
    for sel in img_selectors:
        tag = soup.find("meta", attrs=sel)
        if tag and tag.get("content"):
            meta_data["image"] = tag["content"]
            break

    # 2. Description Priority: og:description -> twitter:description -> description
    desc_selectors = [
        {"property": "og:description"},
        {"name": "twitter:description"},
        {"name": "description"},
        {"itemprop": "description"},
    ]
    for sel in desc_selectors:
        tag = soup.find("meta", attrs=sel)
        if tag and tag.get("content"):
            meta_data["description"] = tag["content"]
            break

    # 3. Title Priority: og:title -> twitter:title -> title tag
    title_selectors = [
        {"property": "og:title"},
        {"name": "twitter:title"},
        {"itemprop": "headline"},
    ]
    for sel in title_selectors:
        tag = soup.find("meta", attrs=sel)
        if tag and tag.get("content"):
            meta_data["title"] = tag["content"]
            break

    # 4. Published Time
    time_selectors = [
        {"property": "article:published_time"},
        {"property": "article:modified_time"},
        {"name": "pubdate"},
        {"name": "publish-date"},
        {"itemprop": "datePublished"},
    ]
    for sel in time_selectors:
        tag = soup.find("meta", attrs=sel)
        if tag and tag.get("content"):
            meta_data["published_time"] = tag["content"]
            break

    # 5. Canonical URL
    canon_tag = soup.find("link", rel="canonical")
    if canon_tag and canon_tag.get("href"):
        meta_data["canonical"] = canon_tag["href"]

    return meta_data


def contains_disaster_keywords(text: str) -> bool:
    """Check if text contains disaster keywords using centralized NLP logic."""
    from . import nlp

    return nlp.contains_disaster_keywords(text)


class HTMLScraper:
    """Scrapes news articles from websites without RSS feeds."""

    _shared_client: Optional[httpx.AsyncClient] = None

    def __init__(self, timeout: int = 15):
        if not _HAS_BS4:
            logger.warning("BeautifulSoup4 not available - HTML scraping disabled")

        self.timeout = timeout
        self.default_ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"

    async def get_client(self) -> httpx.AsyncClient:
        """Get or create singleton httpx client for connection pooling."""
        if HTMLScraper._shared_client is None or HTMLScraper._shared_client.is_closed:
            limits = httpx.Limits(max_connections=100, max_keepalive_connections=20)
            HTMLScraper._shared_client = httpx.AsyncClient(
                timeout=self.timeout,
                follow_redirects=True,
                limits=limits,
                headers={"User-Agent": self.default_ua},
            )
        return HTMLScraper._shared_client

    @classmethod
    async def close_client(cls):
        """Close the shared httpx client."""
        if cls._shared_client and not cls._shared_client.is_closed:
            await cls._shared_client.aclose()
            cls._shared_client = None

    async def _get_with_retry(self, url: str) -> Optional[str]:
        """Fetch URL with retries, random User-Agent, and Playwright fallback."""

        for attempt in range(3):
            # INNER JITTER: Sleep between attempts and between different sources
            await asyncio.sleep(random.uniform(0.5, 2.0))

            try:
                ua = (
                    random.choice(settings.user_agents)
                    if hasattr(settings, "user_agents") and settings.user_agents
                    else self.default_ua
                )
                headers = {"User-Agent": ua}

                # If we have proxies, use a one-off client for this request to rotate IPs effectively
                if settings.crawler_proxies:
                    proxy = random.choice(settings.crawler_proxies)
                    async with httpx.AsyncClient(
                        proxy=proxy, timeout=self.timeout, follow_redirects=True, verify=False
                    ) as client:
                        response = await client.get(url, headers=headers)
                        response.raise_for_status()
                else:
                    client = await self.get_client()
                    response = await client.get(url, headers=headers)
                    response.raise_for_status()

                html = response.text
                # Check for Cloudflare or empty content
                if "cloudflare" in html.lower() or len(html) < 500:
                    if _HAS_PLAYWRIGHT:
                        logger.info(
                            f"Detected Cloudflare or empty content at {url}, trying Playwright..."
                        )
                        pw_res = await fetch_with_playwright(url, timeout=20)
                        if pw_res:
                            return pw_res["html"]

                return html
            except httpx.HTTPError as e:
                if attempt == 2:
                    if _HAS_PLAYWRIGHT:
                        logger.info(f"HTTP error for {url}, attempting Playwright fallback...")
                        pw_res = await fetch_with_playwright(url, timeout=20)
                        if pw_res:
                            return pw_res["html"]
                    logger.debug(f"Failed to fetch {url} after 3 attempts: {e}")
                    return None
                await asyncio.sleep(0.5 * (attempt + 1))
            except Exception as e:
                logger.debug(f"Unexpected error fetching {url}: {e}")
                return None
        return None

    async def scrape_tuoitre(self) -> List[dict]:
        """Scrape Tuổi Trẻ news listing - fallback only."""
        if not _HAS_BS4:
            return []

        html_content = await self._get_with_retry("https://tuoitre.vn/")
        if not html_content:
            return []
        return await self._extract_generic_links(html_content, "tuoitre.vn", max_items=15)

    async def scrape_vnexpress(self) -> List[dict]:
        """Scrape VnExpress news listing - fallback only."""
        if not _HAS_BS4:
            return []

        html_content = await self._get_with_retry("https://vnexpress.net/")
        if not html_content:
            return []
        return await self._extract_generic_links(html_content, "vnexpress.net", max_items=15)

    async def scrape_dantri(self) -> List[dict]:
        """Scrape Dân Trí news listing - fallback only."""
        if not _HAS_BS4:
            return []

        html_content = await self._get_with_retry("https://dantri.com.vn/")
        if not html_content:
            return []
        return await self._extract_generic_links(html_content, "dantri.com.vn", max_items=15)

    async def scrape_nld(self) -> List[dict]:
        """Scrape Người Lao Động news listing - fallback only."""
        if not _HAS_BS4:
            return []

        html_content = await self._get_with_retry("https://nld.com.vn/")
        if not html_content:
            return []
        return await self._extract_generic_links(html_content, "nld.com.vn", max_items=15)

    async def scrape_sggp(self) -> List[dict]:
        """Scrape SGGP news listing - fallback only."""
        if not _HAS_BS4:
            return []

        html_content = await self._get_with_retry("https://sggp.org.vn/")
        if not html_content:
            return []
        return await self._extract_generic_links(html_content, "sggp.org.vn", max_items=15)

    async def scrape_thanhnien(self) -> List[dict]:
        """Scrape Thanh Niên news listing."""
        if not _HAS_BS4:
            return []
        html_content = await self._get_with_retry("https://thanhnien.vn/thoi-su.htm")
        if not html_content:
            return []
        return await self._extract_generic_links(html_content, "thanhnien.vn", max_items=15)

    async def scrape_vietnamnet(self) -> List[dict]:
        """Scrape VietNamNet news listing."""
        if not _HAS_BS4:
            return []
        html_content = await self._get_with_retry("https://vietnamnet.vn/thoi-su")
        if not html_content:
            return []
        return await self._extract_generic_links(html_content, "vietnamnet.vn", max_items=15)

    async def scrape_laodong(self) -> List[dict]:
        """Scrape Lao Động news listing."""
        if not _HAS_BS4:
            return []
        html_content = await self._get_with_retry("https://laodong.vn/thoi-su")
        if not html_content:
            return []
        return await self._extract_generic_links(html_content, "laodong.vn", max_items=15)

    async def scrape_nhandan(self) -> List[dict]:
        """Scrape Nhân Dân news listing."""
        if not _HAS_BS4:
            return []
        html_content = await self._get_with_retry("https://nhandan.vn/xa-hoi")
        if not html_content:
            return []
        return await self._extract_generic_links(html_content, "nhandan.vn", max_items=15)

    async def scrape_tienphong(self) -> List[dict]:
        """Scrape Tiền Phong news listing."""
        if not _HAS_BS4:
            return []
        html_content = await self._get_with_retry("https://tienphong.vn/xa-hoi")
        if not html_content:
            return []
        return await self._extract_generic_links(html_content, "tienphong.vn", max_items=15)

    async def scrape_baotintuc(self) -> List[dict]:
        """Scrape Báo Tin Tức news listing."""
        if not _HAS_BS4:
            return []
        html_content = await self._get_with_retry("https://baotintuc.vn/thoi-su.htm")
        if not html_content:
            return []
        return await self._extract_generic_links(html_content, "baotintuc.vn", max_items=15)

    async def scrape_vtv(self) -> List[dict]:
        """Scrape VTV News news listing."""
        if not _HAS_BS4:
            return []
        html_content = await self._get_with_retry("https://vtv.vn/xa-hoi.htm")
        if not html_content:
            return []
        return await self._extract_generic_links(html_content, "vtv.vn", max_items=15)

    async def scrape_vov(self) -> List[dict]:
        """Scrape VOV (Voice of Vietnam) news listing."""
        if not _HAS_BS4:
            return []
        html_content = await self._get_with_retry("https://vov.vn/xa-hoi")
        if not html_content:
            return []
        return await self._extract_generic_links(html_content, "vov.vn", max_items=15)

    async def scrape_vietnamplus(self) -> List[dict]:
        """Scrape VietnamPlus news listing."""
        if not _HAS_BS4:
            return []
        html_content = await self._get_with_retry("https://www.vietnamplus.vn/xa-hoi/")
        if not html_content:
            return []
        return await self._extract_generic_links(html_content, "vietnamplus.vn", max_items=15)

    async def scrape_vietnamvn(self) -> List[dict]:
        """Scrape Vietnam.vn (Official Portal)."""
        if not _HAS_BS4:
            return []
        html_content = await self._get_with_retry("https://www.vietnam.vn/category/xa-hoi/")
        if not html_content:
            return []
        return await self._extract_generic_links(html_content, "vietnam.vn", max_items=15)

    async def scrape_vtcnews(self) -> List[dict]:
        """Scrape VTC News news listing."""
        if not _HAS_BS4:
            return []
        html_content = await self._get_with_retry("https://vtcnews.vn/thoi-su")
        if not html_content:
            return []
        return await self._extract_generic_links(html_content, "vtcnews.vn", max_items=15)

    async def scrape_bnews(self) -> List[dict]:
        """Scrape Bnews (VNA branch) news listing."""
        if not _HAS_BS4:
            return []
        html_content = await self._get_with_retry("https://bnews.vn/thoi-su/50.html")
        if not html_content:
            return []
        return await self._extract_generic_links(html_content, "bnews.vn", max_items=15)

    async def scrape_suckhoedoisong(self) -> List[dict]:
        """Scrape Báo Sức khỏe & Đời sống news listing."""
        if not _HAS_BS4:
            return []
        html_content = await self._get_with_retry("https://suckhoedoisong.vn/thoi-su.htm")
        if not html_content:
            return []
        return await self._extract_generic_links(html_content, "suckhoedoisong.vn", max_items=15)

    async def scrape_monre_news(self) -> List[dict]:
        """Scrape Báo Tài nguyên & Môi trường news listing."""
        if not _HAS_BS4:
            return []
        html_content = await self._get_with_retry("https://baotainguyenmoitruong.vn/thoi-su")
        if not html_content:
            return []
        return await self._extract_generic_links(
            html_content, "baotainguyenmoitruong.vn", max_items=15
        )

    async def scrape_generic(self, domain: str) -> List[dict]:
        """Generic fallback scraper for any domain."""
        if not _HAS_BS4:
            return []
        html_content = await self._get_with_retry(f"https://{domain}/")
        if not html_content:
            return []
        return await self._extract_generic_links(html_content, domain, max_items=15)

    RE_NEWS_CONTAINER = re.compile(
        r"list-news|uk-list|news-list|tin-tuc|lastest-news", re.IGNORECASE
    )
    RE_SUMMARY_CLASS = re.compile(r"summary|desc|lead|snippet|short", re.IGNORECASE)

    async def scrape_kttv_portal(self, domain: str) -> List[dict]:
        """Scrape any KTTV portal (National or Provincial) - Targeted Scrape."""
        if not _HAS_BS4:
            return []

        # Build start URL based on domain
        if "thoitietvietnam" in domain:
            url = f"https://www.thoitietvietnam.gov.vn/kttv/"
        elif domain.startswith("http"):
            url = domain
        else:
            url = (
                f"https://{domain}/kttv/"
                if "kttv.gov.vn" in domain and domain != "kttv.gov.vn"
                else f"https://{domain}"
            )

        html_content = await self._get_with_retry(url)
        if not html_content:
            # Try standard /kttv/ path if root fails
            if not url.endswith("/kttv/"):
                url_alt = url.rstrip("/") + "/kttv/"
                html_content = await self._get_with_retry(url_alt)

            if not html_content:
                # Fallback to nchmf for national domain
                if "thoitietvietnam" in domain or "nchmf" in domain:
                    url = "https://nchmf.gov.vn/kttv/"
                    html_content = await self._get_with_retry(url)

                if not html_content:
                    return []

        articles = []
        try:
            soup = await asyncio.to_thread(BeautifulSoup, html_content, "html.parser")
            # Provincial sites often have news in these containers
            content_containers = soup.find_all(["ul", "div"], class_=self.RE_NEWS_CONTAINER)

            seen_titles = set()
            all_links = []

            if content_containers:
                for container in content_containers:
                    all_links.extend(container.find_all("a", href=True))

            # If no containers found, try all links
            if not all_links:
                all_links = soup.find_all("a", href=True)

            base_domain = domain if not domain.startswith("www.") else domain[4:]

            for link in all_links:
                if len(articles) >= 30:
                    break

                href = link.get("href", "").strip()
                title = link.get_text(strip=True)

                # If title is empty, check 'title' or 'alt' attribute
                if not title:
                    title = link.get("title", "") or link.get("alt", "")

                if not title or len(title) < 15:
                    continue

                # Deduplicate
                if title in seen_titles:
                    continue

                # Filter out utility links (contact, login, etc)
                if any(
                    x in href.lower() for x in ["contact", "login", "signup", "feedback", "search"]
                ):
                    continue

                # Heuristic for news links in KTTV portals:
                # 1. Contains 'post', 'view', 'detail', 'tin-tuc'
                # 2. Ends with .html or has a numeric ID
                is_news = False
                if any(
                    x in href.lower()
                    for x in ["post", "view", "detail", "tin-tuc", "news", "dubao"]
                ):
                    is_news = True
                elif re.search(r"/\d+/?$", href) or re.search(r"-\d+\.html", href):
                    is_news = True

                if not is_news:
                    continue

                # Fix relative URL
                full_url = href
                if not href.startswith("http"):
                    if href.startswith("/"):
                        full_url = f"https://{domain.rstrip('/')}{href}"
                    else:
                        full_url = f"{url.rstrip('/')}/{href}"

                # Attempt to find summary/description
                summary = ""
                # Strategy: Look inside the same container for p, span, or div with class summary/desc
                parent = link.find_parent(["li", "div", "article"])
                if parent:
                    desc_tag = parent.find(["p", "div", "span"], class_=self.RE_SUMMARY_CLASS)
                    if desc_tag:
                        summary = desc_tag.get_text(strip=True)
                    else:
                        # Fallback: Look for any p or div that isn't the title link
                        all_p = parent.find_all("p")
                        for p in all_p:
                            p_text = p.get_text(strip=True)
                            if p_text and p_text != title:
                                summary = p_text
                                break

                seen_titles.add(title)

                articles.append(
                    {
                        "title": title,
                        "url": full_url,
                        "source": domain,
                        "summary": summary,
                        "scraped_at": datetime.now(timezone.utc).isoformat(),
                    }
                )
        except Exception as e:
            logger.debug(f"Error scraping KTTV portal {domain}: {e}")

        return articles

    async def scrape_source(self, domain: str) -> List[dict]:
        """Route to appropriate scraper based on domain."""
        if not _HAS_BS4:
            logger.warning(f"BeautifulSoup4 not available - cannot scrape {domain}")
            return []

        domain_lower = domain.lower()

        if "tuoitre" in domain_lower:
            return await self.scrape_tuoitre()
        elif "vnexpress" in domain_lower:
            return await self.scrape_vnexpress()
        elif "dantri" in domain_lower:
            return await self.scrape_dantri()
        elif "nld" in domain_lower:
            return await self.scrape_nld()
        elif "sggp" in domain_lower:
            return await self.scrape_sggp()
        elif "thanhnien" in domain_lower:
            return await self.scrape_thanhnien()
        elif "vietnamnet" in domain_lower:
            return await self.scrape_vietnamnet()
        elif "laodong" in domain_lower:
            return await self.scrape_laodong()
        elif "nhandan" in domain_lower:
            return await self.scrape_nhandan()
        elif "tienphong" in domain_lower:
            return await self.scrape_tienphong()
        elif "baotintuc" in domain_lower:
            return await self.scrape_baotintuc()
        elif "vtv" in domain_lower:
            return await self.scrape_vtv()
        elif "vov" in domain_lower:
            return await self.scrape_vov()
        elif "vietnamplus" in domain_lower:
            return await self.scrape_vietnamplus()
        elif "vietnam.vn" in domain_lower:
            return await self.scrape_vietnamvn()
        elif "vtcnews" in domain_lower:
            return await self.scrape_vtcnews()
        elif "bnews" in domain_lower:
            return await self.scrape_bnews()
        elif "suckhoedoisong" in domain_lower:
            return await self.scrape_suckhoedoisong()
        elif "baotainguyenmoitruong" in domain_lower:
            return await self.scrape_monre_news()
        elif any(
            x in domain_lower
            for x in [
                "gov.vn",
                "nchmf.gov.vn",
                "thoitietvietnam.gov.vn",
                "phongchongthientai.mard.gov.vn",
                "dyke.gov.vn",
                "mrcc.gov.vn",
                "vinasar.gov.vn",
            ]
        ):
            return await self.scrape_kttv_portal(domain)
        else:
            return await self.scrape_generic(domain)

    def _has_disaster_keyword(self, text: str) -> bool:
        """Check if text contains disaster-related keywords."""
        return contains_disaster_keywords(text)

    async def _extract_generic_links(
        self, html: str, domain: str, max_items: int = 15
    ) -> List[dict]:
        """Extract links from generic HTML using minimal assumptions."""
        articles = []
        try:
            soup = await asyncio.to_thread(BeautifulSoup, html, "html.parser")
            all_links = soup.find_all("a", href=True)

            seen_titles = set()
            for link in all_links:
                if len(articles) >= max_items:
                    break

                try:
                    title = link.get_text(strip=True)

                    # Filter by length and keyword
                    if len(title) < 20 or len(title) > 500:
                        continue
                    if title in seen_titles:
                        continue
                    if not self._has_disaster_keyword(title):
                        continue

                    url = link.get("href", "").strip()

                    # Ensure absolute URL
                    if url.startswith("//"):
                        url = "https:" + url
                    elif url.startswith("/"):
                        url = f"https://{domain}" + url
                    elif not url.startswith("http"):
                        continue

                    seen_titles.add(title)
                    articles.append(
                        {
                            "title": title,
                            "url": url,
                            "source": domain,
                            "summary": "",
                            "scraped_at": datetime.now(timezone.utc).isoformat(),
                        }
                    )
                except Exception:
                    continue
        except Exception as e:
            logger.debug(f"Error parsing HTML for {domain}: {e}")

        return articles

    async def scrape_all_available(self) -> dict:
        """Scrape all implemented sources concurrently."""
        if not _HAS_BS4:
            logger.warning("HTML scraping disabled - BeautifulSoup4 not available")
            return {}

        results_list = await asyncio.gather(
            self.scrape_tuoitre(),
            self.scrape_vnexpress(),
            self.scrape_dantri(),
            self.scrape_nld(),
            self.scrape_sggp(),
            self.scrape_thanhnien(),
            self.scrape_vietnamnet(),
            self.scrape_vtv(),
            self.scrape_vov(),
            self.scrape_vietnamplus(),
            self.scrape_vietnamvn(),
            self.scrape_vtcnews(),
            self.scrape_bnews(),
            self.scrape_laodong(),
            self.scrape_nhandan(),
            self.scrape_tienphong(),
            self.scrape_baotintuc(),
            self.scrape_kttv_portal("thoitietvietnam.gov.vn"),
            return_exceptions=True,
        )

        keys = [
            "tuoitre.vn",
            "vnexpress.net",
            "dantri.com.vn",
            "nld.com.vn",
            "sggp.org.vn",
            "thanhnien.vn",
            "vietnamnet.vn",
            "vtv.vn",
            "vov.vn",
            "vietnamplus.vn",
            "vietnam.vn",
            "vtcnews.vn",
            "bnews.vn",
            "laodong.vn",
            "nhandan.vn",
            "tienphong.vn",
            "baotintuc.vn",
            "thoitietvietnam.gov.vn",
        ]
        results = {}
        for i, key in enumerate(keys):
            if isinstance(results_list[i], list):
                results[key] = results_list[i]
            else:
                logger.error(f"Error scraping {key}: {results_list[i]}")
                results[key] = []
        return results


def decode_gnews_url(url: str) -> str:
    """
    Decodes a Google News redirect URL to extract the original article URL.
    Handles the newer nested Protobuf-like binary format.
    """
    if "news.google.com/rss/articles/" not in url:
        return url

    try:
        encoded_part = url.split("articles/")[1].split("?")[0]

        import base64

        padding = (4 - len(encoded_part) % 4) % 4
        encoded_part += "=" * padding

        # Original binary protobuf
        decoded = base64.urlsafe_b64decode(encoded_part)

        # Strategy 1: UTF-8 scan for http
        content = decoded.decode("utf-8", errors="ignore")
        match = re.search(r"https?://[^\x00-\x1f\x7f-\xff]+", content)
        if match:
            extracted_url = match.group(0)
            clean_url = re.split(r"[\?\"\'\s\x00]", extracted_url)[0]
            if "." in clean_url and len(clean_url) > 10:
                return clean_url

        # Strategy 2: Greedy search for known news domains (for when bits are scrambled)
        # This works if the URL is plain but preceded by binary headers.
        domains = [".vn", ".com.vn", ".net.vn", ".org.vn", ".gov.vn", ".net", ".edu.vn"]
        for dom in domains:
            idx = decoded.find(dom.encode())
            if idx != -1:
                # Found the domain! Now backtrack to find 'http' or start of path
                start = decoded.rfind(b"http", 0, idx)
                if start != -1:
                    # Found http, extract until next binary junk
                    end = idx + len(dom)
                    # Extend end to catch the path
                    while end < len(decoded) and (33 <= decoded[end] <= 126):
                        end += 1
                    extracted = decoded[start:end].decode("utf-8", errors="ignore")
                    if "." in extracted:
                        return extracted
                else:
                    # Only found domain, try to extract surrounding printable chars
                    # (Useful for path-only or root matches)
                    start = idx
                    while start > 0 and (33 <= decoded[start - 1] <= 126):
                        start -= 1
                    end = idx + len(dom)
                    while end < len(decoded) and (33 <= decoded[end] <= 126):
                        end += 1
                    extracted = decoded[start:end].decode("utf-8", errors="ignore")
                    if extracted.startswith(("http", "www")):
                        if not extracted.startswith("http"):
                            extracted = "https://" + extracted
                        return extracted

    except Exception:
        pass

    return url


async def fetch_with_playwright(url: str, timeout: int = 30) -> Optional[dict]:
    """
    Fallback fetcher using Playwright to handle JS-heavy sites or bot detection.
    """
    if not _HAS_PLAYWRIGHT:
        logger.debug("Playwright not available - skipping browser fallback")
        return None

    try:
        async with async_playwright() as p:
            # Proxy configuration
            launch_kwargs = {"headless": True}
            if settings.crawler_proxies:
                proxy_server = random.choice(settings.crawler_proxies)
                launch_kwargs["proxy"] = {"server": proxy_server}
                logger.debug(f"Using proxy for Playwright: {proxy_server}")

            browser = await p.chromium.launch(**launch_kwargs)
            context = await browser.new_context(
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                viewport={"width": 1280, "height": 800},
            )
            page = await context.new_page()

            # Set a shorter timeout for navigation
            try:
                # Wait for 'domcontentloaded' instead of 'networkidle' for speed
                await page.goto(url, timeout=timeout * 1000, wait_until="domcontentloaded")
                # Wait a bit for JS content
                await asyncio.sleep(1)

                content = await page.content()
                final_url = page.url

                return {"html": content, "final_url": final_url}
            except Exception as e:
                logger.debug(f"Playwright navigation error for {url}: {e}")
                return None
            finally:
                await browser.close()
    except Exception as e:
        logger.debug(f"Playwright execution error: {e}")
        return None


async def fetch_article_full_text_async(url: str, timeout: int = 15) -> Optional[dict]:
    """
    Asynchronous version of fetch_article_full_text.
    Returns a dict with 'text', 'images', 'final_url', and 'is_broken'.
    """
    if not _HAS_BS4:
        return None

    # 0. Decode Google News URL if possible
    decoded_url = decode_gnews_url(url)
    url = decoded_url

    # Use a very browser-like header set
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
        "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
    }

    final_url = url
    html_content = None

    try:
        if settings.crawler_proxies:
            proxy = random.choice(settings.crawler_proxies)
            async with httpx.AsyncClient(
                proxy=proxy, timeout=timeout, follow_redirects=True, verify=False
            ) as client:
                resp = await client.get(url, headers=headers)
                resp.raise_for_status()
                final_url = str(resp.url)
                if resp.encoding == "ISO-8859-1" or not resp.encoding:
                    resp.encoding = resp.apparent_encoding
                html_content = resp.text
        else:
            scraper = HTMLScraper(timeout=timeout)
            client = await scraper.get_client()
            resp = await client.get(url, follow_redirects=True, headers=headers)
            resp.raise_for_status()
            final_url = str(resp.url)
            if resp.encoding == "ISO-8859-1" or not resp.encoding:
                resp.encoding = resp.apparent_encoding
            html_content = resp.text
    except Exception as e:
        logger.debug(f"Initial httpx fetch failed for {url}: {e}")

    # --- NEW: Fallback to Playwright if content is missing, suspicious or blocked ---
    is_suspicious = (
        not html_content
        or len(html_content) < 3000
        or "cloudflare" in html_content.lower()
        or "javascript" in html_content.lower()
        and len(html_content) < 10000
    )

    if is_suspicious and _HAS_PLAYWRIGHT:
        logger.info(
            f"Content from {url} is missing, suspicious or blocked. Retrying with Playwright..."
        )
        pw_res = await fetch_with_playwright(url, timeout=20)
        if pw_res:
            html_content = pw_res["html"]
            final_url = pw_res["final_url"]
            logger.debug(f"Successfully fetched {url} using Playwright fallback")

    if not html_content:
        return None

    # Offload heavy parsing to thread
    return await asyncio.to_thread(_parse_article_sync, html_content, final_url)


def _parse_article_sync(html_content: str, final_url: str) -> dict:
    """Sync helper to parse full text and metadata using BS4."""
    try:
        soup = BeautifulSoup(html_content, "html.parser")
        meta = extract_metadata(soup)

        # 1. Image Extraction
        images = []
        if meta["image"]:
            images.append(meta["image"])

        for img in soup.find_all("img", src=True):
            src = img["src"]
            if any(x in src.lower() for x in ["logo", "icon", "avatar", "ads", "placeholder"]):
                continue
            if src.startswith("http") and any(
                src.lower().endswith(ext) for ext in [".jpg", ".jpeg", ".png", ".webp"]
            ):
                images.append(src)
                if len(images) > 3:
                    break

        # 2. Text Extraction
        content_text = ""
        potential_containers = [
            "article",
            ".article",
            ".fck_detail",
            ".detail-content",
            ".cms-body",
            ".post-content",
            ".content-detail",
            ".article-body",
            ".article__body",
            ".article__sapo",
            ".article-content",
            ".content_detail",
            "#content_detail",
            ".main-content-detail",
            ".detail-content-body",
        ]

        for selector in potential_containers:
            container = soup.select_one(selector)
            if container:
                for unwanted in container.select("script, style, .sidebar, .ads, .comment"):
                    unwanted.decompose()
                content_text = container.get_text(separator="\n", strip=True)
                if len(content_text) > 200:
                    break

        # Fallback: Paragraph extraction
        if len(content_text) < 200:
            paragraphs = [
                p.get_text(strip=True)
                for p in soup.find_all("p")
                if len(p.get_text(strip=True)) > 40
            ]
            content_text = "\n".join(paragraphs)

        # 3. Meta Description Fallback
        if len(content_text) < 150 and meta["description"]:
            content_text = meta["description"]

        return {
            "text": content_text,
            "images": images,
            "final_url": final_url,
            "is_broken": len(content_text) < 100,
        }
    except Exception as e:
        logger.error(f"Error parsing article HTML: {e}")
        return {"text": "", "images": [], "final_url": final_url, "is_broken": True}


def fetch_article_full_text(url: str, timeout: int = 15) -> Optional[str]:
    """Synchronous wrapper for fetching full article text."""
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            return None
        res = loop.run_until_complete(fetch_article_full_text_async(url, timeout))
        return res["text"] if res else None
    except Exception:
        return None


# Simple test function
async def test_scraper():
    """Test the HTML scraper."""
    scraper = HTMLScraper()
    logger.info("Testing HTML scraper... (Results in logs)")

    try:
        results = await scraper.scrape_all_available()
        for source, articles in results.items():
            msg = f"{source}: {len(articles)} articles found"
            logger.info(msg)
            for article in articles[:3]:
                logger.info(f"  - {article['title'][:70]}...")
    except Exception as e:
        logger.error(f"Test failed: {e}")


if __name__ == "__main__":
    asyncio.run(test_scraper())
