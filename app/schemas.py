"""
Pydantic schemas for request/response validation.
"""
from datetime import datetime
from typing import Optional
from pydantic import BaseModel, field_validator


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
    @field_validator('total_urls', 'completed', 'failed', 'in_progress', 'pending')
    @classmethod
    def validate_non_negative(cls, v):
        if v < 0:
            raise ValueError('Count cannot be negative')
        return v
    
    @field_validator('status')
    @classmethod
    def validate_status(cls, v):
        allowed = ['queued', 'processing', 'completed', 'failed']
        if v not in allowed:
            raise ValueError(f'Status must be one of {allowed}')
        return v


class JobTaskResponse(BaseModel):
    """Response schema for individual task status."""
    url: str
    status: str
    error: Optional[str] = None
    records_extracted: int
    duration_seconds: Optional[float] = None
    attempts: int
