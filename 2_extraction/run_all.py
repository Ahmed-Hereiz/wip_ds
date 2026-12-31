#!/usr/bin/env python3
"""Run the four extraction stages in order; each one resumes from its own cache.

    python3 run_all.py                 # 1 bundles -> 2 profiles -> 3 npm -> 4 clones
    python3 run_all.py --only 4        # just the clones
    python3 run_all.py --from 2        # profiles, npm, clones
    python3 run_all.py --limit 20      # smoke test: N items per stage, writes data/_sample/

Results: ../data/{bundles,profiles,npm,clones}.csv
"""

from __future__ import annotations

import argparse
import importlib
import logging
import sys
import time
import traceback

from common.util import DATA, STAGES, fmt_secs, setup_logging

MODULES = {1: "1_bundles", 2: "2_profiles", 3: "3_npm", 4: "4_clones"}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--only", type=int, choices=STAGES, help="run one stage")
    ap.add_argument("--from", dest="start", type=int, choices=STAGES, default=1, help="first stage to run")
    ap.add_argument("--to", dest="end", type=int, choices=STAGES, default=4, help="last stage to run")
    ap.add_argument("--limit", type=int, help="smoke test: N items per stage, results in data/_sample/")
    ap.add_argument("--retry-failed", action="store_true", help="stage 4: try failed clones again")
    a = ap.parse_args()
    stages = [a.only] if a.only else list(range(a.start, a.end + 1))

    log = setup_logging("run_all")
    logging.info("extraction: stages %s%s | log %s", ", ".join(f"{s} {STAGES[s]}" for s in stages),
                 f" | --limit {a.limit}" if a.limit else "", log)
    t_all, timings = time.monotonic(), []
    for s in stages:
        t = time.monotonic()
        try:
            mod = importlib.import_module(MODULES[s])
            if s == 4:
                mod.main(a.limit, a.retry_failed)
            else:
                mod.main(a.limit)
        except KeyboardInterrupt:
            logging.warning("interrupted during stage %d (%s) -- rerun the same command to resume", s, STAGES[s])
            return 130
        except Exception:
            logging.error("stage %d (%s) FAILED -- later stages not run; rerun with --from %d after fixing:\n%s",
                          s, STAGES[s], s, traceback.format_exc())
            return 1
        timings.append((s, time.monotonic() - t))
    logging.info("=" * 78)
    for s, secs in timings:
        logging.info("  stage %d %-9s %s", s, STAGES[s], fmt_secs(secs))
    logging.info("all done in %s -> %s", fmt_secs(time.monotonic() - t_all), DATA / ("_sample" if a.limit else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
