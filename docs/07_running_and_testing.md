# 7. Running & Testing — How to Start, Use, Test & Understand the System

---

## 7.1 Prerequisites

| Requirement | Version | Check Command |
|-------------|---------|---------------|
| Python | 3.10+ | `python --version` |
| pip | any | `pip --version` |
| PostgreSQL | Optional (SQLite used by default) | `psql --version` |

---

## 7.2 Installation

```bash
# Navigate to project directory
cd "Task Orchestrator"

# Install all Python dependencies
pip install -r requirements.txt
```

**What gets installed:**

| Package | Purpose |
|---------|---------|
| `fastapi` | Web framework for the API |
| `uvicorn` | ASGI server to run FastAPI |
| `sqlalchemy` | Database ORM |
| `psycopg2-binary` | PostgreSQL driver (optional) |
| `pydantic` | Data validation |
| `pydantic-settings` | Config from env vars |
| `httpx` | HTTP client for `http_call_task` |
| `pytest` | Test runner |

---

## 7.3 Starting the System

You need **two terminals**: one for the API server, one for the workers.

### Terminal 1: Start the API Server

```bash
cd "Task Orchestrator"
uvicorn app.main:app --reload --port 8000
```

You should see:
```
INFO:     Uvicorn running on http://127.0.0.1:8000 (Press CTRL+C to quit)
INFO:     Started reloader process [12345]
INFO:     Started server process [12346]
```

**Flags:**
- `--reload` — Auto-restart when code changes (dev mode)
- `--port 8000` — Listen on port 8000

### Terminal 2: Start the Workers

```bash
cd "Task Orchestrator"
python run_worker.py --workers 2
```

You should see:
```
2026-02-11 11:00:00 | INFO    | runner | Database initialised. Starting 2 worker(s)…
2026-02-11 11:00:00 | INFO    | runner | Spawned worker-0 (pid=23456)
2026-02-11 11:00:00 | INFO    | runner | Spawned worker-1 (pid=23457)
2026-02-11 11:00:01 | INFO    | worker | Worker worker-0 starting.
2026-02-11 11:00:01 | INFO    | worker | Worker worker-1 starting.
```

**The system is now fully operational.** Workers are polling the database every 1 second, waiting for tasks.

---

## 7.4 Submitting Tasks

### Using curl (Command Line)

**Submit a sleep task:**
```bash
curl -X POST http://localhost:8000/tasks \
  -H "Content-Type: application/json" \
  -d '{"task_type": "sleep_task", "payload": {"duration": 5}}'
```

**Submit a file write task:**
```bash
curl -X POST http://localhost:8000/tasks \
  -H "Content-Type: application/json" \
  -d '{"task_type": "file_write_task", "payload": {"filename": "demo.txt", "content": "Hello World!"}}'
```

**Submit an HTTP call task:**
```bash
curl -X POST http://localhost:8000/tasks \
  -H "Content-Type: application/json" \
  -d '{"task_type": "http_call_task", "payload": {"url": "https://httpbin.org/get"}}'
```

### Using PowerShell (Windows)

```powershell
# Submit a sleep task
$body = '{"task_type":"sleep_task","payload":{"duration":5}}'
Invoke-RestMethod -Uri http://localhost:8000/tasks -Method Post -Body $body -ContentType "application/json"
```

### Using Python

```python
import httpx

response = httpx.post("http://localhost:8000/tasks", json={
    "task_type": "sleep_task",
    "payload": {"duration": 5},
    "max_retries": 3,
})
print(response.json())
```

### Using the Browser

Visit `http://localhost:8000/docs` for the **interactive Swagger UI**. You can submit tasks directly from the browser.

---

## 7.5 Monitoring Tasks

### Check a specific task's status

```bash
curl http://localhost:8000/tasks/d815436e-4a93-4d7a-a792-56a54be9f2b3
```

### List all tasks

```bash
curl http://localhost:8000/tasks
```

### Filter by status

```bash
# See what's waiting
curl "http://localhost:8000/tasks?status=PENDING"

# See what's currently running
curl "http://localhost:8000/tasks?status=RUNNING"

# See what succeeded
curl "http://localhost:8000/tasks?status=SUCCESS"

# See what failed
curl "http://localhost:8000/tasks?status=FAILED"
```

### What to look for in the response

```json
{
    "status": "SUCCESS",         ← The task completed!
    "retry_count": 0,            ← It succeeded on the first try
    "worker_id": "worker-0",     ← Worker-0 processed it
    "result": {"slept_for": 5},  ← The output from the task function
    "error_message": null        ← No errors
}
```

For a failed task:
```json
{
    "status": "FAILED",                              ← Permanently failed
    "retry_count": 3,                                 ← Tried 3 times
    "max_retries": 3,                                 ← All retries exhausted
    "error_message": "ConnectionError: ..."           ← What went wrong
}
```

---

## 7.6 Understanding Worker Logs

Worker output tells you exactly what's happening:

```
2026-02-11 11:00:05 | INFO    | worker | Worker worker-0 claimed task d815436e-... [sleep_task].
2026-02-11 11:00:10 | INFO    | worker | Task d815436e-... completed successfully.
```

**Successful execution:**
```
claimed task <UUID> [<task_type>]     ← Worker grabbed the task
completed successfully                 ← Task function returned normally
```

**Failed with retry:**
```
claimed task <UUID> [http_call_task]                            ← Worker grabbed the task
Task <UUID> failed (attempt 1/3). Retrying in 2s.             ← Failed, will retry
Task <UUID> failed (attempt 2/3). Retrying in 4s.             ← Failed again
Task <UUID> permanently failed after 3 attempts.              ← Gave up
```

