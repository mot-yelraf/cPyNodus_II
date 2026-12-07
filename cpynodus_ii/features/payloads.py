"""Build normalized payloads for MQTT publication and web consumption.

The payload helpers keep topic-specific formatting, discovery metadata, and
state serialization in one place so publish paths remain consistent across the
runtime.
"""

from time import time

from cpynodus_ii.core.obfuscation import encode_password
from cpynodus_ii.features.topics import mqtt_base_topic, mqtt_topic  # noqa: F401


def _slugify(value):
    text = str(value or "").strip().lower()
    out = []
    previous_underscore = False
    for char in text:
        code = ord(char)
        if (48 <= code <= 57) or (97 <= code <= 122) or char == "_":
            out.append(char)
            previous_underscore = char == "_"
            continue
        if not previous_underscore:
            out.append("_")
            previous_underscore = True
    return "".join(out).strip("_") or "field"


def _short_hash(value):
    accumulator = 2166136261
    for byte in str(value or "").encode("utf-8", "ignore"):
        accumulator ^= byte
        accumulator = (accumulator * 16777619) & 0xFFFFFFFF
    return "{:08x}".format(accumulator)[:6]


def _ha_device_block(runtime_config):
    sensor = runtime_config.sensor
    switch = runtime_config.switch
    device_id = _slugify(
        sensor.sensor_id
        or switch.device_id
        or runtime_config.network.hostname
        or "nodus"
    )
    name = (
        sensor.sensor_id
        or switch.device_id
        or runtime_config.network.hostname
        or "Nodus"
    )
    location = sensor.location or switch.location
    device = {
        "identifiers": [device_id],
        "name": "{} {}".format(name, location).strip() if location else name,
        "manufacturer": "Nodus",
        "model": sensor.device or "switch" if switch.present else "",
    }
    if not device["model"]:
        device.pop("model")
    return device


def _ha_state_base_topic(runtime_config, entity_id):
    return mqtt_topic(runtime_config, entity_id)


def build_sensor_data_payload(runtime_config, sensor_snapshot):
    """Build a compact sensor data payload from an enriched sensor snapshot."""
    sensor = runtime_config.sensor
    return {
        "schema": "nodus-sensor-data/v1",
        "sensor_id": sensor.sensor_id,
        "device": sensor.device,
        "location": sensor.location,
        "values": dict(sensor_snapshot.metrics or {}),
        "timestamp": int(time()),
    }


def build_sensor_availability_payload(runtime_config, *, online):
    """Build the canonical online or offline sensor availability payload."""
    sensor = runtime_config.sensor
    return {
        "schema": "nodus-availability/v1",
        "sensor_id": sensor.sensor_id,
        "status": "online" if online else "offline",
        "timestamp": int(time()),
    }


def build_switch_state_payload(runtime_config, switch_state_snapshot):
    """Build per-channel switch state payloads keyed by switch channel key."""
    payloads = {}
    for channel in runtime_config.switch.channels:
        snapshot = switch_state_snapshot.get(channel.key, {})
        state = snapshot.get("state")
        if state is None:
            state = bool(channel.last_state)
        payloads[channel.key] = {
            "schema": "nodus-switch-state/v1",
            "device_id": runtime_config.switch.device_id,
            "channel_id": channel.channel_id,
            "label": channel.label,
            "state": "ON" if state else "OFF",
            "timestamp": int(time()),
        }
    return payloads


def build_switch_event_payload(runtime_config, channel, state, *, message_id=""):
    """Build a non-retained switch event payload for accepted state changes."""
    return {
        "schema": "nodus-switch-event/v1",
        "device_id": runtime_config.switch.device_id,
        "channel_id": channel.channel_id,
        "label": channel.label,
        "state": "ON" if state else "OFF",
        "message_id": str(message_id or ""),
        "timestamp": int(time()),
    }


