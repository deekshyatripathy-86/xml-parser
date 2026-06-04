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
        extra_fields = [
            "job_id", "url", "error", "url_count",
            "records_count", "attempt", "status_code",
            "timestamp", "source",
        ]
        for field in extra_fields:
            value = getattr(record, field, None)
            if value is not None:
                log_data[field] = value
        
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
    
    def _apply_extra(self, record, kwargs):
        """Apply extra fields to a log record."""
        extra = kwargs.pop("extra", None)
        if isinstance(extra, dict):
            for key, value in extra.items():
                setattr(record, key, value)
        for key, value in kwargs.items():
            setattr(record, key, value)

    def log(self, event_name: str, **kwargs):
        """Log an event with structured data."""
        record = self.logger.makeRecord(
            self.logger.name,
            logging.INFO,
            "(structured)",
            0,
            event_name,
            (),
            None,
        )
        self._apply_extra(record, kwargs)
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
        self._apply_extra(record, kwargs)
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
        self._apply_extra(record, kwargs)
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
        self._apply_extra(record, kwargs)
        self.logger.handle(record)
