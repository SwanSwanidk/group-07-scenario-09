from datetime import datetime
from typing import Literal
from uuid import UUID
from fastapi import APIRouter, Query
from app.models.utc_datetime import UtcDateTime


class TelemetryRoutes:
    """Expose read-only telemetry use cases through HTTP routes."""

    def __init__(self, service):
        self.service = service
        self.router = APIRouter(prefix="/api/v1")
        # Register bound methods so each router uses its own service instance.
        self.router.add_api_route("/health", self.health, methods=["GET"])
        self.router.add_api_route("/telemetry", self.history, methods=["GET"])
        self.router.add_api_route("/telemetry/latest", self.latest, methods=["GET"])
        self.router.add_api_route("/traces", self.traces, methods=["GET"])
        # S09 Oil Registration (US-01).
        self.router.add_api_route("/s09/events/{event_id}", self.s09_event, methods=["GET"])
        self.router.add_api_route("/s09/latest", self.s09_latest, methods=["GET"])

    def health(self):
        """Check the API and its database."""
        return self.service.health()

    def s09_event(self, event_id: str):
        """Look up one S09 source event ID in raw and processed SQL."""
        return self.service.s09_event(event_id)

    def s09_latest(self):
        """Latest processed TANK-01 reading for each field in this run."""
        return self.service.s09_latest()

    def history(
        self,
        start: datetime | None = None,
        end: datetime | None = None,
        device_id: str | None = None,
        metric: Literal["temperature", "pm25", "smoke", "leak"] | None = None,
        limit: int = Query(500, ge=1, le=1000),
        offset: int = Query(0, ge=0),
    ):
        """Read a time-ordered page of telemetry."""
        return self.service.history(
            UtcDateTime.parse(start),
            UtcDateTime.parse(end),
            device_id,
            metric,
            limit,
            offset,
        )

    def latest(
        self,
        device_id: str | None = None,
        metric: Literal["temperature", "pm25", "smoke", "leak"] | None = None,
    ):
        """Read the latest observation for each device and metric."""
        return self.service.latest(device_id, metric)

    def traces(
        self,
        page: int = Query(1, ge=1),
        page_size: int = Query(50, ge=1, le=100),
        trace_id: UUID | None = None,
        event_id: UUID | None = None,
        device_id: str | None = None,
        stage: (
            Literal[
                "mqtt_received",
                "message_validated",
                "message_rejected",
                "queue_enqueued",
                "queue_enqueue_failed",
                "transform_started",
                "transform_succeeded",
                "transform_failed",
                "database_write_started",
                "database_inserted",
                "database_duplicate",
                "database_write_failed",
            ]
            | None
        ) = None,
        outcome: (
            Literal["started", "succeeded", "rejected", "duplicate", "failed"] | None
        ) = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ):
        """Read filtered ingestion stages, newest first."""
        return self.service.traces(
            dict(
                trace_id=trace_id,
                event_id=event_id,
                device_id=device_id,
                stage=stage,
                outcome=outcome,
                start=UtcDateTime.parse(start),
                end=UtcDateTime.parse(end),
            ),
            page,
            page_size,
        )
