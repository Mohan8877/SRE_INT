"""Production worker entrypoint with frozen model hash verification and graceful shutdown."""

from __future__ import annotations

import logging
import os
from pathlib import Path
import signal
import sys
import time

from psycopg import OperationalError
from redis.exceptions import RedisError

from . import log_intelligence, worker
from .erasure import verify_reopen_gate
from .metric_intelligence import get_metric_bundle
from .model_verify import verify_models
from .shared import ALL_STREAMS, GROUP, queue

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s aws_worker: %(message)s",
)
logger = logging.getLogger("aws_worker")


class ShutdownState:
    def __init__(self) -> None:
        self.running = True

    def handle_signal(self, signum: int, _frame: object) -> None:
        logger.info("Received signal %s; draining current batch before exit.", signum)
        self.running = False


def main() -> int:
    mode = os.getenv("MODEL_MODE", "all").strip().lower()
    base_dir = Path(os.getenv("MODEL_BASE_DIR", "/app/.local"))

    verify_reopen_gate()
    logger.info("Verifying frozen ML artifacts (MODEL_MODE=%s, base=%s)...", mode, base_dir)
    report = verify_models(base_dir, mode)
    logger.info("Model verification passed: %s", list(report["parity"].keys()))

    if mode == "metrics":
        # Explicitly disable HDFS log transformer in metrics-only mode
        log_intelligence._load_attempted = True
        log_intelligence._detector = None
        logger.info("MODEL_MODE=metrics: HDFS Causal Transformer disabled.")
    else:
        log_intelligence.get_detector()

    get_metric_bundle()

    state = ShutdownState()
    signal.signal(signal.SIGTERM, state.handle_signal)
    signal.signal(signal.SIGINT, state.handle_signal)

    while state.running:
        try:
            worker.ensure_groups()
            while state.running:
                had_work = False
                for stream in ALL_STREAMS:
                    if not state.running:
                        break
                    _, entries, *_ = queue.xautoclaim(
                        stream, GROUP, worker.consumer, 2000, "0-0", count=20
                    )
                    if entries:
                        had_work = True
                        for entry, fields in entries:
                            worker.handle_entry(stream, entry, fields)
                if not had_work and state.running:
                    batches = queue.xreadgroup(
                        GROUP,
                        worker.consumer,
                        {s: ">" for s in ALL_STREAMS},
                        count=20,
                        block=1000,
                    )
                    for stream, entries in batches or []:
                        for entry, fields in entries:
                            worker.handle_entry(stream, entry, fields)
        except (RedisError, OperationalError) as exc:
            if not state.running:
                break
            logger.warning("Store unavailable (%s), retrying in 1s...", type(exc).__name__)
            time.sleep(1)

    logger.info("Worker stopped cleanly.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
