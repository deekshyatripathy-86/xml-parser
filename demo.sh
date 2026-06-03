#!/usr/bin/env bash

set -e

# Colors for output
GREEN='\033[0;32m'
BLUE='\033[0;34m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m' # No Color

echo -e "${BLUE}==========================================${NC}"
echo -e "${BLUE}  XML Parser Pipeline - Demo${NC}"
echo -e "${BLUE}==========================================${NC}\n"

# Check if docker-compose is available
if ! command -v docker-compose &> /dev/null; then
    echo -e "${RED}Error: docker-compose is not installed${NC}"
    exit 1
fi

# Start services
echo -e "${YELLOW}Starting services...${NC}"
docker-compose up -d --quiet

# Wait for API to be ready
echo -e "${YELLOW}Waiting for API to be ready...${NC}"
max_attempts=30
attempt=0
while [ $attempt -lt $max_attempts ]; do
    if curl -s http://localhost:8000/health > /dev/null 2>&1; then
        echo -e "${GREEN}✓ API is ready${NC}"
        break
    fi
    attempt=$((attempt + 1))
    if [ $attempt -eq $max_attempts ]; then
        echo -e "${RED}Error: API did not start in time${NC}"
        exit 1
    fi
    sleep 1
done

# Create a job
echo -e "\n${YELLOW}Creating processing job...${NC}"
JOB_RESPONSE=$(curl -s -X POST http://localhost:8000/jobs)
JOB_ID=$(echo $JOB_RESPONSE | grep -o '"job_id":"[^"]*' | cut -d'"' -f4)

if [ -z "$JOB_ID" ]; then
    echo -e "${RED}Error: Failed to create job${NC}"
    echo $JOB_RESPONSE
    exit 1
fi

echo -e "${GREEN}✓ Job created: $JOB_ID${NC}\n"

# Poll for job completion
echo -e "${YELLOW}Processing URLs (this may take a few minutes)...${NC}"
echo -e "${YELLOW}Progress:${NC}"

iteration=0
while true; do
    iteration=$((iteration + 1))
    
    STATUS_RESPONSE=$(curl -s http://localhost:8000/jobs/$JOB_ID)
    
    OVERALL_STATUS=$(echo $STATUS_RESPONSE | grep -o '"status":"[^"]*' | head -1 | cut -d'"' -f4)
    TOTAL=$(echo $STATUS_RESPONSE | grep -o '"total_urls":[0-9]*' | cut -d':' -f2)
    COMPLETED=$(echo $STATUS_RESPONSE | grep -o '"completed":[0-9]*' | cut -d':' -f2)
    FAILED=$(echo $STATUS_RESPONSE | grep -o '"failed":[0-9]*' | cut -d':' -f2)
    IN_PROGRESS=$(echo $STATUS_RESPONSE | grep -o '"in_progress":[0-9]*' | cut -d':' -f2)
    PENDING=$(echo $STATUS_RESPONSE | grep -o '"pending":[0-9]*' | cut -d':' -f2)
    
    # Calculate progress bar
    if [ ! -z "$TOTAL" ] && [ "$TOTAL" -gt 0 ]; then
        PROGRESS=$((COMPLETED * 100 / TOTAL))
        PROGRESS_BAR=""
        for ((i=0; i<PROGRESS/5; i++)); do
            PROGRESS_BAR="${PROGRESS_BAR}█"
        done
        for ((i=PROGRESS/5; i<20; i++)); do
            PROGRESS_BAR="${PROGRESS_BAR}░"
        done
        
        printf "\r  [${PROGRESS_BAR}] ${COMPLETED}/${TOTAL} (${PROGRESS}%%) | Failed: ${FAILED} | In Progress: ${IN_PROGRESS} | Pending: ${PENDING}"
    fi
    
    if [ "$OVERALL_STATUS" == "completed" ] || [ "$OVERALL_STATUS" == "failed" ]; then
        echo ""
        break
    fi
    
    sleep 2
done

echo ""

# Display final status
echo -e "\n${BLUE}==========================================${NC}"
echo -e "${BLUE}  Final Job Status${NC}"
echo -e "${BLUE}==========================================${NC}\n"

FINAL_STATUS=$(curl -s http://localhost:8000/jobs/$JOB_ID)
echo "$FINAL_STATUS" | jq .

# Display per-URL breakdown
echo -e "\n${BLUE}==========================================${NC}"
echo -e "${BLUE}  Per-URL Task Status (First 10)${NC}"
echo -e "${BLUE}==========================================${NC}\n"

TASKS=$(curl -s http://localhost:8000/jobs/$JOB_ID/tasks)
echo "$TASKS" | jq '.[0:10]'

# Summary statistics
echo -e "\n${BLUE}==========================================${NC}"
echo -e "${BLUE}  Summary${NC}"
echo -e "${BLUE}==========================================${NC}\n"

COMPLETED_COUNT=$(echo $FINAL_STATUS | jq '.completed')
FAILED_COUNT=$(echo $FINAL_STATUS | jq '.failed')
TOTAL_COUNT=$(echo $FINAL_STATUS | jq '.total_urls')
ELAPSED=$(echo $FINAL_STATUS | jq '.elapsed_seconds')

SUCCESS_RATE=$(echo "scale=2; $COMPLETED_COUNT * 100 / $TOTAL_COUNT" | bc)

echo -e "Total URLs:        ${GREEN}$TOTAL_COUNT${NC}"
echo -e "Completed:         ${GREEN}$COMPLETED_COUNT${NC}"
echo -e "Failed:            ${RED}$FAILED_COUNT${NC}"
echo -e "Success Rate:      ${GREEN}${SUCCESS_RATE}%${NC}"
echo -e "Total Time:        ${BLUE}${ELAPSED}s${NC}"

# Display failures if any
if [ "$FAILED_COUNT" -gt 0 ]; then
    echo -e "\n${YELLOW}Failed URLs:${NC}"
    echo "$TASKS" | jq '.[] | select(.status == "failed") | {url: .url, error: .error}' | head -20
fi

# Display sample logs
echo -e "\n${BLUE}==========================================${NC}"
echo -e "${BLUE}  Sample Logs${NC}"
echo -e "${BLUE}==========================================${NC}\n"

docker-compose logs api | grep "$JOB_ID" | tail -15

echo -e "\n${GREEN}✓ Demo complete!${NC}"
echo -e "\n${BLUE}View all logs:${NC}"
echo -e "  docker-compose logs api | grep $JOB_ID"
echo -e "\n${BLUE}Access job status anytime:${NC}"
echo -e "  curl http://localhost:8000/jobs/$JOB_ID"
echo -e "\n${BLUE}Stop services:${NC}"
echo -e "  docker-compose down"
