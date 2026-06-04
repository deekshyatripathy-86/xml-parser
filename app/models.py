"""
Database models for XML parsing pipeline.
"""
from datetime import datetime
from sqlalchemy import Column, String, DateTime, Integer, ForeignKey, Text
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import relationship

Base = declarative_base()


class Job(Base):
    """
    Represents a processing job for a batch of XML URLs.
    """
    __tablename__ = "jobs"
    
    id = Column(String(36), primary_key=True)
    status = Column(String(20), default="queued")  # queued, processing, completed, failed
    created_at = Column(DateTime, default=datetime.utcnow)
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    
    # Relationships
    tasks = relationship("Task", back_populates="job", cascade="all, delete-orphan")
    
    def to_dict(self):
        return {
            "id": self.id,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at is not None else None,
            "started_at": self.started_at.isoformat() if self.started_at is not None else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at is not None else None,
        }


class Task(Base):
    """
    Represents a single URL processing task within a job.
    """
    __tablename__ = "tasks"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    job_id = Column(String(36), ForeignKey("jobs.id"), nullable=False)
    url = Column(String(2048), nullable=False)
    status = Column(String(20), default="pending")  # pending, in_progress, completed, failed
    error = Column(Text, nullable=True)
    attempt_count = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    
    # Relationships
    job = relationship("Job", back_populates="tasks")
    records = relationship("Record", back_populates="task", cascade="all, delete-orphan")
    
    def to_dict(self):
        return {
            "id": self.id,
            "job_id": self.job_id,
            "url": self.url,
            "status": self.status,
            "error": self.error,
            "attempt_count": self.attempt_count,
            "created_at": self.created_at.isoformat() if self.created_at is not None else None,
            "started_at": self.started_at.isoformat() if self.started_at is not None else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at is not None else None,
        }


class Record(Base):
    """
    Represents a parsed record (article, entry, etc.) from XML feed.
    """
    __tablename__ = "records"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    task_id = Column(Integer, ForeignKey("tasks.id"), nullable=False)
    title = Column(String(512), nullable=True)
    link = Column(String(2048), nullable=True)
    published_date = Column(DateTime, nullable=True)
    author = Column(String(256), nullable=True)
    summary = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    
    # Relationships
    task = relationship("Task", back_populates="records")
    
    def to_dict(self):
        return {
            "id": self.id,
            "task_id": self.task_id,
            "title": self.title,
            "link": self.link,
            "published_date": self.published_date.isoformat() if self.published_date is not None else None,
            "author": self.author,
            "summary": self.summary,
            "created_at": self.created_at.isoformat() if self.created_at is not None else None,
        }