def build_switch_meta_payload(
    runtime_config, switch_state_snapshot=None, *, settings_root=None
):
    """Build retained switch channel metadata for the split meta contract."""
    switch = runtime_config.switch
    device_id = (
        runtime_config.sensor.sensor_id
        or switch.device_id
        or runtime_config.network.hostname
    )
    state_snapshot = switch_state_snapshot or {}
    channels = []
    for index, channel in enumerate(switch.channels, start=1):
        snapshot = state_snapshot.get(channel.key, {})
        state = snapshot.get("state")
        if state is None:
            state = bool(channel.last_state)
        channels.append(
            {
                "index": index,
                "label": channel.label,
                "channel_id": channel.channel_id,
                "pin": channel.control_pin,
                "enable_pin": channel.enable_pin,
                "override_script": bool(channel.override_script),
                "state": bool(state),
                "event_topic": mqtt_topic(runtime_config, channel.channel_id, "event"),
                "state_topic": mqtt_topic(runtime_config, channel.channel_id, "state"),
                "set_topic": mqtt_topic(
                    runtime_config, channel.channel_id, "config", "set"
                ),
                "ack_topic": mqtt_topic(
                    runtime_config, channel.channel_id, "config", "ack"
                ),
                "result_topic": mqtt_topic(
                    runtime_config, channel.channel_id, "config", "result"
                ),
                "availability_topic": mqtt_topic(
                    runtime_config, channel.channel_id, "availability"
                ),
            }
        )
    payload = {
        "schema": "nodus-meta-switch/v1",
        "device_id": device_id,
        "switch_device_id": switch.device_id,
        "location": switch.location,
        "channel_count": len(switch.channels),
        "channels": channels,
        "timestamp": int(time()),
    }
    if settings_root is not None:
        from cpynodus_ii.features.metadata_snapshot import apply_saved_switch

        apply_saved_switch(payload, switch, settings_root)
    return payload


def build_device_heartbeat_payload(runtime_config, *, online):
    """Build the compact heartbeat payload for device liveness."""
    device_id = (
        runtime_config.sensor.sensor_id
        or runtime_config.switch.device_id
        or runtime_config.network.hostname
    )
    return {
        "schema": "nodus-heartbeat/v1",
        "device_id": device_id,
        "status": "online" if online else "offline",
        "timestamp": int(time()),
    }


