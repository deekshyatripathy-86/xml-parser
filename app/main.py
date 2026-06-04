"""
FastAPI application for concurrent XML parsing pipeline.
"""
import asyncio
import logging
from datetime import datetime
from typing import Optional
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from sqlalchemy.orm import Session

from app.db import engine, SessionLocal, Base
from app.models import Job, Task, Record
from app.processor import XMLProcessor
from app.schemas import JobStatusResponse, JobTaskResponse
from app.logging_config import StructuredLogger, setup_logging

# Initialize logging
logger = StructuredLogger(setup_logging())

# Create database tables
Base.metadata.create_all(bind=engine)

app = FastAPI(title="XML Parser Pipeline", version="1.0.0")

# In-memory job tracking for quick status checks
job_state = {}


def get_db():
    """Database session dependency."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@app.post("/jobs")
async def create_job():
    """
    Start a new XML parsing job.
    Returns job_id immediately without blocking.
    """
    job_id = str(uuid4())
    db = SessionLocal()
    
    try:
        # Create job record
        job = Job(id=job_id, status="queued", started_at=datetime.utcnow())
        db.add(job)
        db.commit()
        
        # Initialize in-memory state
        job_state[job_id] = {
            "status": "queued",
            "started_at": datetime.utcnow(),
            "completed_at": None,
        }
        
        logger.info(
            "job_created",
            extra={
                "job_id": job_id,
                "timestamp": datetime.utcnow().isoformat(),
            },
        )
        
        # Start processing in background
        asyncio.create_task(process_job(job_id))
        
        return {"job_id": job_id}
    finally:
        db.close()


@app.get("/jobs/{job_id}", response_model=JobStatusResponse)
async def get_job_status(job_id: str):
    """Get overall job status and progress."""
    db = SessionLocal()
    
    try:
        job: Optional[Job] = db.query(Job).filter(Job.id == job_id).first()
        if not job:
            logger.warning(
                "job_not_found",
                extra={
                    "job_id": job_id,
                    "timestamp": datetime.utcnow().isoformat(),
                },
            )
            raise HTTPException(status_code=404, detail="Job not found")
        
        # Get task statistics
        tasks: list[Task] = db.query(Task).filter(Task.job_id == job_id).all()
        total_urls = len(tasks)
        
        status_counts = {
            "completed": len([t for t in tasks if str(t.status) == "completed"]),
            "failed": len([t for t in tasks if str(t.status) == "failed"]),
            "in_progress": len([t for t in tasks if str(t.status) == "in_progress"]),
            "pending": len([t for t in tasks if str(t.status) == "pending"]),
        }
        
        elapsed_seconds: Optional[float] = None
        started_at_val = job.started_at
        if started_at_val is not None:
            end_time = job.completed_at or datetime.utcnow()
            elapsed_seconds = (end_time - started_at_val).total_seconds()

                # Calculate useful metrics
        success_rate = 0
        if total_urls > 0:
            success_rate = (status_counts["completed"] / total_urls) * 100
        
        # Estimate remaining time
        estimated_remaining = None
        if status_counts["in_progress"] > 0 and elapsed_seconds:
            avg_time_per_url = elapsed_seconds / (status_counts["completed"] or 1)
            remaining_urls = status_counts["pending"] + status_counts["in_progress"]
            estimated_remaining = avg_time_per_url * remaining_urls

        response = JobStatusResponse(
            job_id=job_id,
            status=str(job.status),
            total_urls=total_urls,
            completed=status_counts["completed"],
            failed=status_counts["failed"],
            in_progress=status_counts["in_progress"],
            pending=status_counts["pending"],
            elapsed_seconds=elapsed_seconds,
            started_at=started_at_val,  # type: ignore
            completed_at=job.completed_at,  # type: ignore
        )
        response.success_rate = success_rate
        response.estimated_remaining_seconds = estimated_remaining

        return response
    finally:
        db.close()


@app.get("/jobs/{job_id}/tasks", response_model=list[JobTaskResponse])
async def get_job_tasks(job_id: str):
    """Get per-URL task status and results."""
    db = SessionLocal()
    
    try:
        job: Optional[Job] = db.query(Job).filter(Job.id == job_id).first()
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        
        tasks: list[Task] = db.query(Task).filter(Task.job_id == job_id).all()
        
        result = []
        for task in tasks:
            # Count records extracted for this URL
            records_count = (
                db.query(Record)
                .filter(Record.task_id == task.id)
                .count()
            )

            duration = None
            if task.started_at is not None and task.completed_at is not None:
                duration = (task.completed_at - task.started_at).total_seconds()
            
            result.append(
                JobTaskResponse(
                    url=str(task.url) if task.url is not None else "",
                    status=str(task.status) if task.status is not None else "unknown",
                    error=str(task.error) if task.error is not None else None,
                    records_extracted=records_count,
                    duration_seconds=duration,
                    attempts=task.attempt_count if isinstance(task.attempt_count, int) else int(str(task.attempt_count)),
                )
            )
        
        return result
    finally:
        db.close()


@app.get("/health")
async def health_check():
    """Health check endpoint."""
    return {"status": "healthy"}


async def process_job(job_id: str):
    """Process all URLs for a given job."""
    db = SessionLocal()
    
    try:
        # Fetch XML URLs from Google Sheets
        processor = XMLProcessor(job_id)
        
        logger.info(
            "job_processing_started",
            extra={
                "job_id": job_id,
                "timestamp": datetime.utcnow().isoformat(),
            },
        )
        
        # Update job status to processing
        job: Optional[Job] = db.query(Job).filter(Job.id == job_id).first()
        if job:
            job.status = "processing"  # type: ignore
            db.commit()
        job_state[job_id]["status"] = "processing"
        
        # Get URLs and create tasks
        urls = await processor.fetch_xml_urls()
        
        logger.info(
            "urls_fetched",
            extra={
                "job_id": job_id,
                "url_count": len(urls),
                "timestamp": datetime.utcnow().isoformat(),
            },
        )
        
        # Create task records
        for url in urls:
            task = Task(job_id=job_id, url=url, status="pending")
            db.add(task)
        db.commit()
        
        # Process URLs concurrently
        await processor.process_urls(urls, db)
        
        # Mark job as completed
        if job:
            job.status = "completed"  # type: ignore
            job.completed_at = datetime.utcnow()  # type: ignore
            db.commit()
        
        job_state[job_id]["status"] = "completed"
        job_state[job_id]["completed_at"] = datetime.utcnow()
        
        logger.info(
            "job_completed",
            extra={
                "job_id": job_id,
                "timestamp": datetime.utcnow().isoformat(),
            },
        )
    except Exception as e:
        logger.error(
            "job_processing_failed",
            extra={
                "job_id": job_id,
                "error": str(e),
                "timestamp": datetime.utcnow().isoformat(),
            },
        )
        
        # Mark job as failed
        job_failed: Optional[Job] = db.query(Job).filter(Job.id == job_id).first()
        if job_failed:
            job_failed.status = "failed"  # type: ignore
            job_failed.completed_at = datetime.utcnow()  # type: ignore
            db.commit()
        
        job_state[job_id]["status"] = "failed"
        job_state[job_id]["completed_at"] = datetime.utcnow()
    finally:
        db.close()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
