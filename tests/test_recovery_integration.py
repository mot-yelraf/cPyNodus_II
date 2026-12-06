"""Exercise the firmware entrypoint and recovery decisions on the host.

Run the application loop with an isolated settings directory, synthetic station
network and controlled clock. No device, broker or physical relay is required.
"""

import asyncio
import builtins
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from cpynodus_ii import app
from cpynodus_ii.core.config import NetworkConfig, RuntimeConfig
from cpynodus_ii.core.mqtt import MQTTTransport
from cpynodus_ii.core.mqtt_client import MQTTClientAdapter, MQTTClientSyncResult
from cpynodus_ii.core.network import NetworkStack
from cpynodus_ii.features import steady_state, web_runtime
from cpynodus_ii.ota import http
from cpynodus_ii.ota.state import FwUpdateState, load_ota_state, save_ota_state
from scripts.nodus_log_analyze import parse_reboot_log


class _StopLoop(BaseException):
    pass


@pytest.mark.parametrize("phase", ["applying", "boot_pending"])
def test_entrypoint_restores_then_reloads_before_importing_app(
    tmp_path, monkeypatch, phase
):
    source = Path(app.__file__).parents[1].joinpath("code.py").read_text()
    monkeypatch.chdir(tmp_path)
    save_ota_state(FwUpdateState(phase=phase), "_ota/state.json")
    events = []

    def reload():
        events.append("reload")
        raise _StopLoop

    def intercept(name, *args, **kwargs):
        if name == "cpynodus_ii.app":
            pytest.fail("imported application before restored interpreter reloaded")
        return original_import(name, *args, **kwargs)

    original_import = builtins.__import__
    monkeypatch.setattr(
        http, "recover_interrupted_ota_apply", lambda root: events.append(root)
    )
    monkeypatch.setitem(sys.modules, "supervisor", SimpleNamespace(reload=reload))
    implementation = dict(vars(sys.implementation), name="circuitpython")
    monkeypatch.setattr(sys, "implementation", SimpleNamespace(**implementation))
    monkeypatch.setattr(builtins, "__import__", intercept)
    with pytest.raises(_StopLoop):
        exec(compile(source, "code.py", "exec"), {})
    assert events == [".", "reload"]


@pytest.fixture
def start_app(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "settings.toml").touch()
    clock = [100.0]

    def setup(
        profile, *, writable=True, fallback=False, on_tick=None, step=None, limit=20
    ):
        config = RuntimeConfig(
            active_profile=profile,
            network=NetworkConfig(ssid="station", password="pw", hostname="node"),
        )
        settings = app.Settings.from_runtime_config(config)
        monkeypatch.setattr(
            app, "_load_settings_for_startup", lambda root: (settings, writable, False)
        )

        def network(config, **kwargs):
            phase = "ap" if config.ap_mode else ("error" if fallback else "ready")
            return NetworkStack(
                phase,
                phase,
                "station",
                "node",
                "" if phase == "error" else "192.0.2.1",
                object(),
            )

        async def sleep(seconds):
            clock[0] += seconds if step is None else step
            if on_tick:
                on_tick(clock[0])
            if clock[0] > 100 + limit:
                pytest.fail("application loop did not reach expected checkpoint")

        monkeypatch.setattr(app, "build_network_stack", network)
        monkeypatch.setattr(
            app,
            "time",
            SimpleNamespace(monotonic=lambda: clock[0], time=lambda: 1700000000),
        )
        monkeypatch.setattr(app, "asyncio", SimpleNamespace(sleep=sleep))
        return clock

    return setup


@pytest.mark.parametrize(
    "fallback,listener,expected",
    [
        (False, "ready", "applied"),
        (True, "ready", "boot_pending"),
        (False, "error", "boot_pending"),
    ],
)
def test_web_ota_health_requires_prior_station_and_listener(
    start_app, monkeypatch, fallback, listener, expected
):
    def stop(now):
        raise _StopLoop

    start_app("nodusweb", fallback=fallback, on_tick=stop)
    save_ota_state(
        FwUpdateState(prior_profile="nodusweb", phase="boot_pending"), "_ota/state.json"
    )

    def start(self):
        self.phase = listener
        return self

    monkeypatch.setattr(web_runtime.WebRuntimeController, "start", start)
    monkeypatch.setattr(web_runtime.WebRuntimeController, "poll", lambda self: self)
    with pytest.raises(_StopLoop):
        asyncio.run(
            app.main(
                ota_first_boot_armed=True,
                startup_plan_override=lambda plan: replace(plan, ntp_enabled=False),
            )
        )
    assert load_ota_state("_ota/state.json").phase == expected


