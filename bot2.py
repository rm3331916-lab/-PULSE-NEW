"""Independent entry point for PULSE Bot 2."""
import logging
import os

from bot2_app import main as run_bot

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s | BOT2 | %(levelname)s | %(name)s | %(message)s",
)

if __name__ == "__main__":
    run_bot()
