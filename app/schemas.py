"""
Pydantic schemas for request/response validation.
"""
from datetime import datetime
from typing import Optional
from pydantic import BaseModel


class JobStatusResponse(BaseModel):
    """Response schema for job status endpoint."""
    job_id: str
    status: str
    total_urls: int
    completed: int
    failed: int
    in_progress: int
    pending: int
    elapsed_seconds: Optional[float] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None


class JobTaskResponse(BaseModel):
    """Response schema for individual task status."""
    url: str
    status: str
    error: Optional[str] = None
    records_extracted: int
    attempts: int
