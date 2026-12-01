"""Worker CLI: ``python -m gadziriro_worker <op> [--job-dir <path>]``."""

from __future__ import annotations

import argparse

from .jobio import job_dir
from .ops import HANDLERS


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="gadziriro_worker")
    parser.add_argument("op", choices=sorted(HANDLERS))
    parser.add_argument("--job-dir", default=None)
    args = parser.parse_args(argv)

    root = job_dir(args.job_dir)
    HANDLERS[args.op](root)
    return 0
