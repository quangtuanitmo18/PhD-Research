"""Private inner executable: lifecycle evidence is distinct from acceptance."""

import argparse
import math
import sys
from pathlib import Path

from paper1.engine_overhead_lifecycle import LifecycleInterrupted, run_inner_lifecycle
from paper1.engine_overhead_prepare import load_overhead_manifest


def _require_no_site(flags=sys.flags):
    if flags.no_site != 1:
        raise ValueError("private worker requires Python -S site isolation")


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--absolute-study-deadline", type=float, required=True)
    parser.add_argument("--lifecycle-record", type=Path, required=True)
    return parser


def main(argv=None) -> int:
    try:
        _require_no_site()
        args = build_parser().parse_args(argv)
        if not math.isfinite(args.absolute_study_deadline) or args.absolute_study_deadline <= 0:
            raise ValueError("invalid deadline")
        prep = load_overhead_manifest(args.manifest, require_live=False)
        if args.lifecycle_record != Path(prep.paths["lifecycle_root"]) / "lifecycle.json":
            raise ValueError("lifecycle record path is not manifest-bound")
        record = run_inner_lifecycle(args.manifest, absolute_study_deadline=args.absolute_study_deadline)
        signals = [int(r.removeprefix("signal_")) for r in record.stop_reasons if r.startswith("signal_")]
        if signals:
            return 128 + signals[0]
        return 0 if record.lifecycle_outcome == "COMPLETE" else 2
    except LifecycleInterrupted as exc:
        return 128 + exc.signum
    except (ValueError, TypeError, OSError, KeyError):
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
