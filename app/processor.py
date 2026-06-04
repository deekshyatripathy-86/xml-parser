"""
Core XML processing logic with concurrent fetching and parsing.
Uses asyncio for I/O-bound concurrent operations.
"""
import asyncio
import aiohttp
import feedparser
from datetime import datetime
from pathlib import Path
from typing import List, Optional
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

import openpyxl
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
    
    def __init__(self, job_id: str):
        self.job_id = job_id
        self.session = None
        self.semaphore = None
    
    async def fetch_xml_urls(self) -> List[str]:
        """
        Fetch XML URLs from the workbook `XML List.xlsx` only.
        Returns an empty list if the workbook is missing or contains no URLs.
        """
        try:
            excel_urls = self._load_urls_from_excel()
            if not excel_urls:
                logger.error(
                    "excel_urls_missing_or_empty",
                    extra={
                        "job_id": self.job_id,
                        "path": str(Path.cwd() / "XML List.xlsx"),
                    },
                )
                return []

            logger.info(
                "urls_loaded_from_excel",
                extra={
                    "job_id": self.job_id,
                    "url_count": len(excel_urls),
                    "source": "XML List.xlsx",
                },
            )
            return excel_urls[:100]
        except Exception as e:
            logger.error(
                "fetch_urls_failed",
                extra={"job_id": self.job_id, "error": str(e)},
            )
            return []

    def _load_urls_from_excel(self) -> List[str]:
        """Load URL list from the workbook XML List.xlsx if it exists."""
        workbook_path = Path.cwd() / "XML List.xlsx"
        if not workbook_path.exists():
            logger.warning(
                "excel_missing",
                extra={
                    "job_id": self.job_id,
                    "path": str(workbook_path),
                },
            )
            return []

        try:
            workbook = openpyxl.load_workbook(workbook_path, read_only=True, data_only=True)
            sheet = workbook.active
            urls: list[str] = []

            if sheet is None:
                logger.warning(
                    "excel_no_active_sheet",
                    extra={"job_id": self.job_id, "path": str(workbook_path)},
                )
                return []

            for idx, row in enumerate(sheet.iter_rows(values_only=True), start=1):
                if not row:
                    continue

                value = row[0]
                if value is None:
                    continue

                if isinstance(value, str):
                    value = value.strip()
                    if not value or value.lower() in {"url", "link", "xml url", "xml_url"}:
                        continue
                else:
                    value = str(value).strip()

                if value:
                    urls.append(value)

            if not urls:
                logger.warning(
                    "excel_empty",
                    extra={
                        "job_id": self.job_id,
                        "path": str(workbook_path),
                    },
                )
            return urls
        except Exception as e:
            logger.error(
                "excel_load_failed",
                extra={
                    "job_id": self.job_id,
                    "error": str(e),
                    "path": str(workbook_path),
                },
            )
            return []
    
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
                extra={
                    "job_id": self.job_id,
                    "total_urls": len(urls),
                    "completed": sum(1 for r in results if r is True),
                    "failed": sum(1 for r in results if r is False),
                },
            )
        finally:
            await self.session.close()
    
    async def _process_single_url(self, url: str, db: Session) -> bool:
        """
        Process a single URL with retry logic.
        Returns True if successful, False if failed.
        """
        semaphore = self.semaphore
        if semaphore is None:
            raise RuntimeError("Semaphore not initialized")
        async with semaphore:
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
                    task.status = "in_progress"  # type: ignore
                    task.started_at = datetime.utcnow()  # type: ignore
                    task.attempt_count = attempt + 1  # type: ignore
                    db.commit()
                    
                    logger.info(
                        "fetch_started",
                        extra={
                            "job_id": self.job_id,
                            "url": url,
                            "attempt": attempt + 1,
                        },
                    )
                    
                    # Fetch XML
                    xml_content = await self._fetch_xml(url)
                    
                    logger.info(
                        "fetch_succeeded",
                        extra={
                            "job_id": self.job_id,
                            "url": url,
                            "content_length": len(xml_content),
                        },
                    )
                    
                    # Parse and extract records
                    records = self._parse_xml(xml_content)
                    
                    logger.info(
                        "parse_succeeded",
                        extra={
                            "job_id": self.job_id,
                            "url": url,
                            "records_count": len(records),
                        },
                    )
                    
                    # Store records
                    await self._store_records(task, records, db)
                    
                    # Mark task as completed
                    task.status = "completed"  # type: ignore
                    task.completed_at = datetime.utcnow()  # type: ignore
                    db.commit()
                    
                    logger.info(
                        "records_persisted",
                        extra={
                            "job_id": self.job_id,
                            "url": url,
                            "records_count": len(records),
                        },
                    )
                    
                    return True
                
                except asyncio.TimeoutError:
                    # Timeout error - retry
                    logger.warning(
                        "fetch_timeout",
                        extra={
                            "job_id": self.job_id,
                            "url": url,
                            "attempt": attempt + 1,
                            "error": "Request timeout",
                        },
                    )
                    
                    if attempt < self.MAX_RETRIES - 1:
                        await asyncio.sleep(self.RETRY_BACKOFF[attempt])
                        continue
                
                except aiohttp.ClientError as e:
                    # Network error - retry with backoff
                    logger.warning(
                        "fetch_failed_network",
                        extra={
                            "job_id": self.job_id,
                            "url": url,
                            "attempt": attempt + 1,
                            "error": str(e),
                        },
                    )
                    
                    if attempt < self.MAX_RETRIES - 1:
                        await asyncio.sleep(self.RETRY_BACKOFF[attempt])
                        continue
                
                except ValueError as e:
                    # Malformed XML - don't retry
                    logger.error(
                        "parse_failed_malformed",
                        extra={
                            "job_id": self.job_id,
                            "url": url,
                            "error": str(e),
                        },
                    )
                    
                    task.status = "failed"  # type: ignore
                    task.error = f"Malformed XML: {str(e)}"  # type: ignore
                    task.completed_at = datetime.utcnow()  # type: ignore
                    db.commit()
                    
                    return False
                
                except Exception as e:
                    # Unexpected error - log and fail
                    logger.error(
                        "processing_failed_unexpected",
                        extra={
                            "job_id": self.job_id,
                            "url": url,
                            "error": str(e),
                            "attempt": attempt + 1,
                        },
                    )
                    
                    task.status = "failed"  # type: ignore
                    task.error = str(e)  # type: ignore
                    task.completed_at = datetime.utcnow()  # type: ignore
                    db.commit()
                    
                    return False
            
            # All retries exhausted
            task.status = "failed"  # type: ignore
            task.error = f"Failed after {self.MAX_RETRIES} attempts"  # type: ignore
            task.completed_at = datetime.utcnow()  # type: ignore
            db.commit()
            
            logger.error(
                "fetch_exhausted_retries",
                extra={
                    "job_id": self.job_id,
                    "url": url,
                    "max_retries": self.MAX_RETRIES,
                },
            )
            
            return False
    
    async def _fetch_xml(self, url: str) -> str:
        """
        Fetch XML content from URL.
        Raises exceptions for network errors, malformed content, etc.
        """
        if self.session is None:
            raise RuntimeError("aiohttp session not initialized")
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
                author_name = entry.get("author", "")
                author_detail = entry.get("author_detail")
                if not author_name and isinstance(author_detail, dict):
                    author_name = author_detail.get("name", "")

                record = {
                    "title": entry.get("title", ""),
                    "link": entry.get("link", ""),
                    "author": author_name,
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
            if "published_parsed" in entry:
                published_parsed = entry.get("published_parsed")
                if published_parsed:
                    return datetime(*published_parsed[:6])
            
            if "updated_parsed" in entry:
                updated_parsed = entry.get("updated_parsed")
                if updated_parsed:
                    return datetime(*updated_parsed[:6])
            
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
