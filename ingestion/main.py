import logging
import signal

from ingestion_application import IngestionApplication


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        IngestionApplication().run()
    except KeyboardInterrupt:
        pass