@pytest.mark.parametrize(
    "confirm, log_mode",
    [(True, "writable"), (True, "readonly"), (True, "error"), (False, "writable")],
)
def test_app_restart_waits_for_result_or_cancels(
    start_app, monkeypatch, confirm, log_mode
):
    clock = start_app("sensorius", writable=log_mode != "readonly")
    transport = MQTTTransport()
    transport.mark_connected()
    transport.publish("earlier/status", "up")
    transport.receive(
        "nodus/node/config/set", '{"message_id":"test-rst","payload":{},"restart":true}'
    )
    sent = []
    reset = []
    log_attempts = []
    reboot_log = Path("_reboot.log")
    append = app.append_recovery_event

    def append_event(event, detail="", **kwargs):
        if kwargs.get("reboot_kind"):
            log_attempts.append(clock[0])
            assert not reset
            if log_mode == "error":
                raise MemoryError
            return append(event, detail, path=str(reboot_log), **kwargs)
        return True

    monkeypatch.setattr(app, "append_recovery_event", append_event)

    class Socket:
        def __init__(self):
            self.incoming = bytearray(b"\x40\x02\x00\x01" if confirm else b"")

        def send(self, data):
            sent.append((bytes(data), clock[0]))
            return len(data)

        def recv(self, n):
            part = bytes(self.incoming[:n])
            del self.incoming[:n]
            return part

    client = SimpleNamespace(_sock=Socket())
    adapter = MQTTClientAdapter(
        "ready", "test", "broker", 1883, active_broker="192.0.2.10", client=client
    )
    monkeypatch.setattr(
        app, "_refresh_broker_ip_for_mqtt", lambda config, *a, **kw: (config, False)
    )
    monkeypatch.setattr(app, "_build_mqtt_transport", lambda config: transport)
    monkeypatch.setattr(app, "build_mqtt_client_adapter", lambda *a, **kw: adapter)
    monkeypatch.setattr(app, "_condition_startup_mqtt_socket", lambda *a, **kw: adapter)
    monkeypatch.setattr(
        app, "poll_mqtt_client", lambda a, t: MQTTClientSyncResult("polled", a)
    )
    operational = steady_state.SteadyState(
        connection_generation=transport.connection_generation,
        switch_meta_generation=transport.connection_generation,
        last_availability_publish_at=clock[0],
        last_sensor_publish_at=clock[0],
    )
    monkeypatch.setattr(
        steady_state, "SteadyState", lambda **kw: replace(operational, **kw)
    )
    monkeypatch.setattr(
        app, "_hard_reboot", lambda reason, **kw: reset.append((reason, clock[0]))
    )

    def log(component, message, **kw):
        if "mqtt restart canceled" in message:
            assert "test-rst" in message
            raise _StopLoop

    monkeypatch.setattr(app, "_print_log", log)
    run = app.main(startup_plan_override=lambda plan: replace(plan, ntp_enabled=False))
    if confirm:
        asyncio.run(run)
        assert [reason for reason, now in reset] == ["mqtt:restart"]
    else:
        with pytest.raises(_StopLoop):
            asyncio.run(run)
        assert not reset
    times = [
        next(t for data, t in sent if topic in data)
        for topic in (b"earlier/status", b"node/config/ack", b"node/config/result")
    ]
    assert times[0] < times[1] < times[2]
    if confirm:
        assert reset[0][1] - times[2] >= 2
    if confirm and log_mode != "readonly":
        assert len(log_attempts) == 1 and log_attempts[0] - times[2] >= 2
    else:
        assert not log_attempts
    if confirm and log_mode == "writable":
        reboot = parse_reboot_log(reboot_log)
        assert reboot["kind"] == "hard" and reboot["reason"] == "mqtt:restart"
        assert reboot["fields"]["message_id"] == "test-rst"
        assert reboot["fields"]["requested"] == "soft"
        assert reboot["fields"]["broker"] == "192.0.2.10"
    else:
        assert not reboot_log.exists()


def test_web_missing_sensor_uses_bounded_reinitialization(start_app, monkeypatch):
    start_app("nodusweb", step=60, limit=1500)
    sample = SimpleNamespace(phase="error", metrics={}, errors=("sensor_not_found",))
    service = SimpleNamespace(phase="error", errors=sample.errors)
    monkeypatch.setattr(
        app,
        "_build_sensor_stack",
        lambda config: (None, None, service, sample, service),
    )
    monkeypatch.setattr(app, "read_sensor_snapshot", lambda sensor, config: sample)
    attempts = []

    def reinit(*args):
        attempts.append("reinit")
        return service, service, sample

    def reboot(reason, kind, **kw):
        attempts.append((reason, kind))
        raise _StopLoop

    monkeypatch.setattr(app, "_restart_sensor_stack", reinit)
    monkeypatch.setattr(app, "_perform_recovery_reboot", reboot)
    with pytest.raises(_StopLoop):
        asyncio.run(
            app.main(
                startup_plan_override=lambda plan: replace(plan, ntp_enabled=False)
            )
        )
    assert attempts == ["reinit", "reinit", ("sensor_not_found", "hard")]
