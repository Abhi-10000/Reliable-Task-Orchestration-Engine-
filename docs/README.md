# Task Orchestrator — Documentation Index

Welcome to the complete documentation for the **Reliable Task Orchestration Engine**. Start with the overview and work your way through — each document builds on the previous.

---

## 📖 Documentation Map

| # | Document | What It Covers |
|---|----------|---------------|
| 1 | [Project Overview](./01_project_overview.md) | Scope, objectives, inputs/outputs, system architecture, design decisions, glossary |
| 2 | [Folder Structure](./02_folder_structure.md) | Every file in the project — what it is, why it exists, how it works |
| 3 | [Database Design](./03_database_design.md) | Schema, status lifecycle, worked scenarios, cross-DB compatibility |
| 4 | [Core Engine Deep-Dive](./04_core_engine.md) | Claim logic, concurrency safety, execution loop, retry strategy, crash recovery |
| 5 | [API Reference](./05_api_reference.md) | Every endpoint with request/response examples and error cases |
| 6 | [Task Types](./06_task_types.md) | Each task type explained with payloads, results, scenarios, and how to add new ones |
| 7 | [Running & Testing](./07_running_and_testing.md) | Installation, starting the system, submitting tasks, monitoring, running tests |
| 8 | [Validation Results](./08_validation_results.md) | Test metrics, live verification, correctness proofs, performance notes |

---

## 🚀 Quick Start

```bash
pip install -r requirements.txt         # Install dependencies
uvicorn app.main:app --reload            # Start API (Terminal 1)
python run_worker.py --workers 2         # Start workers (Terminal 2)
```

Then submit a task:
```bash
curl -X POST http://localhost:8000/tasks \
  -H "Content-Type: application/json" \
  -d '{"task_type": "sleep_task", "payload": {"duration": 3}}'
```

For the full guide, see [07_running_and_testing.md](./07_running_and_testing.md).
