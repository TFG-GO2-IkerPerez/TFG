from __future__ import annotations

import asyncio
import mimetypes
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx


class ASGISyncClient:
    """Small synchronous ASGI client for tests.

    Starlette's TestClient depends on a cross-thread AnyIO portal. The project
    tests only need in-process ASGI calls and direct access to ``app.state``.
    """

    __test__ = False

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
            file_response = self._local_file_response(url, kwargs.get("params"))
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

    def put(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("PUT", url, **kwargs)

    def delete(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("DELETE", url, **kwargs)

    def _local_file_response(
        self, url: str, params: Any | None
    ) -> httpx.Response | None:
        split = urlsplit(url)
        path = split.path
        query = parse_qs(split.query)
        if isinstance(params, dict):
            for key, value in params.items():
                query[key] = [str(value)]

        if path.startswith("/api/activity/audio/"):
            event_id = path.rsplit("/", 1)[-1]
            store = getattr(self.app.state, "activity_store", None)
            audio_path = store.get_audio_path(event_id) if store is not None else None
            return self._path_response(audio_path)

        if path.startswith("/api/tts/audio/"):
            filename = path.rsplit("/", 1)[-1]
            service = getattr(self.app.state, "tts_service", None)
            if service is None:
                return self._path_response(None)
            try:
                return self._path_response(service.resolve_audio_path(filename))
            except ValueError:
                return httpx.Response(400, json={"detail": "Nombre de audio invalido."})

        if path == "/api/control/evidence/file":
            requested = (query.get("path") or [""])[0]
            candidate = Path(requested)
            if candidate.is_absolute() or ".." in candidate.parts:
                return httpx.Response(
                    409, json={"detail": "Ruta de evidencia no segura."}
                )
            supervisor = getattr(self.app.state, "supervisor", None)
            repo_root = getattr(supervisor, "repo_root", Path.cwd())
            return self._path_response(Path(repo_root) / candidate)

        static_path = self._static_path(path)
        if static_path is not None:
            return self._path_response(static_path)
        return None

    def _static_path(self, path: str) -> Path | None:
        static_dir = self._static_dir()
        if static_dir is None:
            return None
        if path == "/favicon.ico":
            return static_dir / "favicon.svg"
        if path in {"/", "/control"}:
            name = (
                "index.html" if (static_dir / "index.html").exists() else "control.html"
            )
            return static_dir / name
        if path == "/demo":
            name = (
                "demo.html" if (static_dir / "demo.html").exists() else "control.html"
            )
            return static_dir / name
        if path.startswith("/static/"):
            relative = path.removeprefix("/static/")
            if ".." in Path(relative).parts:
                return None
            return static_dir / relative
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
