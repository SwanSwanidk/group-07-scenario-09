"""Subscriber shutdown runs before pool disposal, including interruption."""

import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ingestion"))
# These tests replace the external pool entirely; no database driver pool is
# needed to verify subscriber shutdown ordering.
with patch.dict(sys.modules, {"psycopg_pool": Mock()}):
    import ingestion_application as application


class IngestionShutdownTests(unittest.TestCase):
    def exercise(self, interrupted=False, disconnect_failure=False):
        events, subscriber_threads = [], []
        pool = Mock()
        pool.__enter__ = Mock(side_effect=lambda: events.append("pool_open") or pool)
        pool.__exit__ = Mock(side_effect=lambda *args: events.append("pool_close") or False)
        def subscriber(*args):
            instance = Mock()
            index = len(clients)
            def disconnect():
                events.append(f"disconnect{index}")
                if disconnect_failure and index == 0:
                    raise OSError("unavailable")
            instance.client.disconnect.side_effect = disconnect
            clients.append(instance.client)
            return instance
        def thread(**kwargs):
            instance = Mock()
            self.assertTrue(kwargs["daemon"])
            if kwargs["name"].startswith("subscriber"):
                index = len(subscriber_threads)
                def join(timeout=None):
                    events.append((f"join{index}", timeout))
                    if interrupted and timeout is None:
                        raise KeyboardInterrupt
                instance.join.side_effect = join
                subscriber_threads.append(instance)
            return instance
        clients = []
        with patch.dict(os.environ, {"DATABASE_URL": "test", "SUBSCRIBER_THREADS": "2",
                                    "TRANSFORMER_THREADS": "1", "MQTT_PORT": "1883"}), \
             patch.object(application, "ConnectionPool", return_value=pool), \
             patch.object(application, "Database"), patch.object(application, "Worker"), \
             patch.object(application, "Subscriber", side_effect=subscriber), \
             patch.object(application, "Thread", side_effect=thread), \
             patch.object(application, "monotonic", side_effect=[10, 10.5, 12]):
            if interrupted:
                with self.assertRaises(KeyboardInterrupt):
                    application.IngestionApplication().run()
            else:
                application.IngestionApplication().run()
        self.assertEqual(len(clients), 2)
        for client in clients:
            client.disconnect.assert_called_once()
        self.assertEqual(events[-5:], ["disconnect0", "disconnect1", ("join0", 1.5), ("join1", 0), "pool_close"])

    def test_normal_exit_disconnects_and_joins_before_pool_close(self):
        self.exercise()

    def test_interrupt_disconnects_and_joins_before_pool_close(self):
        self.exercise(interrupted=True)

    def test_failed_disconnect_still_stops_other_subscribers(self):
        self.exercise(interrupted=True, disconnect_failure=True)


if __name__ == "__main__":
    unittest.main()
