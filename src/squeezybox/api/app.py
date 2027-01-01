"""HTTP and WebSocket interface.

* ``/display``: the appliance display (kiosk page).
* ``/dev``: development page with preview, virtual remote and diagnostics.
* ``/ws``: state snapshots out, actions in.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from ..albumdates import AlbumDates, TagIndex
from ..config import Config
from ..core import Controller
from ..inputs.actions import REPEATABLE, Action
from ..inputs.keyboard import build_keymap
from ..musicfiles import MusicFiles
from ..sonos.mock import REALISTIC_TRANSITION, MockBackend
from ..sonos.nowplaying import BauerNowPlaying
from .artwork import ArtworkError, ArtworkProxy
from .lookup import ArtworkLookup

log = logging.getLogger(__name__)

STATIC = Path(__file__).resolve().parent.parent / "static"
NO_CACHE = {"Cache-Control": "no-cache"}


class RevalidatedStaticFiles(StaticFiles):
    """Browser files that are always checked with the server before use (a cheap 304),
    so a reload after a deploy never mixes old and new scripts."""

    def file_response(self, *args: Any, **kwargs: Any) -> Response:
        response = super().file_response(*args, **kwargs)
        response.headers.update(NO_CACHE)
        return response


def static_build(directory: Path = STATIC) -> str:
    """A fingerprint of the browser files, so open pages can tell when they are stale."""
    digest = hashlib.sha256()
    for path in sorted(p for p in directory.rglob("*") if p.is_file()):
        digest.update(path.relative_to(directory).as_posix().encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


def origin_allowed(origin: str | None, host: str | None) -> bool:
    """Reject cross-origin browser requests. Non-browser clients send no Origin."""
    if origin is None:
        return True
    if not host:
        return False
    try:
        parts = urlsplit(origin)
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and parts.netloc.lower() == host.lower()


def music_files(config: Config, controller: Controller) -> MusicFiles | None:
    """The music files themselves, for real speakers when this machine can read them."""
    if controller.backend.name != "real" or not config.sonos.music_path:
        return None
    files = MusicFiles(Path(config.sonos.music_path).expanduser())
    controller.backend.files = files
    return files


DATES_REFRESH_SECONDS = 30 * 60  # tags edited while running are picked up this often


def album_dates(
    config: Config, controller: Controller, lookup: ArtworkLookup | None
) -> AlbumDates | None:
    """Release years for real speakers: from the music files' tags, then MusicBrainz."""
    backend = controller.backend
    if backend.name != "real":
        return None
    cache = config.state_path.parent / "library-cache"
    music = Path(config.sonos.music_path).expanduser() if config.sonos.music_path else None
    tags = TagIndex(music, cache / "music-tags.json") if music else None
    if tags and not tags.available():
        log.warning("Music folder %s cannot be read; using MusicBrainz for years", music)
    dates = AlbumDates(cache, tags, lookup)
    backend.dates = dates
    return dates


async def refresh_dates(dates: AlbumDates, controller: Controller) -> None:
    while True:
        if controller.backend.name == "real":  # not while simulated speakers stand in
            await dates.prepare(controller.backend.album_names)
        await asyncio.sleep(DATES_REFRESH_SECONDS)


