from __future__ import annotations

import argparse
from pathlib import Path
import sys

import pandas as pd

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.ai_research_dashboard.openalex import OpenAlexCandidateRequest, fetch_ai_candidates


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Fetch AI candidate researchers from OpenAlex.")
    parser.add_argument("--output-file", required=True, type=Path, help="CSV file to write.")
    parser.add_argument("--pages", type=int, default=5, help="Number of OpenAlex pages to fetch.")
    parser.add_argument("--per-page", type=int, default=200, help="Rows per page.")
    parser.add_argument("--mailto", type=str, default=None, help="Optional contact email for OpenAlex polite pool.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    request = OpenAlexCandidateRequest(
        pages=args.pages,
        per_page=args.per_page,
        mailto=args.mailto,
    )
    rows = fetch_ai_candidates(request)
    frame = pd.DataFrame(rows)
    args.output_file.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(args.output_file, index=False)
    print(f"Wrote {len(frame)} rows to {args.output_file}")


if __name__ == "__main__":
    main()
