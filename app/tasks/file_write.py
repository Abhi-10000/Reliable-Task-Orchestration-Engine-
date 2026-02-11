"""
file_write_task — writes content to a file (tests idempotency).
payload: {"filename": "output.txt", "content": "hello world"}
"""

import os
from pathlib import Path


# All task-written files go into this directory
OUTPUT_DIR = Path("task_output")


def execute(payload: dict) -> dict:
    """Write content to the specified file inside OUTPUT_DIR."""
    filename = payload.get("filename")
    content = payload.get("content", "")

    if not filename:
        raise ValueError("payload must include 'filename'")

    # Prevent path traversal
    safe_name = os.path.basename(filename)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    target = OUTPUT_DIR / safe_name

    target.write_text(content, encoding="utf-8")
    return {"file": str(target), "bytes_written": len(content)}
