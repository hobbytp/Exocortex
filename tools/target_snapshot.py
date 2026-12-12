"""Inspect one existing output for a caller's pending overwrite confirmation."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from exo.files import approval_for
from exo.protocol import emit, valid_id


def main():
    sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path)
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    try:
        token = approval_for(args.target, valid_id(args.run_id))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    emit({"target": str(args.target.resolve()), "snapshot": token, "run_id": args.run_id}, 0)


if __name__ == "__main__":
    main()