---

## 7.7 Running Tests

### Run all tests

```bash
cd "Task Orchestrator"
pytest tests/ -v
```

**Expected output:**
```
tests/test_models.py::test_task_creation_defaults PASSED
tests/test_models.py::test_task_status_transition PASSED
tests/test_models.py::test_task_payload_roundtrip PASSED
tests/test_claim.py::test_claim_returns_pending_task PASSED
tests/test_claim.py::test_claim_returns_none_when_empty PASSED
tests/test_claim.py::test_claim_skips_already_running PASSED
tests/test_claim.py::test_claim_picks_up_expired_lease PASSED
tests/test_claim.py::test_claim_oldest_first PASSED
tests/test_claim.py::test_claim_skips_task_with_future_next_run_at PASSED
tests/test_retry.py::test_backoff_exponential PASSED
tests/test_retry.py::test_backoff_caps_at_300 PASSED
tests/test_retry.py::test_retry_requeues_as_pending PASSED
tests/test_retry.py::test_task_fails_after_max_retries PASSED
tests/test_retry.py::test_mark_success_clears_lease PASSED
tests/test_api.py::test_health PASSED
tests/test_api.py::test_create_task PASSED
tests/test_api.py::test_create_task_unknown_type PASSED
tests/test_api.py::test_get_task_by_id PASSED
tests/test_api.py::test_get_task_not_found PASSED
tests/test_api.py::test_list_tasks PASSED
tests/test_api.py::test_list_tasks_filter_status PASSED
tests/test_api.py::test_list_tasks_invalid_status PASSED
tests/test_integration.py::test_end_to_end_sleep_task PASSED
tests/test_integration.py::test_end_to_end_file_write_task PASSED
tests/test_integration.py::test_retry_on_failure PASSED

========================= 26 passed =========================
```

### Run specific test files

```bash
pytest tests/test_claim.py -v       # Only claim logic tests
pytest tests/test_api.py -v         # Only API tests
pytest tests/test_integration.py -v # Only integration tests
```

### Understanding test output

- **PASSED** — Test behaved as expected
- **FAILED** — Something broke (you'll see the assertion error and traceback)
- Each test uses an **in-memory SQLite database** — tests are isolated and don't affect your real data

---

## 7.8 Switching to PostgreSQL

### Step 1: Create a database

```bash
createdb taskdb
```

### Step 2: Set the DATABASE_URL

Create a `.env` file in the project root:

```env
DATABASE_URL=postgresql://username:password@localhost:5432/taskdb
```

Or set it as an environment variable:

```bash
# Linux/Mac
export DATABASE_URL=postgresql://username:password@localhost:5432/taskdb

# Windows PowerShell
$env:DATABASE_URL = "postgresql://username:password@localhost:5432/taskdb"
```

### Step 3: Restart

```bash
uvicorn app.main:app --reload     # Tables are auto-created on startup
python run_worker.py              # Workers connect to PostgreSQL
```

No code changes needed. The engine automatically uses `FOR UPDATE SKIP LOCKED` when it detects PostgreSQL.

---

## 7.9 Stopping the System

**Graceful shutdown (recommended):**
Press `Ctrl+C` in both terminal windows. Workers finish their current task and stop.

**Forceful shutdown:**
Close the terminal windows or `kill` the processes. Any in-progress tasks will have their leases expire and be re-claimed by new workers when you restart.

---

## 7.10 Common Scenarios Walkthrough

### Scenario A: Submit 10 tasks, watch 2 workers process them

```bash
# Submit 10 sleep tasks (1 second each)
for i in $(seq 1 10); do
    curl -s -X POST http://localhost:8000/tasks \
      -H "Content-Type: application/json" \
      -d '{"task_type": "sleep_task", "payload": {"duration": 1}}'
done

# Watch them get processed
watch -n 1 'curl -s "http://localhost:8000/tasks?status=PENDING" | python -m json.tool | grep -c "id"'
```

With 2 workers, 10 × 1-second tasks should complete in ~5 seconds (2 tasks processed in parallel).

### Scenario B: Test crash recovery

```bash
# 1. Submit a long-running task
curl -X POST http://localhost:8000/tasks \
  -H "Content-Type: application/json" \
  -d '{"task_type": "sleep_task", "payload": {"duration": 120}}'

# 2. Note the task ID from the response

# 3. Check that a worker claimed it
curl "http://localhost:8000/tasks?status=RUNNING"

# 4. Kill the worker process (simulate crash)
#    Find the worker PID and: kill -9 <pid>

# 5. Wait 30 seconds (lease duration)

# 6. Start a new worker
python run_worker.py --workers 1

# 7. Watch the task get re-claimed
curl "http://localhost:8000/tasks/<task_id>"
# → status should be RUNNING with a new worker_id
```

### Scenario C: Test retry behaviour

```bash
# Submit a task that will always fail
curl -X POST http://localhost:8000/tasks \
  -H "Content-Type: application/json" \
  -d '{
    "task_type": "http_call_task",
    "payload": {"url": "http://this-does-not-exist.invalid"},
    "max_retries": 3
  }'

# Watch the retries (check every few seconds)
curl http://localhost:8000/tasks/<task_id>
# retry_count will increment: 0 → 1 → 2 → 3
# status will go: PENDING → RUNNING → PENDING → ... → FAILED
```
