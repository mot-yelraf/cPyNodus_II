"""Tests for bounded recovery-log append and trim behavior.

The cases verify compact record formatting, size bounds, and resilient file
handling for recovery diagnostics.
"""

from cpynodus_ii import __version__
from cpynodus_ii.core.recovery_log import append_recovery_event


def test_append_recovery_event_writes_header_and_detail(tmp_path):
    log_path = tmp_path / "_recovery.log"

    written = append_recovery_event(
        "phase_change",
        "previous=idle phase=mqtt wifi_ready=True mqtt_connected=False",
        path=str(log_path),
        device_id="soil-bd1234",
    )

    assert written is True
    content = log_path.read_text(encoding="utf-8")
    assert "=== recovery event: phase_change | ts=" in content
    assert " | version={} | device=soil-bd1234 ===".format(__version__) in content
    assert "previous=idle phase=mqtt wifi_ready=True mqtt_connected=False" in content


def test_append_recovery_event_trims_log_to_max_size(tmp_path):
    log_path = tmp_path / "_recovery.log"
    log_path.write_text(
        "=== old-entry ===\n"
        + ("x" * 300)
        + "\n"
        + "=== recent-entry ===\n"
        + ("y" * 300)
        + "\n",
        encoding="utf-8",
    )

    written = append_recovery_event(
        "mqtt_rebuild",
        "broker=homeassistant.local socket_pool=ready",
        path=str(log_path),
        device_id="co2-ph244",
        max_bytes=360,
    )

    assert written is True
    content = log_path.read_text(encoding="utf-8")
    assert len(content.encode("utf-8")) <= 360
    assert "=== recovery event: mqtt_rebuild | ts=" in content
    assert "broker=homeassistant.local socket_pool=ready" in content
    assert "=== old-entry ===" not in content


def test_boot_and_uptime_survive_wall_clock_changes(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from cpynodus_ii.core import reboot_log

    ticks = iter((115.9, 117.0))
    timestamps = iter(((2026, 12, 5, 10, 0, 0), (2000, 1, 1, 0, 0, 0)))
    monkeypatch.setattr(reboot_log, "_boot_id", None)
    monkeypatch.setattr(reboot_log, "_LOG_START", 100.0)
    monkeypatch.setattr(reboot_log.os, "urandom", lambda n: bytes.fromhex("ff123456"))
    monkeypatch.setattr(
        reboot_log,
        "time",
        SimpleNamespace(
            monotonic=lambda: next(ticks),
            localtime=lambda: next(timestamps),
        ),
    )
    path = tmp_path / "_recovery.log"
    for _ in range(2):
        assert append_recovery_event("mqtt_rebuild", path=str(path), device_id="node")
    text = path.read_text()
    assert "ts=unknown" in text
    assert "boot=ff123456 uptime_s=15" in text and "boot=ff123456 uptime_s=17" in text


def test_connect_failure_preserves_first_cause_and_cleanup_separately():
    from types import SimpleNamespace

    from cpynodus_ii.core.recovery_log import mqtt_failure_detail

    transport = SimpleNamespace(first_recovery_error="", recovery_connect_ms=817)
    transport.last_disconnect_reason = "mqtt_tcp_preflight_failed:[Errno 119]"
    assert "op=tcp_preflight" in mqtt_failure_detail(True, transport, 1)
    result = SimpleNamespace(
        errors=("mqtt_connect_failed:[Errno 12]", "close:Out of sockets")
    )
    detail = mqtt_failure_detail(True, transport, 2, result)
    assert "elapsed_ms=817 error=mqtt_connect_failed:[Errno_12]" in detail
    assert "close=close:Out_of_sockets" in detail
    assert "first_error=mqtt_tcp_preflight_failed:[Errno_119]" in detail
