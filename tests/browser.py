"""Run the built UI against an isolated DB, never the running Docker instance."""

import os
import socket
import subprocess
import tempfile
import threading
import time
from unittest.mock import patch

import uvicorn
from fastapi.staticfiles import StaticFiles


def main():
    with tempfile.TemporaryDirectory() as folder:
        os.environ.update(
            DATABASE_URL="sqlite:///" + folder + "/test.db",
            WORKSPACE=folder,
            LAB_API_KEYS="test",
            LAB_WEB_TEST_KEY="test",
            LAB_ORIGINS="",
            LAB_CREDENTIALS="{}",
            MODEL_API_KEY="",
            LAB_VOICE_READY="yes",
            LAB_VOICE_MODEL="test",
            LAB_VOICE_KEY="",
        )
        from apps.api.main import app
        from apps.worker.main import claim, process
        from packages.core import engine

        app.mount("/", StaticFiles(directory="apps/web/dist", html=True))
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        os.environ["LAB_WEB_TEST_URL"] = "http://127.0.0.1:" + str(
            sock.getsockname()[1]
        )
        web = threading.Thread(
            target=server.run, kwargs={"sockets": [sock]}, daemon=True
        )
        web.start()
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.1)

        def consume():
            while not server.should_exit:
                item = claim()
                if item:
                    process(item)
                else:
                    time.sleep(0.1)

        worker = threading.Thread(target=consume, daemon=True)
        worker.start()
        try:
            with patch("apps.api.main.notify"):
                for name in [
                    "e2e.mjs",
                    "markdown.e2e.mjs",
                    "tools.e2e.mjs",
                    "platform.e2e.mjs",
                ]:
                    if os.getenv("LAB_TEST_ONLY", name) == name:
                        subprocess.run(["node", name], cwd="apps/web", check=True)
        finally:
            server.should_exit = True
            worker.join(3)
            web.join(4)
            engine.dispose()


if __name__ == "__main__":
    main()
