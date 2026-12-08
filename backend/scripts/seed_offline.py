"""Seed BidForge reference data offline without starting the FastAPI server."""

import os
import sys

# Ensure `app` is importable when run from backend/ or repo root
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.database import SessionLocal
from app.services.seeder import seed_all


def main() -> None:
    db = SessionLocal()
    try:
        summary = seed_all(db)
        print(f"Seed complete: {summary}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
