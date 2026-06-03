import json
import logging
import time
import uuid

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware


logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("store_intelligence")


class StructuredLoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        started = time.perf_counter()
        trace_id = request.headers.get("x-trace-id", str(uuid.uuid4()))
        request.state.trace_id = trace_id
        event_count = None
        if request.url.path == "/events/ingest" and request.method == "POST":
            try:
                body = await request.body()
                import json as json_lib

                payload = json_lib.loads(body or b"{}")
                event_count = len(payload.get("events", []))
                async def receive():
                    return {"type": "http.request", "body": body, "more_body": False}
                request = Request(request.scope, receive)
                request.state.trace_id = trace_id
            except Exception:
                event_count = None

        response = await call_next(request)
        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        store_id = request.path_params.get("id") or request.query_params.get("store_id")
        logger.info(
            json.dumps(
                {
                    "trace_id": trace_id,
                    "store_id": store_id,
                    "endpoint": request.url.path,
                    "latency_ms": latency_ms,
                    "event_count": event_count,
                    "status_code": response.status_code,
                }
            )
        )
        response.headers["x-trace-id"] = trace_id
        return response
