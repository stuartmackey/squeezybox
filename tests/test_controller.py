from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from squeezybox import simulation
from squeezybox.core import UP_NEXT_COUNT, Controller, in_night_window
from squeezybox.sonos.backend import BackendError
from squeezybox.store import Store

LIVING = "RINCON_MOCK_LIVING"
STUDY = "RINCON_MOCK_STUDY"


async def press(controller, *actions):
    result = None
    for action in actions:
        result = await controller.dispatch(action)
    return result


async def test_starts_on_a_coordinator_without_changing_playback(controller):
    assert controller.room_id == LIVING
    assert controller.playback.state == "playing"
    assert controller.view == "now_playing"
    assert controller.connection["ok"]


async def test_unknown_action(controller):
    assert not (await controller.dispatch("explode"))["ok"]


async def test_menu_navigation_remembers_position(controller):
    await press(controller, "home")
    assert controller.view == "menu"
    assert controller.navigator.current.selected.title == "Now Playing"
    await press(controller, "down", "into")  # Music Library
    assert controller.navigator.current.title == "Music Library"
    await press(controller, "down", "down", "into")  # Genres
    assert controller.navigator.current.title == "Genres"
    await press(controller, "back")
    assert controller.navigator.current.selected.title == "Genres"
    await press(controller, "back")
    assert controller.navigator.current.selected.title == "Music Library"
    await press(controller, "back")
    assert controller.view == "now_playing"


async def test_cursor_wraps_at_ends(controller):
    await press(controller, "home", "up")
    assert controller.navigator.current.cursor == 7  # wrapped from the top to the bottom
    for _ in range(9):
        await press(controller, "down")
    assert controller.navigator.current.cursor == 0


async def test_play_track_in_album_queues_album(controller):
    await press(controller, "browse", "down", "into")  # Albums
    screen = controller.navigator.current
    titles = [i.title for i in screen.items]
    for _ in range(titles.index("Ten")):
        await press(controller, "down")
    await press(controller, "into")  # tracks of Ten
    for _ in range(4):
        await press(controller, "down")
    result = await press(controller, "play")
    assert result["message"] == "Playing Ten"
    assert controller.view == "now_playing"
    assert controller.playback.track.title == "Black"
    assert controller.playback.queue_length == 11
    assert controller.overlay["text"] == "Playing Ten"


async def test_add_keeps_current_track(controller):
    before = controller.playback
    await press(controller, "browse", "down", "into")  # Albums, cursor on first album
    await press(controller, "add")
    assert controller.view == "menu"
    assert controller.playback.track.title == before.track.title
    assert controller.playback.queue_length > before.queue_length
    assert controller.overlay["text"].startswith("Added")


async def test_volume_overlay_and_limit(controller, config):
    config.volume.maximum = 30
    await press(controller, "volume_up")
    assert controller.overlay["kind"] == "volume"
    for _ in range(30):
        await press(controller, "volume_up")
    assert controller.playback.volume == 30
    assert controller.overlay["at_limit"]
    await press(controller, "volume_down")
    assert controller.playback.volume == 29  # one step at a time


async def test_mute_toggles(controller):
    await press(controller, "mute")
    assert controller.playback.muted and controller.overlay["muted"]
    await press(controller, "mute")
    assert not controller.playback.muted


async def test_play_pause_and_backend_errors_become_messages(controller):
    await press(controller, "play_pause")
    assert controller.playback.state == "paused"
    await controller.dispatch("select_room", {"room_id": "RINCON_MOCK_BEDROOM"})
    result = await press(controller, "play_pause")
    assert not result["ok"]
    assert "not responding" in controller.overlay["text"]


async def test_room_selection_persists(controller, config):
    await controller.dispatch("select_room", {"room_id": STUDY})
    assert controller.playback.source == "spotify"
    assert Store(config.state_path).state.room == STUDY


async def test_rooms_menu_highlights_selected_room(controller):
    await press(controller, "rooms")
    assert controller.navigator.current.selected.ref["room_id"] == LIVING


