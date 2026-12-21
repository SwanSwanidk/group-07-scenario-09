import json
import logging
import os
import signal
import sys

from ingestion_application import IngestionApplication


def replay(event_id):
    """F-02: explicit, documented replay of ONE raw event into SQL.

    Nothing replays automatically. Run only after writes are restored:
        docker compose exec ingestion python main.py replay s09-failure-02
    """
    from psycopg_pool import ConnectionPool
    from database import Database
    from event_transformer import S09_EVENT_ID
    if not S09_EVENT_ID.fullmatch(event_id):
        print(json.dumps({"s09": "replay_refused", "reason": "invalid event_id"}))
        return 2
    try:
        with ConnectionPool(os.environ["DATABASE_URL"], min_size=1, max_size=1, timeout=5) as pool:
            status = Database(pool).s09_process(event_id)
    except Exception as exc:
        print(json.dumps({"s09": "replay_failed", "event_id": event_id, "error_type": type(exc).__name__}))
        return 1
    print(json.dumps({"s09": "replayed", "event_id": event_id, "status": status}))
    return 0


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "replay":
        sys.exit(replay(sys.argv[2]))
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        IngestionApplication().run()
    except KeyboardInterrupt:
        pass
