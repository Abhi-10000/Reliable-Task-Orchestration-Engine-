# 6. Task Types — Implementations, Payloads & Scenarios

The system ships with 3 task types, each testing a different aspect of orchestration:

| Task Type | Tests | Real-World Analogy |
|-----------|-------|-------------------|
| `sleep_task` | Long-running jobs, lease handling | Video encoding, ML training |
| `file_write_task` | Idempotency, disk I/O | Report generation, CSV exports |
| `http_call_task` | External failures, retries | API calls, webhooks, scraping |

---

## 6.1 `sleep_task` — Simulating Long-Running Work

### What It Does

Sleeps for a specified number of seconds, then returns.

### Payload

```json
{
    "duration": 10
}
```

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `duration` | number | Yes | Seconds to sleep (int or float) |

### Result (on success)

```json
{
    "slept_for": 10
}
```

### Example Usage

```bash
# Create a task that sleeps for 5 seconds
curl -X POST http://localhost:8000/tasks \
  -H "Content-Type: application/json" \
  -d '{"task_type": "sleep_task", "payload": {"duration": 5}}'
```

### Why This Task Exists

1. **Simulates slow jobs** — Real tasks (image processing, ML inference) take minutes. `sleep_task` lets you test the same timing behaviour without the heavy computation.

2. **Tests lease timing** — If you set `duration: 60` but the lease is 30 seconds, the lease will expire mid-execution. This scenario tests whether the system breaks or handles it correctly.

3. **Benchmarking workers** — Submit 10 `sleep_task(duration=5)` tasks and measure how fast 2 workers vs 4 workers clear the queue.

### Scenario: What Happens with Duration > Lease?

```
Task:   sleep_task(duration=60)
Lease:  30 seconds

t=0s    Worker-0 claims the task, lease_expires_at = t+30s
t=30s   Lease expires — but Worker-0 is still sleeping!
t=31s   Worker-1 claims the orphaned task (status=RUNNING, lease expired)
t=60s   Worker-0 finishes, tries to mark SUCCESS → already re-claimed!
t=91s   Worker-1 finishes → marks SUCCESS

Result: The task ran TWICE (at-least-once guarantee)
```

For extremely long tasks, you would use `renew_lease()` inside the task to extend the lease periodically. The built-in `sleep_task` doesn't do this because it's meant to be a simple demo.

---

## 6.2 `file_write_task` — Testing Idempotency

### What It Does

Writes text content to a file in the `task_output/` directory.

### Payload

```json
{
    "filename": "report.txt",
    "content": "Hello, this is the report content."
}
```

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `filename` | string | Yes | Name of the file to create |
| `content` | string | No | Text content to write (default: empty) |

### Result (on success)

```json
{
    "file": "task_output/report.txt",
    "bytes_written": 34
}
```

### Example Usage

```bash
# Create a file write task
curl -X POST http://localhost:8000/tasks \
  -H "Content-Type: application/json" \
  -d '{"task_type": "file_write_task", "payload": {"filename": "hello.txt", "content": "Hello World!"}}'

# After worker processes it, check:
cat task_output/hello.txt
# Output: Hello World!
```

### Why This Task Exists

1. **Tests idempotency** — Running this task twice with the same payload produces the same file. The second run simply overwrites the first with identical content. This is what "safe to re-run" looks like.

2. **Tests disk I/O** — Writes to the filesystem test permissions, disk space, and file locking.

### Security: Path Traversal Protection

The task uses `os.path.basename()` to strip directory components:

```python
# User sends: {"filename": "../../etc/passwd", "content": "hacked"}
# os.path.basename("../../etc/passwd") → "passwd"
# File is written to: task_output/passwd  (safe!)
```

An attacker cannot escape the `task_output/` directory.

---

## 6.3 `http_call_task` — Testing External Failures

### What It Does

Makes an HTTP request to an external URL and returns the status code and response body.

### Payload

```json
{
    "url": "https://httpbin.org/get",
    "method": "GET",
    "timeout": 10,
    "headers": {"Authorization": "Bearer token123"},
    "body": null
}
```

| Field | Type | Required | Default | Description |
|-------|------|----------|---------|-------------|
| `url` | string | Yes | — | URL to call |
| `method` | string | No | `"GET"` | HTTP method (GET, POST, PUT, etc.) |
| `timeout` | number | No | `10` | Request timeout in seconds |
| `headers` | object | No | `{}` | Custom HTTP headers |
| `body` | any | No | `null` | JSON body for POST/PUT requests |

### Result (on success)

```json
{
    "status_code": 200,
    "body_preview": "{\n  \"args\": {}, \n  \"headers\": {...}...(first 500 chars)"
}
```

### Example Usage

```bash
# Call a public API
curl -X POST http://localhost:8000/tasks \
  -H "Content-Type: application/json" \
  -d '{"task_type": "http_call_task", "payload": {"url": "https://httpbin.org/get"}}'

# Call an API that returns an error (for testing retries)
curl -X POST http://localhost:8000/tasks \
  -H "Content-Type: application/json" \
  -d '{"task_type": "http_call_task", "payload": {"url": "https://httpbin.org/status/500"}, "max_retries": 3}'
```

### Why This Task Exists

1. **Tests real network failures** — DNS errors, timeouts, connection refused
2. **Tests HTTP error handling** — 4xx and 5xx responses raise exceptions, triggering retries
3. **Demonstrates retry behaviour** — Submit a task to a flaky endpoint and watch it retry with backoff

### Scenario: Retrying a Flaky API

```bash
# Submit a task that will always fail (server returns 500)
curl -X POST http://localhost:8000/tasks \
  -H "Content-Type: application/json" \
  -d '{
    "task_type": "http_call_task",
    "payload": {"url": "https://httpbin.org/status/500"},
    "max_retries": 3
  }'
```

What happens:
```
Attempt 1: GET https://httpbin.org/status/500 → 500 → FAIL → retry in 2s
Attempt 2: GET https://httpbin.org/status/500 → 500 → FAIL → retry in 4s
Attempt 3: GET https://httpbin.org/status/500 → 500 → FAIL → PERMANENTLY FAILED
```

The task's `error_message` will contain the full traceback from each failure.

---

## 6.4 The Task Registry — Adding New Task Types

All task types are registered in `app/tasks/registry.py`:

```python
TASK_REGISTRY = {
    "sleep_task":      sleep_task.execute,
    "file_write_task": file_write.execute,
    "http_call_task":  http_call.execute,
}
```

### How to Add a New Task Type

**Step 1:** Create a new file `app/tasks/email_send.py`:

```python
def execute(payload: dict) -> dict:
    to = payload["to"]
    subject = payload["subject"]
    body = payload["body"]
    # ... send the email using smtplib or an API ...
    return {"sent_to": to, "subject": subject}
```

**Step 2:** Register it in `app/tasks/registry.py`:

```python
from app.tasks import sleep_task, file_write, http_call, email_send

TASK_REGISTRY = {
    "sleep_task":      sleep_task.execute,
    "file_write_task": file_write.execute,
    "http_call_task":  http_call.execute,
    "email_send_task": email_send.execute,    # ← New!
}
```

**Step 3:** Use it:

```bash
curl -X POST http://localhost:8000/tasks \
  -H "Content-Type: application/json" \
  -d '{
    "task_type": "email_send_task",
    "payload": {"to": "user@example.com", "subject": "Hello", "body": "..."}
  }'
```

That's it — no other code changes needed. The worker automatically knows how to execute any registered task type.
