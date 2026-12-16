"""Thin protected routes and a fail-closed HTTP/audit boundary.

The boundary buffers the small JSON response until its audit commit succeeds.
It also covers validation, unknown protected paths and unexpected exceptions.
"""
import logging
import re
from uuid import UUID, uuid4
from fastapi import APIRouter, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from app.models.personal_access import PersonalResponse, PersonalPage, SensitiveResponse

PREFIX = "/api/v1/personal-records"
ERRORS = {
    400: ("invalid_request", "Invalid request."),
    401: ("unauthenticated", "Demo identity is required."),
    404: ("not_found", "Record not available."),
    503: ("service_unavailable", "Protected data is temporarily unavailable."),
}


def protected_path(path):
    return path == PREFIX or path.startswith(PREFIX + "/")


def error_response(status):
    code, message = ERRORS[status]
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}},
                        headers={"WWW-Authenticate": "Bearer"} if status == 401 else None)


class InvalidProtectedRequest(Exception):
    pass


class ProtectedAccessBoundary:
    def __init__(self, app, service):
        self.app, self.service = app, service

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not protected_path(scope["path"]):
            return await self.app(scope, receive, send)
        correlation_id = uuid4()
        actor, resource_id = None, None
        suffix = scope["path"][len(PREFIX):].strip("/")
        action = "personal_list" if not suffix else (
            "sensitive_read" if suffix.endswith("/sensitive") else "personal_read")
        if suffix:
            try:
                resource_id = UUID(suffix.split("/")[0])
            except ValueError:
                pass
        messages = []
        try:
            headers = Headers(scope=scope)
            actor = await run_in_threadpool(self.service.resolve_actor, headers.getlist("authorization"))
            if actor is None:
                status = 401
            else:
                scope.setdefault("state", {})["demo_actor"] = actor
                # No writes or request body on this read-only surface.
                if scope["method"] != "GET" or headers.get("content-length", "0") != "0" or "transfer-encoding" in headers:
                    raise InvalidProtectedRequest()
                first_message = await receive()
                if first_message.get("body") or first_message.get("more_body"):
                    raise InvalidProtectedRequest()
                first_pending = True
                async def replay_receive():
                    nonlocal first_pending
                    if first_pending:
                        first_pending = False
                        return first_message
                    return await receive()
                await self.app(scope, replay_receive, self._collector(messages))
                status = next(m["status"] for m in messages if m["type"] == "http.response.start")
                if status not in (200, 400, 401, 404, 503):
                    status = 400
        except (InvalidProtectedRequest, RequestValidationError):
            status = 400
        except Exception:
            # Never log exception messages, request fragments or private DTOs.
            status = 503
        try:
            await run_in_threadpool(self.service.audit, actor, action, resource_id, status, correlation_id)
        except Exception:
            logging.error("Protected access audit unavailable")
            status = 503
        if status != 200:
            messages = []
            await error_response(status)(scope, receive, self._collector(messages))
        # Nothing has been sent to the client before the required commit.
        for message in messages:
            if message["type"] == "http.response.start":
                message["headers"] = [(k, v) for k, v in message["headers"]
                                      if k.lower() not in (b"cache-control", b"x-correlation-id")]
                message["headers"].extend([(b"cache-control", b"no-store"),
                                           (b"x-correlation-id", str(correlation_id).encode("ascii"))])
            await send(message)

    @staticmethod
    def _collector(messages):
        async def collect(message):
            messages.append(message)
        return collect


class PersonalAccessRoutes:
    def __init__(self, service):
        self.service = service
        self.router = APIRouter(prefix=PREFIX)
        self.router.add_api_route("", self.list_personal, methods=["GET"], response_model=PersonalPage)
        self.router.add_api_route("/{person_id}", self.personal, methods=["GET"], response_model=PersonalResponse)
        self.router.add_api_route("/{person_id}/sensitive", self.sensitive, methods=["GET"], response_model=SensitiveResponse)

    @staticmethod
    def validate(request, allowed=()):
        keys = list(request.query_params.keys())
        if any(key not in allowed or len(request.query_params.getlist(key)) != 1 for key in keys):
            raise InvalidProtectedRequest()

    @staticmethod
    def identifier(person_id):
        # UUID text only; malformed input never appears in errors or audit.
        if not re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", person_id):
            raise InvalidProtectedRequest()
        return UUID(person_id)

    def list_personal(self, request: Request):
        self.validate(request, ("limit", "offset"))
        values = []
        for key, default, lower, upper in (("limit", "20", 1, 100), ("offset", "0", 0, 10000)):
            raw = request.query_params.get(key, default)
            if len(raw) > 5 or not re.fullmatch(r"[0-9]+", raw):
                raise InvalidProtectedRequest()
            value = int(raw)
            if not lower <= value <= upper:
                raise InvalidProtectedRequest()
            values.append(value)
        limit, offset = values
        rows, total = self.service.list_personal(request.state.demo_actor, limit, offset)
        return PersonalPage(items=[self.personal_dto(row) for row in rows], total=total, limit=limit, offset=offset)

    @staticmethod
    def personal_dto(row):
        return PersonalResponse(person_id=row.person_id, display_name=row.display_name,
                                home_id=row.home_id, home_label=row.home_label)

    def personal(self, request: Request, person_id: str):
        self.validate(request)
        row = self.service.get_personal(request.state.demo_actor, self.identifier(person_id))
        return self.personal_dto(row) if row else error_response(404)

    def sensitive(self, request: Request, person_id: str):
        self.validate(request)
        row = self.service.get_sensitive(request.state.demo_actor, self.identifier(person_id))
        return SensitiveResponse(person_id=row.person_id, accommodation_note=row.accommodation_note) if row else error_response(404)
