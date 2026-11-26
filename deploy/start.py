"""One container, private REST + MCP listeners, public nginx. No startup DDL."""

import logging
import os
from pathlib import Path
import signal
import subprocess
import sys
import time


def main():
    from app.config import settings
    from app.mcp.http import HttpSettings, create_app

    config = settings()
    if config.environment != "production":
        raise SystemExit("Deployment launcher requires ENVIRONMENT=production")
    create_app(HttpSettings())  # Validate OAuth before opening public listener.
    port = int(os.environ.get("PORT", "10000"))
    if not 1024 <= port <= 65535:
        raise SystemExit("PORT must be an unprivileged TCP port")
    template = Path("/app/deploy/nginx.conf").read_text()
    Path("/tmp/aq-nginx.conf").write_text(template.replace("__PORT__", str(port)))
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    processes = []
    stopping = False

    def stop(signum, frame):
        nonlocal stopping
        stopping = True

    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, stop)
    base = [sys.executable, "-m", "uvicorn"]
    common = [
        "--host",
        "127.0.0.1",
        "--proxy-headers",
        "--forwarded-allow-ips",
        "127.0.0.1",
        "--no-access-log",
        "--timeout-graceful-shutdown",
        "20",
        "--limit-concurrency",
        "32",
    ]
    commands = [
        base + ["app.main:app", "--port", "8000"] + common,
        base + ["app.mcp.http:create_app", "--factory", "--port", "8765"] + common,
        ["/usr/sbin/nginx", "-c", "/tmp/aq-nginx.conf", "-g", "daemon off;"],
    ]
    exit_code = 0
    try:
        for command in commands:
            processes.append(subprocess.Popen(command))
        while not stopping:
            if any(p.poll() is not None for p in processes):
                exit_code = 1
                break
            time.sleep(0.25)
    finally:
        # Stop accepting new requests before draining private listeners.
        for p in reversed(processes):
            if p.poll() is None:
                p.terminate()
        deadline = time.monotonic() + 25
        for p in processes:
            try:
                p.wait(timeout=max(0.1, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
