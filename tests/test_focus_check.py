"""Maker Studio's focus check: POST /focus-check -> one test JPEG, only while idle."""
import json
import socket
import urllib.request
import urllib.error
from unittest import mock

import pytest

from bambucam.camera.gphoto2 import GPhoto2Camera
from bambucam.camera.mock import MockCamera, _MOCK_JPEG
from bambucam.config import BambuCamConfig, _dict_to_config
from bambucam.orchestrator import BusyError, Orchestrator
from bambucam.printer.http import HttpPrinterProvider
from bambucam.state_machine import State


def _orch(tmp_path):
    cfg = BambuCamConfig()
    cfg.capture.base_dir = str(tmp_path / "prints")
    return Orchestrator(cfg, MockCamera(), mock.Mock(), mock.Mock())


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def test_focus_check_returns_jpeg_when_idle(tmp_path):
    o = _orch(tmp_path)
    assert o.focus_check(autofocus=True) == _MOCK_JPEG
    assert not (tmp_path / "prints" / ".focus-check.jpg").exists()


def test_focus_check_refused_during_a_print(tmp_path):
    o = _orch(tmp_path)
    o._sm.force_state(State.CAPTURING)
    with pytest.raises(BusyError):
        o.focus_check()


def test_http_endpoint(tmp_path):
    o = _orch(tmp_path)
    port = _free_port()
    p = HttpPrinterProvider(port=port)
    p.focus_handler = o.focus_check
    p.start(callback=lambda e, j: None)
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/focus-check", data=b'{"autofocus": false}',
                                     method="POST", headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as r:
            assert r.headers["Content-Type"] == "image/jpeg" and r.read() == _MOCK_JPEG
        o._sm.force_state(State.CAPTURING)
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req, timeout=5)
        assert e.value.code == 409
    finally:
        p.stop()


def test_gphoto2_focus_check_always_restores(tmp_path):
    cam = GPhoto2Camera(focus_before=["autofocusdrive=1"], focus_after=["focusmode2=MF"], focus_settle=0)
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return mock.Mock(returncode=0, stderr="")

    with mock.patch("bambucam.camera.gphoto2.subprocess.run", side_effect=fake_run), \
         mock.patch.object(cam, "capture_and_download", side_effect=RuntimeError("no shot")):
        with pytest.raises(RuntimeError):
            cam.focus_check(tmp_path / "f.jpg")
    assert calls == [["gphoto2", "--set-config", "autofocusdrive=1"], ["gphoto2", "--set-config", "focusmode2=MF"]]


def test_focus_settings_load_from_yaml():
    cfg = _dict_to_config({"camera": {"focus_before": ["autofocusdrive=1"], "focus_after": ["focusmode2=MF"]}})
    assert cfg.camera.focus_after == ["focusmode2=MF"]
