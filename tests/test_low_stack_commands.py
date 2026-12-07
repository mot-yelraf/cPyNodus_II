"""Regression coverage for shallow MQTT mutation dispatch and persistence.

These tests guard the one-key pacing contract and ensure constrained-memory
failures remain correlated with MQTT acknowledgements and results.
"""

import json
import sys
from types import SimpleNamespace

import pytest

import cpynodus_ii.features.command_intake as command_intake
from cpynodus_ii.core.config import (
    DetectedSensor,
    NetworkConfig,
    RuntimeConfig,
    SensorCalibration,
    SwitchChannelConfig,
    SwitchConfig,
)
from cpynodus_ii.core.mqtt import MQTTTransport
from cpynodus_ii.features import scalar_persistence, toml_batch
from cpynodus_ii.features.steady_state import run_steady_state_iteration


def _config():
    return RuntimeConfig(
        network=NetworkConfig(hostname="co2-test"),
        sensor=DetectedSensor(
            family="i2c",
            active_config_file="sensor_i2c.toml",
            device="co2",
            sensor_id="co2-test",
            calibration_system=SensorCalibration(),
            calibration_device=SensorCalibration(),
        ),
        switch=SwitchConfig(
            present=True,
            device_id="switch-test",
            channel_count=1,
            channels=(
                SwitchChannelConfig(key="SWITCH_1", channel_id="S1-test", label="Fan"),
            ),
        ),
    )


def _service():
    handle = SimpleNamespace(value=False)
    channel = SimpleNamespace(
        key="SWITCH_1",
        channel_id="S1-test",
        phase="ready",
        control_handle=handle,
        enable_handle=SimpleNamespace(value=True),
        errors=(),
    )
    return SimpleNamespace(
        phase="ready", device_id="switch-test", channels=(channel,), errors=()
    )


def test_network_credentials_use_scalar_writer_and_never_heavy_handler(
    monkeypatch, tmp_path
):
    (tmp_path / "settings.toml").write_text(
        '[Network]\nSSID = "old"\nPASSWORD = "old"\nHOSTNAME = "co2-test"\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(
        command_intake,
        "_handlers",
        lambda: (_ for _ in ()).throw(AssertionError("heavy handler imported")),
    )
    config = _config()
    for message_id, key, value in (
        ("wifi-1", "SSID", "new-network"),
        ("wifi-2", "PASSWORD", "new-password"),
    ):
        transport = MQTTTransport("broker.local", 1883)
        transport.receive(
            "nodus/co2-test/config/set",
            '{{"message_id":"{}","payload":{{"updates":[{{"section":"Network",'
            '"key":"{}","value":"{}"}}]}}}}'.format(message_id, key, value),
        )
        results = command_intake.process_inbound_messages(
            transport, config, _service(), settings_root=tmp_path
        )
        assert results[0].phase == "published"
        assert transport.published_messages[1].payload["applied"] is True
        if key == "PASSWORD":
            patch_value = transport.published_messages[2].payload["updates"][0]["value"]
            assert patch_value.startswith("obf1:")
            assert value not in patch_value
    text = (tmp_path / "settings.toml").read_text(encoding="utf-8")
    assert 'SSID = "new-network"' in text
    assert 'PASSWORD = "obf1:' in text
    assert "new-password" not in text


def test_restart_required_pystack_is_failed_not_volatile_success(monkeypatch, tmp_path):
    (tmp_path / "settings.toml").write_text(
        '[Network]\nSSID = "old"\n', encoding="utf-8"
    )

    def raise_pystack(*args, **kwargs):
        raise RuntimeError("pystack exhausted")

    monkeypatch.setattr(scalar_persistence, "write_toml_scalar", raise_pystack)
    transport = MQTTTransport("broker.local", 1883)
    transport.receive(
        "nodus/co2-test/config/set",
        '{"message_id":"wifi-stack","payload":{"updates":['
        '{"section":"Network","key":"SSID","value":"new"}]}}',
    )
    result = command_intake.process_inbound_messages(
        transport, _config(), _service(), settings_root=tmp_path
    )[0]
    assert result.phase == "error"
    assert result.errors == ("config_persist_pystack",)
    assert result.persistence_mode == "failed"
    assert transport.published_messages[1].payload["applied"] is False


def test_live_config_pystack_remains_applied_and_volatile(monkeypatch, tmp_path):
    (tmp_path / "sensor_i2c.toml").write_text(
        '[Sensor]\nLOCATION = "old"\n', encoding="utf-8"
    )

    def raise_pystack(*args, **kwargs):
        raise RuntimeError("pystack exhausted")

    monkeypatch.setattr(scalar_persistence, "write_toml_scalar", raise_pystack)
    transport = MQTTTransport("broker.local", 1883)
    transport.receive(
        "nodus/co2-test/config/set",
        '{"message_id":"loc-stack","payload":{"updates":['
        '{"section":"Sensor","key":"LOCATION","value":"new"}]}}',
    )
    result = command_intake.process_inbound_messages(
        transport, _config(), _service(), settings_root=tmp_path
    )[0]
    assert result.phase == "published"
    assert result.persistence_mode == "volatile"
    assert result.runtime_config.sensor.location == "new"
    assert transport.published_messages[1].payload["applied"] is True


