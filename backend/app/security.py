import asyncio
import os
import time
from collections import defaultdict, deque

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app):
        super().__init__(app)
        self.window_seconds = 60
        self.default_limit = max(1, int(os.getenv("RATE_LIMIT_PER_MINUTE", "120")))
        self.search_limit = max(1, int(os.getenv("SEARCH_RATE_LIMIT_PER_MINUTE", "20")))
        self.requests = defaultdict(deque)
        self.lock = asyncio.Lock()
        self.request_count = 0

    async def dispatch(self, request: Request, call_next) -> Response:
        path = request.url.path
        if request.method == "OPTIONS" or path in {"/api/health", "/api/providers"}:
            return await call_next(request)

        client = request.client.host if request.client else "unknown"
        category = "search" if path.startswith("/api/discovery/") or path == "/api/v1/compare" else "api"
        key = (client, category)
        now = time.monotonic()
        limit = self.search_limit if category == "search" else self.default_limit

        async with self.lock:
            timestamps = self.requests[key]
            cutoff = now - self.window_seconds
            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()
            if len(timestamps) >= limit:
                retry_after = max(1, int(self.window_seconds - (now - timestamps[0])))
                return JSONResponse(
                    {"detail": "Too many requests. Please wait before trying again."},
                    status_code=429,
                    headers={"Retry-After": str(retry_after)},
                )
            timestamps.append(now)
            self.request_count += 1
            if self.request_count % 300 == 0:
                for stale_key in list(self.requests):
                    stale = self.requests[stale_key]
                    while stale and stale[0] <= cutoff:
                        stale.popleft()
                    if not stale:
                        del self.requests[stale_key]

        return await call_next(request)
