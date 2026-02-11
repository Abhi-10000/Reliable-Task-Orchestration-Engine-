# 3. Database Design — Schema, Lifecycle & Cross-DB Compatibility

## 3.1 The `tasks` Table — Your System's Memory

Everything the orchestrator knows is stored in a single table called `tasks`. There are no hidden queues, no in-memory state, no temporary files. If it is not in this table, it does not exist.

### Schema Diagram

```
┌──────────────────────────────────────────────────────────────┐
│                        tasks                                  │
├──────────────────┬────────────────┬───────────────────────────┤
│ Column           │ Type           │ Description               │
├──────────────────┼────────────────┼───────────────────────────┤
│ id (PK)          │ UUID / CHAR(36)│ Unique task identifier    │
│ task_type        │ VARCHAR(64)    │ Function to execute       │
│ payload          │ JSON / TEXT    │ Input data                │
│ status           │ VARCHAR(16)    │ PENDING/RUNNING/          │
│                  │                │ SUCCESS/FAILED            │
│ retry_count      │ INTEGER        │ Current attempt number    │
│ max_retries      │ INTEGER        │ Maximum allowed attempts  │
│ next_run_at      │ TIMESTAMP (tz) │ Backoff: earliest retry   │
│ lease_expires_at │ TIMESTAMP (tz) │ When lease expires        │
│ worker_id        │ VARCHAR(128)   │ Which worker owns it      │
│ result           │ JSON / TEXT    │ Output (on success)       │
│ error_message    │ TEXT           │ Traceback (on failure)    │
│ created_at       │ TIMESTAMP (tz) │ When task was submitted   │
│ updated_at       │ TIMESTAMP (tz) │ Last modification time    │
└──────────────────┴────────────────┴───────────────────────────┘
```

### Indexes

| Index | Column(s) | Why |
|-------|-----------|-----|
| Primary Key | `id` | Unique lookup |
| Index | `task_type` | Filter tasks by type |
| Index | `status` | Workers query `WHERE status = 'PENDING'` constantly |

---

## 3.2 Task Status Lifecycle

A task goes through these states:

```
                    ┌──────────────────────────────────────────┐
                    │                                          │
                    ▼                                          │
              ┌──────────┐                                     │
    Created──▶│ PENDING  │──── Worker claims it                │
              └────┬─────┘                                     │
                   │                                           │
                   ▼                                           │
              ┌──────────┐                                     │
              │ RUNNING  │──── Worker is executing it          │
              └────┬─────┘                                     │
                   │                                           │
            ┌──────┴──────┐                                    │
            │             │                                    │
         Success       Failure                                 │
            │             │                                    │
            ▼             ▼                                    │
      ┌──────────┐  ┌────────────┐                             │
      │ SUCCESS  │  │ retry_count │                            │
      │ (done!)  │  │ < max?     │                             │
      └──────────┘  └─────┬──────┘                             │
                          │                                    │
                   ┌──────┴──────┐                             │
                   │             │                             │
                  Yes           No                             │
                   │             │                             │
                   │        ┌──────────┐                       │
                   │        │ FAILED   │                       │
                   │        │ (gave up)│                       │
                   │        └──────────┘                       │
                   │                                           │
                   └───── Set status=PENDING ──────────────────┘
                          + next_run_at = now + backoff
```

### State Transition Table

| From | To | Trigger | What Changes |
|------|----|---------|-------------|
| — | `PENDING` | `POST /tasks` | New row created |
| `PENDING` | `RUNNING` | Worker claims task | `worker_id` set, `lease_expires_at` set |
| `RUNNING` | `SUCCESS` | Task function returns | `result` stored, `lease_expires_at` cleared |
| `RUNNING` | `PENDING` | Task fails + retries left | `retry_count++`, `next_run_at` set (backoff) |
| `RUNNING` | `FAILED` | Task fails + no retries left | `error_message` stored |
| `RUNNING` | `PENDING` | Lease expires (crash recovery) | Another worker re-claims it |

---

## 3.3 Scenario: Walking Through a Task's Life

Let's trace a task from creation to completion:

