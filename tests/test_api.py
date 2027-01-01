from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from squeezybox.api.app import create_app, origin_allowed, static_build
from squeezybox.api.artwork import ArtworkProxy
from squeezybox.core import Controller
from squeezybox.sonos.mock import MockBackend
from squeezybox.store import Store


@pytest.fixture
def client(config):
    controller = Controller(config, MockBackend(), Store(config.state_path))
    with TestClient(create_app(config, controller)) as client:
        yield client


def test_pages_served(client):
    assert client.get("/display").status_code == 200
    assert client.get("/dev").status_code == 200
    assert client.get("/static/js/dotmatrix.js").status_code == 200
    assert client.get("/", follow_redirects=False).headers["location"] == "/dev"


def test_state_and_keymap(client):
    state = client.get("/api/state").json()
    assert state["playback"]["track"]["title"] == "So What"
    keymap = client.get("/api/keymap").json()
    assert keymap["keys"][" "] == "play_pause"
    assert keymap["preset_hold_seconds"] == 2.0


def test_action(client):
    response = client.post("/api/action", json={"action": "display_mode"})
    assert response.status_code == 200
    assert client.get("/api/state").json()["look"]["typeface"] == "dots"


def test_failed_action_returns_422(client):
    response = client.post("/api/action", json={"action": "preset_recall", "args": {"slot": 99}})
    assert response.status_code == 422


def test_input_from_another_device(client):
    response = client.post("/api/input", json={"action": "display_mode", "args": {}})
    assert response.status_code == 202
    assert client.get("/api/state").json()["look"]["typeface"] == "dots"
    key = {"key": "SLIM_UP", "code": "ir:0x7689e01f", "mapped": "up"}
    assert client.post("/api/input", json=key).status_code == 202
    seen = client.app.state.controller.keys_seen[0]
    assert (seen["key"], seen["action"]) == ("SLIM_UP", "up")


def test_bad_input_from_another_device_is_refused(client):
    for body in ({"action": "explode"}, {"action": ["up"]}, {"action": "up", "args": [1]}, {}):
        assert client.post("/api/input", json=body).status_code == 422
    evil = {"Origin": "http://evil.example"}
    assert client.post("/api/input", json={"action": "up"}, headers=evil).status_code == 403


def test_cross_origin_post_refused(client):
    response = client.post(
        "/api/action", json={"action": "play_pause"}, headers={"Origin": "http://evil.example"}
    )
    assert response.status_code == 403


def test_same_origin_post_allowed(client):
    response = client.post(
        "/api/action", json={"action": "mute"}, headers={"Origin": "http://testserver"}
    )
    assert response.status_code == 200


def test_form_post_refused(client):
    response = client.post("/api/action", data={"action": "play_pause"})
    assert response.status_code == 415


def test_websocket_state_and_actions(client):
    with client.websocket_connect("/ws") as ws:
        hello = ws.receive_json()
        assert hello["type"] == "hello" and hello["build"] == static_build()
        first = ws.receive_json()
        assert first["type"] == "state"
        ws.send_json({"action": "home", "id": 7})
        messages = [ws.receive_json() for _ in range(2)]
        result = next(m for m in messages if m["type"] == "result")
        assert result["id"] == 7 and result["ok"]


def test_websocket_cross_origin_refused(client):
    from starlette.websockets import WebSocketDisconnect

    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect("/ws", headers={"Origin": "http://evil.example"}) as ws,
    ):
        ws.receive_json()


def test_mock_art(client):
    response = client.get("/art/mock/kind-of-blue.svg")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/svg+xml")
    assert client.get("/art/mock/chet-baker-sings.svg").status_code == 404


def test_artwork_proxy_refuses_untrusted(client):
    assert client.get("/art/proxy", params={"url": "http://169.254.169.254/x"}).status_code == 403


def test_mock_tools(client):
    response = client.post("/api/dev/mock", json={"tool": "toggle_offline"})
    assert response.status_code == 200
    assert client.get("/api/state").json()["playback"]["online"] is False


def test_origin_rules():
    assert origin_allowed(None, "localhost:8080")
    assert origin_allowed("http://localhost:8080", "localhost:8080")
    assert not origin_allowed("http://localhost:9999", "localhost:8080")
    assert not origin_allowed("null", "localhost:8080")


def test_artwork_allowlist():
    proxy = ArtworkProxy(lambda: {"192.168.5.40"}, ["i.scdn.co"])
    assert proxy.is_allowed("http://192.168.5.40:1400/getaa?s=1&u=x")
    assert not proxy.is_allowed("http://192.168.5.40:8080/getaa")
    assert not proxy.is_allowed("http://192.168.5.41:1400/getaa")
    assert proxy.is_allowed("https://i.scdn.co/image/abc")
    assert not proxy.is_allowed("http://i.scdn.co/image/abc")
    assert not proxy.is_allowed("https://user@i.scdn.co/image/abc")
    assert not proxy.is_allowed("file:///etc/passwd")
    assert not proxy.is_allowed("https://evil.example/x.jpg")


def test_websocket_key_report(client):
    with client.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_json({"type": "key", "key": "Select", "code": "", "action": "play"})
        ws.send_json({"action": "home", "id": 1})
        for _ in range(3):
            if ws.receive_json()["type"] == "result":
                break
    assert client.get("/api/state").json()["keys_seen"][0]["key"] == "Select"


def test_media_keys_mapped_by_default(client):
    keys = client.get("/api/keymap").json()["keys"]
    assert keys["MediaPlayPause"] == "play_pause"
    assert keys["BrowserBack"] == "back"


def test_static_build_changes_with_files(tmp_path):
    (tmp_path / "js").mkdir()
    (tmp_path / "js" / "a.js").write_text("one")
    before = static_build(tmp_path)
    assert static_build(tmp_path) == before
    (tmp_path / "js" / "a.js").write_text("two")
    assert static_build(tmp_path) != before


def test_static_files_are_revalidated(client):
    response = client.get("/static/js/display.js")
    assert response.headers["cache-control"] == "no-cache"
    again = client.get("/static/js/display.js", headers={"If-None-Match": response.headers["etag"]})
    assert again.status_code == 304


def test_websocket_display_report(client):
    with client.websocket_connect("/ws") as ws:
        ws.receive_json()
        info = {"page": "display", "viewport": [3840, 2160], "screen": [3840, 2160]}
        ws.send_json({"type": "display_info", "info": info})
        ws.send_json({"action": "home", "id": 1})
        for _ in range(3):
            if ws.receive_json()["type"] == "result":
                break
        assert client.get("/api/diagnostics").json()["displays"][0]["screen"] == [3840, 2160]
    assert client.get("/api/diagnostics").json()["displays"] == []


def test_simulation_files_served(client):
    for path in ("/static/js/simulate.js", "/static/js/scroll.js", "/static/css/simulate.css"):
        assert client.get(path).status_code == 200