async def test_rooms_hidden_with_one_speaker(controller, backend):
    await press(controller, "home")
    titles = [i.title for i in controller.navigator.current.items]
    assert "Rooms" in titles and controller.snapshot()["multi_room"] is True
    everything = backend.rooms

    async def only_living_room():
        return [r for r in await everything() if r.id == LIVING]

    backend.rooms = only_living_room
    await controller.refresh_rooms()
    assert controller.snapshot()["multi_room"] is False
    assert "Rooms" not in [i.title for i in controller.navigator.current.items]
    await press(controller, "rooms")
    assert controller.navigator.current.container_id == "menu:home"
    # A second speaker brings Rooms back.
    backend.rooms = everything
    await controller.refresh_rooms()
    assert "Rooms" in [i.title for i in controller.navigator.current.items]


async def test_room_chosen_from_preferred_name(config, backend, clock, noon):
    config.sonos.preferred_room = "study"
    controller = Controller(config, backend, Store(config.state_path), clock=clock, wall=noon)
    await controller.start(background=False)
    assert controller.room_id == STUDY


async def test_preset_save_from_menu_and_recall(controller, config):
    await press(controller, "favourites", "down")  # BBC Radio 6 Music
    result = await controller.dispatch("preset_save", {"slot": 2})
    assert result["message"] == "BBC Radio 6 Music"
    assert controller.overlay["text"] == "Preset 2 saved: BBC Radio 6 Music"
    assert controller.playback.source == "library"  # saving does not play
    await controller.dispatch("preset_recall", {"slot": 2})
    assert controller.playback.source == "radio"
    assert controller.view == "now_playing"
    assert Store(config.state_path).get_preset(2)["backend"] == "mock"


async def test_preset_save_from_now_playing_and_slot_ten(controller):
    await controller.dispatch("preset_save", {"slot": 10})
    assert controller.overlay["text"] == "Preset 0 saved: So What"
    assert controller.snapshot()["presets"]["10"] == "So What"


async def test_empty_preset_and_invalid_slot(controller):
    await controller.dispatch("preset_recall", {"slot": 4})
    assert controller.overlay["text"] == "Preset 4 is empty"
    assert not (await controller.dispatch("preset_recall", {"slot": 11}))["ok"]


async def test_spotify_cannot_be_saved(controller):
    await controller.dispatch("select_room", {"room_id": STUDY})
    await controller.dispatch("preset_save", {"slot": 1})
    assert controller.overlay["text"] == "This can't be saved as a preset"


async def test_standby_wake_rules(controller):
    await press(controller, "standby")
    assert controller.standby
    # Navigation keys only wake.
    await press(controller, "down")
    assert not controller.standby and controller.view == "now_playing"
    # Other keys wake and act.
    await press(controller, "standby", "play_pause")
    assert not controller.standby
    assert controller.playback.state == "paused"


async def test_standby_does_not_pause_by_default(controller, config):
    await press(controller, "standby")
    assert controller.playback.state == "playing"
    await press(controller, "standby")  # wakes
    config.display.standby_pauses_playback = True
    await press(controller, "standby")
    assert controller.playback.state == "paused"


async def test_automatic_standby_after_stopped_period(controller, clock, config):
    await press(controller, "play_pause")  # pause
    clock.advance(config.display.standby_timeout - 1)
    controller.tick()
    assert not controller.standby
    clock.advance(2)
    controller.tick()
    assert controller.standby


async def test_no_automatic_standby_while_playing(controller, clock, config):
    clock.advance(config.display.standby_timeout * 3)
    await controller.refresh_playback()
    controller.tick()
    assert not controller.standby


async def test_wakes_when_playback_starts_elsewhere(controller, backend):
    await press(controller, "play_pause", "standby")
    assert controller.standby
    await backend.simulate_external(LIVING, "play")
    await controller.refresh_playback()
    assert not controller.standby


async def test_inactivity_returns_to_now_playing(controller, clock, config):
    await press(controller, "browse")
    clock.advance(config.display.inactivity_timeout + 1)
    controller.tick()
    assert controller.view == "now_playing"


async def test_display_button_switches_dot_matrix_and_persists(controller, config):
    await controller.dispatch("set_typeface", {"value": "inter"})
    faces = [(await press(controller, "display_mode"))["message"] for _ in range(3)]
    assert faces == ["Dot-matrix", "Inter", "Dot-matrix"]  # back to the face last used
    assert Store(config.state_path).state.typeface == "dots"


async def test_text_size_button_cycles(controller):
    sizes = [(await press(controller, "text_size"))["message"] for _ in range(4)]
    assert sizes == ["Large", "Extra large", "Small", "Normal"]
    assert controller.snapshot()["look"]["text_size"] == "normal"


