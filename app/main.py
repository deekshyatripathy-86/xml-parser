"""
FastAPI application for concurrent XML parsing pipeline.
"""
import asyncio
import logging
from datetime import datetime
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from sqlalchemy.orm import Session

from app.db import engine, SessionLocal, Base
from app.models import Job, Task, Record
from app.processor import XMLProcessor
from app.schemas import JobStatusResponse, JobTaskResponse
from app.logging_config import setup_logging

# Initialize logging
logger = setup_logging()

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
            job_id=job_id,
            timestamp=datetime.utcnow().isoformat(),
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
        job = db.query(Job).filter(Job.id == job_id).first()
        if not job:
            logger.warning(
                "job_not_found",
                job_id=job_id,
                timestamp=datetime.utcnow().isoformat(),
            )
            raise HTTPException(status_code=404, detail="Job not found")
        
        # Get task statistics
        tasks = db.query(Task).filter(Task.job_id == job_id).all()
        total_urls = len(tasks)
        
        status_counts = {
            "completed": len([t for t in tasks if t.status == "completed"]),
            "failed": len([t for t in tasks if t.status == "failed"]),
            "in_progress": len([t for t in tasks if t.status == "in_progress"]),
            "pending": len([t for t in tasks if t.status == "pending"]),
        }
        
        elapsed_seconds = None
        if job.started_at:
            end_time = job.completed_at or datetime.utcnow()
            elapsed_seconds = (end_time - job.started_at).total_seconds()
        
        return JobStatusResponse(
            job_id=job_id,
            status=job.status,
            total_urls=total_urls,
            completed=status_counts["completed"],
            failed=status_counts["failed"],
            in_progress=status_counts["in_progress"],
            pending=status_counts["pending"],
            elapsed_seconds=elapsed_seconds,
            started_at=job.started_at,
            completed_at=job.completed_at,
        )
    finally:
        db.close()


@app.get("/jobs/{job_id}/tasks", response_model=list[JobTaskResponse])
async def get_job_tasks(job_id: str):
    """Get per-URL task status and results."""
    db = SessionLocal()
    
    try:
        job = db.query(Job).filter(Job.id == job_id).first()
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        
        tasks = db.query(Task).filter(Task.job_id == job_id).all()
        
        result = []
        for task in tasks:
            # Count records extracted for this URL
            records_count = (
                db.query(Record)
                .filter(Record.task_id == task.id)
                .count()
            )
            
            result.append(
                JobTaskResponse(
                    url=task.url,
                    status=task.status,
                    error=task.error,
                    records_extracted=records_count,
                    attempts=task.attempt_count,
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
            job_id=job_id,
            timestamp=datetime.utcnow().isoformat(),
        )
        
        # Update job status to processing
        job = db.query(Job).filter(Job.id == job_id).first()
        job.status = "processing"
        db.commit()
        job_state[job_id]["status"] = "processing"
        
        # Get URLs and create tasks
        urls = await processor.fetch_xml_urls()
        
        logger.info(
            "urls_fetched",
            job_id=job_id,
            url_count=len(urls),
            timestamp=datetime.utcnow().isoformat(),
        )
        
        # Create task records
        for url in urls:
            task = Task(job_id=job_id, url=url, status="pending")
            db.add(task)
        db.commit()
        
        # Process URLs concurrently
        await processor.process_urls(urls, db)
        
        # Mark job as completed
        job.status = "completed"
        job.completed_at = datetime.utcnow()
        db.commit()
        
        job_state[job_id]["status"] = "completed"
        job_state[job_id]["completed_at"] = datetime.utcnow()
        
        logger.info(
            "job_completed",
            job_id=job_id,
            timestamp=datetime.utcnow().isoformat(),
        )
    except Exception as e:
        logger.error(
            "job_processing_failed",
            job_id=job_id,
            error=str(e),
            timestamp=datetime.utcnow().isoformat(),
        )
        
        # Mark job as failed
        job = db.query(Job).filter(Job.id == job_id).first()
        job.status = "failed"
        job.completed_at = datetime.utcnow()
        db.commit()
        
        job_state[job_id]["status"] = "failed"
        job_state[job_id]["completed_at"] = datetime.utcnow()
    finally:
        db.close()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
