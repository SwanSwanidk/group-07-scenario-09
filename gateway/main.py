"""Run one gateway instance beside the Mosquitto broker."""

import logging
import signal
from threading import Event

from configurations import logging_configuration  # noqa: F401
from gateway.gateway import Gateway

logger = logging.getLogger(__name__)


def main() -> None:
    """Start the Gateway MQTT bridge and keep it running."""

    signal.signal(signal.SIGTERM, signal.default_int_handler)

    gw = Gateway("gw")
    gw.start()
    logger.info("Gateway gw started")
    try:
        # Wait forever without consuming CPU; Ctrl+C raises KeyboardInterrupt.
        Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        gw.stop()


if __name__ == "__main__":
    main()