def build_runtime_meta_payload(
    runtime_config,
    *,
    version,
    active_broker="",
    ip_address="",
    include_switch_channels=False,
    settings_root=None,
):
    """Build the retained runtime metadata payload."""
    sensor = runtime_config.sensor
    switch = runtime_config.switch
    device_id = sensor.sensor_id or switch.device_id or runtime_config.network.hostname
    location = sensor.location or switch.location
    members = [
        member
        for member in [sensor.sensor_id]
        + [channel.channel_id for channel in switch.channels]
        if member
    ]
    mqtt_payload = {
        "broker": runtime_config.mqtt.broker,
        "broker_ip": runtime_config.mqtt.broker_ip,
        "active_broker": str(
            active_broker or runtime_config.mqtt.preferred_host or ""
        ),
        "port": runtime_config.mqtt.port,
        "use_tls": bool(runtime_config.mqtt.use_tls),
        "base_topic": runtime_config.mqtt.base_topic,
    }
    if runtime_config.mqtt.username:
        mqtt_payload["username"] = runtime_config.mqtt.username
    if runtime_config.mqtt.password:
        mqtt_payload["password"] = _obfuscated_password(
            runtime_config.mqtt.password, runtime_config
        )

    payload = {
        "schema": "nodus-meta/v1",
        "device_id": device_id,
        "hostname": runtime_config.network.hostname,
        "serial": sensor.serial_number or switch.serial_number,
        "type": "nodus",
        "mcu": _mcu_board_type(),
        "version": version,
        "capabilities": {
            "sensor": sensor.present,
            "switch": switch.present,
            "fwupdate": True,
            "log_transfer": True,
            "halt": True,
        },
        "status": {
            "heartbeat_topic": mqtt_topic(
                runtime_config, device_id, "status", "heartbeat"
            ),
        },
        "network": {
            "ssid": runtime_config.network.ssid,
            "password": _obfuscated_password(
                runtime_config.network.password, runtime_config
            ),
            "ipv4addr": str(ip_address or "").strip(),
        },
        "profile": {
            "active_profile": runtime_config.active_profile,
        },
        "mqtt": mqtt_payload,
        "fwupdate": {
            "schema": "nodus-fwupdate/v2",
            "transport": "http",
            "prepare_topic": mqtt_topic(runtime_config, device_id, "fwupdate"),
            "ack_topic": mqtt_topic(runtime_config, device_id, "fwupdate", "ack"),
            "result_topic": mqtt_topic(
                runtime_config, device_id, "fwupdate", "result"
            ),
        },
        "location_group": {
            "location": location,
            "members": members,
        },
        "timestamp": int(time()),
    }
    # Sensorius can read the top-level hostname on the constrained Pico 2 W.
    if payload["mcu"] != "pico2w":
        payload["network"]["hostname"] = runtime_config.network.hostname

    if sensor.present:
        sensor_payload = {
            "sensor_id": sensor.sensor_id,
            "device": sensor.device,
            "config_file": sensor.active_config_file,
            "location": sensor.location,
            "data_topic": mqtt_topic(runtime_config, sensor.sensor_id, "data"),
            "event_topic": mqtt_topic(runtime_config, sensor.sensor_id, "event"),
            "availability_topic": mqtt_topic(
                runtime_config, sensor.sensor_id, "availability"
            ),
        }
        hardware = str(getattr(sensor, "hardware", "") or "").strip()
        if hardware:
            sensor_payload["hardware"] = hardware
        payload["sensor"] = sensor_payload

    if switch.present:
        channels = []
        if include_switch_channels:
            for index, channel in enumerate(switch.channels, start=1):
                channels.append(
                    {
                        "index": index,
                        "label": channel.label,
                        "channel_id": channel.channel_id,
                        "enable_pin": channel.enable_pin,
                        "pin": channel.control_pin,
                        "override_script": bool(channel.override_script),
                        "state": bool(channel.last_state),
                        "event_topic": mqtt_topic(
                            runtime_config, channel.channel_id, "event"
                        ),
                        "state_topic": mqtt_topic(
                            runtime_config, channel.channel_id, "state"
                        ),
                        "set_topic": mqtt_topic(
                            runtime_config, channel.channel_id, "config", "set"
                        ),
                        "result_topic": mqtt_topic(
                            runtime_config, channel.channel_id, "config", "result"
                        ),
                        "availability_topic": mqtt_topic(
                            runtime_config, channel.channel_id, "availability"
                        ),
                    }
                )
        payload["switch"] = {
            "device_id": switch.device_id,
            "channel_count": len(switch.channels),
            "meta_topic": mqtt_topic(runtime_config, device_id, "meta", "switch"),
        }
        if include_switch_channels:
            payload["switch"]["channels"] = channels

    from cpynodus_ii.features.metadata_snapshot import add_configuration_snapshot

    payload["config_topic"] = mqtt_topic(runtime_config, device_id, "meta", "config")
    add_configuration_snapshot(payload, runtime_config, settings_root, compact=True)
    return payload


def build_configuration_meta_payload(runtime_config, *, settings_root=None):
    """Build the retained saved-configuration companion to compact metadata."""
    from cpynodus_ii.features.metadata_snapshot import add_configuration_snapshot

    sensor = runtime_config.sensor
    payload = {
        "schema": "nodus-meta-config/v1",
        "device_id": (
            sensor.sensor_id or runtime_config.switch.device_id
            or runtime_config.network.hostname
        ),
        "timestamp": int(time()),
    }
    if sensor.present:
        payload["sensor"] = {
            "sensor_id": sensor.sensor_id,
            "device": sensor.device,
            "config_file": sensor.active_config_file,
            "display_metrics": _display_metrics_for_meta(sensor),
            "display_styles": _display_styles_for_meta(sensor),
        }
    add_configuration_snapshot(payload, runtime_config, settings_root)
    return payload


