<h1 align="center">⚙️ Reliable Task Orchestration Engine</h1>

<p align="center">
  <strong>A database-centric, lease-based task queue with crash recovery and exponential backoff — no message broker required.</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/python-3.10%2B-blue?logo=python&logoColor=white" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/FastAPI-0.110%2B-009688?logo=fastapi&logoColor=white" alt="FastAPI">
  <img src="https://img.shields.io/badge/SQLAlchemy-2.0-red?logo=python&logoColor=white" alt="SQLAlchemy 2.0">
  <img src="https://img.shields.io/badge/PostgreSQL%20%7C%20SQLite-supported-336791?logo=postgresql&logoColor=white" alt="DB Support">
  <img src="https://img.shields.io/badge/tests-26%20passed-brightgreen" alt="Tests">
</p>

---

## 🧠 What Is This?

A **production-style task orchestration engine** that runs on a single machine. You submit tasks via a REST API, and worker processes pick them up, execute them, and report results — all coordinated through the database.

**No Redis. No RabbitMQ. No Kafka.** The database is the single source of truth.

```
Client (curl / code)
       │
       ▼
  FastAPI API ──── POST /tasks, GET /tasks, GET /health
       │
       ▼
  PostgreSQL / SQLite ── tasks table (source of truth)
       ▲
       │
  Worker Processes ── poll → claim → execute → report
       │
       ▼
  Task Functions (sleep, file_write, http_call)
```

---

## ✨ Key Features

| Feature | Description |
|---------|-------------|
| **Lease-Based Claiming** | Workers atomically claim tasks using `SELECT … FOR UPDATE SKIP LOCKED` (PostgreSQL) or optimistic locking (SQLite). No double-processing. |
| **Crash Recovery** | If a worker crashes, its lease expires → another worker re-claims the orphaned task. Zero human intervention. |
| **Exponential Backoff** | Failed tasks retry with `2^retry_count` delay (capped at 5 min). Prevents poison tasks from overwhelming the system. |
| **At-Least-Once Execution** | Every task runs at least once. Tasks are never silently lost. |
| **Multi-Worker Parallelism** | Spawn N worker processes — they share the database, not memory. True OS-level parallelism. |
| **Dual Database Support** | PostgreSQL for production, SQLite for local development. Zero code changes to switch. |

---

## 🚀 Quick Start

### 1. Clone & Install

```bash
git clone https://github.com/<your-username>/task-orchestrator.git
cd task-orchestrator
pip install -r requirements.txt
```

### 2. Start the API Server

```bash
uvicorn app.main:app --reload --port 8000
```

### 3. Start Workers (new terminal)

```bash
python run_worker.py --workers 2
```

### 4. Submit a Task

```bash
curl -X POST http://localhost:8000/tasks \
  -H "Content-Type: application/json" \
  -d '{"task_type": "sleep_task", "payload": {"duration": 5}}'
```

### 5. Watch It Complete

```bash
curl http://localhost:8000/tasks
```

The task status will progress: `PENDING` → `RUNNING` → `SUCCESS`.

---

## 📡 API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/health` | Health check |
| `POST` | `/tasks` | Create a new task |
| `GET` | `/tasks/{id}` | Get task by UUID |
| `GET` | `/tasks?status=PENDING` | List tasks with optional filters |

> 📖 **Interactive API docs** available at `http://localhost:8000/docs` (Swagger UI)

### Example: Create a Task

```bash
curl -X POST http://localhost:8000/tasks \
  -H "Content-Type: application/json" \
  -d '{
    "task_type": "http_call_task",
    "payload": {"url": "https://httpbin.org/get"},
    "max_retries": 3
  }'
```

Response:
```json
{
    "id": "d815436e-4a93-4d7a-a792-56a54be9f2b3",
    "task_type": "http_call_task",
    "status": "PENDING",
    "retry_count": 0,
    "max_retries": 3
}
```

---

## 🔧 Task Types

| Type | Payload | Purpose |
|------|---------|---------|
| `sleep_task` | `{"duration": 10}` | Simulates long-running work |
| `file_write_task` | `{"filename": "a.txt", "content": "hello"}` | Tests idempotent file writes |
| `http_call_task` | `{"url": "https://httpbin.org/get"}` | Tests external API calls + retries |

**Adding a new task type** is simple — write an `execute(payload) → dict` function and register it in `app/tasks/registry.py`. See [Task Types Guide](docs/06_task_types.md) for details.

---

## 🏗️ Project Structure

