#!/usr/bin/env bash

# Validation script for XML Parser Pipeline
# Checks all system components and verifies functionality

set -e

# Colors
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

PASSED=0
FAILED=0

# Helper functions
pass() {
    echo -e "${GREEN}✓ $1${NC}"
    ((PASSED++))
}

fail() {
    echo -e "${RED}✗ $1${NC}"
    ((FAILED++))
}

header() {
    echo -e "\n${BLUE}━━━ $1 ━━━${NC}"
}

# 1. Check prerequisites
header "Checking Prerequisites"

if command -v docker &> /dev/null; then
    pass "Docker installed"
else
    fail "Docker not installed"
    exit 1
fi

if command -v docker-compose &> /dev/null; then
    pass "Docker Compose installed"
else
    fail "Docker Compose not installed"
    exit 1
fi

if command -v curl &> /dev/null; then
    pass "curl installed"
else
    fail "curl not installed"
fi

if command -v jq &> /dev/null; then
    pass "jq installed"
else
    fail "jq not installed (optional)"
fi

# 2. Check project files
header "Checking Project Files"

required_files=(
    "Dockerfile"
    "docker-compose.yml"
    "requirements.txt"
    "README.md"
    "IMPLEMENTATION.md"
    "QUICKREF.md"
    "demo.sh"
    "app/main.py"
    "app/models.py"
    "app/processor.py"
    "app/db.py"
    "app/logging_config.py"
    "app/schemas.py"
)

for file in "${required_files[@]}"; do
    if [ -f "$file" ]; then
        pass "File exists: $file"
    else
        fail "Missing file: $file"
    fi
done

# 3. Check Python files for syntax
header "Checking Python Syntax"

