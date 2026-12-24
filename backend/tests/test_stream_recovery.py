"""The picture must come back after the C64 stops sending or misses a command."""

import time

import pytest

from app.ultimate.client import UltimateError


@pytest.fixture
def device(app_client, monkeypatch):
    with app_client() as c:
        dev = c.app.state.container.device
        calls = []

        async def start(kind, target):  # noqa: ANN001, ARG001
            calls.append(("start", kind))

        async def stop(kind):  # noqa: ANN001
            calls.append(("stop", kind))
            raise UltimateError("streams.video.stop", 0, detail="timeout")

        async def bind(kind):  # noqa: ANN001, ARG001
            return True
        monkeypatch.setattr(dev, "simulator", None)
        monkeypatch.setattr(dev.client, "stream_start", start)
        monkeypatch.setattr(dev.client, "stream_stop", stop)
        monkeypatch.setattr(dev.streams, "bind", bind)
        yield dev, calls, c.portal.call
        dev.streams.active.clear()


def test_next_viewer_gets_a_picture_after_a_stop_that_timed_out(device):
    dev, calls, call = device
    call(dev.join_stream, "video")
    with pytest.raises(UltimateError):
        call(dev.stop_stream, "video")
    assert "video" not in dev.streams.active
    call(dev.join_stream, "video")
    assert calls == [("start", "video"), ("stop", "video"), ("start", "video")]


def test_a_silent_stream_is_asked_for_again_only_while_watched(device):
    dev, calls, call = device
    call(dev.join_stream, "video")
    call(dev.revive_streams)
    assert len(calls) == 1                                  # just asked: give it time
    dev._stream_asked["video"] = time.time() - 60
    dev.streams.video.last_frame_at = time.time()
    call(dev.revive_streams)
    assert len(calls) == 1                                  # frames are arriving
    dev.streams.video.last_frame_at = time.time() - 60
    dev._viewers["video"] = 0
    call(dev.revive_streams)
    assert len(calls) == 1                                  # nobody is watching
    dev._viewers["video"] = 1
    call(dev.revive_streams)
    assert calls == [("start", "video")] * 2
    dev._stream_asked["video"] = time.time() - 60
    call(dev.join_stream, "video")
    assert len(calls) == 3                                  # a new viewer does not wait for the next check