def _display_metrics_for_meta(sensor):
    metrics = tuple(getattr(getattr(sensor, "display", None), "metrics", ()) or ())
    return [
        str(metric or "").strip() for metric in metrics if str(metric or "").strip()
    ]


def _display_styles_for_meta(sensor):
    styles = tuple(getattr(getattr(sensor, "display", None), "styles", ()) or ())
    return [str(style or "").strip() for style in styles if str(style or "").strip()]


def _obfuscated_password(password, runtime_config):
    return encode_password(
        str(password or ""),
        hostname=getattr(getattr(runtime_config, "network", None), "hostname", ""),
    )


def _mcu_board_type():
    try:
        from cpynodus_ii.core.board_profile import selected_board_profile

        return str(getattr(selected_board_profile(), "key", "") or "pico2w")
    except Exception:
        return "pico2w"


def build_onboarding_hello_payload(runtime_config, onboarding_state, *, version):
    """Build the MQTT onboarding hello payload when bootstrap state exists."""
    state = onboarding_state if isinstance(onboarding_state, dict) else {}
    onboard_token = str(state.get("onboard_token", "") or "").strip()
    if not onboard_token:
        return None

    sensor = runtime_config.sensor
    switch = runtime_config.switch
    device_id = sensor.sensor_id or switch.device_id or runtime_config.network.hostname
    serial_number = sensor.serial_number or switch.serial_number
    sensor_payload = {"present": bool(sensor.present)}
    if sensor.present:
        sensor_payload["device"] = sensor.device
        hardware = str(getattr(sensor, "hardware", "") or "").strip()
        if hardware:
            sensor_payload["hardware"] = hardware

    return {
        "onboard_token": onboard_token,
        "device_id": device_id,
        "hostname": runtime_config.network.hostname,
        "serial": serial_number,
        "type": "nodus",
        "mcu": _mcu_board_type(),
        "version": version,
        "capabilities": {
            "sensor": bool(sensor.present),
            "switch": bool(switch.present),
        },
        "sensor": sensor_payload,
    }