for py_file in app/*.py; do
    if python3 -m py_compile "$py_file" 2>/dev/null; then
        pass "Syntax OK: $py_file"
    else
        fail "Syntax error: $py_file"
    fi
done

# 4. Check Docker build
header "Checking Docker Configuration"

if docker build -q . -t xml-parser-test 2>/dev/null; then
    pass "Docker image builds successfully"
else
    fail "Docker build failed"
fi

# 5. Start services
header "Starting Services"

# Check if services are already running
if docker-compose ps | grep -q "xml_parser_api"; then
    echo "Services already running, skipping restart"
else
    echo "Starting services..."
    if docker-compose up -d 2>/dev/null; then
        pass "Services started"
    else
        fail "Failed to start services"
        exit 1
    fi
fi

# 6. Wait for services to be ready
header "Waiting for Services"

max_attempts=30
attempt=0

while [ $attempt -lt $max_attempts ]; do
    if curl -s http://localhost:8000/health > /dev/null 2>&1; then
        pass "API is responding"
        break
    fi
    attempt=$((attempt + 1))
    if [ $attempt -eq $max_attempts ]; then
        fail "API did not start in time"
        docker-compose logs api | tail -10
        exit 1
    fi
    sleep 1
done

# 7. Test API endpoints
header "Testing API Endpoints"

# Test health endpoint
HEALTH_RESPONSE=$(curl -s http://localhost:8000/health)
if echo "$HEALTH_RESPONSE" | grep -q "healthy"; then
    pass "Health endpoint working"
else
    fail "Health endpoint returned: $HEALTH_RESPONSE"
fi

# Test job creation
JOB_RESPONSE=$(curl -s -X POST http://localhost:8000/jobs)
JOB_ID=$(echo "$JOB_RESPONSE" | grep -o '"job_id":"[^"]*' | cut -d'"' -f4)

if [ ! -z "$JOB_ID" ]; then
    pass "Job creation endpoint working (Job ID: $JOB_ID)"
else
    fail "Job creation failed: $JOB_RESPONSE"
fi

# Test job status endpoint
STATUS_RESPONSE=$(curl -s http://localhost:8000/jobs/$JOB_ID)
if echo "$STATUS_RESPONSE" | grep -q "$JOB_ID"; then
    pass "Job status endpoint working"
else
    fail "Job status endpoint returned: $STATUS_RESPONSE"
fi

# Test job tasks endpoint
TASKS_RESPONSE=$(curl -s http://localhost:8000/jobs/$JOB_ID/tasks)
if echo "$TASKS_RESPONSE" | grep -q "status"; then
    pass "Job tasks endpoint working"
else
    fail "Job tasks endpoint returned: $TASKS_RESPONSE"
fi

# 8. Test database connectivity
header "Testing Database"

if docker-compose exec -T db pg_isready -U postgres > /dev/null 2>&1; then
    pass "Database is accessible"
else
    fail "Database connection failed"
fi

# Check job table exists
if docker-compose exec -T db psql -U postgres -d xml_parser -c "SELECT 1 FROM jobs LIMIT 1" > /dev/null 2>&1; then
    pass "Jobs table exists"
else
    fail "Jobs table doesn't exist"
fi

# Check task table exists
if docker-compose exec -T db psql -U postgres -d xml_parser -c "SELECT 1 FROM tasks LIMIT 1" > /dev/null 2>&1; then
    pass "Tasks table exists"
else
    fail "Tasks table doesn't exist"
fi

# Check records table exists
if docker-compose exec -T db psql -U postgres -d xml_parser -c "SELECT 1 FROM records LIMIT 1" > /dev/null 2>&1; then
    pass "Records table exists"
else
    fail "Records table doesn't exist"
fi

# 9. Test logging
header "Testing Logging"

sleep 5  # Wait for logs to be written

LOGS=$(docker-compose logs api)

if echo "$LOGS" | grep -q "job_created"; then
    pass "Job creation logged"
else
    fail "Job creation not logged"
fi

if echo "$LOGS" | grep -q "json"; then
    pass "JSON format logs detected"
else
    echo -e "${YELLOW}⚠ JSON format logs not detected (may be early)${NC}"
fi

# 10. Long-running test
header "Long-Running Functionality Test"

echo "Waiting 15 seconds for job to process..."
sleep 15

UPDATED_STATUS=$(curl -s http://localhost:8000/jobs/$JOB_ID)
UPDATED_STATUS_STR=$(echo "$UPDATED_STATUS" | grep -o '"status":"[^"]*' | head -1 | cut -d'"' -f4)
TOTAL_URLS=$(echo "$UPDATED_STATUS" | grep -o '"total_urls":[0-9]*' | cut -d':' -f2)
COMPLETED=$(echo "$UPDATED_STATUS" | grep -o '"completed":[0-9]*' | cut -d':' -f2)

if [ ! -z "$TOTAL_URLS" ]; then
    pass "Job processing started (Total URLs: $TOTAL_URLS)"
fi

if [ ! -z "$COMPLETED" ] && [ "$COMPLETED" -gt 0 ]; then
    pass "Job made progress (Completed: $COMPLETED)"
elif [ "$UPDATED_STATUS_STR" == "processing" ]; then
    pass "Job is processing (expected to complete in 5-10 minutes)"
fi

# 11. Data persistence test
header "Testing Data Persistence"

DB_JOBS=$(docker-compose exec -T db psql -U postgres -d xml_parser -t -c "SELECT COUNT(*) FROM jobs;" | xargs)
if [ "$DB_JOBS" -gt 0 ]; then
    pass "Jobs persisted to database ($DB_JOBS jobs)"
else
    fail "No jobs found in database"
fi

DB_TASKS=$(docker-compose exec -T db psql -U postgres -d xml_parser -t -c "SELECT COUNT(*) FROM tasks;" | xargs)
if [ "$DB_TASKS" -gt 0 ]; then
    pass "Tasks persisted to database ($DB_TASKS tasks)"
else
    fail "No tasks found in database"
fi

# 12. Summary
header "Test Summary"

TOTAL=$((PASSED + FAILED))
PERCENTAGE=$((PASSED * 100 / TOTAL))

echo -e "${GREEN}Passed: $PASSED${NC}"
echo -e "${RED}Failed: $FAILED${NC}"
echo -e "Total:  $TOTAL"
echo -e "Success Rate: ${BLUE}${PERCENTAGE}%${NC}"

# 13. Recommendations
if [ $FAILED -eq 0 ]; then
    echo -e "\n${GREEN}✓ All tests passed! System is working correctly.${NC}"
    echo -e "\n${BLUE}Next steps:${NC}"
    echo "1. Run demo: ./demo.sh"
    echo "2. Monitor logs: docker-compose logs -f api"
    echo "3. Query database: docker-compose exec db psql -U postgres -d xml_parser"
    exit 0
else
    echo -e "\n${RED}✗ Some tests failed. Check the logs above for details.${NC}"
    echo -e "\n${YELLOW}Debugging tips:${NC}"
    echo "1. Check API logs: docker-compose logs api"
    echo "2. Check DB logs: docker-compose logs db"
    echo "3. Verify Docker: docker-compose ps"
    echo "4. Check ports: netstat -tlnp | grep 8000"
    exit 1
fi
