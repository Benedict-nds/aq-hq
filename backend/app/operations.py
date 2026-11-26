"""Safe, payload-free HTTP telemetry and bounded request bodies."""

import json
import logging
from time import monotonic
from uuid import uuid4
from starlette.responses import JSONResponse
from sqlalchemy import text

log = logging.getLogger("aq.http")
log.setLevel(logging.INFO)
log.propagate = False
if not log.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(handler)
# httpx's normal INFO access log includes query strings; our status-only logs
# and MCP tool errors provide the operational evidence instead.
logging.getLogger("httpx").setLevel(logging.WARNING)


def readiness():
    from .db import engine

    try:
        with engine.connect() as conn:
            return (
                conn.scalar(text("SELECT version_num FROM alembic_version")) == "0007"
            )
    except Exception:
        return False


class OperationalMiddleware:
    def __init__(self, app, max_body_bytes=1048576):
        self.app, self.limit = app, max_body_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        # Generate our own ID; never trust client values as log text.
        request_id = uuid4().hex
        start = monotonic()
        status = 500
        sent = False
        headers = dict(scope.get("headers", []))

        async def output(message):
            nonlocal status, sent
            if message["type"] == "http.response.start":
                sent = True
                status = message["status"]
                message.setdefault("headers", []).extend(
                    [
                        (b"x-request-id", request_id.encode()),
                        (b"x-content-type-options", b"nosniff"),
                        (b"cache-control", b"no-store"),
                        (b"referrer-policy", b"no-referrer"),
                    ]
                )
            await send(message)

        try:
            try:
                length = int(headers.get(b"content-length", b"0"))
            except ValueError:
                length = -1
            if length < 0 or length > self.limit:
                return await JSONResponse(
                    {
                        "detail": "Request body too large or invalid",
                        "request_id": request_id,
                    },
                    status_code=413,
                )(scope, receive, output)
            # Buffer only up to the limit, including chunked bodies; never log it.
            chunks, size = [], 0
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                size += len(message.get("body", b""))
                if size > self.limit:
                    return await JSONResponse(
                        {"detail": "Request body too large", "request_id": request_id},
                        status_code=413,
                    )(scope, receive, output)
                chunks.append(message.get("body", b""))
                if not message.get("more_body", False):
                    break
            consumed = False

            async def bounded_receive():
                nonlocal consumed
                if consumed:
                    return await receive()
                consumed = True
                return {
                    "type": "http.request",
                    "body": b"".join(chunks),
                    "more_body": False,
                }

            await self.app(scope, bounded_receive, output)
        except Exception as error:
            # No exception strings, headers, URLs/queries, tokens, or payloads.
            log.error(
                json.dumps(
                    {
                        "event": "request_error",
                        "request_id": request_id,
                        "error_type": type(error).__name__,
                    }
                )
            )
            if sent:
                raise
            await JSONResponse(
                {"detail": "Internal server error", "request_id": request_id},
                status_code=500,
            )(scope, receive, output)
        finally:
            route = scope.get("route")
            log.info(
                json.dumps(
                    {
                        "event": "http_request",
                        "request_id": request_id,
                        "method": scope["method"],
                        "route": getattr(route, "path", "unmatched"),
                        "status": status,
                        "duration_ms": round((monotonic() - start) * 1000),
                    }
                )
            )