### Scenario: Successful `sleep_task`

```
Time 00:00 — Client sends POST /tasks {"task_type": "sleep_task", "payload": {"duration": 5}}
```

**Database row after creation:**
| id | status | retry_count | worker_id | lease_expires_at | next_run_at |
|----|--------|-------------|-----------|-----------------|-------------|
| `abc-123` | PENDING | 0 | NULL | NULL | NULL |

```
Time 00:01 — Worker-0 polls, finds the PENDING task, claims it
```

**Database row after claim:**
| id | status | retry_count | worker_id | lease_expires_at | next_run_at |
|----|--------|-------------|-----------|-----------------|-------------|
| `abc-123` | RUNNING | 0 | worker-0 | 00:31 (now+30s) | NULL |

```
Time 00:06 — Worker-0 finishes sleeping for 5 seconds, marks success
```

**Database row after success:**
| id | status | retry_count | worker_id | result | lease_expires_at |
|----|--------|-------------|-----------|--------|-----------------|
| `abc-123` | SUCCESS | 0 | worker-0 | `{"slept_for": 5}` | NULL |

### Scenario: Failed `http_call_task` with Retries

```
Time 00:00 — Client sends POST /tasks {"task_type": "http_call_task", "payload": {"url": "https://down-server.com"}, "max_retries": 3}
```

| Time | Event | status | retry | next_run_at |
|------|-------|--------|-------|-------------|
| 00:00 | Created | PENDING | 0 | NULL |
| 00:01 | Worker-0 claims | RUNNING | 0 | NULL |
| 00:02 | HTTP fails (ConnectionError) | PENDING | 1 | 00:04 (now+2s) |
| 00:04 | Worker-1 claims (after backoff) | RUNNING | 1 | NULL |
| 00:05 | HTTP fails again | PENDING | 2 | 00:09 (now+4s) |
| 00:09 | Worker-0 claims | RUNNING | 2 | NULL |
| 00:10 | HTTP fails again | FAILED | 3 | NULL |

Backoff delays: `2^1 = 2s`, `2^2 = 4s`. After 3 failures, the task is permanently `FAILED`.

### Scenario: Worker Crash + Recovery

```
Time 00:00 — Worker-0 claims sleep_task(duration=60)
             lease_expires_at = 00:30 (30 seconds from now)

Time 00:10 — Worker-0 crashes! (process killed, power outage, etc.)
             The task is stuck as RUNNING with worker_id = "worker-0"

Time 00:30 — Lease expires. No one updates it because the worker is dead.

Time 00:31 — Worker-1 polls and sees:
             status = RUNNING AND lease_expires_at < now()
             → Claims the task! Sets worker_id = "worker-1"

Time 01:31 — Worker-1 finishes the task → SUCCESS
```

The task was **never lost**. This is the power of lease-based claiming.

---

## 3.4 Cross-Database Compatibility

The system supports both PostgreSQL and SQLite transparently:

### UUID Handling

| Database | Storage | Size |
|----------|---------|------|
| PostgreSQL | Native `UUID` type | 16 bytes |
| SQLite | `CHAR(36)` string | 36 bytes |

The custom `GUID` type in `models.py` handles conversion:
- **Writing:** Python `uuid.UUID` object → `str(uuid)` → stored as text
- **Reading:** text from DB → `uuid.UUID(text)` → Python UUID object

### JSON Handling

| Database | Storage | Native? |
|----------|---------|---------|
| PostgreSQL | Native `JSON/JSONB` type | Yes |
| SQLite | `TEXT` (JSON string) | No |

The custom `JSONType`:
- **Writing:** Python dict → `json.dumps()` → stored as text
- **Reading:** text from DB → `json.loads()` → Python dict

### Concurrency Handling

| Database | Locking Strategy | How |
|----------|-----------------|-----|
| PostgreSQL | `FOR UPDATE SKIP LOCKED` | Row-level lock; other workers skip locked rows |
| SQLite | Optimistic `UPDATE … WHERE` | Check `rowcount` after update; retry if 0 |

This is the most important difference — see [04_core_engine.md](./04_core_engine.md) for details.
