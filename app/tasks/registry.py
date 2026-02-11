"""
Task registry — maps task_type strings to their execute() functions.
"""

from typing import Callable

from app.tasks import sleep_task, file_write, http_call


TASK_REGISTRY: dict[str, Callable[[dict], dict]] = {
    "sleep_task": sleep_task.execute,
    "file_write_task": file_write.execute,
    "http_call_task": http_call.execute,
}


def get_task_fn(task_type: str) -> Callable[[dict], dict]:
    """Look up the execute function for a given task type."""
    fn = TASK_REGISTRY.get(task_type)
    if fn is None:
        available = ", ".join(sorted(TASK_REGISTRY.keys()))
        raise ValueError(
            f"Unknown task_type '{task_type}'. Available types: {available}"
        )
    return fn
