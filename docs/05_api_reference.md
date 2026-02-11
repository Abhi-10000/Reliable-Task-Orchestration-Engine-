# 5. API Reference — Every Endpoint with Examples

The API is built with **FastAPI** and runs on `http://localhost:8000`. All requests and responses use JSON.

> **Interactive docs:** FastAPI auto-generates Swagger UI at `http://localhost:8000/docs` and ReDoc at `http://localhost:8000/redoc`.

---

## 5.1 `GET /health` — Health Check

**Purpose:** Verify the API server is running and responding.

**Request:**
```bash
curl http://localhost:8000/health
```

**Response (200 OK):**
```json
{
    "status": "ok",
    "version": "0.1.0"
}
```

**When to use:** Health probes from monitoring tools, load balancers, or just to check if the server is up.

---

## 5.2 `POST /tasks` — Create a New Task

**Purpose:** Submit a new task to the queue. The task is created with `status = PENDING` and will be picked up by the next available worker.

### Request Format

```bash
curl -X POST http://localhost:8000/tasks \
  -H "Content-Type: application/json" \
  -d '{
    "task_type": "sleep_task",
    "payload": {"duration": 5},
    "max_retries": 3
  }'
```

| Field | Type | Required | Default | Description |
|-------|------|----------|---------|-------------|
| `task_type` | string | ✅ Yes | — | One of: `sleep_task`, `file_write_task`, `http_call_task` |
| `payload` | object | No | `{}` | Input data for the task function |
| `max_retries` | integer | No | `3` | Max retry attempts (0–20) |

### Response (201 Created)

```json
{
    "id": "d815436e-4a93-4d7a-a792-56a54be9f2b3",
    "task_type": "sleep_task",
    "payload": {"duration": 5},
    "status": "PENDING",
    "retry_count": 0,
    "max_retries": 3,
    "next_run_at": null,
    "lease_expires_at": null,
    "worker_id": null,
    "result": null,
    "error_message": null,
    "created_at": "2026-02-11T05:30:00Z",
    "updated_at": "2026-02-11T05:30:00Z"
}
```

### Error Responses

**Unknown task type (400):**
```bash
curl -X POST http://localhost:8000/tasks \
  -H "Content-Type: application/json" \
  -d '{"task_type": "nonexistent", "payload": {}}'
```
```json
{
    "detail": "Unknown task_type 'nonexistent'. Available: file_write_task, http_call_task, sleep_task"
}
```

**Invalid max_retries (422):**
```bash
curl -X POST http://localhost:8000/tasks \
  -H "Content-Type: application/json" \
  -d '{"task_type": "sleep_task", "max_retries": -1}'
```
```json
{
    "detail": [
        {
            "msg": "Input should be greater than or equal to 0",
            "loc": ["body", "max_retries"],
            "type": "greater_than_equal"
        }
    ]
}
```

---

## 5.3 `GET /tasks/{id}` — Get Task by ID

**Purpose:** Retrieve a single task's full details including status, result, and error information.

**Request:**
```bash
curl http://localhost:8000/tasks/d815436e-4a93-4d7a-a792-56a54be9f2b3
```

**Response (200 OK):**
```json
{
    "id": "d815436e-4a93-4d7a-a792-56a54be9f2b3",
    "task_type": "sleep_task",
    "payload": {"duration": 5},
    "status": "SUCCESS",
    "retry_count": 0,
    "max_retries": 3,
    "next_run_at": null,
    "lease_expires_at": null,
    "worker_id": "worker-0",
    "result": {"slept_for": 5},
    "error_message": null,
    "created_at": "2026-02-11T05:30:00Z",
    "updated_at": "2026-02-11T05:30:05Z"
}
```

**Task not found (404):**
```json
{
    "detail": "Task not found"
}
```

---

## 5.4 `GET /tasks` — List Tasks

**Purpose:** List all tasks with optional filtering by status and pagination.

### Examples

**List all tasks:**
```bash
curl http://localhost:8000/tasks
```

**Filter by status:**
```bash
curl "http://localhost:8000/tasks?status=PENDING"
curl "http://localhost:8000/tasks?status=RUNNING"
curl "http://localhost:8000/tasks?status=SUCCESS"
curl "http://localhost:8000/tasks?status=FAILED"
```

**Pagination:**
```bash
curl "http://localhost:8000/tasks?limit=10&offset=0"    # First 10 tasks
curl "http://localhost:8000/tasks?limit=10&offset=10"   # Next 10 tasks
```

### Query Parameters

| Parameter | Type | Default | Range | Description |
|-----------|------|---------|-------|-------------|
| `status` | string | — | PENDING, RUNNING, SUCCESS, FAILED | Filter by task status |
| `limit` | integer | 50 | 1–200 | Max tasks to return |
| `offset` | integer | 0 | 0+ | Skip this many tasks |

### Response (200 OK)

```json
[
    {
        "id": "d815436e-...",
        "task_type": "sleep_task",
        "status": "SUCCESS",
        ...
    },
    {
        "id": "e926547f-...",
        "task_type": "http_call_task",
        "status": "PENDING",
        ...
    }
]
```

Tasks are returned in **reverse chronological order** (newest first).

**Invalid status (400):**
```bash
curl "http://localhost:8000/tasks?status=INVALID"
```
```json
{
    "detail": "Invalid status 'INVALID'. Valid: FAILED, PENDING, RUNNING, SUCCESS"
}
```

---

## 5.5 Summary Table

| Method | Path | Status Codes | Description |
|--------|------|-------------|-------------|
| `GET` | `/health` | 200 | Health check |
| `POST` | `/tasks` | 201, 400, 422 | Create task |
| `GET` | `/tasks/{id}` | 200, 404 | Get task by UUID |
| `GET` | `/tasks` | 200, 400 | List tasks (filter + paginate) |