async def test_look_settings_validate(controller, config):
    assert (await controller.dispatch("set_artwork", {"value": "start"}))["ok"]
    assert (await controller.dispatch("set_text_size", {"value": "xlarge"}))["ok"]
    bad = (("set_artwork", "maybe"), ("set_text_size", "huge"), ("set_typeface", "comic"))
    for action, value in bad:
        assert not (await controller.dispatch(action, {"value": value}))["ok"]
    look = controller.snapshot()["look"]
    assert (look["artwork"], look["text_size"], look["typeface"]) == ("start", "xlarge", "nunito")
    assert Store(config.state_path).state.artwork == "start"


def test_old_display_mode_carried_over(config, backend, clock):
    store = Store(config.state_path)
    store.update(display_mode="classic")
    controller = Controller(config, backend, store, clock=clock)
    assert (controller.look("typeface"), controller.look("artwork")) == ("dots", "off")
    assert Store(config.state_path).state.display_mode == ""


async def test_settings_menu_changes_values(controller):
    await press(controller, "home")
    for _ in range(7):
        await press(controller, "down")
    await press(controller, "into")  # Settings
    assert controller.navigator.current.title == "Settings"
    assert [i.title for i in controller.navigator.current.items[:3]] == [
        "Artwork",
        "Text size",
        "Typeface",
    ]
    await press(controller, "play")  # Artwork: on, off, at track start
    assert controller.look("artwork") == "off"
    assert controller.navigator.current.selected.subtitle == "Off"


async def test_queue_menu_jumps_to_track(controller):
    await press(controller, "queue", "down", "down", "play")
    assert controller.playback.queue_position == 2
    assert controller.playback.track.title == "Blue in Green"


async def test_snapshot_is_complete(controller):
    snap = controller.snapshot()
    for key in (
        "view",
        "look",
        "standby",
        "brightness",
        "clock",
        "room",
        "playback",
        "overlay",
        "connection",
        "presets",
        "resolution",
    ):
        assert key in snap
    assert snap["connection"]["backend"] == "mock"
    assert snap["playback"]["track"]["art_url"] == "/art/mock/kind-of-blue.svg"


async def test_external_art_routed_through_proxy(controller):
    controller.playback.track.art_url = "http://192.168.5.40:1400/getaa?u=x"
    url = controller.snapshot()["playback"]["track"]["art_url"]
    assert url.startswith("/art/proxy?url=http%3A%2F%2F192.168.5.40")


def test_night_window():
    tz = ZoneInfo("Europe/London")
    at = lambda h, m: datetime(2026, 1, 1, h, m, tzinfo=tz)  # noqa: E731
    assert in_night_window(at(23, 0), "22:30", "07:00")
    assert in_night_window(at(6, 59), "22:30", "07:00")
    assert not in_night_window(at(7, 0), "22:30", "07:00")
    assert not in_night_window(at(12, 0), "22:30", "07:00")
    assert in_night_window(at(13, 0), "12:00", "14:00")


async def test_night_brightness(config, backend, clock):
    night = lambda: datetime(2026, 1, 1, 23, 30, tzinfo=ZoneInfo("Europe/London"))  # noqa: E731
    controller = Controller(config, backend, Store(config.state_path), clock=clock, wall=night)
    assert controller.brightness() == config.display.night_brightness


async def test_keys_are_recorded_for_learning(controller):
    controller.record_key("MediaPlayPause", "MediaPlayPause", "play_pause")
    controller.record_key("Unidentified", "", None)
    seen = controller.snapshot()["keys_seen"]
    assert [k["key"] for k in seen] == ["Unidentified", "MediaPlayPause"]
    assert seen[0]["action"] is None
    for n in range(20):
        controller.record_key(str(n), "", None)
    assert len(controller.snapshot()["keys_seen"]) == 12


async def test_dedicated_play_and_pause_never_toggle(controller):
    await press(controller, "resume")
    assert controller.playback.state == "playing"  # already playing: unchanged
    await press(controller, "pause", "pause")
    assert controller.playback.state == "paused"
    await press(controller, "resume", "resume")
    assert controller.playback.state == "playing"


async def test_play_on_now_playing_resumes(controller):
    await press(controller, "pause")
    assert controller.view == "now_playing"
    await press(controller, "play")
    assert controller.playback.state == "playing"


