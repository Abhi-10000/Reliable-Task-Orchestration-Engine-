# 4. Core Engine Deep-Dive — Claim Logic, Execution, Retry & Crash Recovery

This is the most important document. `worker/engine.py` is the **brain** of the entire system. Everything else — the API, the database, the task functions — exists to support what this file does.

---

## 4.1 The Worker Loop (Big Picture)

Each worker process runs one simple loop forever:

```
┌─────────────────────────────────────────┐
│            Worker Loop                  │
│                                         │
│   ┌──────────────┐                      │
│   │ 1. Poll DB   │ ◀─── sleep(1s) ──┐  │
│   └──────┬───────┘                   │  │
│          │                           │  │
│     Found task?                      │  │
│      │        │                      │  │
│     No       Yes                     │  │
│      │        │                      │  │
│      └────────┤                      │  │
│               ▼                      │  │
│   ┌──────────────┐                   │  │
│   │ 2. Claim it  │                   │  │
│   └──────┬───────┘                   │  │
│          │                           │  │
│          ▼                           │  │
│   ┌──────────────┐                   │  │
│   │ 3. Execute   │                   │  │
│   └──────┬───────┘                   │  │
│          │                           │  │
│     ┌────┴────┐                      │  │
│  Success    Failure                  │  │
│     │         │                      │  │
│     ▼         ▼                      │  │
│   ┌──────┐ ┌──────────┐             │  │
│   │  ✓   │ │ Retry or │             │  │
│   │ Done │ │  Fail    │             │  │
│   └──┬───┘ └────┬─────┘             │  │
│      │          │                    │  │
│      └──────────┴────────────────────┘  │
│                                         │
└─────────────────────────────────────────┘
```

In code (simplified):

```python
while self._running:
    task = claim_task(session, self.worker_id)
    if task is None:
        time.sleep(1)       # Nothing to do — wait and try again
        continue

    try:
        result = execute_task(task)     # Run the actual function
        mark_success(session, task, result)
    except Exception as exc:
        handle_retry_or_fail(session, task, exc)
```

That's it. The complexity is in `claim_task()`.

---

## 4.2 Claim Logic — The Heart of Concurrency Safety

### The Problem

Imagine 4 workers polling simultaneously. Without careful design:

```
Worker-0: "I see task #5 is PENDING, I'll take it!"
Worker-1: "I see task #5 is PENDING, I'll take it!"
Worker-2: "I see task #5 is PENDING, I'll take it!"
Worker-3: "I see task #5 is PENDING, I'll take it!"
```

All four workers execute the same task. This is called a **race condition**.

### The Solution: Atomic Claim

The claim operation must be **atomic** — a single, indivisible database operation that either succeeds entirely or fails entirely. No worker can see a "half-claimed" task.

### PostgreSQL — `FOR UPDATE SKIP LOCKED`

```sql
-- Inside a single transaction:

-- Step 1: Find ONE eligible task and LOCK IT
SELECT * FROM tasks
WHERE (status = 'PENDING' AND (next_run_at IS NULL OR next_run_at <= now()))
   OR (status = 'RUNNING' AND lease_expires_at < now())
ORDER BY created_at
LIMIT 1
FOR UPDATE SKIP LOCKED;

-- Step 2: Update it (only this transaction can see it)
UPDATE tasks SET
    status = 'RUNNING',
    worker_id = 'worker-0',
    lease_expires_at = now() + interval '30 seconds'
WHERE id = '<found_task_id>';

-- Step 3: Commit — release the lock
COMMIT;
```

**Key keywords:**

| Keyword | What It Does |
|---------|-------------|
| `FOR UPDATE` | Locks the selected row — no other transaction can modify it until we commit |
| `SKIP LOCKED` | If a row is already locked by another transaction, skip it instead of waiting |

**Why `SKIP LOCKED` matters:**

Without it, Worker-1 would **wait** for Worker-0 to finish. With it, Worker-1 immediately skips the locked row and grabs the next available task. This prevents workers from blocking each other.

**Visual example with 2 workers and 3 tasks:**

