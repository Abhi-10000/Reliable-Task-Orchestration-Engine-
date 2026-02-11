"""
sleep_task — simulates long-running work.
payload: {"duration": <seconds>}
"""

import time


def execute(payload: dict) -> dict:
    """Sleep for the given duration and return elapsed time."""
    duration = payload.get("duration", 5)
    if not isinstance(duration, (int, float)) or duration < 0:
        raise ValueError(f"Invalid duration: {duration}")

    time.sleep(duration)
    return {"slept_for": duration}