def build_homeassistant_discovery_plan(
    runtime_config,
    *,
    sensor_snapshot=None,
    retain=True,
    previous_topics=None,
):
    """Build HA discovery messages plus stale retained-topic cleanup."""
    if (
        str(getattr(runtime_config, "active_profile", "") or "").strip().lower()
        != "homeassistant"
    ):
        return ()

    discovery_prefix = str(
        getattr(runtime_config.homeassistant, "discovery_prefix", "") or "homeassistant"
    ).strip()
    if not discovery_prefix:
        discovery_prefix = "homeassistant"
    device = _ha_device_block(runtime_config)
    base_id = device["identifiers"][0]
    messages = []
    published_topics = set()

    metrics = ()
    if sensor_snapshot is not None and getattr(sensor_snapshot, "phase", "") == "ready":
        metric_map = getattr(sensor_snapshot, "metrics", {}) or {}
        metrics = tuple(metric_map.keys())
    metadata_map = {
        "Air Quality": ("AQI", "", "measurement"),
        "Ambient VPD": ("kPa", "pressure", "measurement"),
        "Auto Light": ("lx", "illuminance", "measurement"),
        "Baro-Pressure": ("hPa", "atmospheric_pressure", "measurement"),
        "CO2": ("ppm", "carbon_dioxide", "measurement"),
        "Dew Point": ("\u00b0C", "temperature", "measurement"),
        "Dew Point Deficit": ("\u00b0C", "temperature_delta", "measurement"),
        "DewVPD Risk": ("%", "", "measurement"),
        "Estimated PPFD": ("\u00b5mol/m\u00b2/s", "", "measurement"),
        "Gas": ("\u03a9", "", "measurement"),
        "Humidity": ("g/m\u00b3", "absolute_humidity", "measurement"),
        "Light Intensity": ("lx", "illuminance", "measurement"),
        "Plant Baro-Pressure": ("hPa", "atmospheric_pressure", "measurement"),
        "Plant Dew Point": ("\u00b0C", "temperature", "measurement"),
        "Plant Dew Point Deficit": (
            "\u00b0C",
            "temperature_delta",
            "measurement",
        ),
        "Plant DewVPD Risk": ("%", "", "measurement"),
        "Plant Humidity": ("g/m\u00b3", "absolute_humidity", "measurement"),
        "Plant Rel-Humidity": ("%", "humidity", "measurement"),
        "Plant Temperature": ("\u00b0C", "temperature", "measurement"),
        "Plant VPD": ("kPa", "pressure", "measurement"),
        "PPFD": ("\u00b5mol/m\u00b2/s", "", "measurement"),
        "Pressure": ("Pa", "pressure", "measurement"),
        "Rel-Humidity": ("%", "humidity", "measurement"),
        "Soil EC": ("mS/cm", "", "measurement"),
        "Soil Fertility Index": ("%", "", "measurement"),
        "Soil Moisture": ("%", "moisture", "measurement"),
        "Soil Moisture Deficit": ("%", "", "measurement"),
        "Soil Nitrogen": ("mg/kg", "", "measurement"),
        "Soil Phosphorus": ("mg/kg", "", "measurement"),
        "Soil Potassium": ("mg/kg", "", "measurement"),
        "Soil Stress Index": ("%", "", "measurement"),
        "Soil Temperature": ("\u00b0C", "temperature", "measurement"),
        "Soil pH": ("pH", "ph", "measurement"),
        "Temperature": ("\u00b0C", "temperature", "measurement"),
        "Visible Light Intensity": ("mol/m\u00b2/day", "", "measurement"),
    }
    used_object_ids = set()
    if runtime_config.sensor.present:
        sensor_id = runtime_config.sensor.sensor_id
        sensor_data_topic = mqtt_topic(runtime_config, sensor_id, "data")
        availability_topic = mqtt_topic(runtime_config, sensor_id, "availability")
        for metric in metrics:
            metric_text = str(metric or "").strip()
            if not metric_text:
                continue
            object_id = _slugify(metric_text)
            if object_id in used_object_ids:
                object_id = "{}_{}".format(object_id, _short_hash(metric_text))
            used_object_ids.add(object_id)
            topic = "{}/sensor/{}/{}/config".format(
                discovery_prefix, base_id, object_id
            )
            payload = {
                "name": "{} {}".format(base_id, metric_text),
                "unique_id": "{}_{}".format(base_id, object_id),
                "state_topic": sensor_data_topic,
                "value_template": "{{{{ value_json['values'].get('{}', '') }}}}".format(
                    metric_text
                ),
                "availability_topic": availability_topic,
                "availability_template": "{{ value_json['status'] }}",
                "payload_available": "online",
                "payload_not_available": "offline",
                "device": device,
            }
            unit, device_class, state_class = _ha_metric_metadata(
                metric_text, metadata_map
            )
            if unit:
                payload["unit_of_measurement"] = unit
            if device_class:
                payload["device_class"] = device_class
            if state_class:
                payload["state_class"] = state_class
            messages.append((topic, payload, bool(retain), False))
            published_topics.add(topic)

    if runtime_config.switch.present:
        for channel in runtime_config.switch.channels:
            channel_id = str(channel.channel_id or "").strip()
            if not channel_id:
                continue
            object_id = _slugify(channel_id)
            topic = "{}/switch/{}/{}/config".format(
                discovery_prefix, base_id, object_id
            )
            payload = {
                "name": "{} {}".format(base_id, channel.label or channel_id),
                "unique_id": "{}_{}".format(base_id, object_id),
                "state_topic": mqtt_topic(runtime_config, channel_id, "state"),
                "command_topic": mqtt_topic(
                    runtime_config, channel_id, "config", "set"
                ),
                "payload_on": "ON",
                "payload_off": "OFF",
                "state_on": "ON",
                "state_off": "OFF",
                "availability_topic": mqtt_topic(
                    runtime_config, channel_id, "availability"
                ),
                "availability_template": "{{ value_json['status'] }}",
                "payload_available": "online",
                "payload_not_available": "offline",
                "device": device,
            }
            messages.append((topic, payload, bool(retain), False))
            published_topics.add(topic)

    previous_topics = set(previous_topics or ())
    if retain:
        stale_topics = previous_topics - published_topics
        for topic in stale_topics:
            messages.append((topic, "", True, True))
    return tuple(messages)


