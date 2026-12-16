from app.application import Application

# Uvicorn imports this ASGI application after the components are composed.
app = Application().app
