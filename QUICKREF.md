# Quick Reference Guide

## Starting the Service

### Option 1: Docker Compose (Recommended)
```bash
docker-compose up -d
```

Wait for output:
```
✓ xml_parser_db is healthy
✓ xml_parser_api is running
```

### Option 2: Local Development
```bash
# Terminal 1: Start PostgreSQL
docker run -d \
  -e POSTGRES_USER=postgres \
  -e POSTGRES_PASSWORD=postgres \
  -p 5432:5432 \
  postgres:15

# Terminal 2: Run application
export DATABASE_URL="postgresql://postgres:postgres@localhost:5432/xml_parser"
python -m uvicorn app.main:app --reload
```

## Running a Job

### Create Job
```bash
curl -X POST http://localhost:8000/jobs
```

Returns:
```json
{"job_id": "3f8d9e2a-1c4b-4e9f-a5d3-2b8c1a4d7e6f"}
```

### Monitor Progress
```bash
JOB_ID="3f8d9e2a-1c4b-4e9f-a5d3-2b8c1a4d7e6f"
curl http://localhost:8000/jobs/$JOB_ID | jq .
```

Expected output:
```json
{
  "job_id": "3f8d9e2a-1c4b-4e9f-a5d3-2b8c1a4d7e6f",
  "status": "processing",
  "total_urls": 100,
  "completed": 42,
  "failed": 2,
  "in_progress": 15,
  "pending": 41,
  "elapsed_seconds": 127.5
}
```

### Automated Demo
```bash
./demo.sh
```

Shows progress bar and final results.

## Viewing Results

### Per-URL Status
```bash
JOB_ID="3f8d9e2a-1c4b-4e9f-a5d3-2b8c1a4d7e6f"
curl http://localhost:8000/jobs/$JOB_ID/tasks | jq .
```

### Failed URLs Only
```bash
curl http://localhost:8000/jobs/$JOB_ID/tasks | jq '.[] | select(.status == "failed")'
```

### Extract Records Count
```bash
curl http://localhost:8000/jobs/$JOB_ID/tasks | jq '[.[] | .records_extracted] | add'
```

## Viewing Logs

### All Logs
```bash
docker-compose logs api
```

### Filter by Job ID
```bash
JOB_ID="3f8d9e2a-1c4b-4e9f-a5d3-2b8c1a4d7e6f"
docker-compose logs api | grep "$JOB_ID"
```

### Filter by Event Type
```bash
# Parse failures
docker-compose logs api | grep "parse_failed"

# Network failures
docker-compose logs api | grep "fetch_failed"

# Successful persists
docker-compose logs api | grep "records_persisted"
```

### Real-time Log Streaming
```bash
docker-compose logs -f api
```

## Database Access

### Connect to Database
```bash
docker-compose exec db psql -U postgres -d xml_parser
```

### Common Queries
```sql
-- View job status
SELECT id, status, created_at, started_at, completed_at 
FROM jobs 
ORDER BY created_at DESC 
LIMIT 5;

-- Task breakdown
SELECT status, COUNT(*) as count 
FROM tasks 
WHERE job_id = '3f8d9e2a-1c4b-4e9f-a5d3-2b8c1a4d7e6f'
GROUP BY status;

-- Failed URLs
SELECT url, error 
FROM tasks 
WHERE job_id = '3f8d9e2a-1c4b-4e9f-a5d3-2b8c1a4d7e6f' 
AND status = 'failed';

-- Extracted records
SELECT COUNT(*) as total_records 
FROM records 
WHERE task_id IN (
  SELECT id FROM tasks 
  WHERE job_id = '3f8d9e2a-1c4b-4e9f-a5d3-2b8c1a4d7e6f'
);

-- Sample extracted records
SELECT r.title, r.link, r.published_date, r.author
FROM records r
JOIN tasks t ON r.task_id = t.id
WHERE t.job_id = '3f8d9e2a-1c4b-4e9f-a5d3-2b8c1a4d7e6f'
LIMIT 10;
```

## Troubleshooting

### API Not Starting
```bash
# Check logs
docker-compose logs api

# Verify database is ready
docker-compose logs db | grep "database system is ready"

# Restart services
docker-compose restart
```

### Database Connection Error
```bash
# Check database is running
docker-compose ps

# Check database logs
docker-compose logs db

# Reset database
docker-compose down -v  # Remove volume
docker-compose up -d    # Recreate
```

### Job Stuck in "queued" Status
```bash
# Check processor logs
docker-compose logs api | grep "processing_failed"

# Restart API
docker-compose restart api
```

### High Memory Usage
```bash
# Check memory per container
docker stats

# Limit memory (in docker-compose.yml)
services:
  api:
    deploy:
      resources:
        limits:
          memory: 1G
```

## Performance Testing