def create_app(config: Config, controller: Controller) -> FastAPI:
    proxy = ArtworkProxy(controller.backend.trusted_artwork_hosts, config.sonos.artwork_hosts)
    lookup = (
        ArtworkLookup(config.state_path.parent / "artwork-cache")
        if config.sonos.artwork_lookup and controller.backend.name == "real"
        else None
    )
    speaker_misses: dict[str, float] = {}  # artwork URLs the speaker had none for
    build = static_build()
    dates = album_dates(config, controller, lookup)
    files = music_files(config, controller)
    if config.sonos.radio_lookup and controller.backend.name == "real":
        controller.radio_lookup = BauerNowPlaying(on_update=controller.request_refresh)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        await controller.start()
        log.info("Squeezybox ready (%s backend)", controller.backend.name)
        refresh = asyncio.create_task(refresh_dates(dates, controller)) if dates else None
        yield
        if refresh:
            refresh.cancel()
        await controller.stop()
        await proxy.close()
        if lookup:
            await lookup.close()
        if controller.radio_lookup:
            await controller.radio_lookup.close()

    app = FastAPI(title="Squeezybox", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.controller = controller
    app.mount("/static", RevalidatedStaticFiles(directory=STATIC), name="static")

    def check_origin(request: Request) -> None:
        if not origin_allowed(request.headers.get("origin"), request.headers.get("host")):
            raise HTTPException(403, "Cross-origin request refused")

    async def json_body(request: Request) -> dict[str, Any]:
        check_origin(request)
        if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
            raise HTTPException(415, "Expected application/json")
        try:
            body = await request.json()
        except ValueError:
            raise HTTPException(400, "Invalid JSON") from None
        if not isinstance(body, dict):
            raise HTTPException(400, "Expected a JSON object")
        return body

    @app.get("/", include_in_schema=False)
    async def index() -> RedirectResponse:
        return RedirectResponse("/dev")

    @app.get("/display", include_in_schema=False)
    async def display() -> FileResponse:
        return FileResponse(STATIC / "display.html", headers=NO_CACHE)

    @app.get("/dev", include_in_schema=False)
    async def dev() -> FileResponse:
        return FileResponse(STATIC / "dev.html", headers=NO_CACHE)

    @app.get("/api/state")
    async def state() -> dict[str, Any]:
        return controller.snapshot()

    @app.get("/api/keymap")
    async def keymap() -> dict[str, Any]:
        return {
            "keys": build_keymap(config.input.keys),
            "repeatable": sorted(a.value for a in REPEATABLE),
            "preset_hold_seconds": config.input.preset_hold_seconds,
        }

    @app.get("/api/diagnostics")
    async def diagnostics() -> dict[str, Any]:
        return controller.diagnostics()

    @app.post("/api/action")
    async def action(request: Request) -> JSONResponse:
        body = await json_body(request)
        name = body.get("action")
        args = body.get("args") or {}
        if not isinstance(name, str) or not isinstance(args, dict):
            raise HTTPException(400, "Expected {action: string, args: object}")
        result = await controller.dispatch(name, args)
        return JSONResponse(result, status_code=200 if result["ok"] else 422)

    pressed: set[asyncio.Task[Any]] = set()

    @app.post("/api/input", status_code=202)
    async def remote_input(request: Request) -> dict[str, Any]:
        """A button from squeezybox-inputs on another device: an action, or a key to list
        on /dev. Answers at once, without waiting for the speaker, so that a slow answer
        there means a network fault."""
        body = await json_body(request)
        if "key" in body:
            mapped = body.get("mapped")
            controller.record_key(
                str(body["key"]),
                str(body.get("code", "")),
                mapped if isinstance(mapped, str) else None,
            )
            return {"ok": True}
        name, args = body.get("action"), body.get("args") or {}
        if not isinstance(name, str) or name not in set(Action) or not isinstance(args, dict):
            raise HTTPException(422, "Expected {action: string, args: object}")
        task = asyncio.create_task(controller.dispatch(name, args))
        pressed.add(task)
        task.add_done_callback(pressed.discard)
        return {"ok": True}

    @app.post("/api/rediscover")
    async def rediscover(request: Request) -> dict[str, Any]:
        check_origin(request)
        await controller.refresh_rooms(rediscover=True)
        await controller.refresh_playback()
        return {"rooms": [r.to_dict() for r in controller.rooms]}

    @app.post("/api/dev/speakers")
    async def dev_speakers(request: Request) -> dict[str, Any]:
        """Simulated speakers in place of the real ones, to try the display on a real
        screen (/dev). The real speakers are not touched, and come back when switched off.
        With the mock backend already in use, there is nothing to switch."""
        check_origin(request)
        body = await json_body(request)
        simulated = body.get("simulated")
        if not isinstance(simulated, bool):
            raise HTTPException(400, "simulated must be true or false")
        if simulated and not controller.simulating and controller.backend.name == "mock":
            raise HTTPException(409, "Already using simulated speakers")
        if simulated:
            await controller.switch_backend(MockBackend(transition=REALISTIC_TRANSITION))
        else:
            await controller.switch_backend(None)
        return {"ok": True, "simulating": controller.simulating}

    @app.post("/api/dev/mock")
    async def mock_tools(request: Request) -> dict[str, Any]:
        """Development helpers that only exist for the mock backend."""
        body = await json_body(request)
        backend = controller.backend
        if not isinstance(backend, MockBackend):
            raise HTTPException(409, "Only available in mock mode")
        room_id = str(body.get("room_id") or controller.room_id)
        tool = body.get("tool")
        if tool == "toggle_offline":
            room = next((r for r in controller.rooms if r.id == room_id), None)
            if room is None:
                raise HTTPException(404, "Unknown room")
            backend.set_online(room_id, not room.online)
            await controller.refresh_rooms()
        elif tool in ("next", "pause", "play", "volume", "buffer"):
            await backend.simulate_external(room_id, tool)
        else:
            raise HTTPException(400, "Unknown tool")
        await controller.refresh_playback()
        controller.changed()
        return {"ok": True}

    @app.get("/art/mock/{key}.svg", include_in_schema=False)
    async def mock_art(key: str) -> Response:
        backend = controller.backend
        svg = backend.artwork_svg(key) if isinstance(backend, MockBackend) else None
        if svg is None:
            raise HTTPException(404, "No artwork")
        return Response(svg, media_type="image/svg+xml", headers={"Cache-Control": "max-age=86400"})

    @app.get("/art/proxy", include_in_schema=False)
    async def art_proxy(url: str, artist: str = "", album: str = "") -> Response:
        cache = {"Cache-Control": "max-age=86400"}
        # The owner's own cover first: speakers do not always serve embedded artwork.
        if files and proxy.is_allowed(url):
            own = await asyncio.to_thread(files.artwork, url)
            if own:
                return Response(own[0], media_type=own[1], headers=cache)
        failure: ArtworkError | None = None
        if time.monotonic() - speaker_misses.get(url, -3600.0) < 3600:
            failure = ArtworkError(404, "No artwork")
        else:
            try:
                body, content_type = await proxy.fetch(url)
                return Response(body, media_type=content_type, headers=cache)
            except ArtworkError as exc:
                failure = exc
                if exc.status == 403:
                    raise HTTPException(403, str(exc)) from None
                if exc.status != 504:  # not reachable just now: ask again next time
                    speaker_misses[url] = time.monotonic()
                if len(speaker_misses) > 500:
                    speaker_misses.pop(next(iter(speaker_misses)))
        if lookup and artist and album:
            found = await lookup.find(artist, album)
            if found:
                return Response(found[0], media_type=found[1], headers=cache)
        raise HTTPException(failure.status, str(failure))

    @app.websocket("/ws")
    async def websocket(ws: WebSocket) -> None:
        if not origin_allowed(ws.headers.get("origin"), ws.headers.get("host")):
            await ws.close(code=1008)
            return
        await ws.accept()
        # Sent first on every connection: a page that reconnects to a server with new
        # browser files reloads itself (see client.js).
        await ws.send_json({"type": "hello", "build": build})
        queue = controller.subscribe()
        client = f"{ws.client.host if ws.client else '?'}:{id(ws)}"

        async def sender() -> None:
            while True:
                await ws.send_json(await queue.get())

        send_task = asyncio.create_task(sender())
        try:
            while True:
                message = await ws.receive_json()
                if not isinstance(message, dict):
                    continue
                if message.get("type") == "key":
                    action = message.get("action")
                    controller.record_key(
                        str(message.get("key", "")),
                        str(message.get("code", "")),
                        action if isinstance(action, str) else None,
                    )
                    continue
                if message.get("type") == "display_info":
                    info = message.get("info")
                    if isinstance(info, dict):
                        controller.record_display(client, info)
                    continue
                name, args = message.get("action"), message.get("args") or {}
                if isinstance(name, str) and isinstance(args, dict):
                    result = await controller.dispatch(name, args)
                    await ws.send_json({"type": "result", "id": message.get("id"), **result})
        except (WebSocketDisconnect, RuntimeError):
            pass
        except ValueError:
            log.info("Closing WebSocket after invalid message")
        finally:
            controller.unsubscribe(queue)
            controller.forget_display(client)
            send_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await send_task

    return app