```
tasks table:
  Task A — PENDING
  Task B — PENDING
  Task C — PENDING

Worker-0 (Transaction 1):
  SELECT ... FOR UPDATE SKIP LOCKED → locks Task A
  UPDATE Task A → RUNNING, worker_id = worker-0

Worker-1 (Transaction 2, simultaneously):
  SELECT ... FOR UPDATE SKIP LOCKED → Task A is locked, SKIP
                                     → locks Task B
  UPDATE Task B → RUNNING, worker_id = worker-1

Result: Worker-0 has Task A, Worker-1 has Task B. No conflict.
```

### SQLite — Optimistic Locking

SQLite doesn't support `FOR UPDATE SKIP LOCKED`. Instead, SQLite serialises ALL writes through a single write lock. We use **optimistic locking**:

```python
# Step 1: Find a candidate (just a SELECT, no lock)
candidate = SELECT * FROM tasks WHERE status = 'PENDING' ORDER BY created_at LIMIT 1;

# Step 2: Try to update it, but ONLY IF it's still in the same state
result = UPDATE tasks SET
    status = 'RUNNING',
    worker_id = 'worker-0',
    lease_expires_at = now() + 30
WHERE id = candidate.id
  AND status = 'PENDING';    -- ← This is the optimistic check

# Step 3: Check if the update actually modified a row
if result.rowcount == 0:
    # Another worker already grabbed it — try again next poll
    return None
```

**Why this works with SQLite:** SQLite serialises writes at the database level (only one write can happen at a time), so the `UPDATE ... WHERE status = 'PENDING'` is inherently atomic. If two workers try simultaneously, only one will succeed; the other sees `rowcount = 0`.

---

## 4.3 What Makes a Task "Claimable"?

A worker looks for tasks matching either of these conditions:

```sql
WHERE
    -- Condition 1: Ready to run
    (status = 'PENDING' AND (next_run_at IS NULL OR next_run_at <= now()))

    OR

    -- Condition 2: Crashed worker (lease expired)
    (status = 'RUNNING' AND lease_expires_at < now())
```

| Condition | Meaning | When It Happens |
|-----------|---------|----------------|
| `status = PENDING` + no `next_run_at` | Fresh task, never been tried | Just created via API |
| `status = PENDING` + `next_run_at <= now()` | Retried task, backoff period over | Failed previously, ready for retry |
| `status = RUNNING` + `lease_expires_at < now()` | Orphaned task from dead worker | Worker crashed, lease expired |

Tasks that are NOT claimable:
- `status = RUNNING` with a valid (future) lease → another worker owns it
- `status = PENDING` with `next_run_at > now()` → still in backoff wait
- `status = SUCCESS` → already done
- `status = FAILED` → permanently failed

---

## 4.4 Task Execution

Once a task is claimed, execution is straightforward:

```python
def execute_task(task):
    fn = get_task_fn(task.task_type)    # Look up "sleep_task" → sleep_task.execute
    return fn(task.payload)             # Call it with the payload dict
```

The registry lookup (`get_task_fn`) raises `ValueError` for unknown task types — this is caught by the worker and treated as a permanent failure.

---

## 4.5 Retry Strategy — Exponential Backoff

When a task fails, we don't immediately retry. That would be dangerous:

- If the task fails because an external API is down, retrying instantly floods that API
- If the task has a bug, retrying in a tight loop wastes CPU

Instead, we wait **exponentially longer** between each retry:

```
Retry 1: wait 2^1 = 2 seconds
Retry 2: wait 2^2 = 4 seconds
Retry 3: wait 2^3 = 8 seconds
Retry 4: wait 2^4 = 16 seconds
...
Capped at: 300 seconds (5 minutes)
```

### Implementation

