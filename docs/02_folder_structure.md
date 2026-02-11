# 2. Folder Structure — Every File Explained

## 2.1 Complete Project Tree

```
Task Orchestrator/
│
├── app/                          # ← Application package (API + models + tasks)
│   ├── __init__.py               #    Package marker (empty)
│   ├── config.py                 #    All configuration settings
│   ├── database.py               #    DB engine, sessions, init_db()
│   ├── main.py                   #    FastAPI application entry point
│   ├── models.py                 #    SQLAlchemy ORM model (tasks table)
│   ├── routes.py                 #    API endpoint definitions
│   ├── schemas.py                #    Pydantic request/response schemas
│   └── tasks/                    # ← Task implementations sub-package
│       ├── __init__.py           #    Package marker (empty)
│       ├── registry.py           #    Maps task_type strings → functions
│       ├── sleep_task.py         #    sleep_task implementation
│       ├── file_write.py         #    file_write_task implementation
│       └── http_call.py          #    http_call_task implementation
│
├── worker/                       # ← Worker package (engine + runner)
│   ├── __init__.py               #    Package marker (empty)
│   ├── engine.py                 #    Core: claim logic, execution loop, retry
│   └── runner.py                 #    CLI: spawns multiple worker processes
│
├── tests/                        # ← Test suite
│   ├── __init__.py               #    Package marker (empty)
│   ├── conftest.py               #    Shared pytest fixtures
│   ├── test_models.py            #    Task model unit tests
│   ├── test_claim.py             #    Claim logic unit tests
│   ├── test_retry.py             #    Retry + backoff unit tests
│   ├── test_api.py               #    FastAPI endpoint tests
│   └── test_integration.py       #    End-to-end integration tests
│
├── docs/                         # ← Documentation (you are here)
│
├── task_output/                  # ← Created at runtime by file_write_task
│
├── run_worker.py                 #    Convenience script to start workers
├── requirements.txt              #    Python dependencies
├── README.md                     #    Quick-start guide
└── task_orchestrator.db          #    SQLite database (created at runtime)
```

---

## 2.2 File-by-File Breakdown

### `app/` — The Application Package

This package contains everything the FastAPI server needs: configuration, database setup, API routes, data models, and task implementations.

---

#### `app/config.py` — Configuration Settings

**Purpose:** Centralise all tuneable parameters in one place. Uses Pydantic's `BaseSettings` so values can be overridden via environment variables or a `.env` file.

**What it contains:**

| Setting | Default | What It Controls |
|---------|---------|-----------------|
| `DATABASE_URL` | `sqlite:///./task_orchestrator.db` | Which database to connect to |
| `LEASE_DURATION_SECONDS` | `30` | How long a worker holds a lease on a task |
| `POLL_INTERVAL_SECONDS` | `1.0` | How often workers check for new tasks |
| `WORKER_COUNT` | `2` | Default number of worker processes |
| `DEFAULT_MAX_RETRIES` | `3` | Default retry limit for new tasks |

**Why it exists:** Without this, you'd have magic numbers scattered across the codebase. Changing the lease duration from 30 to 60 seconds would require editing multiple files. With `config.py`, you change ONE place (or set an env var).

**Example — switching to PostgreSQL:**
```bash
# Create a .env file in the project root
echo DATABASE_URL=postgresql://user:pass@localhost:5432/taskdb > .env
```
No code changes needed. The app reads `.env` on startup.

---

#### `app/models.py` — Database Model (The `tasks` Table)

**Purpose:** Define the exact structure of the `tasks` table using SQLAlchemy ORM. This is the **single source of truth** for the entire system.

**The Task model has these columns:**

