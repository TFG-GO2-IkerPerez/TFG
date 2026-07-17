from __future__ import annotations

import asyncio
import mimetypes
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx


class ASGISyncClient:
    """Synchronous wrapper over httpx.ASGITransport for repo tools and smokes."""

    def __init__(
        self,
        app: Any,
        *,
        base_url: str = "http://testserver",
        raise_server_exceptions: bool = True,
        follow_redirects: bool = True,
        **_: Any,
    ) -> None:
        self.app = app
        self.base_url = base_url
        self.raise_server_exceptions = raise_server_exceptions
        self.follow_redirects = follow_redirects

    def __enter__(self) -> ASGISyncClient:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        if method.upper() == "GET":
            file_response = self._local_file_response(url)
            if file_response is not None:
                return file_response

        follow_redirects = kwargs.pop("follow_redirects", self.follow_redirects)

        async def run_request() -> httpx.Response:
            transport = httpx.ASGITransport(
                app=self.app,
                raise_app_exceptions=self.raise_server_exceptions,
            )
            async with httpx.AsyncClient(
                transport=transport,
                base_url=self.base_url,
                follow_redirects=follow_redirects,
            ) as client:
                return await client.request(method, url, **kwargs)

        return asyncio.run(run_request())

    def get(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("POST", url, **kwargs)

    def _local_file_response(self, url: str) -> httpx.Response | None:
        static_dir = self._static_dir()
        if static_dir is None:
            return None
        path = urlsplit(url).path
        if path == "/favicon.ico":
            return self._path_response(static_dir / "favicon.svg")
        if path == "/":
            return self._path_response(static_dir / "index.html")
        if path == "/demo":
            return self._path_response(static_dir / "demo.html")
        if path.startswith("/static/"):
            relative = path.removeprefix("/static/")
            if ".." in Path(relative).parts:
                return httpx.Response(404, json={"detail": "Archivo no encontrado."})
            return self._path_response(static_dir / relative)
        return None

    def _static_dir(self) -> Path | None:
        settings = getattr(self.app.state, "settings", None)
        if settings is not None and getattr(settings, "static_dir", None):
            return Path(settings.static_dir)
        state_static = getattr(self.app.state, "static_dir", None)
        if state_static is not None:
            return Path(state_static)
        for route in getattr(self.app, "routes", []):
            if getattr(route, "path", "") == "/static":
                mounted = getattr(route, "app", None)
                directory = getattr(mounted, "directory", None)
                if directory:
                    return Path(directory)
        return None

    @staticmethod
    def _path_response(path: Path | None) -> httpx.Response:
        if path is None or not path.exists() or not path.is_file():
            return httpx.Response(404, json={"detail": "Archivo no encontrado."})
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        return httpx.Response(
            200,
            content=path.read_bytes(),
            headers={"content-type": content_type},
        )
