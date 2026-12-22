"""Run periodic database maintenance without requiring a paid worker service.

Examples:
    python -m app.scripts.maintenance --once
    python -m app.scripts.maintenance --interval 60
"""

import argparse
import time

from app.core.database import SessionLocal
from app.services.maintenance_service import expire_stock_reservations


def run_once() -> int:
    with SessionLocal() as db:
        return expire_stock_reservations(db)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", type=int, default=300)
    args = parser.parse_args()

    if args.once:
        print(f"expired_reservations={run_once()}")
        return

    while True:
        print(f"expired_reservations={run_once()}")
        time.sleep(max(10, args.interval))


if __name__ == "__main__":
    main()