async def test_brightness_steps_down_and_wraps(controller):
    seen = []
    for _ in range(5):
        await press(controller, "brightness")
        seen.append(controller.store.state.brightness)
    assert seen == [0.7, 0.45, 0.25, 1.0, 0.7]


async def test_up_or_down_on_now_playing_opens_menu(controller):
    assert controller.view == "now_playing"
    await press(controller, "down")
    assert controller.view == "menu"


async def test_menu_wraps_round_when_fully_loaded(controller):
    await press(controller, "home")
    total = controller.navigator.current.total
    await press(controller, "up")
    assert controller.navigator.current.cursor == total - 1
    await press(controller, "down")
    assert controller.navigator.current.cursor == 0


async def test_up_next_lists_following_queue_items(controller, backend):
    pb = controller.playback
    assert pb.source == "library" and pb.queue_position + 1 < pb.queue_length
    page = await backend.queue(LIVING, pb.queue_position + 1, UP_NEXT_COUNT)
    assert [i["title"] for i in controller.up_next] == [i.title for i in page.items]
    assert controller.snapshot()["up_next"] == controller.up_next


async def test_up_next_follows_the_track_and_hides_with_shuffle(controller, backend):
    await press(controller, "browse", "down", "into")  # Albums
    await press(controller, "play")  # first album, from its first track
    await controller.refresh_playback()
    pb = controller.playback
    assert pb.queue_position == 0 and pb.queue_length > 2
    page = await backend.queue(LIVING, 1, UP_NEXT_COUNT)
    assert [i["title"] for i in controller.up_next] == [i.title for i in page.items]

    await press(controller, "next")
    await controller.refresh_playback()
    page = await backend.queue(LIVING, 2, UP_NEXT_COUNT)
    assert [i["title"] for i in controller.up_next] == [i.title for i in page.items]

    await backend.set_play_mode(LIVING, True, "none")
    await controller.refresh_playback()
    assert controller.up_next == []


async def test_colour_setting_cycles_and_persists(controller, config):
    assert controller.snapshot()["theme"]["id"] == "turquoise"
    await press(controller, "home")
    while controller.navigator.current.selected.title != "Settings":
        await press(controller, "down")
    await press(controller, "into")
    while controller.navigator.current.selected.title != "Colour":
        await press(controller, "down")
    assert controller.navigator.current.selected.subtitle == "Turquoise"
    await press(controller, "play")
    assert controller.navigator.current.selected.subtitle == "Amber"
    snapshot = controller.snapshot()
    assert snapshot["theme"]["id"] == "amber" and snapshot["theme"]["primary"].startswith("#")
    assert Store(config.state_path).state.theme == "amber"


async def test_set_theme_action(controller):
    assert (await controller.dispatch("set_theme", {"theme": "green"}))["ok"]
    assert controller.theme() == "green"
    assert not (await controller.dispatch("set_theme", {"theme": "pink"}))["ok"]
    assert controller.theme() == "green"


async def test_tv_mode_setting_toggles_and_persists(controller, config):
    assert controller.snapshot()["tv_mode"] is False
    await press(controller, "home")
    while controller.navigator.current.selected.title != "Settings":
        await press(controller, "down")
    await press(controller, "into")
    while controller.navigator.current.selected.title != "TV mode":
        await press(controller, "down")
    await press(controller, "play")
    assert controller.navigator.current.selected.subtitle == "On"
    assert controller.snapshot()["tv_mode"] is True
    assert Store(config.state_path).state.tv_mode is True
    assert (await controller.dispatch("set_tv_mode", {"on": False}))["ok"]
    assert controller.navigator.current.selected.subtitle == "Off"
    assert not (await controller.dispatch("set_tv_mode", {"on": "yes"}))["ok"]


async def test_tv_mode_default_from_config(config, backend, clock, noon):
    config.display.tv_mode = True
    controller = Controller(config, backend, Store(config.state_path), clock=clock, wall=noon)
    assert controller.tv_mode() is True


async def test_add_does_nothing_on_now_playing(controller):
    controller.view = "now_playing"
    before = controller.playback.queue_length if controller.playback else None
    assert (await controller.dispatch("add"))["message"] == ""
    after = controller.playback.queue_length if controller.playback else None
    assert before == after


