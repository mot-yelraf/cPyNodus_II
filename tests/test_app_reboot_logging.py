"""Exercise persisted recovery decisions and their Python call depth.

Run the MQTT recovery ladder against local files, including rotation. The
profiler counts firmware frames only and does not measure board pystack bytes.
"""

import sys
from types import SimpleNamespace

import pytest

from cpynodus_ii import app
from cpynodus_ii.core.config import RuntimeConfig
from cpynodus_ii.core.mqtt import MQTTTransport
from scripts.nodus_log_analyze import parse_reboot_log, parse_recovery_log


@pytest.mark.parametrize("action", ["rebuild", "station", "soft", "hard", "poison"])
def test_failure_record_and_call_depth(tmp_path, monkeypatch, action):
    monkeypatch.chdir(tmp_path)
    transport = MQTTTransport()
    transport.mark_connected()
    transport.first_recovery_error = "mqtt_connect_failed:earlier"
    result = SimpleNamespace(
        operation="subscribe",
        topic="nodus/test/config/set",
        elapsed_ms=1000,
        errors=(
            "mqtt_subscribe_failed:"
            + "x" * 180
            + " mqtt_suback_stage=header:[Errno 116]",
        ),
    )
    close_errors = ()
    if action == "poison":
        result.operation = "publish"
        result.topic = "nodus/test/availability"
        result.errors = ("mqtt_publish_slow:availability",)
        close_errors = (
            "mqtt_close_failed:first",
            "mqtt_socket_close_failed:Socket not managed",
        )

    def close(*args):
        transport.mark_disconnected(reason="mqtt_close_requested")
        return SimpleNamespace(errors=close_errors)

    # Both runtime files rotate inside the isolated test directory.
    original_append = app.append_recovery_event

    def append(event, detail="", **kwargs):
        path = "_reboot.log" if kwargs.get("reboot_kind") else "_recovery.log"
        return original_append(event, detail, path=path, max_bytes=800, **kwargs)

    monkeypatch.setattr(app, "append_recovery_event", append)
    for name in ("_recovery.log", "_reboot.log"):
        (tmp_path / name).write_text("=== older ===\n" + "x" * 780 + "\n")
    monkeypatch.setattr(app, "close_mqtt_client", close)
    monkeypatch.setattr(
        app,
        "_mqtt_subscription_recovery_marker_is_set",
        lambda nvm=None: action == "hard",
    )
    monkeypatch.setattr(
        app, "_mark_mqtt_subscription_recovery_requested", lambda: action != "hard"
    )
    monkeypatch.setattr(
        app, "_recovery_hard_reset_marker_should_suppress", lambda *a: False
    )
    monkeypatch.setattr(app, "_prepare_soft_recovery_reboot", lambda **kw: None)
    monkeypatch.setattr(app, "_soft_reboot", lambda **kw: None)
    monkeypatch.setattr(app, "_hard_reboot", lambda **kw: None)
    network = SimpleNamespace(socket_pool=None, ssl_context=None)
    adapter = SimpleNamespace(broker="broker", active_broker="")
    monkeypatch.setattr(app, "reconnect_network_stack", lambda *a, **kw: network)
    monkeypatch.setattr(app, "build_mqtt_client_adapter", lambda *a, **kw: adapter)

    depth = {}

    def profile(frame, event, arg):
        if event != "call" or not frame.f_globals["__name__"].startswith(
            "cpynodus_ii."
        ):
            return
        count = 0
        logging = False
        leaf = frame.f_code.co_name
        while frame:
            module = frame.f_globals.get("__name__", "")
            if module.startswith("cpynodus_ii."):
                count += 1
            if module in (
                "cpynodus_ii.core.reboot_log",
                "cpynodus_ii.core.recovery_log",
            ):
                logging = True
            if frame.f_code.co_name == "_handle_mqtt_subscription_failure":
                if logging:
                    depth[leaf] = max(count, depth.get(leaf, 0))
                break
            frame = frame.f_back

    count = {"rebuild": 1, "station": 2, "soft": 3, "hard": 3, "poison": 1}[action]
    previous = sys.getprofile()
    sys.setprofile(profile)
    try:
        app._handle_mqtt_subscription_failure(
            failure_count=count,
            first_failure_at=10,
            station_reset_done=False,
            now_monotonic=100,
            runtime_config=RuntimeConfig(active_profile="sensorius"),
            mqtt_adapter=adapter,
            transport=transport,
            network_stack=network,
            sync_result=result,
            fs_writable=True,
            start_monotonic=0,
        )
    finally:
        sys.setprofile(previous)
    assert "commit_file" in depth
    assert max(depth.values()) <= (6 if action == "hard" else 5), depth
    event = parse_recovery_log("_recovery.log")[-1]
    fields = event["fields"]
    assert fields["op"] == result.operation and fields["topic"] == result.topic
    assert fields["attempt"] == str(count) and fields["elapsed_ms"] == "1000"
    assert (
        fields["gen"] == "1" and fields["first_error"] == transport.first_recovery_error
    )
    assert len(fields["boot"]) == 8 and int(fields["uptime_s"]) >= 0
    if action == "poison":
        assert "mqtt_publish_slow" in fields["error"]
        assert "Socket_not_managed" in fields["close"]
    else:
        assert "mqtt_suback_stage=header:[Errno_116]" in fields["error"]
        assert len(fields["error"]) <= 96
    if action in ("rebuild", "station"):
        assert event["event"] == "mqtt_rebuild"
        assert fields["action"] == (
            "station_reset" if action == "station" else "mqtt_rebuild"
        )
        assert fields["close"] == "ok"
    else:
        reboot = parse_reboot_log("_reboot.log")
        kind = "hard" if action in ("poison", "hard") else "soft"
        assert reboot["kind"] == kind and event["event"] == kind + "_reboot"
        assert reboot["reason"] == fields["reason"]
        assert reboot["fields"]["boot"] == fields["boot"]
        assert reboot["fields"]["error"] == fields["error"]
        assert "Traceback" not in (tmp_path / "_reboot.log").read_text()


def test_readonly_and_logging_failure_still_reset(monkeypatch):
    writes = []
    resets = []

    def fail_write(*a, **kw):
        writes.append(True)
        raise MemoryError

    monkeypatch.setattr(app, "append_recovery_event", fail_write)
    monkeypatch.setattr(app, "_hard_reboot", lambda **kw: resets.append(kw["reason"]))
    for writable in (False, True):
        app._perform_recovery_reboot(
            "mqtt_repeated_connect_failures",
            "hard",
            fs_writable=writable,
            start_monotonic=0,
        )
    assert len(resets) == 2 and writes == [True]
