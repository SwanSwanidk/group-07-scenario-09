from fastapi import APIRouter, Body, Request


class ActuatorRoutes:
    def __init__(self, service):
        self.service = service
        self.router = APIRouter(prefix="/api/v1")
        self.router.add_api_route("/actuators", self.actuators, methods=["GET"])
        self.router.add_api_route("/actuators/{device_id}/commands", self.command, methods=["POST"], status_code=202)
        # S09 (US-02): operator-only TANK-01 commands, e.g. {"device_id": "TANK-01", "command": "close inlet"}.
        self.router.add_api_route("/s09/commands", self.s09_command, methods=["POST"], status_code=202)

    def actuators(self):
        return self.service.actuators()

    def command(self, device_id: str, payload: object = Body(...)):
        return self.service.command(device_id, payload)

    def s09_command(self, request: Request, payload: object = Body(...)):
        return self.service.s09_command(request.headers.getlist("authorization"), payload)