### Load Testing with Multiple Jobs
```bash
# Create 5 concurrent jobs
for i in {1..5}; do
  JOB_ID=$(curl -s -X POST http://localhost:8000/jobs | jq -r '.job_id')
  echo "Created job: $JOB_ID"
done

# Monitor all jobs
for JOB_ID in job1 job2 job3 job4 job5; do
  echo "=== $JOB_ID ==="
  curl -s http://localhost:8000/jobs/$JOB_ID | jq '.status, .completed, .failed'
done
```

### Memory Usage During Processing
```bash
# Terminal 1: Monitor memory
docker stats --no-stream xml_parser_api

# Terminal 2: Create job
curl -X POST http://localhost:8000/jobs
```

### Database Query Performance
```bash
# Check slow queries
docker-compose exec db psql -U postgres -d xml_parser \
  -c "SELECT query, calls, mean_time FROM pg_stat_statements ORDER BY mean_time DESC LIMIT 10;"
```

## Configuration

### Adjust Concurrent Connections
Edit `app/processor.py`:
```python
MAX_CONCURRENT_REQUESTS = 20  # Increase to 50 for faster processing
```

### Change Request Timeout
Edit `app/processor.py`:
```python
TIMEOUT_SECONDS = 30  # Increase for slow feeds
```

### Adjust Database Pool Size
Edit `app/db.py`:
```python
engine = create_engine(
    DATABASE_URL,
    pool_size=50,      # Increase for more concurrent connections
    max_overflow=100,  # Increase for burst traffic
)
```

### Set Custom Database URL
```bash
export DATABASE_URL="postgresql://user:pass@host:5432/db_name"
docker-compose up -d
```

## Maintenance

### Backup Database
```bash
docker-compose exec db pg_dump -U postgres xml_parser > backup.sql
```

### Restore Database
```bash
docker-compose exec db psql -U postgres xml_parser < backup.sql
```

### Clean Old Jobs
```bash
# Connect to database
docker-compose exec db psql -U postgres -d xml_parser

# Delete jobs older than 7 days
DELETE FROM jobs WHERE created_at < NOW() - INTERVAL '7 days';
```

### View Database Size
```bash
docker-compose exec db psql -U postgres -d xml_parser \
  -c "SELECT pg_size_pretty(pg_database_size('xml_parser')) as size;"
```

## Stopping Services

### Graceful Shutdown
```bash
docker-compose stop
```

### Hard Stop
```bash
docker-compose down
```

### Remove Everything (Caution!)
```bash
docker-compose down -v  # Also removes database volume
```

## Environment Variables

```bash
# Database URL
export DATABASE_URL="postgresql://postgres:postgres@db:5432/xml_parser"

# Python logging level
export LOGLEVEL="DEBUG"  # or INFO, WARNING, ERROR

# Application port
export PORT="8000"
```

## Health Checks

### API Health
```bash
curl http://localhost:8000/health
# Returns: {"status": "healthy"}
```

### Database Health
```bash
docker-compose exec db pg_isready -U postgres
# Returns: accepting connections
```

### Full System Health
```bash
#!/bin/bash
API=$(curl -s http://localhost:8000/health | jq -r '.status')
DB=$(docker-compose exec -T db pg_isready -U postgres | grep "accepting")

echo "API: $API"
echo "DB: $DB"

if [ "$API" == "healthy" ] && [ ! -z "$DB" ]; then
    echo "✓ System is healthy"
else
    echo "✗ System has issues"
fi
```

## Advanced Usage

### Export Results to CSV
```bash
JOB_ID="3f8d9e2a-1c4b-4e9f-a5d3-2b8c1a4d7e6f"
curl http://localhost:8000/jobs/$JOB_ID/tasks | jq -r '.[] | [.url, .status, .records_extracted] | @csv' > results.csv
```

### Send Results to External System
```bash
JOB_ID="3f8d9e2a-1c4b-4e9f-a5d3-2b8c1a4d7e6f"
curl http://localhost:8000/jobs/$JOB_ID | jq . | \
  curl -X POST http://external-api/job-results -d @-
```

### Monitor in Real-time with watch
```bash
JOB_ID="3f8d9e2a-1c4b-4e9f-a5d3-2b8c1a4d7e6f"
watch -n 1 "curl -s http://localhost:8000/jobs/$JOB_ID | jq '.status, .completed, .failed, .elapsed_seconds'"
```

## Common Error Messages

### "Job not found"
- Job ID doesn't exist
- Job was deleted or database was reset
- Check job ID spelling

### "Database connection refused"
- PostgreSQL container not running
- Try: `docker-compose up -d db`

### "Malformed XML: ..."
- Feed has invalid XML structure
- Check logs for specific URL
- These are non-retryable failures (as designed)

### "Request timeout"
- Feed took >30 seconds to respond
- Increase TIMEOUT_SECONDS in processor.py
- May indicate slow server or network

### "Failed after 3 attempts"
- Network errors persisted through all retries
- Likely temporary issue or server offline
- Retry the job later
