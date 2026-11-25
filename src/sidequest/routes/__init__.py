"""Feature routers. Each module exposes `router = APIRouter(prefix="/api")` and is mounted by api.create_app.
A module that adds background job kinds calls `sidequest.jobs.register_handler(kind, fn)` at import time."""