def test_multi_key_device_config_is_rejected_after_ack():
    transport = MQTTTransport("broker.local", 1883)
    transport.receive(
        "nodus/co2-test/config/set",
        '{"message_id":"multi","payload":{"updates":['
        '{"section":"Network","key":"SSID","value":"one"},'
        '{"section":"Network","key":"PASSWORD","value":"two"}]}}',
    )
    result = command_intake.process_inbound_messages(transport, _config(), _service())[
        0
    ]
    assert result.errors == ("single_update_required",)
    assert transport.published_messages[1].payload["applied"] is False


def test_onboarding_envelope_persists_supported_keys_and_finishes_session(tmp_path):
    settings = tmp_path / "settings.toml"
    settings.write_text('[Time]\nTZ_NAME = "UTC"\n')
    (tmp_path / "sensor_i2c.toml").write_text('[Sensor]\nDEVICE = "co2"\n')
    switch = tmp_path / "switch.toml"
    switch.write_text('[Switch]\nSWITCH_1_LAST_STATE = "OFF"\n')
    state = tmp_path / "onboarding_state.json"
    state.write_text('{"onboard_token":"pending"}')
    transport = MQTTTransport("broker.local", 1883)
    config = _config()
    message = json.dumps({
        "message_id": "full-config",
        "onboard_token": "pending",
        "payload": {"settings": {
            "Time": {"TZ": "America/Denver", "TZ_NAME": "MST", "TZ_OFFSET": -25200},
            "Network": {"PASSWORD": "fixture-password", "HUB_ONLY": "ignore"},
            "MQTT": {"BASE_TOPIC": "new-base"},
            "Calibration": {"Device": {"TEMP_OFFSET": 1.5}},
            "Switch": {"Switch": {
                "SWITCH_1_LABEL": "Vent", "SWITCH_1_LAST_STATE": "ON",
            }},
        }},
    })
    topic = "nodus/co2-test/config/set"
    transport.receive(topic, message)
    result = command_intake.process_inbound_messages(
        transport, config, _service(), settings_root=tmp_path
    )[0]

    assert result.persistence_mode == "persisted"
    assert result.ntp_resync_requested
    assert config.time.tz_offset == -25200
    assert config.sensor.calibration_device.temp_offset == 1.5
    assert config.switch.channels[0].label == "Vent"
    text = settings.read_text()
    assert 'TZ_NAME = "MST"' in text and 'PASSWORD = "obf1:' in text
    assert "fixture-password" not in text and "HUB_ONLY" not in text
    assert settings.with_suffix(".toml.bak").read_text() == '[Time]\nTZ_NAME = "UTC"\n'
    assert 'SWITCH_1_LAST_STATE = "OFF"' in switch.read_text()
    assert not state.exists()
    ack, reply = transport.published_messages
    assert ack.topic == "nodus/co2-test/config/ack"
    assert reply.topic == "nodus/co2-test/config/result"
    assert ack.payload["message_id"] == reply.payload["message_id"] == "full-config"
    assert reply.payload["applied"] and reply.payload["updated"] == 7


@pytest.mark.parametrize("pending, token", [("pending", "wrong"), (None, "pending")])
def test_onboarding_envelope_requires_matching_pending_token(tmp_path, pending, token):
    if pending:
        (tmp_path / "onboarding_state.json").write_text(
            json.dumps({"onboard_token": pending})
        )
    transport = MQTTTransport("broker.local", 1883)
    transport.receive(
        "nodus/co2-test/config/set",
        json.dumps({"message_id": "bad-token", "onboard_token": token,
                    "payload": {"settings": {"Time": {"TZ_NAME": "MST"}}}}),
    )
    result = command_intake.process_inbound_messages(
        transport, _config(), _service(), settings_root=tmp_path
    )[0]
    assert result.errors == ("onboard_token_invalid",)
    assert not transport.published_messages[0].payload["accepted"]
    assert transport.published_messages[1].payload["message_id"] == "bad-token"


