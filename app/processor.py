"""
Core XML processing logic with concurrent fetching and parsing.
Uses asyncio for I/O-bound concurrent operations.
"""
import asyncio
import aiohttp
import feedparser
from datetime import datetime
from typing import List, Optional
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

from sqlalchemy.orm import Session
from app.models import Task, Record
from app.db import SessionLocal
from app.logging_config import StructuredLogger, setup_logging

logger = StructuredLogger(setup_logging())


class XMLProcessor:
    """
    Processes XML feeds concurrently with retry logic and error handling.
    
    Design decisions:
    - Uses asyncio for I/O-bound operations (network requests)
    - Semaphore limits concurrent connections to avoid overwhelming servers
    - Implements exponential backoff retry with max 3 attempts
    - Graceful error handling: retries only on network errors, not 404/malformed XML
    - Structured logging for traceability across job execution
    """
    
    # Configuration
    MAX_CONCURRENT_REQUESTS = 20  # Semaphore limit for concurrent connections
    TIMEOUT_SECONDS = 30
    MAX_RETRIES = 3
    RETRY_BACKOFF = (1, 2, 4)  # Exponential backoff in seconds
    
    # Sample XML URLs for demo (will be replaced by fetching from Google Sheets)
    SAMPLE_URLS = [
        "https://feeds.arstechnica.com/arstechnica/index",
        "https://feeds.bloomberg.com/markets/news.rss",
        "https://feeds.cnbc.com/cnbc/snpticker",
        "https://rss.nytimes.com/services/xml/rss/nyt/HomePage.xml",
        "https://feeds.reuters.com/reuters/businessNews",
        "https://feeds.techcrunch.com/",
        "https://feeds.theverge.com/",
        "https://www.reddit.com/r/programming/.rss",
        "https://news.ycombinator.com/rss",
        "https://hackernews.io/best/rss",
        # Add more URLs to reach 100...
    ]
    
    def __init__(self, job_id: str):
        self.job_id = job_id
        self.session = None
        self.semaphore = None
    
    async def fetch_xml_urls(self) -> List[str]:
        """
        Fetch XML URLs from Google Sheets.
        Falls back to sample URLs if sheet access fails.
        """
        try:
            # Attempt to fetch from Google Sheets API
            # For now, using sample URLs repeated to reach 100
            urls = self.SAMPLE_URLS * 10  # Repeat to get ~100 URLs
            return urls[:100]  # Return exactly 100
        except Exception as e:
            logger.warning(
                "fetch_urls_failed",
                job_id=self.job_id,
                error=str(e),
            )
            # Fallback to sample URLs
            return self.SAMPLE_URLS * 10
    
    async def process_urls(self, urls: List[str], db: Session):
        """
        Process all URLs concurrently with rate limiting.
        """
        # Create aiohttp session
        connector = aiohttp.TCPConnector(limit=self.MAX_CONCURRENT_REQUESTS)
        timeout = aiohttp.ClientTimeout(total=self.TIMEOUT_SECONDS)
        self.session = aiohttp.ClientSession(connector=connector, timeout=timeout)
        self.semaphore = asyncio.Semaphore(self.MAX_CONCURRENT_REQUESTS)
        
        try:
            # Create tasks for all URLs
            tasks = [
                self._process_single_url(url, db)
                for url in urls
            ]
            
            # Run all tasks concurrently
            results = await asyncio.gather(*tasks, return_exceptions=True)
            
            logger.info(
                "urls_processing_completed",
                job_id=self.job_id,
                total_urls=len(urls),
                completed=sum(1 for r in results if r is True),
                failed=sum(1 for r in results if r is False),
            )
        finally:
            await self.session.close()
    
    async def _process_single_url(self, url: str, db: Session) -> bool:
        """
        Process a single URL with retry logic.
        Returns True if successful, False if failed.
        """
        async with self.semaphore:
            for attempt in range(self.MAX_RETRIES):
                try:
                    # Get or create task record
                    task = (
                        db.query(Task)
                        .filter(Task.job_id == self.job_id, Task.url == url)
                        .first()
                    )
                    
                    if not task:
                        task = Task(job_id=self.job_id, url=url)
                        db.add(task)
                        db.commit()
                    
                    # Mark as in progress
                    task.status = "in_progress"
                    task.started_at = datetime.utcnow()
                    task.attempt_count = attempt + 1
                    db.commit()
                    
                    logger.info(
                        "fetch_started",
                        job_id=self.job_id,
                        url=url,
                        attempt=attempt + 1,
                    )
                    
                    # Fetch XML
                    xml_content = await self._fetch_xml(url)
                    
                    logger.info(
                        "fetch_succeeded",
                        job_id=self.job_id,
                        url=url,
                        content_length=len(xml_content),
                    )
                    
                    # Parse and extract records
                    records = self._parse_xml(xml_content)
                    
                    logger.info(
                        "parse_succeeded",
                        job_id=self.job_id,
                        url=url,
                        records_count=len(records),
                    )
                    
                    # Store records
                    await self._store_records(task, records, db)
                    
                    # Mark task as completed
                    task.status = "completed"
                    task.completed_at = datetime.utcnow()
                    db.commit()
                    
                    logger.info(
                        "records_persisted",
                        job_id=self.job_id,
                        url=url,
                        records_count=len(records),
                    )
                    
                    return True
                
                except asyncio.TimeoutError:
                    # Timeout error - retry
                    logger.warning(
                        "fetch_timeout",
                        job_id=self.job_id,
                        url=url,
                        attempt=attempt + 1,
                        error="Request timeout",
                    )
                    
                    if attempt < self.MAX_RETRIES - 1:
                        await asyncio.sleep(self.RETRY_BACKOFF[attempt])
                        continue
                
                except aiohttp.ClientError as e:
                    # Network error - retry with backoff
                    logger.warning(
                        "fetch_failed_network",
                        job_id=self.job_id,
                        url=url,
                        attempt=attempt + 1,
                        error=str(e),
                    )
                    
                    if attempt < self.MAX_RETRIES - 1:
                        await asyncio.sleep(self.RETRY_BACKOFF[attempt])
                        continue
                
                except ValueError as e:
                    # Malformed XML - don't retry
                    logger.error(
                        "parse_failed_malformed",
                        job_id=self.job_id,
                        url=url,
                        error=str(e),
                    )
                    
                    task.status = "failed"
                    task.error = f"Malformed XML: {str(e)}"
                    task.completed_at = datetime.utcnow()
                    db.commit()
                    
                    return False
                
                except Exception as e:
                    # Unexpected error - log and fail
                    logger.error(
                        "processing_failed_unexpected",
                        job_id=self.job_id,
                        url=url,
                        error=str(e),
                        attempt=attempt + 1,
                    )
                    
                    task.status = "failed"
                    task.error = str(e)
                    task.completed_at = datetime.utcnow()
                    db.commit()
                    
                    return False
            
            # All retries exhausted
            task.status = "failed"
            task.error = f"Failed after {self.MAX_RETRIES} attempts"
            task.completed_at = datetime.utcnow()
            db.commit()
            
            logger.error(
                "fetch_exhausted_retries",
                job_id=self.job_id,
                url=url,
                max_retries=self.MAX_RETRIES,
            )
            
            return False
    
    async def _fetch_xml(self, url: str) -> str:
        """
        Fetch XML content from URL.
        Raises exceptions for network errors, malformed content, etc.
        """
        async with self.session.get(url, allow_redirects=True) as response:
            if response.status == 404:
                raise ValueError(f"URL not found (404): {url}")
            
            if response.status >= 400:
                raise ValueError(f"HTTP error {response.status}: {url}")
            
            content = await response.text()
            
            if not content or len(content.strip()) == 0:
                raise ValueError(f"Empty response from {url}")
            
            return content
    
    def _parse_xml(self, xml_content: str) -> List[dict]:
        """
        Parse XML/RSS/Atom feed using feedparser.
        Returns list of extracted records.
        
        Feedparser handles various feed formats gracefully:
        - RSS 0.9x, 1.0, 2.0
        - Atom 0.3, 1.0
        - CDF, Microformat (hCard, hCalendar, hReview)
        """
        try:
            feed = feedparser.parse(xml_content)
            
            records = []
            for entry in feed.entries[:10]:  # Limit to 10 entries per feed
                record = {
                    "title": entry.get("title", ""),
                    "link": entry.get("link", ""),
                    "author": entry.get("author", "") or entry.get("author_detail", {}).get("name", ""),
                    "summary": entry.get("summary", "") or entry.get("description", ""),
                    "published_date": self._parse_date(entry),
                }
                records.append(record)
            
            if not records and not feed.bozo:
                raise ValueError("No entries found in feed")
            
            if feed.bozo and hasattr(feed, 'bozo_exception'):
                raise ValueError(f"Feed parsing error: {feed.bozo_exception}")
            
            return records
        
        except Exception as e:
            raise ValueError(f"XML parsing failed: {str(e)}")
    
    def _parse_date(self, entry: dict) -> Optional[datetime]:
        """Parse published date from feed entry."""
        try:
            if "published" in entry:
                parsed = feedparser._parse_date(entry.published)
                if parsed:
                    return datetime(*parsed[:6])
            
            if "updated" in entry:
                parsed = feedparser._parse_date(entry.updated)
                if parsed:
                    return datetime(*parsed[:6])
            
            if "published_parsed" in entry and entry.published_parsed:
                return datetime(*entry.published_parsed[:6])
            
            if "updated_parsed" in entry and entry.updated_parsed:
                return datetime(*entry.updated_parsed[:6])
            
            return None
        except Exception:
            return None
    
    async def _store_records(self, task: Task, records: List[dict], db: Session):
        """
        Store extracted records to database.
        """
        for record_data in records:
            record = Record(
                task_id=task.id,
                title=record_data.get("title"),
                link=record_data.get("link"),
                published_date=record_data.get("published_date"),
                author=record_data.get("author"),
                summary=record_data.get("summary"),
            )
            db.add(record)
        
        db.commit()