| Column | Type | Purpose | Example Value |
|--------|------|---------|---------------|
| `id` | UUID | Unique identifier | `d815436e-4a93-4d7a-...` |
| `task_type` | String(64) | Which function to run | `"sleep_task"` |
| `payload` | JSON | Input data for the function | `{"duration": 5}` |
| `status` | String(16) | Current state | `"PENDING"` |
| `retry_count` | Integer | How many times it has been retried | `0` |
| `max_retries` | Integer | Maximum retry attempts allowed | `3` |
| `next_run_at` | DateTime | Earliest time this task can be claimed (for backoff) | `2026-02-11 12:00:30` |
| `lease_expires_at` | DateTime | When the current worker's lease expires | `2026-02-11 12:01:00` |
| `worker_id` | String(128) | ID of the worker currently processing this | `"worker-0"` |
| `result` | JSON | Output from a successful execution | `{"slept_for": 5}` |
| `error_message` | Text | Traceback from the last failure | `"ConnectionError: ..."` |
| `created_at` | DateTime | When the task was created | auto-set |
| `updated_at` | DateTime | When the task was last modified | auto-set |

**Why custom types (GUID, JSONType)?**

SQLite and PostgreSQL handle UUIDs and JSON differently:
- PostgreSQL has native `UUID` and `JSON` column types
- SQLite stores them as `CHAR(36)` and `TEXT`

The custom `GUID` and `JSONType` classes automatically convert between Python objects and the correct DB format, so the same code runs on both databases.

**Status lifecycle:**
```
  PENDING ──claim──▶ RUNNING ──success──▶ SUCCESS
     ▲                  │
     │              failure
     │                  │
     │                  ▼
     └──retry──── (retry_count < max?)
                        │
                     (no more)
                        │
                        ▼
                      FAILED
```

---

#### `app/database.py` — Database Engine & Sessions

**Purpose:** Create the SQLAlchemy engine (connection to the database), provide sessions for queries, and create tables on startup.

**Key components:**

| Component | What It Does |
|-----------|-------------|
| `_build_engine()` | Creates the SQLAlchemy engine from `DATABASE_URL`. Enables WAL mode for SQLite. |
| `SessionLocal` | Session factory — call it to get a new database session |
| `init_db()` | Runs `CREATE TABLE IF NOT EXISTS` for all models |
| `get_db_session()` | Context manager for workers: auto-commits on success, rolls back on error |
| `get_db()` | FastAPI dependency: yields a session per HTTP request |

**What is WAL mode?**

SQLite normally locks the entire database during writes. **WAL (Write-Ahead Logging)** allows readers and writers to operate concurrently, which is essential when multiple workers poll the database simultaneously.

```python
# This is set automatically on every SQLite connection
PRAGMA journal_mode=WAL;
PRAGMA busy_timeout=5000;    # Wait up to 5 seconds if DB is busy
```

---

#### `app/schemas.py` — Request/Response Schemas

**Purpose:** Define what the API accepts (request bodies) and returns (response bodies) using Pydantic models. FastAPI uses these for automatic validation and OpenAPI documentation.

| Schema | Used For |
|--------|---------|
| `TaskCreate` | `POST /tasks` request body — validates `task_type`, `payload`, `max_retries` |
| `TaskResponse` | All task-related responses — serialises the full Task model |
| `HealthResponse` | `GET /health` — returns `{"status": "ok", "version": "0.1.0"}` |

**Example — what happens if you send an invalid request:**
```bash
curl -X POST http://localhost:8000/tasks \
  -H "Content-Type: application/json" \
  -d '{"task_type": "sleep_task", "max_retries": -5}'
```
Response (automatic Pydantic validation):
```json
{
    "detail": [
        {
            "msg": "Input should be greater than or equal to 0",
            "type": "greater_than_equal",
            "loc": ["body", "max_retries"]
        }
    ]
}
```

---

#### `app/routes.py` — API Endpoints

**Purpose:** Define all HTTP endpoints. Each endpoint receives a request, talks to the database, and returns a response.

| Endpoint | Method | What It Does |
|----------|--------|-------------|
| `/health` | GET | Returns system status and version |
| `/tasks` | POST | Creates a new task in `PENDING` status |
| `/tasks/{id}` | GET | Retrieves a single task by its UUID |
| `/tasks?status=PENDING` | GET | Lists tasks with optional status filter, pagination |

See [05_api_reference.md](./05_api_reference.md) for full request/response examples.

---

#### `app/main.py` — FastAPI Application

**Purpose:** The entry point that ties everything together. Creates the FastAPI app, registers routes, and runs `init_db()` on startup.

**Lifespan pattern:**
```python
@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()    # ← Create tables when the server starts
    yield        # ← Server runs here
    # (cleanup would go after yield, but we don't need any)
```

