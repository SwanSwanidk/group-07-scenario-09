"""Logging configuration for the IoT lesson application."""

import logging.config

# Python's logging module reads this dictionary to decide where messages go
# and how they look. Each service imports this module at startup.
LOGGING_CONFIG = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "standard": {
            "format": "%(asctime)s - %(levelname)s - %(name)s - %(message)s",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "level": "INFO",
            "formatter": "standard",
        },
    },
    "root": {
        "level": "INFO",
        "handlers": ["console"],
    },
}

# Importing this module applies the configuration to the running process.
logging.config.dictConfig(LOGGING_CONFIG)
