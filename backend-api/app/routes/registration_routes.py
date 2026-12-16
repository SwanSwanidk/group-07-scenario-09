from fastapi import APIRouter, Body
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse


class RegistrationRoutes:
    """Translate registration service results to HTTP only."""
    def __init__(self, service):
        self.service = service
        self.router = APIRouter(prefix="/api/v1")
        self.router.add_api_route("/devices/catalogue", self.catalogue, methods=["GET"])
        self.router.add_api_route("/registrations", self.register, methods=["POST"])
        self.router.add_api_route("/registrations", self.registrations, methods=["GET"])
        self.router.add_api_route("/registrations/snapshot", self.snapshot, methods=["GET"])
        self.router.add_api_route("/gateway/activation", self.acknowledge, methods=["POST"])

    def catalogue(self):
        return self.service.catalogue()

    def register(self, payload: object = Body(...)):
        status, result = self.service.register(payload)
        return JSONResponse(status_code=status, content=jsonable_encoder(result))

    def registrations(self):
        return self.service.registrations()

    def snapshot(self):
        return self.service.snapshot()

    def acknowledge(self, payload: object = Body(...)):
        return self.service.acknowledge(payload)
