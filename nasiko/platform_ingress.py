"""Platform-network ingress for the A2A adapter inside a Nasiko-deployed container (T-09).

Why: devin's adapter (nasiko/a2a_server.py, T-22) refuses to bind beyond loopback without A2A_TOKEN, but
for an UPLOADED agent Nasiko sends no bearer: its agent proxy strips `authorization` and attaches the
card credential only for External agents. Nasiko's server is the sole ingress (no container port is
published), so inside the container the platform network is the auth boundary. The adapter therefore
stays on 127.0.0.1 and this ingress, on 0.0.0.0:$PORT, forwards to it.

Guards: starts only with A2A_AUTH=platform (an explicit statement that we run behind Nasiko's proxy),
and refuses JSON-RPC POSTs without the `x-user-id` header Nasiko's agent proxy always adds. The card
(GET) is public, as the adapter's is. Bodies are small JSON-RPC messages; nothing is logged but the
method line.
"""

from __future__ import annotations

import os
import sys

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

FORWARD_HEADERS = ("content-type", "accept", "a2a-version", "traceparent", "tracestate",
                   "x-user-id", "x-username", "x-is-superuser")


def create_app(upstream: str, transport: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    # Outlast the adapter: it holds a run message up to A2A_RUN_WAIT_SECONDS, each worker poll up to A2A_WORKER_TIMEOUT.
    timeout = max(float(os.environ.get("A2A_RUN_WAIT_SECONDS") or 120),
                  float(os.environ.get("A2A_WORKER_TIMEOUT") or 150)) + 60
    client = httpx.AsyncClient(base_url=upstream.rstrip("/"), transport=transport, timeout=timeout)
    app = FastAPI(title="Nasiko platform ingress")

    @app.api_route("/{path:path}", methods=["GET", "POST"])
    async def forward(path: str, request: Request) -> Response:
        if request.method == "POST" and not request.headers.get("x-user-id"):
            return JSONResponse({"error": "only Nasiko's agent proxy may call this agent"}, status_code=401)
        headers = {k: v for k, v in request.headers.items() if k.lower() in FORWARD_HEADERS}
        try:
            r = await client.request(request.method, f"/{path}", content=await request.body(), headers=headers,
                                     params=request.query_params)
        except httpx.TransportError:
            return JSONResponse({"error": "A2A adapter not reachable yet"}, status_code=503)
        return Response(r.content, status_code=r.status_code, media_type=r.headers.get("content-type"))

    return app


def main() -> int:
    if os.environ.get("A2A_AUTH", "").strip() != "platform":
        print("refusing to start: set A2A_AUTH=platform (Nasiko-deployed container only) or use A2A_TOKEN",
              file=sys.stderr)
        return 2
    import uvicorn

    upstream = os.environ.get("A2A_UPSTREAM", "http://127.0.0.1:8002")
    print(f">>> platform ingress 0.0.0.0:{os.environ.get('PORT', '8000')} -> {upstream} (auth: Nasiko proxy)",
          flush=True)
    uvicorn.run(create_app(upstream), host="0.0.0.0", port=int(os.environ.get("PORT", "8000")), log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
