"""
Worker runner — CLI entry-point that spawns multiple worker processes.

Usage:
    python -m worker.runner            # uses WORKER_COUNT from config
    python -m worker.runner --workers 4
"""

from __future__ import annotations

import argparse
import logging
import multiprocessing
import sys
import time

from app.config import settings
from app.database import init_db
from worker.engine import WorkerLoop


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("runner")


def _run_worker(worker_id: str) -> None:
    """Target function for each child process."""
    loop = WorkerLoop(worker_id=worker_id)
    loop.run()


def main() -> None:
    parser = argparse.ArgumentParser(description="Task Orchestrator Worker Runner")
    parser.add_argument(
        "--workers",
        type=int,
        default=settings.WORKER_COUNT,
        help=f"Number of worker processes (default: {settings.WORKER_COUNT})",
    )
    args = parser.parse_args()

    # Ensure tables exist before workers start polling
    init_db()
    logger.info("Database initialised. Starting %d worker(s)…", args.workers)

    processes: list[multiprocessing.Process] = []

    for i in range(args.workers):
        worker_id = f"worker-{i}"
        p = multiprocessing.Process(target=_run_worker, args=(worker_id,), name=worker_id)
        p.start()
        processes.append(p)
        logger.info("Spawned %s (pid=%d)", worker_id, p.pid)

    try:
        # Keep the parent alive while children run
        while any(p.is_alive() for p in processes):
            time.sleep(1)
    except KeyboardInterrupt:
        logger.info("KeyboardInterrupt — terminating workers…")
        for p in processes:
            p.terminate()

    for p in processes:
        p.join(timeout=5)

    logger.info("All workers stopped.")


if __name__ == "__main__":
    main()