@pytest.mark.parametrize("failed_stage", ["handler", "persist"])
def test_failed_onboarding_can_retry_same_message_id(
    tmp_path, monkeypatch, failed_stage
):
    settings = tmp_path / "settings.toml"
    settings.write_text('[Time]\nTZ_NAME = "UTC"\n')
    state = tmp_path / "onboarding_state.json"
    state.write_text('{"onboard_token":"pending"}')
    transport = MQTTTransport("broker.local", 1883)
    config = _config()
    topic = "nodus/co2-test/config/set"
    message = (
        '{"message_id":"retry","onboard_token":"pending",'
        '"payload":{"settings":{"Time":{"TZ_NAME":"MDT","TZ_OFFSET":-21600}}}}'
    )

    def raise_pystack(*args):
        raise RuntimeError("pystack exhausted")

    transport.receive(topic, message)
    with monkeypatch.context() as patch:
        if failed_stage == "handler":
            patch.setattr(command_intake, "_load_device_config_handler", raise_pystack)
        else:
            patch.setattr(toml_batch, "write_toml_batch", raise_pystack)
        failed = run_steady_state_iteration(
            transport, config, _service(), None, now_monotonic=1, settings_root=tmp_path
        )
    expected_error = "config_{}_pystack".format(failed_stage)
    assert failed.command_results[0].errors == (expected_error,)
    assert not transport.published_messages[-1].payload["applied"]
    assert transport.published_messages[-1].payload["message_id"] == "retry"
    assert failed.state.handled_message_ids == ()
    assert state.exists()
    assert config.time.tz_offset == -25200
    assert settings.read_text() == '[Time]\nTZ_NAME = "UTC"\n'

    transport.receive(topic, message)
    succeeded = run_steady_state_iteration(
        transport, config, _service(), None, state=failed.state,
        now_monotonic=2, settings_root=tmp_path,
    )
    assert succeeded.state.handled_message_ids == ("retry",)
    assert succeeded.command_results[0].persistence_mode == "persisted"
    assert config.time.tz_offset == -21600
    assert not state.exists()

    transport.receive(topic, message)
    repeated = run_steady_state_iteration(
        transport, config, _service(), None, state=succeeded.state,
        now_monotonic=3, settings_root=tmp_path,
    )
    assert repeated.command_results[0].duplicate
    assert transport.published_messages[-1].payload["updated"] == 0


def test_calibration_apply_and_status_never_use_heavy_handler(monkeypatch, tmp_path):
    (tmp_path / "sensor_i2c.toml").write_text(
        "[Calibration.Device]\nTEMP_OFFSET = 0.0\n", encoding="utf-8"
    )
    monkeypatch.setattr(
        command_intake,
        "_handlers",
        lambda: (_ for _ in ()).throw(AssertionError("heavy handler imported")),
    )
    config = _config()
    for payload in (
        '{"message_id":"cal-1","action":"apply","payload":{"offsets":['
        '{"key":"Calibration.Device.TEMP_OFFSET","value":1.5}]}}',
        '{"message_id":"cal-2","action":"status"}',
    ):
        transport = MQTTTransport("broker.local", 1883)
        transport.receive("nodus/co2-test/calibration/set", payload)
        result = command_intake.process_inbound_messages(
            transport, config, _service(), settings_root=tmp_path
        )[0]
        assert result.phase == "published"


def test_switch_pystack_is_correlated_failure(monkeypatch):
    def raise_pystack(*args, **kwargs):
        raise RuntimeError("pystack exhausted")

    monkeypatch.setattr(command_intake, "_apply_switch_state", raise_pystack)
    transport = MQTTTransport("broker.local", 1883)
    result = command_intake.process_switch_command_message(
        transport,
        _config(),
        _service(),
        topic="nodus/S1-test/config/set",
        payload_text='{"message_id":"switch-stack","payload":{"state":"ON"}}',
    )
    assert result.errors == ("switch_command_pystack",)
    assert transport.published_messages[1].payload["applied"] is False


def test_scalar_mqtt_update_stays_within_six_firmware_frames(tmp_path):
    """Keep durable commit within the shallow inbound command stack budget."""
    (tmp_path / "settings.toml").write_text('[Network]\nSSID = "old"\n')
    transport = MQTTTransport("broker.local", 1883)
    transport.receive(
        "nodus/co2-test/config/set",
        '{"message_id":"depth","payload":{"updates":['
        '{"section":"Network","key":"SSID","value":"new"}]}}',
    )
    depths = []

    def profile(frame, event, arg):
        if event != "call" or "/cpynodus_ii/" not in frame.f_code.co_filename:
            return
        depth = 0
        while frame is not None:
            if "/cpynodus_ii/" in frame.f_code.co_filename:
                depth += 1
            frame = frame.f_back
        depths.append(depth)

    previous = sys.getprofile()
    sys.setprofile(profile)
    try:
        result = command_intake.process_inbound_messages(
            transport, _config(), _service(), settings_root=tmp_path
        )[0]
    finally:
        sys.setprofile(previous)
    assert result.phase == "published"
    assert result.persistence_mode == "persisted"
    assert max(depths) <= 6
