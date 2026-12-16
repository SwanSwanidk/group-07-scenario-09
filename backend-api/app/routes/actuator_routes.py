from fastapi import APIRouter, Body


class ActuatorRoutes:
    def __init__(self, service):
        self.service = service
        self.router = APIRouter(prefix="/api/v1")
        self.router.add_api_route("/actuators", self.actuators, methods=["GET"])
        self.router.add_api_route("/actuators/{device_id}/commands", self.command, methods=["POST"], status_code=202)

    def actuators(self):
        return self.service.actuators()

    def command(self, device_id: str, payload: object = Body(...)):
        return self.service.command(device_id, payload)
