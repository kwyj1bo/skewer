"""ML worker: trains opponent bots (and, later, mistake embeddings) from the job queue.

    DATABASE_URL=postgres://... MODELS_DIR=models uv run python -m skewer_ml.worker
"""

from __future__ import annotations

import json
import logging
import os
import sys

import torch

from .bot import handle_bot
from .calibrate import handle_calibrate
from .jobs import Runner
from .maia_bot import handle_maia_bot
from .patterns import handle_patterns


class JSONFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out = {"time": self.formatTime(record), "level": record.levelname, "svc": "ml-worker", "msg": record.getMessage()}
        for k in ("job_id", "kind", "s"):
            if hasattr(record, k):
                out[k] = getattr(record, k)
        if record.exc_info:
            out["err"] = self.formatException(record.exc_info)
        return json.dumps(out)


def main() -> None:
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(JSONFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[h])
    torch.set_num_threads(int(os.environ.get("TORCH_THREADS", "4")))
    dsn = os.environ.get("DATABASE_URL", "postgres://skewer:skewer@localhost:5432/skewer")
    models = os.environ.get("MODELS_DIR", "models")
    resnet, maia = handle_bot(dsn, models), handle_maia_bot(dsn)

    def train_bot(job):
        family = job.payload.get("modelFamily", "resnet")
        if family == "maia3":
            maia(job)
        elif family == "resnet":
            resnet(job)
        else:
            from .jobs import Permanent
            raise Permanent("unknown modelFamily")

    handlers = {"ml.bot": train_bot, "ml.calibrate": handle_calibrate(dsn)}
    themes = os.path.join(models, "themes-v1.pt")
    if os.path.exists(themes):
        handlers["ml.patterns"] = handle_patterns(dsn, themes)
    else:
        logging.getLogger("skewer").warning("no theme model at %s: ml.patterns jobs stay queued", themes)
    Runner(dsn, handlers).run()


if __name__ == "__main__":
    main()
