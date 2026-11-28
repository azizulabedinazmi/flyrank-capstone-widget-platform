"""Pure ASGI middleware: body-size cap and CORS for the public paths."""

import json

from app.config import get_settings
from app.errors import error_body

PUBLIC_PREFIXES = ("/v1/public/", "/widget.js", "/static/")
CORS_HEADERS = [
    (b"access-control-allow-origin", b"*"),
    (b"access-control-expose-headers", b"Retry-After, Idempotent-Replayed, ETag"),
    (b"vary", b"Origin"),
]
ALLOWED_METHODS = {"GET", "POST", "OPTIONS"}
ALLOWED_HEADERS = {"content-type", "idempotency-key"}


def _is_public(path: str) -> bool:
    return path.startswith(PUBLIC_PREFIXES)


async def _send_json(send, status: int, body: dict, extra_headers=()) -> None:
    raw = json.dumps(body).encode()
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(raw)).encode()), *extra_headers]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": raw})


class PublicCORSMiddleware:
    """CORS for the public widget paths only. The admin API gets no CORS headers at all, so a random website
    can't call it from a browser.

    We use `Access-Control-Allow-Origin: *` because the public endpoints never use cookies or credentials. The
    per-widget origin allow-list is enforced by the submission route (403), where the widget is known.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not _is_public(scope["path"]):
            return await self.app(scope, receive, send)

        headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
        if scope["method"] == "OPTIONS" and "access-control-request-method" in headers:
            method = headers["access-control-request-method"].upper()
            requested = {h.strip().lower() for h in headers.get("access-control-request-headers", "").split(",") if h.strip()}
            if method not in ALLOWED_METHODS or not requested <= ALLOWED_HEADERS:
                return await _send_json(send, 403, error_body(
                    "cors_preflight_rejected",
                    f"Allowed methods: {sorted(ALLOWED_METHODS)}; allowed headers: {sorted(ALLOWED_HEADERS)}.",
                ))
            await send({"type": "http.response.start", "status": 204, "headers": [
                *CORS_HEADERS,
                (b"access-control-allow-methods", b"GET, POST, OPTIONS"),
                (b"access-control-allow-headers", b"Content-Type, Idempotency-Key"),
                (b"access-control-max-age", b"600"),
            ]})
            return await send({"type": "http.response.body", "body": b""})

        async def send_with_cors(message):
            if message["type"] == "http.response.start":
                existing = {k.lower() for k, _ in message.get("headers", [])}
                message["headers"] = list(message.get("headers", [])) + [
                    h for h in CORS_HEADERS if h[0] not in existing
                ]
            await send(message)

        await self.app(scope, receive, send_with_cors)


class BodySizeLimitMiddleware:
    """Rejects oversized bodies with 413 before any handler parses them.

    Checks Content-Length up front, and also counts bytes as they stream in, so a chunked upload without a
    Content-Length can't sneak past the cap.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in ("POST", "PUT", "PATCH"):
            return await self.app(scope, receive, send)

        s = get_settings()
        limit = s.max_submission_bytes if scope["path"].startswith("/v1/public/") else s.max_admin_body_bytes
        cors = CORS_HEADERS if _is_public(scope["path"]) else ()
        too_big = error_body("payload_too_large", f"Request body exceeds {limit} bytes.")

        for k, v in scope["headers"]:
            if k.lower() == b"content-length":
                try:
                    if int(v) > limit:
                        return await _send_json(send, 413, too_big, cors)
                except ValueError:
                    return await _send_json(send, 400, error_body("bad_content_length", "Invalid Content-Length."), cors)

        # Buffer up to the limit, then replay the body to the app.
        chunks, size = [], 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > limit:
                return await _send_json(send, 413, too_big, cors)
            chunks.append(chunk)
            if not message.get("more_body", False):
                break
        body = b"".join(chunks)
        sent = False

        async def replay():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)