def _ha_metric_metadata(metric_text, metadata_map):
    metadata = metadata_map.get(metric_text)
    if metadata is not None:
        return metadata
    for suffix, candidate in metadata_map.items():
        if suffix.startswith("Soil ") and str(metric_text or "").endswith(
            " {}".format(suffix)
        ):
            return candidate
    return ("", "", "")


def build_config_ack_payload(message_id, *, accepted=True, duplicate=False):
    """Build a compact configuration-command acknowledgement payload."""
    return {
        "message_id": str(message_id or ""),
        "accepted": bool(accepted),
        "duplicate": bool(duplicate),
    }


def build_config_result_payload(
    message_id,
    *,
    applied,
    updated=0,
    error="",
    duplicate=False,
    restart=False,
    restart_mode="",
):
    """Build the result payload for an applied configuration command."""
    payload = {
        "message_id": str(message_id or ""),
        "applied": bool(applied),
        "updated": int(updated or 0),
        "duplicate": bool(duplicate),
        "error": str(error or ""),
    }
    if restart:
        payload["restart"] = True
        payload["restart_mode"] = str(restart_mode or "soft")
    return payload


def build_meta_patch_payload(runtime_config, *, source, message_id, updates):
    """Build a normalized metadata patch payload from applied updates."""
    device_id = (
        runtime_config.sensor.sensor_id
        or runtime_config.switch.device_id
        or runtime_config.network.hostname
    )
    normalized_updates = []
    sections = []
    for update in updates:
        section = str(update.get("section", "") or "").strip()
        key = str(update.get("key", "") or "").strip()
        if not (section and key):
            continue
        if section not in sections:
            sections.append(section)
        normalized_updates.append(
            {
                "section": section,
                "key": key,
                "value": update.get("value"),
            }
        )
    return {
        "schema": "nodus-meta-patch/v1",
        "device_id": device_id,
        "timestamp": int(time()),
        "source": str(source or ""),
        "message_id": str(message_id or ""),
        "sections": sections,
        "updates": normalized_updates,
    }


def build_calibration_ack_payload(message_id, *, accepted=True):
    """Build a compact calibration-command acknowledgement payload."""
    return {
        "message_id": str(message_id or ""),
        "accepted": bool(accepted),
    }


def build_calibration_result_payload(
    message_id,
    *,
    applied,
    updated=0,
    error="",
    started=False,
    status=None,
    sample_interval_s=None,
    sample_count=None,
    reference_ph=None,
):
    """Build the result payload for a calibration command."""
    payload = {
        "message_id": str(message_id or ""),
        "applied": bool(applied),
        "updated": int(updated or 0),
        "error": str(error or ""),
    }
    if started:
        payload["started"] = True
    if status is not None:
        payload["status"] = dict(status)
    if sample_interval_s is not None:
        payload["sample_interval_s"] = float(sample_interval_s)
    if sample_count is not None:
        payload["sample_count"] = int(sample_count)
    if reference_ph is not None:
        payload["reference_ph"] = float(reference_ph)
    return payload


def build_calibration_status_payload(
    runtime_config, *, status="idle", calibrated=False, extra=None
):
    """Build a calibration status payload with optional extra fields."""
    sensor = runtime_config.sensor
    payload = {
        "schema": "nodus-calibration-status/v1",
        "status": str(status or "idle"),
        "calibrated": bool(calibrated),
        "sensor_id": sensor.sensor_id,
        "timestamp": int(time()),
    }
    if isinstance(extra, dict):
        payload.update(extra)
    return payload
