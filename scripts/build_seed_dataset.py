from __future__ import annotations

import argparse
from pathlib import Path
import sys

import pandas as pd

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.ai_research_dashboard.dataset import build_dataset_from_seed, write_dashboard_data


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build dashboard CSV files from a seed researcher list.")
    parser.add_argument("--seed-file", required=True, type=Path, help="CSV file with at least name and scholar_user_id.")
    parser.add_argument("--output-dir", required=True, type=Path, help="Directory for researchers/publications/citations output.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    seed_df = pd.read_csv(args.seed_file)
    researchers, publications, citations_by_year = build_dataset_from_seed(seed_df)
    write_dashboard_data(args.output_dir, researchers, publications, citations_by_year)
    print(f"Wrote {len(researchers)} researchers to {args.output_dir}")


if __name__ == "__main__":
    main()