```python
def _backoff_delay(retry_count: int) -> float:
    return min(2 ** retry_count, 300)    # Cap at 5 minutes

def handle_retry_or_fail(session, task, error):
    task.retry_count += 1
    task.error_message = traceback.format_exc()
    task.worker_id = None              # Release ownership
    task.lease_expires_at = None       # Clear lease

    if task.retry_count < task.max_retries:
        delay = _backoff_delay(task.retry_count)
        task.status = "PENDING"
        task.next_run_at = now() + timedelta(seconds=delay)
        # → Task goes back to queue, but won't be picked up until next_run_at
    else:
        task.status = "FAILED"
        # → Task is permanently failed, no more retries
```

### Why This Prevents "Poison Tasks"

A **poison task** is one that always fails (e.g., calls a URL that doesn't exist). Without backoff:

```
Fail → retry → fail → retry → fail → retry → ... (infinite loop, consuming CPU)
```

With backoff + max_retries:

```
Fail → wait 2s → fail → wait 4s → fail → PERMANENTLY FAILED (stop)
```

The system self-limits. Even if the default `max_retries` is 3, the task will only consume ~14 seconds of wait time (2+4+8) before giving up.

---

## 4.6 Crash Recovery — The Lease System

### The Concept

When a worker claims a task, it sets `lease_expires_at = now() + 30 seconds`. This is a **promise**: "I will finish within 30 seconds, or you can assume I'm dead."

If the worker finishes normally, it clears the lease (sets `lease_expires_at = NULL`) and marks the task as `SUCCESS` or retries it.

If the worker **crashes** (power outage, OOM kill, `kill -9`), it can't clear the lease. But that's fine — the lease expires on its own, and another worker picks up the orphaned task.

### Timeline of a Crash

```
t=0s    Worker-0 claims Task-X, sets lease_expires_at = t+30s
t=5s    Worker-0 starts executing Task-X
t=10s   Worker-0 CRASHES (killed by OS, power failure, etc.)
        ↓
        Worker-0 is dead. It cannot update the database.
        Task-X is stuck: status=RUNNING, lease_expires_at=t+30s
        ↓
t=30s   Lease expires. Task-X is now claimable again.
        ↓
t=31s   Worker-1 polls and finds:
        status=RUNNING AND lease_expires_at < now()  ← MATCH!
        Worker-1 claims Task-X, sets new lease
        ↓
t=36s   Worker-1 finishes Task-X → SUCCESS
```

### What About Long-Running Tasks?

If a task genuinely takes longer than 30 seconds (e.g., `sleep_task(duration=60)`), the lease will expire while the task is still running. This would cause another worker to re-claim it.

**Solution:** The `renew_lease()` function extends the lease:

```python
def renew_lease(session, task):
    task.lease_expires_at = now() + timedelta(seconds=LEASE_DURATION)
    session.commit()
```

For truly long tasks, the task function should periodically call `renew_lease()` to signal that it's still alive. (The current built-in tasks don't need this since they complete well within 30 seconds.)

---

## 4.7 Graceful Shutdown

Workers handle `SIGINT` (Ctrl+C) and `SIGTERM` (system shutdown) gracefully:

```python
def _shutdown(self, signum, frame):
    self._running = False    # Stops the while loop after the current task finishes
```

This means:
- The worker **finishes the current task** before stopping
- It does NOT abandon a task mid-execution
- No orphaned leases are created by graceful shutdown

### What if you `kill -9` a worker?

`SIGKILL` cannot be caught. The worker dies immediately, the current task has its lease expire after 30 seconds, and another worker picks it up. This is the crash recovery scenario.

---

## 4.8 The Worker Runner — Multiprocessing

`worker/runner.py` spawns N worker processes:

```python
for i in range(num_workers):
    p = multiprocessing.Process(target=_run_worker, args=(f"worker-{i}",))
    p.start()
```

**Why multiprocessing (not threading)?**

Python's **Global Interpreter Lock (GIL)** prevents true parallelism in threads. `multiprocessing` creates separate OS processes, each with:
- Its own Python interpreter
- Its own memory space
- Its own database connection

This is true parallelism — Worker-0 and Worker-1 genuinely run simultaneously on different CPU cores.

### Worker Identity

Each worker gets a unique ID: `worker-0`, `worker-1`, etc. This ID is stored in `worker_id` column when a task is claimed, so you can always see which worker processed which task.
