"""
Structured JSON logging configuration.
"""
import json
import logging
import sys
from datetime import datetime


class JSONFormatter(logging.Formatter):
    """Custom formatter that outputs JSON logs."""
    
    def format(self, record):
        log_data = {
            "timestamp": datetime.utcnow().isoformat(),
            "level": record.levelname,
            "message": record.getMessage(),
        }
        
        # Include extra fields from the record
        if hasattr(record, "job_id"):
            log_data["job_id"] = record.job_id
        if hasattr(record, "url"):
            log_data["url"] = record.url
        if hasattr(record, "error"):
            log_data["error"] = record.error
        if hasattr(record, "url_count"):
            log_data["url_count"] = record.url_count
        if hasattr(record, "records_count"):
            log_data["records_count"] = record.records_count
        if hasattr(record, "attempt"):
            log_data["attempt"] = record.attempt
        if hasattr(record, "status_code"):
            log_data["status_code"] = record.status_code
        
        return json.dumps(log_data)


def setup_logging():
    """Initialize structured JSON logging."""
    logger = logging.getLogger("xml_parser")
    logger.setLevel(logging.DEBUG)
    
    # Remove default handlers
    logger.handlers.clear()
    
    # Console handler with JSON formatter
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JSONFormatter())
    logger.addHandler(handler)
    
    # File handler for persistent logs
    file_handler = logging.FileHandler("logs/xml_parser.log")
    file_handler.setFormatter(JSONFormatter())
    logger.addHandler(file_handler)
    
    return logger


class StructuredLogger:
    """Helper class for structured logging with extra fields."""
    
    def __init__(self, logger):
        self.logger = logger
    
    def log(self, event_name: str, **kwargs):
        """Log an event with structured data."""
        # Create a custom record with extra fields
        record = self.logger.makeRecord(
            self.logger.name,
            logging.INFO,
            "(structured)",
            0,
            event_name,
            (),
            None,
        )
        
        # Add custom fields to the record
        for key, value in kwargs.items():
            setattr(record, key, value)
        
        self.logger.handle(record)
    
    def info(self, event_name: str, **kwargs):
        """Log info level event."""
        record = self.logger.makeRecord(
            self.logger.name,
            logging.INFO,
            "(structured)",
            0,
            event_name,
            (),
            None,
        )
        for key, value in kwargs.items():
            setattr(record, key, value)
        self.logger.handle(record)
    
    def warning(self, event_name: str, **kwargs):
        """Log warning level event."""
        record = self.logger.makeRecord(
            self.logger.name,
            logging.WARNING,
            "(structured)",
            0,
            event_name,
            (),
            None,
        )
        for key, value in kwargs.items():
            setattr(record, key, value)
        self.logger.handle(record)
    
    def error(self, event_name: str, **kwargs):
        """Log error level event."""
        record = self.logger.makeRecord(
            self.logger.name,
            logging.ERROR,
            "(structured)",
            0,
            event_name,
            (),
            None,
        )
        for key, value in kwargs.items():
            setattr(record, key, value)
        self.logger.handle(record)