async def test_simulation_off_by_default(controller):
    sim = controller.snapshot()["simulation"]
    assert sim["enabled"] is False
    assert sim["profiles"]["small"]["resolution"] == [1920, 480]
    assert "layout" not in sim and "font" not in sim


async def test_simulation_settings_validate_and_persist(controller, config):
    result = await controller.dispatch(
        "set_simulation", {"enabled": True, "profile": "small", "enclosure": True}
    )
    assert result["ok"]
    stored = Store(config.state_path).state.simulation
    assert (stored["enabled"], stored["profile"], stored["enclosure"]) == (True, "small", True)
    assert (await controller.dispatch("set_simulation", {"outline": True}))["ok"]
    assert Store(config.state_path).state.simulation["outline"] is True
    bad_changes = (
        {"outline": "on"},
        {"text_size": "large"},
        {"layout": "hybrid"},
        {"profile": "huge"},
        {"enclosure": "yes"},
        {"colour": 1},
    )
    for bad in bad_changes:
        assert not (await controller.dispatch("set_simulation", bad))["ok"]
    # A rejected change leaves everything as it was.
    assert controller.simulation_settings()["enclosure"] is True


async def test_tv_mode_turns_the_panel_simulation_off(controller):
    await controller.dispatch("set_simulation", {"enabled": True})
    await controller.dispatch("set_tv_mode", {"on": False})
    assert controller.simulation_settings()["enabled"] is True  # off leaves it alone
    await controller.dispatch("set_tv_mode", {"on": True})
    assert controller.tv_mode() is True
    assert controller.simulation_settings()["enabled"] is False


async def test_simulation_calibration(controller):
    await controller.dispatch("set_simulation", {"calibration_scale": 100 / 97})
    assert controller.simulation_settings()["calibration"] == pytest.approx(1.0309, abs=1e-4)
    await controller.dispatch("set_simulation", {"calibration_scale": 1.01})
    assert controller.simulation_settings()["calibration"] == pytest.approx(1.0412, abs=1e-4)
    await controller.dispatch("set_simulation", {"calibration": 5})
    assert controller.simulation_settings()["calibration"] == 2.0  # kept within range


async def test_simulation_does_not_touch_playback(controller, backend):
    before = controller.playback.to_dict()
    await controller.dispatch("set_simulation", {"enabled": True, "diagnostics": True})
    after = controller.playback.to_dict()
    assert before["state"] == after["state"]
    assert before["volume"] == after["volume"]
    assert controller.standby is False


def test_stored_simulation_ignores_invalid_values():
    # "large" was the 12.6 inch candidate; layouts and typefaces are no longer kept here.
    settings = simulation.current(
        {"profile": "large", "layout": "classic", "font": "inter", "enclosure": 1}
    )
    assert settings["profile"] == "small"
    assert "layout" not in settings and "font" not in settings
    assert settings["enclosure"] is False


async def test_display_reports_in_diagnostics(controller):
    controller.record_display("a", {"viewport": [3840, 2160], "device_pixel_ratio": 1, "x": 1})
    displays = controller.diagnostics()["displays"]
    assert displays[0]["viewport"] == [3840, 2160]
    assert "x" not in displays[0]
    controller.forget_display("a")
    assert controller.diagnostics()["displays"] == []


def _radio(title: str, artist: str):
    from squeezybox.sonos.models import Playback, Track

    track = Track(title=title, artist=artist, station="Absolute Radio 90s")
    return Playback(room_id="r", state="playing", source="radio", track=track)


async def test_bauer_station_shows_the_looked_up_song(controller):
    from squeezybox.sonos.nowplaying import Song

    class Lookup:
        song_now: Song | None = Song("Teardrop", "Massive Attack", "https://x/2617.jpg", 0, 1)

        def song(self, stream):
            return (stream == "stream-ar.hellorayo.co.uk/absolute90shigh.aac", self.song_now)

    controller.radio_lookup = Lookup()
    playing = _radio("STOP ADBREAK 1", "")
    playing.track.stream = "stream-ar.hellorayo.co.uk/absolute90shigh.aac"
    shown = controller._radio_song_shown(playing).track
    assert (shown.title, shown.artist, shown.art_url) == (
        "Teardrop",
        "Massive Attack",
        "https://x/2617.jpg",
    )
    Lookup.song_now = None  # nothing current: only the station
    shown = controller._radio_song_shown(playing).track
    assert (shown.title, shown.artist, shown.station) == ("", "", "Absolute Radio 90s")
    other = _radio("Wonderwall", "Oasis")  # not a Bauer stream: its own text
    assert controller._radio_song_shown(other).track.title == "Wonderwall"