This ensures the `tasks` table exists before the first request arrives.

---

#### `app/tasks/registry.py` — Task Type Registry

**Purpose:** A simple dictionary that maps task type strings to their execute functions.

```python
TASK_REGISTRY = {
    "sleep_task":      sleep_task.execute,
    "file_write_task": file_write.execute,
    "http_call_task":  http_call.execute,
}
```

**Why a registry?** When a worker claims a task with `task_type = "sleep_task"`, it needs to know which Python function to call. The registry provides that lookup. Adding a new task type is as simple as:

1. Write a new `execute(payload)` function
2. Add one line to `TASK_REGISTRY`

---

#### `app/tasks/sleep_task.py` — Sleep Task

**Purpose:** Simulates a long-running job by sleeping for a specified duration. Used to test that the orchestrator handles slow tasks correctly (lease renewal, timeouts).

```python
# Input:  {"duration": 10}
# Output: {"slept_for": 10}
```

---

#### `app/tasks/file_write.py` — File Write Task

**Purpose:** Writes content to a file on disk. Tests **idempotency** — running this task twice with the same payload produces the same file.

```python
# Input:  {"filename": "report.txt", "content": "Hello World"}
# Output: {"file": "task_output/report.txt", "bytes_written": 11}
```

**Safety feature:** Uses `os.path.basename()` to prevent path traversal attacks (e.g., `../../etc/passwd`). All files are written to the `task_output/` directory.

---

#### `app/tasks/http_call.py` — HTTP Call Task

**Purpose:** Makes an HTTP request to an external URL. Tests how the system handles **external failures** like network timeouts, DNS errors, and 5xx server errors.

```python
# Input:  {"url": "https://httpbin.org/get", "method": "GET", "timeout": 10}
# Output: {"status_code": 200, "body_preview": "...first 500 chars..."}
```

Uses `httpx` (modern Python HTTP client) with configurable method, headers, and timeout.

---

### `worker/` — The Worker Package

This is where the magic happens — the engine that claims, executes, and manages tasks.

---

#### `worker/engine.py` — Core Engine (THE Most Important File)

**Purpose:** Contains all the critical logic:

| Function | What It Does |
|----------|-------------|
| `claim_task()` | Atomically grabs the next available task from the DB |
| `execute_task()` | Looks up and runs the task function |
| `mark_success()` | Sets `status = SUCCESS`, stores result |
| `handle_retry_or_fail()` | Increments retries, re-queues or marks FAILED |
| `renew_lease()` | Extends lease for long-running tasks |
| `WorkerLoop` | The main poll → claim → execute → report loop |

See [04_core_engine.md](./04_core_engine.md) for the deep-dive on claim logic, concurrency safety, and crash recovery.

---

#### `worker/runner.py` — Worker Process Launcher

**Purpose:** CLI tool that spawns N worker processes using Python's `multiprocessing` module.

```bash
python -m worker.runner --workers 4    # Start 4 worker processes
```

Each worker is a separate OS process with its own PID, memory, and database connection. They communicate ONLY through the database.

---

### `tests/` — Test Suite

| File | Tests | Count |
|------|-------|-------|
| `conftest.py` | Shared fixtures (in-memory SQLite session) | — |
| `test_models.py` | Task creation, defaults, status transitions, JSON roundtrip | 3 |
| `test_claim.py` | Claim logic: basic, empty queue, skip running, expired lease, ordering, next_run_at | 6 |
| `test_retry.py` | Backoff formula, retry re-queue, max retries exhaustion, success cleanup | 5 |
| `test_api.py` | All API endpoints with valid/invalid inputs | 7 |
| `test_integration.py` | End-to-end: API → worker → DB verification | 5 |
| **Total** | | **26** |

---

### Root Files

| File | Purpose |
|------|---------|
| `requirements.txt` | Python dependencies (FastAPI, SQLAlchemy, httpx, pytest, etc.) |
| `run_worker.py` | Convenience script: `python run_worker.py` → starts workers |
| `README.md` | Quick-start guide for the project |
| `task_orchestrator.db` | SQLite database file (created at runtime, not in version control) |