```
├── app/
│   ├── config.py          # Settings (DB URL, lease duration, etc.)
│   ├── database.py        # Engine, sessions, init_db()
│   ├── main.py            # FastAPI app entry point
│   ├── models.py          # Task ORM model (tasks table)
│   ├── routes.py          # API endpoints
│   ├── schemas.py         # Pydantic request/response models
│   └── tasks/
│       ├── registry.py    # task_type → function mapping
│       ├── sleep_task.py
│       ├── file_write.py
│       └── http_call.py
├── worker/
│   ├── engine.py          # Core: claim, execute, retry, crash recovery
│   └── runner.py          # Multiprocessing worker launcher
├── tests/                 # 26 tests (100% pass rate)
├── docs/                  # Detailed 8-part documentation
├── run_worker.py          # Convenience: python run_worker.py
└── requirements.txt
```

---

## 🔑 How It Works

### The Claim Cycle

```
Worker polls DB every 1 second
       │
       ▼
  Any PENDING tasks?  ──No──▶ sleep(1s) ──▶ poll again
       │
      Yes
       │
       ▼
  Atomically claim one task
  (status → RUNNING, set lease for 30s)
       │
       ▼
  Execute the task function
       │
  ┌────┴────┐
  │         │
Success   Failure
  │         │
  ▼         ▼
Mark      retry_count < max?
SUCCESS    ├── Yes → PENDING + backoff delay
           └── No  → FAILED (permanent)
```

### Crash Recovery

If a worker dies mid-task, it can't update the database. After 30 seconds, the lease expires. The next worker that polls sees `status=RUNNING AND lease_expires_at < now()` and re-claims the task. **No task is ever lost.**

---

## ⚙️ Configuration

Set via environment variables or a `.env` file:

| Variable | Default | Description |
|----------|---------|-------------|
| `DATABASE_URL` | `sqlite:///./task_orchestrator.db` | Database connection string |
| `LEASE_DURATION_SECONDS` | `30` | Worker lease duration |
| `POLL_INTERVAL_SECONDS` | `1.0` | Worker polling frequency |
| `WORKER_COUNT` | `2` | Default number of workers |

**Switch to PostgreSQL:**
```bash
echo DATABASE_URL=postgresql://user:pass@localhost:5432/taskdb > .env
```

---

## 🧪 Testing

```bash
pytest tests/ -v
```

```
tests/test_models.py        ✅ 3 passed
tests/test_claim.py          ✅ 6 passed
tests/test_retry.py          ✅ 5 passed
tests/test_api.py            ✅ 7 passed
tests/test_integration.py    ✅ 5 passed
─────────────────────────────────────────
Total                        ✅ 26 passed (100%)
```

| Test Category | What It Validates |
|---------------|------------------|
| **Model** | Task creation, defaults, JSON roundtrip |
| **Claim Logic** | Atomic claim, skip locked, expired lease recovery, FIFO order |
| **Retry** | Exponential backoff formula, re-queue vs permanent failure |
| **API** | All endpoints with valid/invalid inputs, error codes |
| **Integration** | Full pipeline: API → DB → worker → result verification |

---

## 📚 Documentation

The `docs/` folder contains **8 detailed guides** covering every aspect of the system:

| Document | What It Covers |
|----------|---------------|
| [Project Overview](docs/01_project_overview.md) | Scope, objectives, architecture, design decisions |
| [Folder Structure](docs/02_folder_structure.md) | Every file explained |
| [Database Design](docs/03_database_design.md) | Schema, status lifecycle, worked scenarios |
| [Core Engine](docs/04_core_engine.md) | Claim logic, concurrency, crash recovery |
| [API Reference](docs/05_api_reference.md) | All endpoints with examples |
| [Task Types](docs/06_task_types.md) | Each task + how to add new ones |
| [Running & Testing](docs/07_running_and_testing.md) | Installation, usage, scenarios |
| [Validation Results](docs/08_validation_results.md) | Test metrics, correctness proofs |

---

## 🛡️ Design Principles

- **Database as Queue** — No message broker. The `tasks` table IS the queue. ACID-compliant, queryable, debuggable.
- **At-Least-Once** — Every task executes at least once. Honest and realistic (not "exactly-once," which is [theoretically impossible](https://www.confluent.io/blog/exactly-once-semantics-are-possible-heres-how-apache-kafka-does-it/) without 2PC).
- **Self-Healing** — Crashed workers don't require manual cleanup. Leases expire. Tasks recover.
- **Zero External Dependencies** — Python + a database. Nothing else to install, configure, or maintain.

---

## 🧰 Tech Stack

| Technology | Role |
|-----------|------|
| **Python 3.10+** | Language |
| **FastAPI** | REST API framework |
| **SQLAlchemy 2.0** | Database ORM |
| **PostgreSQL / SQLite** | Persistent storage |
| **httpx** | HTTP client for tasks |
| **Pydantic v2** | Data validation |
| **pytest** | Testing |
| **multiprocessing** | Worker parallelism |

---

## 📄 License

This project is open source and available under the [MIT License](LICENSE).