@pytest.mark.parametrize(
    "title",
    [
        "AD 6",
        "Ad1",
        "ad-2",
        "Advert",
        "Advertisement",
        "Ad break",
        "COMMERCIAL",
        "STOP ADBREAK 1",
        "Start Ad Break 2",
        "adbreak",
        "End Ads",
    ],
)
async def test_radio_hides_advert_markers(controller, title):
    shown = controller._radio_song_shown(_radio(title, ""))
    assert (shown.track.title, shown.track.station) == ("", "Absolute Radio 90s")


@pytest.mark.parametrize(
    "title", ["Add It Up", "Adagio for Strings", "Bad", "Ad Astra Per Aspera", "Stop", "Breakout"]
)
async def test_radio_keeps_songs_that_look_a_little_like_adverts(controller, title):
    assert controller._radio_song_shown(_radio(title, "Someone")).track.title == title


@pytest.mark.parametrize(
    "title",
    [
        "ZPSTR_CONNECTING",
        "ZPSTR_BUFFERING",
        "Buffering...",
        "Connecting…",
        "connecting",
        "....",
        " - ",
        "…",
        "_",
    ],
)
async def test_radio_hides_stream_status(controller, title):
    assert controller._radio_song_shown(_radio(title, "")).track.title == ""


async def test_add_on_a_preset_slot_saves_what_is_playing(controller, config):
    await press(controller, "home")
    while controller.navigator.current.selected.title != "Presets":
        await press(controller, "down")
    await press(controller, "into")
    while controller.navigator.current.selected.title != "3  Empty":
        await press(controller, "down")
    await press(controller, "add")
    assert Store(config.state_path).get_preset(3)["item"]["title"] == "So What"
    assert controller.overlay["text"].startswith("Preset 3 saved")
    assert controller.navigator.current.selected.title == "3  So What"


async def test_holding_a_number_says_keep_holding(controller):
    await controller.dispatch("preset_holding", {"slot": 10})
    assert controller.overlay["text"] == "Keep holding to save preset 0"


def test_typeface_from_config_is_validated(config):
    config.display.typeface = "atkinson"
    config.validate()
    config.display.typeface = "comic"
    with pytest.raises(ValueError):
        config.validate()


async def test_simulated_speakers_stand_in_and_leave_the_real_ones_alone(controller):
    from squeezybox.sonos.mock import MockBackend

    own = controller.backend
    room = controller.room_id
    controller.store.update(room=room)
    await controller.switch_backend(MockBackend())
    assert controller.simulating and controller.backend is not own
    assert controller.snapshot()["simulating"] is True
    # Choosing a simulated room or saving a preset does not touch what is saved.
    other = next(r.id for r in controller.rooms if r.id != controller.room_id)
    await controller.dispatch("select_room", {"room_id": other})
    assert controller.store.state.room == room
    await controller.dispatch("preset_save", {"slot": 3})
    assert controller.store.get_preset(3) is None
    await controller.switch_backend(None)
    assert not controller.simulating and controller.backend is own
    assert controller.room_id == room


async def test_mock_reports_transitioning_while_a_track_loads():
    from squeezybox.sonos.mock import MockBackend

    now = [100.0]
    backend = MockBackend(clock=lambda: now[0], transition=1.5)
    room = (await backend.rooms())[0].id
    await backend.next(room)
    assert (await backend.playback(room)).state in ("transitioning", "paused")
    now[0] += 2
    backend.advance()
    assert (await backend.playback(room)).state in ("playing", "paused")


async def test_a_list_is_shown_only_once_loaded(controller, backend):
    """The display can be drawn while a list loads; an empty one made its text jump."""
    browse = backend.browse
    shown = []

    async def watched(container_id, start, count):
        shown.append(controller.snapshot()["menu"])
        return await browse(container_id, start, count)

    await controller.dispatch("home")
    backend.browse = watched
    await controller.navigator.go_to(["menu:library", "albums"])
    await controller.dispatch("into")
    assert controller.navigator.current.selected.kind == "track"
    assert len(shown) >= 2
    assert all(menu["items"] for menu in shown)
    assert shown[-1]["container_id"] == "albums"  # still the albums as the tracks load


