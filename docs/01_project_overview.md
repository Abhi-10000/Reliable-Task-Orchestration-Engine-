# 1. Project Overview — Reliable Task Orchestration Engine

## 1.1 What Is This Project?

Imagine you have a bunch of jobs that need to be done — downloading files, writing reports, calling APIs — and you want a **reliable system** that:

- Picks up each job automatically
- Retries if something goes wrong
- Doesn't lose a job even if a worker crashes mid-way
- Lets multiple workers process jobs in parallel without stepping on each other

That's exactly what this **Task Orchestration Engine** is. Think of it like a **smart to-do list manager** for your computer. You drop tasks into a queue (via an API), and worker processes pick them up, execute them, and report back — all tracked in a database.

---

## 1.2 The Problem We're Solving

In real-world systems, you often need to:

1. **Run background jobs** — things that take too long for a web request (e.g., processing images, sending emails)
2. **Retry on failure** — network calls fail, disks fill up, APIs go down
3. **Handle crashes** — a worker process might die mid-task
4. **Scale horizontally** — run multiple workers to process tasks faster

Most solutions use **message brokers** (RabbitMQ, Redis, Kafka) which add deployment complexity. Our approach is simpler:

> **The database IS the message queue.**

No Redis. No RabbitMQ. No Kafka. Just PostgreSQL (or SQLite for local dev) as the single source of truth.

---

## 1.3 Scope — What This Project IS and IS NOT

### ✅ What It IS

| Feature | Description |
|---------|-------------|
| Single machine | All components run on one computer |
| Multiple workers | 1 or more worker processes, all sharing one DB |
| PostgreSQL / SQLite | PostgreSQL recommended for production; SQLite for local dev |
| At-least-once execution | Every task runs AT LEAST once (never lost) |
| Lease-based claiming | Workers "lease" tasks — prevents double-processing |
| Exponential backoff | Failed tasks wait progressively longer before retry |
| Crash recovery | If a worker dies, another picks up its abandoned tasks |

### ❌ What It IS NOT

| Not Included | Why |
|-------------|-----|
| Distributed cluster | Out of scope — single machine only |
| Message brokers | The database replaces them |
| Frontend / UI | API only — no web dashboard |
| Exactly-once execution | Impossible without 2-phase commit; we do at-least-once |
| User authentication | Not needed for this scope |

---

## 1.4 Objectives

1. **Build a working task queue** backed by a relational database
2. **Implement safe concurrency** — multiple workers never process the same task simultaneously
3. **Handle failures gracefully** — automatic retries with exponential backoff
4. **Recover from crashes** — lease expiration ensures no task is stuck forever
5. **Keep it simple** — no external dependencies beyond Python + a database

---

## 1.5 Inputs and Outputs

### Inputs (What Goes IN)

You submit a **task** via the API. A task is a JSON object with:

```json
{
    "task_type": "sleep_task",
    "payload": {"duration": 5},
    "max_retries": 3
}
```

| Field | Type | Description |
|-------|------|-------------|
| `task_type` | string | Which function to execute (`sleep_task`, `file_write_task`, `http_call_task`) |
| `payload` | JSON object | Input data passed to the task function |
| `max_retries` | integer | How many times to retry on failure (default: 3) |

### Outputs (What Comes OUT)

Each task produces a **result** stored in the database:

```json
{
    "id": "d815436e-4a93-4d7a-a792-56a54be9f2b3",
    "task_type": "sleep_task",
    "status": "SUCCESS",
    "result": {"slept_for": 5},
    "retry_count": 0,
    "error_message": null
}
```

| Field | Description |
|-------|-------------|
| `status` | `PENDING` → `RUNNING` → `SUCCESS` or `FAILED` |
| `result` | JSON output from the task function (on success) |
| `error_message` | Traceback string (on failure) |
| `retry_count` | How many times it was retried |
| `worker_id` | Which worker last processed it |

---

## 1.6 System Architecture

Here is how all the pieces connect:

