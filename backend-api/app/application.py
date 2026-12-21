import logging
import time
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
import psycopg
from app.data.telemetry_repository import TelemetryRepository
from app.routes.telemetry_routes import TelemetryRoutes
from app.services.telemetry_service import TelemetryService
from app.data.registration_repository import RegistrationRepository
from app.entities.registration import RegistrationError
from app.routes.registration_routes import RegistrationRoutes
from app.services.registration_service import RegistrationService
from app.data.actuator_mqtt import ActuatorMqtt
from app.services.actuator_service import ActuatorService
from app.routes.actuator_routes import ActuatorRoutes
from app.data.personal_access_repository import PersonalAccessRepository
from app.services.personal_access_service import PersonalAccessService
from app.routes.personal_access_routes import PersonalAccessRoutes, ProtectedAccessBoundary, protected_path


class Application:
    """Compose the API and translate errors into safe HTTP responses."""
    def __init__(self, repository=None, registration_repository=None, registration_service=None,
                 actuator_transport=None, actuator_service=None,
                 personal_repository=None, personal_service=None):
        logging.basicConfig(level=logging.INFO)
        self.service = TelemetryService(repository if repository is not None else TelemetryRepository())
        self.routes = TelemetryRoutes(self.service)
        self.registration_service = registration_service or RegistrationService(
            registration_repository if registration_repository is not None else RegistrationRepository())
        # Existing telemetry-only injections remain independent of PostgreSQL.
        self._upgrade_schema = repository is None or registration_repository is not None or registration_service is not None
        self.actuator_service = actuator_service or ActuatorService(self.registration_service,
            actuator_transport if actuator_transport is not None else ActuatorMqtt(),
            audit=self.service.repository)  # US-05: S09 command audit in PostgreSQL
        self._start_mqtt = repository is None or actuator_transport is not None or actuator_service is not None
        self.personal_service = personal_service or PersonalAccessService(
            personal_repository if personal_repository is not None else PersonalAccessRepository())
        self._upgrade_personal_schema = repository is None or personal_repository is not None or personal_service is not None
        self.app = FastAPI(title="IoT Telemetry API", openapi_url="/api/openapi.json", docs_url="/api/doc", redoc_url=None, swagger_ui_oauth2_redirect_url=None, lifespan=self.lifespan)
        self.app.include_router(self.routes.router)
        self.app.include_router(RegistrationRoutes(self.registration_service).router)
        self.app.include_router(ActuatorRoutes(self.actuator_service).router)
        self.app.include_router(PersonalAccessRoutes(self.personal_service).router)
        self.app.add_middleware(ProtectedAccessBoundary, service=self.personal_service)
        self.app.openapi = self.openapi
        # Register instance methods as exception handlers at the composition root.
        self.app.add_exception_handler(RequestValidationError, self.invalid_query)
        self.app.add_exception_handler(ValueError, self.invalid_value)
        self.app.add_exception_handler(psycopg.Error, self.database_error)
        self.app.add_exception_handler(RegistrationError, self.registration_error)

    @asynccontextmanager
    async def lifespan(self, app):
        if self._upgrade_schema:
            for attempt in range(3):
                try:
                    self.registration_service.repository.ensure_schema()
                    break
                except psycopg.OperationalError:
                    if attempt == 2:
                        raise
                    time.sleep(0.25 * (attempt + 1))
        if self._upgrade_personal_schema:
            self.personal_service.repository.ensure_schema()
        if self._start_mqtt:
            self.actuator_service.start()
        try:
            yield
        finally:
            if self._start_mqtt:
                self.actuator_service.stop()

    async def registration_error(self, request, exc):
        return JSONResponse(status_code=exc.status, content={"error": {"code": exc.code, "message": exc.message}})

    def openapi(self):
        """Document the same 400 error envelope returned by validation handlers."""
        if self.app.openapi_schema is None:
            schema = get_openapi(title=self.app.title, version=self.app.version, routes=self.app.routes)
            for path in schema["paths"].values():
                for operation in path.values():
                    responses = operation.get("responses", {})
                    if responses.pop("422", None) is not None:
                        responses["400"] = {
                            "description": "Invalid query parameters",
                            "content": {"application/json": {
                                "schema": {
                                    "type": "object", "required": ["error"],
                                    "properties": {"error": {
                                        "type": "object", "required": ["code", "message"],
                                        "properties": {
                                            "code": {"type": "string", "enum": ["invalid_request"]},
                                            "message": {"type": "string"}
                                        }
                                    }}
                                },
                                "example": {"error": {"code": "invalid_request", "message": "Invalid query parameters."}}
                            }}
                        }
            self.app.openapi_schema = schema
        return self.app.openapi_schema

    async def invalid_query(self, request: Request, exc: RequestValidationError):
        """Keep validation errors in the documented response shape."""
        if protected_path(request.url.path):
            raise exc
        logging.warning("Invalid request parameters")
        return JSONResponse(status_code=400, content={"error": {"code": "invalid_request", "message": "Invalid query parameters."}})

    async def invalid_value(self, request: Request, exc: ValueError):
        """Report safe semantic validation errors."""
        if protected_path(request.url.path):
            raise exc
        logging.warning("Invalid request: %s", exc)
        return JSONResponse(status_code=400, content={"error": {"code": "invalid_request", "message": str(exc)}})

    async def database_error(self, request: Request, exc: psycopg.Error):
        """Log database diagnostics and return a safe failure response."""
        if protected_path(request.url.path):
            raise exc
        logging.error("Database request failed: %s", type(exc).__name__)
        return JSONResponse(status_code=503, content={"error": {"code": "service_unavailable", "message": "Telemetry data is temporarily unavailable."}})