async def test_a_list_that_cannot_be_read_leaves_the_last_one(controller, backend):
    await controller.navigator.go_to(["menu:library", "albums"])
    controller.view = "menu"

    async def failing(*_):
        raise BackendError("Living Room is not responding")

    backend.browse = failing
    result = await controller.dispatch("into")
    assert not result["ok"]
    assert controller.navigator.current.container_id == "albums"


async def test_an_artists_all_list_shows_its_albums_covers(controller, backend, monkeypatch):
    from squeezybox.sonos import mock_data

    albums = [{**a, "artist": "Miles Davis"} for a in mock_data.ALBUMS[:3]]
    monkeypatch.setattr(mock_data, "ALBUMS", albums)
    await controller.navigator.go_to(["menu:library", "artists", "artist:miles-davis"])
    controller.view = "menu"
    everything = controller.snapshot()["menu"]["items"][0]
    assert everything["title"] == "All" and not everything["art_url"]
    assert len(everything["covers"]) == 3
    assert all(url.startswith("/art/") for url in everything["covers"])
    controller.snapshot()  # building one must not change the item for the next
    assert controller.navigator.current.items[0].covers[0]["album"] == albums[0]["title"]


async def test_a_menu_says_whose_album_it_is(controller):
    await controller.navigator.go_to(["menu:library", "albums"])
    assert controller.navigator.view()["artist"] == ""
    album = controller.navigator.current.selected
    await controller.navigator.open(album)
    assert controller.navigator.view()["artist"] == album.subtitle != ""
    await controller.navigator.go_to(["menu:library", "artists", "artist:miles-davis"])
    assert controller.navigator.view()["artist"] == "Miles Davis"


async def test_tv_remote_arrows_set_the_volume_on_now_playing(controller):
    start = controller.playback.volume
    await controller.dispatch("up", {"volume": True})
    await controller.dispatch("up", {"volume": True})
    assert controller.view == "now_playing" and controller.playback.volume == start + 2
    await controller.dispatch("down", {"volume": True})
    assert controller.playback.volume == start + 1
    # In a menu they move the highlight, and other remotes' arrows still open the menu.
    await controller.dispatch("home")
    cursor = controller.navigator.current.cursor
    await controller.dispatch("down", {"volume": True})
    assert controller.navigator.current.cursor == cursor + 1
    await controller.dispatch("now_playing")
    await controller.dispatch("up")
    assert controller.view == "menu" and controller.playback.volume == start + 1


async def test_tv_remote_arrows_respect_the_limit_and_only_wake_from_standby(controller):
    controller.config.volume.maximum = controller.playback.volume + 1
    for _ in range(3):
        await controller.dispatch("up", {"volume": True})
    assert controller.playback.volume == controller.config.volume.maximum
    controller.standby = True
    await controller.dispatch("down", {"volume": True})
    assert not controller.standby
    assert controller.playback.volume == controller.config.volume.maximum


async def test_apple_remote_buttons_on_now_playing_and_in_menus(controller):
    calls = []

    def record(name):
        async def call(room):
            calls.append(name)

        return call

    for name in ("next", "previous", "play", "pause"):
        setattr(controller.backend, name, record(name))
    controller.view = "now_playing"
    playing = controller.playback.state == "playing"
    await controller.dispatch("into", {"track": True})
    await controller.dispatch("back", {"track": True})
    await controller.dispatch("play", {"toggle": True})
    assert calls == ["next", "previous", "pause" if playing else "play"]
    assert controller.view == "now_playing"
    # In a menu, Left and Right only move about.
    await controller.dispatch("home")
    await controller.dispatch("down", {"volume": True})  # past Now Playing, to Music Library
    await controller.dispatch("into", {"track": True})
    await controller.dispatch("back", {"track": True})
    assert controller.view == "menu" and len(calls) == 3
    # From standby they only wake the display.
    controller.standby = True
    await controller.dispatch("into", {"track": True})
    assert not controller.standby and len(calls) == 3


async def test_apple_menu_button_switches_between_menu_and_now_playing(controller):
    await controller.dispatch("home")
    await controller.dispatch("down")
    await controller.dispatch("into")  # Music Library, a level down
    await controller.dispatch("back", {"menu": True})
    assert controller.view == "now_playing"
    await controller.dispatch("back", {"menu": True})
    assert controller.view == "menu"