```
┌─────────────────────────────────────────────────────────────┐
│                         YOUR MACHINE                         │
│                                                              │
│   ┌──────────┐          ┌───────────────────┐               │
│   │  Client   │─── HTTP ──▶│   FastAPI Server   │               │
│   │ (curl,    │          │   (port 8000)     │               │
│   │  Postman, │◀── JSON ──│                   │               │
│   │  code)    │          └────────┬──────────┘               │
│   └──────────┘                   │                           │
│                                  │ SQLAlchemy                │
│                                  ▼                           │
│                     ┌─────────────────────┐                  │
│                     │  PostgreSQL / SQLite │                  │
│                     │                     │                  │
│                     │   ┌─────────────┐   │                  │
│                     │   │ tasks table  │   │                  │
│                     │   │ (source of   │   │                  │
│                     │   │  truth)      │   │                  │
│                     │   └─────────────┘   │                  │
│                     └──────────┬──────────┘                  │
│                                │                             │
│                    ┌───────────┼───────────┐                 │
│                    │           │           │                  │
│                    ▼           ▼           ▼                  │
│              ┌──────────┐ ┌──────────┐ ┌──────────┐         │
│              │ Worker 0 │ │ Worker 1 │ │ Worker N │         │
│              │ (process) │ │ (process) │ │ (process) │         │
│              └─────┬────┘ └─────┬────┘ └─────┬────┘         │
│                    │           │           │                  │
│                    ▼           ▼           ▼                  │
│              ┌──────────────────────────────────┐            │
│              │         Task Functions           │            │
│              │  sleep_task │ file_write │ http_call │           │
│              └──────────────────────────────────┘            │
└─────────────────────────────────────────────────────────────┘
```

### Data Flow (Step by Step)

1. **Client** sends `POST /tasks` with task type + payload
2. **FastAPI** validates the request and inserts a row into the `tasks` table with `status = PENDING`
3. **Worker** polls the database every 1 second looking for claimable tasks
4. **Worker** atomically claims a task (sets `status = RUNNING`, assigns itself, sets a lease expiry)
5. **Worker** executes the task function (e.g., sleeps, writes a file, calls an API)
6. **On success:** Worker sets `status = SUCCESS` and stores the result
7. **On failure:** Worker increments `retry_count` and either re-queues as `PENDING` (with backoff) or sets `status = FAILED`
8. **On crash:** The worker dies → its lease expires → another worker picks up the orphaned task

---

## 1.7 Key Design Decisions

### Why the Database as Queue?

| Approach | Pros | Cons |
|----------|------|------|
| Message Broker (Redis/RabbitMQ) | Fast, purpose-built | Extra infrastructure to deploy/maintain |
| **Database as Queue** | **Zero extra infra, ACID guarantees, queryable** | **Slightly slower at very high throughput** |

For single-machine workloads (our scope), the database approach is simpler and equally reliable.

### Why "At-Least-Once" Instead of "Exactly-Once"?

**Exactly-once** is theoretically impossible in a distributed system without 2-phase commit (which is expensive and complex). Our approach is:

- If a worker crashes after executing but before marking success → the task runs again
- This is **safe** as long as tasks are **idempotent** (running them twice produces the same result)
- Example: writing "hello" to a file twice still results in a file containing "hello"

### Why Leases Instead of Simple Locks?

A simple lock says "I own this." But if the owner dies, the lock is held forever (deadlock).

A **lease** says "I own this **for 30 seconds**." If the owner dies, the lease expires automatically, and someone else can take over. Self-healing by design.

---

## 1.8 Glossary

| Term | Definition |
|------|-----------|
| **Task** | A unit of work stored in the database (e.g., "sleep for 5 seconds") |
| **Worker** | A Python process that polls for tasks, claims them, and executes them |
| **Lease** | A time-limited ownership claim on a task (default: 30 seconds) |
| **Claim** | The atomic operation where a worker takes ownership of a task |
| **Backoff** | Waiting progressively longer between retries (`2^retry_count` seconds) |
| **Idempotent** | An operation that produces the same result no matter how many times you run it |
| **At-Least-Once** | Guarantee that every task executes at least one time (may execute more on crash) |
| **Poison Task** | A task that always fails — backoff prevents it from overwhelming the system |
