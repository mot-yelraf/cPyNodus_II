# Sensorius Contract

This document is the canonical forward-only contract between current
`cPyNodus_II` firmware and current Sensorius.

The two projects move together. Old topic names and compatibility shims do not
define the contract. When other docs drift, this document wins.

## Cross-project contract maintenance

The `docs/sensorius_contract.md` files in Sensorius_AI, cPyNodus_II, and
cPyNodus_III describe the same app/device interfaces. Changes to shared topic
names, field names, accepted values, correlation, retention, state ownership,
or user-visible command annotations must be reflected in all three copies.
Keep board/profile-specific behavior explicit rather than copying one
firmware's implementation claims into another project's contract.

Required behavior and current implementation support are distinct. An
implementation gap must remain documented until the corresponding code and
verification exist; updating a contract does not establish deployed support.

## Principles

- AP bootstrap uses only `/itaot-meta` and `/itaot-init`.
- Normal runtime sync uses only MQTT.
- OTA uses MQTT only for the prepare/result control path; package bytes move
  over HTTP while Nodus is in temporary OTA mode.
- Nodus publishes retained compact `meta` on connect/reconnect.
- Nodus publishes retained `meta/switch` with detailed switch channel topics in
  the startup identity publish batch when switch channels are present.
- Accepted runtime changes publish correlated non-retained `meta/patch`.
  Successfully persisted changes also schedule retained snapshot refreshes.
- Sensorius paces ordinary runtime config writes one key at a time per
  physical Nodus host and waits for `ack` plus successful `result`.
- Sensorius restarts a Nodus through device `config/set` with `restart = true`
  and waits for `ack`, successful `result`, then the device's reconnect.

## AP Bootstrap

Routes exposed in AP mode:

- `GET /itaot-meta`
- `POST /itaot-init`

Canonical `/itaot-init` request:

```json
{
  "onboard_token": "token-123",
  "ssid": "MyWiFi",
  "password": "my-password",
  "hostname": "co2-ykdvea",
  "mqtt": {
    "broker_host": "samhain.local",
    "broker_ip": "10.0.0.248",
    "broker_port": 1883
  },
  "time": {
    "TZ": "America/Denver",
    "TZ_OFFSET": -21600,
    "TZ_NAME": "MDT",
    "NTP_SERVER": "us.pool.ntp.org",
    "NTP_SERVER_IP": "132.163.96.6"
  }
}
```

Canonical success response:

```json
{
  "accepted": true,
  "rebooting": true
}
```

Bootstrap rules:

- Validate required fields and types.
- After returning an accepted HTTP response, keep the AP web runtime alive for
  two seconds before rebooting so the response can flush to the client.
- Persist only supported Network, MQTT, Profile, and Time settings.
- Keep onboarding protocol state out of normal TOML config schema.
- If `mqtt.active_profile` is omitted and `mqtt.broker_host` is present,
  infer `ACTIVE_PROFILE = "sensorius"`.
- Explicit `mqtt.active_profile` values are `nodusweb`, `sensorius`, `weewx`,
  `homeassistant`, and `uwn`.
- `mqtt.broker_ip` is optional. `mqtt.broker_host` remains the source of truth;
  Nodus refreshes `BROKER_IP` from the resolver during startup and MQTT
  recovery, then persists the refreshed IP after MQTT connects successfully.
- Sensorius sends available hub `[Time]` values in `time`; Nodus persists
  supported keys when present.
- Current firmware stores the bootstrap token in `onboarding_state.json`,
  validates `config/set` against it when present, and deletes the file after a
  successful config apply. On-device TTL enforcement is not currently
  implemented.

## MQTT Topics

### Startup and steady state

- `nodus/<device_id>/status/heartbeat`
- `nodus/<device_id>/meta`
- `nodus/<device_id>/meta/switch`
- `nodus/<device_id>/meta/config`
- `nodus/<sensor_id>/availability`
- `nodus/<sensor_id>/data`
- `nodus/<channel_id>/event`
- `nodus/<channel_id>/state`
- `nodus/<channel_id>/availability`

### Onboarding

- `nodus/<device_id>/onboard/hello`
- `nodus/<device_id>/config/set`
- `nodus/<device_id>/config/ack`
- `nodus/<device_id>/config/result`

### Ordinary runtime config

- `nodus/<device_id>/config/set`
- `nodus/<device_id>/config/ack`
- `nodus/<device_id>/config/result`
- `nodus/<device_id>/meta/patch`

### Switch runtime config

- `nodus/<channel_id>/config/set`
- `nodus/<channel_id>/config/ack`
- `nodus/<channel_id>/config/result`
- `nodus/<channel_id>/event`
- retained `nodus/<channel_id>/state`
- `nodus/<device_id>/meta/patch`
- optional Sensorius-owned retained empty `nodus/<channel_id>/config/set`
  cleanup when Sensorius used a retained command

### Calibration

- `nodus/<device_id>/calibration/set`
- `nodus/<device_id>/calibration/ack`
- `nodus/<device_id>/calibration/result`
- `nodus/<device_id>/meta/patch`

### Log Transfer

- `nodus/<device_id>/logs/get`
- `nodus/<device_id>/logs/ack`
- `nodus/<device_id>/logs/chunk`
- `nodus/<device_id>/logs/result`

### Firmware Update

- `nodus/<device_id>/fwupdate`
- `nodus/<device_id>/fwupdate/ack`
- `nodus/<device_id>/fwupdate/result`

## Onboarding MQTT Flow

1. Nodus joins Wi-Fi and MQTT.
2. Nodus publishes `nodus/<device_id>/onboard/hello`.
3. Sensorius validates the token and sends one full onboarding
   `nodus/<device_id>/config/set` envelope.
4. Nodus publishes `config/ack`.
5. Nodus publishes `config/result`.
6. Nodus publishes retained `nodus/<device_id>/meta`.
7. If switch channels are present, Nodus publishes retained
   `nodus/<device_id>/meta/switch` in the startup identity publish batch.

The AP bootstrap and full onboarding config both carry hub `[Time]` values.
The bootstrap uses top-level `time`. The full onboarding config uses
`payload.settings.Time`. Nodus persists supported keys when present.
On cPyNodus II, the full envelope requires a matching pending onboarding token.
Nodus applies supported keys for configured hardware, preserves saved relay
state, and clears the token only after all affected TOML writes succeed.
It queues one correlated ACK and one result, then schedules the retained
metadata refresh after success. After a failed write, the same message ID can
retry the pending envelope.

Canonical `onboard/hello` payload:

```json
{
  "onboard_token": "token-123",
  "device_id": "co2-ykdvea",
  "hostname": "co2-ykdvea",
  "serial": "ykdvea",
  "type": "nodus",
  "mcu": "pico2w",
  "version": "v0.26.xxx.x",
  "capabilities": {
    "sensor": true,
    "switch": true
  },
  "sensor": {
    "present": true,
    "device": "co2",
    "hardware": "SCD4x"
  }
}
```

In `onboard/hello`, `type` is the device class and should be `nodus`. `mcu` is
the board target identifier for the running firmware. Verified `mcu` values are
`pico2w` and `xesp32s3`. The `sensor` block is a compact hint for Sensorius
onboarding. `sensor.device` remains the logical Nodus sensor ID, and
`sensor.hardware` reports the concrete sensor hardware family when known. The
sensor identity is not repeated inside this block because top-level `device_id`
already carries the onboarding identity.

## Runtime Payloads

Canonical `/data` payload:

```json
{
  "schema": "nodus-sensor-data/v1",
  "sensor_id": "co2-ykdvea",
  "device": "co2",
  "location": "OfficeDesk",
  "values": {
    "CO2": 792,
    "Temperature": 22.8
  },
  "timestamp": 946709424
}
```

`values` is a dynamic metric map. Soil 7-in-1 devices may include raw N/P/K
nutrient readings and derived metrics such as `Soil Fertility Index` when the
relevant sensor registers and `[NPK]` targets are available.
`Baro-Pressure` and `Plant Baro-Pressure` values are normalized to one decimal
place in hPa before publication.

Temperature-bearing metrics use canonical metric-only names and Celsius
values: `Temperature`, `Plant Temperature`, `Dew Point`, `Plant Dew Point`,
and `Soil Temperature`. Nodus does not publish duplicate Fahrenheit metrics.
Sensorius may convert these canonical Celsius values for imperial display
without changing the MQTT metric names or stored source values.

Canonical heartbeat payload:

```json
{
  "schema": "nodus-heartbeat/v1",
  "device_id": "co2-ykdvea",
  "status": "online",
  "timestamp": 946709424
}
```

Canonical switch event payload:

```json
{
  "schema": "nodus-switch-event/v1",
  "device_id": "switch-ykdvea",
  "channel_id": "S1-ykdvea",
  "label": "Fan",
  "state": "ON",
  "message_id": "cfg-123",
  "timestamp": 946709424
}
```

Retained switch `state` topic implementation note:

- Startup refresh currently publishes a JSON `nodus-switch-state/v1` snapshot.
- Accepted runtime switch commands publish raw retained `ON` or `OFF`.
- Consumers should tolerate both shapes on `nodus/<channel_id>/state` and use
  `event` plus `config/result` for correlated command handling.

NodusWeb-local automation is separate from this MQTT contract. It executes
only in the `nodusweb` profile, where MQTT is disabled, and stores compatible
rules in `automations.toml`. MQTT profiles never load those local rules and
remain controlled through the canonical channel command topics above.

## Retained `meta`

Retained `nodus/<device_id>/meta` is the compact authoritative startup
snapshot. Sensorius uses it to materialize the device, sensor, core MQTT
topics, and switch presence quickly after connect/reconnect.

The payload must include:

- top-level `schema`, `device_id`, `hostname`, `serial`, `version`, `type`,
  `mcu`, `config_topic`
- `capabilities`
- `status.heartbeat_topic`
- `network.ssid`, `network.password`, `network.ipv4addr`
- `profile.active_profile`
- `mqtt.broker`, `mqtt.broker_ip`, `mqtt.active_broker`, `mqtt.port`,
  `mqtt.use_tls`, `mqtt.base_topic`, and configured `mqtt.username` /
  `mqtt.password`
- `fwupdate.schema`, `fwupdate.transport`, `fwupdate.prepare_topic`,
  `fwupdate.ack_topic`, `fwupdate.result_topic`
- `location_group.location`, `location_group.members`
- `sensor.sensor_id`, `sensor.device`, `sensor.config_file`, `sensor.location`,
  `sensor.hardware`, `sensor.data_topic`, `sensor.event_topic`,
  `sensor.availability_topic`; saved `sensor.calibration.Device.ALTITUDE_METERS`
  when present for an I2C sensor
- `switch.device_id`, `switch.channel_count`, and `switch.meta_topic` when
  switch capability is present

`type` remains the device class (`nodus`). `mcu` is the board target identifier
for the running firmware. Verified `mcu` values are `pico2w` and `xesp32s3`.
Use the top-level `hostname` for device settings. The optional duplicate
`network.hostname` remains in XIAO ESP32-S3 payloads and older firmware.
Pico 2 W omits it to keep the retained startup packet small.

`sensor.hardware` is the concrete sensor hardware family when known. Current
I2C values are `BME280`, `BME680`, `VEML7700`, `AHTx0`, `SCD30`, and `SCD4x`.
Soil sensors report the configured `SOIL_VARIANT`, such as `canonical`,
`soil_2in1`, `soil_4in1`, or `soil_7in1`. Logical sensor device IDs remain
unchanged: `avpd`, `apvpd`, `aqi`, `aht`, `co2`, `lux`, and `soil`.

`network.ipv4addr` is the current runtime station IPv4 address from the active
network stack. It is not a TOML setting and should be treated as volatile
runtime state that can change after DHCP lease changes, reconnects, or network
changes.

Retained `meta.capabilities.halt = true` advertises support for the standalone
halt command on device `config/set`. Sensorius should enable Halt only when
this flag is explicitly `true`; an absent or false flag means unsupported.
Send `{"message_id":"halt-001","payload":{},"halt":true}` without retain to
`<mqtt.base_topic>/<device_id>/config/set`, and observe the corresponding
`config/ack` and `config/result` topics. No extra topic map is added to compact
`meta`. Wait for a successful correlated halted result before removing power;
acceptance alone does not confirm filesystem sync.

The retained `meta.status` block intentionally advertises only the heartbeat
topic. Consumers should use retained heartbeat and availability topics for
online/offline state.

The startup `meta` payload intentionally does not include
`switch.channels[*]`. The detailed per-channel switch topic map is published
separately on retained `nodus/<device_id>/meta/switch`. Switch location also
lives in retained `meta/switch` to keep the main retained `meta` packet small
on constrained board MQTT startup paths, especially Pico 2 W.

The startup `meta` payload also intentionally does not include the log-transfer
topic map. When `capabilities.log_transfer` is true, Sensorius should use the
deterministic `nodus/<device_id>/logs/{get,ack,chunk,result}` topic family.

Sensorius compatibility rule:

1. If retained `meta.switch.channels` exists, parse it as the legacy embedded
   switch topic map.
2. Else if retained `meta.switch.meta_topic` exists, read retained
   `meta.switch.meta_topic` and parse `nodus-meta-switch/v1`.
3. Else if `meta.switch.channel_count > 0`, derive the default topic
   `nodus/<device_id>/meta/switch` and read retained `nodus-meta-switch/v1`
   as a fallback.
4. Else treat the device as having no switch channel topic map yet and wait
   for a later retained `meta` or `meta/switch`.

Password fields in retained `meta` use the same `obf1:` obfuscation format as
persisted TOML password fields. They are not plaintext.

## Retained `meta/config`

`meta.config_topic` advertises `nodus/<device_id>/meta/config`, with schema
`nodus-meta-config/v1`. It is retained at startup/reconnect and refreshed after
persisted changes. Its top-level fields are `schema`, `device_id`, `timestamp`,
`time`, `homeassistant`, and `sensor` when a sensor is present. The `sensor`
object includes `sensor_id`, logical `device`, authoritative `config_file`,
`display_metrics`, `display_styles`, and `calibration`.

Calibration uses TOML casing beneath the lowercase `calibration` object:

- `CALIBRATED` and `CALIB_STATUS` are saved values, not transient session state.
- `Device` includes present supported I2C keys: `ALTITUDE_METERS`, `TEMP_OFFSET`,
  `RH_OFFSET`, `CO2_OFFSET`, `AQI_OFFSET`, `GAS_OFFSET`, `LUX_OFFSET`,
  `PPFD_OFFSET`, `APVPD_TEMP_CAL_VAL`, and `APVPD_RH_CAL_VAL`.
- Soil `Device` includes `SOIL_TEMP_CAL_VAL`, `SOIL_MOIST_CAL_VAL`,
  `SOIL_PH_CAL_VAL`, and `SOIL_EC_CAL_VAL`. The legacy moisture spelling is
  normalized; an explicit canonical value wins, including zero.
- `System` includes supported present `TEMP_OFFSET`, `RH_OFFSET`, `CO2_OFFSET`,
  `REF_SENSOR_ID`, `REF_RANGE_HOURS`, `REF_START_TS`, `REF_END_TS`, and `REF_NOTE`.

`time` uses `TZ`, `TZ_OFFSET`, `TZ_NAME`, `NTP_SERVER`, and `NTP_SERVER_IP`.
Values are saved TOML scalars, including blank server settings and the
configuration's supported hours-or-seconds offset representation. II does not
implement `AUTO_TIMEZONE`; absence does not mean false.

`homeassistant` uses `DISCOVERY_PREFIX`, `BASE_TOPIC`,
`PUBLISH_DISCOVERY_RETAIN`, `PUBLISH_STATE_RETAIN`, and
`PUBLISH_LEGACY_SENSOR_TOPIC`. These are saved settings even outside the
Home Assistant profile. No credentials are added to this companion topic.

Example (partial configuration):

```json
{
  "schema": "nodus-meta-config/v1",
  "device_id": "avpd-1jm5s1",
  "timestamp": 1790000000,
  "sensor": {
    "sensor_id": "avpd-1jm5s1",
    "device": "avpd",
    "config_file": "sensor_i2c.toml",
    "display_metrics": ["Temperature"],
    "display_styles": ["gauge"],
    "calibration": {
      "CALIBRATED": false,
      "CALIB_STATUS": "Not Calibrated",
      "Device": {"ALTITUDE_METERS": 1719.0, "TEMP_OFFSET": 0.0},
      "System": {"TEMP_OFFSET": 0.0, "REF_START_TS": 0}
    }
  },
  "time": {"TZ": "Etc/UTC", "TZ_OFFSET": 0},
  "homeassistant": {"PUBLISH_STATE_RETAIN": false}
}
```

Migration and replay rules:

- Sensorius must subscribe to the advertised `config_topic` and merge the
  companion with compact `meta` and `meta/switch` by `device_id`/`sensor_id`.
  `sensor.display_metrics` and `sensor.display_styles` move from compact `meta`
  into this companion. Accept their old embedded location on older firmware.
- Compact `meta` retains altitude as a pressure-client compatibility field;
  its value matches the companion's saved altitude.
- Missing fields mean unknown, not zero/false/default. Preserve previously
  mirrored values when reading partial or older payloads. Explicit zero,
  false, and empty strings are values. Repeated equivalent snapshots should
  not cause redundant hub shadow writes.
- Correlated `meta/patch` remains non-retained. Successful persistence marks
  the retained snapshots dirty; the shallow coordinator coalesces changes
  until command replies and subscriptions drain. After the command coordinator
  returns, the main loop builds and queues one serialized snapshot at a time.
  Remaining topics wait for queue drain, reducing simultaneous allocations.
  Snapshot build failures retain pending work. Queued sends use the existing
  MQTT retry path. Duplicate commands and volatile writes do not request a
  saved-snapshot refresh.
- Snapshot construction reads saved TOML values, so a prior volatile edit
  cannot contaminate advertised calibration/time/display configuration.
  Switch `state` remains live state; pins/override/labels come from saved
  configuration. Persisted restart-required settings can differ from active
  sockets until restart; `mqtt.active_broker` and `network.ipv4addr` remain
  runtime observations.
- An edit followed by immediate reboot is reflected at the next MQTT startup.
  AP/nodusweb saves are likewise reflected at the next MQTT startup; those
  profiles do not run an MQTT publisher concurrently with the web UI.
- Snapshots on separate topics are not an atomic transaction; a consumer may
  briefly see mixed generations during delivery. Reconnect replay converges
  once all refreshed retained topics arrive.

The split preserves the existing 1,460-byte packet guard for the tested Pico2 W
startup fixture. Do not combine these payloads: archived broker captures show
failure delivering the tail of a 1,464-byte packet. Long configured strings
can still increase packet sizes; verify actual deployment payloads and heap
on both boards. Host tests are not proof of broker delivery. Follow
[the metadata validation routine](./metadata_validation.md) before deployment.

## Retained `meta/switch`

Retained `nodus/<device_id>/meta/switch` is the authoritative switch channel
topic map for Sensorius control. Nodus publishes it with the retained startup
identity batch. Sensorius should merge it with the latest retained `meta` for
switch control materialization.

Canonical topic:

- `nodus/<device_id>/meta/switch`

Canonical payload:

```json
{
  "schema": "nodus-meta-switch/v1",
  "device_id": "co2-ykdvea",
  "switch_device_id": "switch-ykdvea",
  "location": "OfficeDesk",
  "channel_count": 2,
  "channels": [
    {
      "index": 1,
      "label": "Fan",
      "channel_id": "S1-ykdvea",
      "pin": "GP28",
      "enable_pin": "GP5",
      "override_script": false,
      "state": false,
      "event_topic": "nodus/S1-ykdvea/event",
      "state_topic": "nodus/S1-ykdvea/state",
      "set_topic": "nodus/S1-ykdvea/config/set",
      "ack_topic": "nodus/S1-ykdvea/config/ack",
      "result_topic": "nodus/S1-ykdvea/config/result",
      "availability_topic": "nodus/S1-ykdvea/availability"
    },
    {
      "index": 2,
      "label": "Humidifier",
      "channel_id": "S2-ykdvea",
      "pin": "GP21",
      "enable_pin": "GP10",
      "override_script": false,
      "state": false,
      "event_topic": "nodus/S2-ykdvea/event",
      "state_topic": "nodus/S2-ykdvea/state",
      "set_topic": "nodus/S2-ykdvea/config/set",
      "ack_topic": "nodus/S2-ykdvea/config/ack",
      "result_topic": "nodus/S2-ykdvea/config/result",
      "availability_topic": "nodus/S2-ykdvea/availability"
    }
  ],
  "timestamp": 946709424
}
```

`meta/switch` must include:

- top-level `schema`, `device_id`, `switch_device_id`, `location`,
  `channel_count`, `channels`, and `timestamp`
- per-channel `index`, `label`, `channel_id`, `pin`, `enable_pin`,
  `override_script`, `state`, `event_topic`,
  `state_topic`, `set_topic`, `ack_topic`, `result_topic`, and
  `availability_topic`

Each channel also advertises `pin`, `enable_pin`, and `override_script` as
configuration metadata. Physical pins are not remote channel identities and
do not change the channel-scoped command topics.

## Retained Command Cleanup

`/set` topics are command topics, not state topics. Sensorius should publish
commands non-retained unless a specific command flow requires retained delivery.

When Sensorius intentionally publishes any `/set` command retained, Sensorius
owns removing that retained command after successful handling by publishing an
empty retained payload to the same topic. Nodus ignores empty `/set` payloads.

Sensorius retained-command sequence:

1. Publish the command to the relevant `/set` topic with `retain = true`.
2. Wait for the correlated `ack`.
3. Wait for the correlated successful `result`.
4. Consume the correlated retained state, event, or `meta/patch` update as
   applicable.
5. Publish an empty retained payload to the same `/set` topic.

Current implementation:

- Nodus ignores empty payloads on switch `nodus/<channel_id>/config/set`.
- Nodus ignores empty payloads on ordinary device
  `nodus/<device_id>/config/set`.
- Nodus ignores empty payloads on `nodus/<device_id>/calibration/set`.
- Nodus does not publish empty retained cleanup payloads to `/set` topics.

## Ordinary `config/set`

Canonical topic:

- `nodus/<device_id>/config/set`

Canonical Sensorius envelope:

```json
{
  "message_id": "cfg-123",
  "payload": {
    "updates": [
      {
        "section": "Sensor",
        "key": "LOCATION",
        "value": "OfficeDesk",
        "name": "sensor_i2c.toml"
      }
    ]
  },
  "restart": false
}
```

Canonical replies:

```json
{"message_id":"cfg-123","accepted":true,"duplicate":false}
{"message_id":"cfg-123","applied":true,"updated":1,"duplicate":false,"error":""}
```

Each ordinary MQTT `config/set` command must contain exactly one update.
Nodus rejects a multi-key mutation after acknowledgement with
`error = "single_update_required"`. Sensorius sends the next key only after
the correlated successful result for the preceding key.

Canonical standalone restart request:

```json
{
  "message_id": "rst-123",
  "payload": {},
  "restart": true,
  "restart_mode": "soft"
}
```

Canonical standalone halt request (non-retained, on device `config/set`):

```json
{"message_id":"halt-001","payload":{},"halt":true}
```

Halt accepts no updates and cannot be combined with `restart = true`.
It uses the existing onboarding-token checks and message-ID deduplication.
The non-retained `config/ack` indicates acceptance only. After synchronous
file transactions have returned and filesystem sync succeeds, the app queues:

```json
{"message_id":"halt-001","applied":true,"updated":0,"duplicate":false,"error":"","halt":true,"phase":"halted","relays":"held"}
```

A filesystem sync failure instead reports `applied = false` and
`error = "filesystem_sync_failed"`; the application still stops and waits,
but does not claim successful sync. Duplicate commands return the existing
duplicate result and do not request halt again. Replies and retained offline
status receive a bounded send attempt before MQTT closes. Lost delivery does
not restart the device or prevent local halt. No further inbound commands are
processed after acceptance, including later commands in the same intake batch.

Relay outputs stay at their current levels; switch handles are not deinitialized
and halt performs no new switch persistence. No halt flag is persisted. The
normal scheduler and recovery loop stop and the app sleeps indefinitely until
power cycle, reset, or operator interruption. A successful halted result means
application writes have stopped and filesystem sync completed, not that host
USB writes have been flushed or prior corruption has been repaired.

Canonical restart replies:

```json
{"message_id":"rst-123","accepted":true,"duplicate":false}
{"message_id":"rst-123","applied":true,"updated":0,"duplicate":false,"error":"","restart":true,"restart_mode":"soft"}
```

Implemented behavior:

- Device configuration is dispatched through a shallow single-scalar handler;
  it does not load the general command handler or full TOML document writer.
- Scalar persistence streams the active TOML file to a temporary file, verifies
  the temporary file, retains the prior file as `.bak`, and renames the
  temporary file into place. Passwords are obfuscated before persistence and
  before inclusion in `meta/patch`.
- Restart-required `Network`, `MQTT`, `Profile`, and `HomeAssistant` writes are
  reported as applied only after durable persistence succeeds. Stack, memory,
  read-only, or filesystem failures return `applied = false`.
- Nodus publishes `config/ack` after a valid envelope is accepted for
  handling.
- Duplicate `message_id` values produce `config/ack` with
  `duplicate = true` and `config/result` with `applied = true`,
  `updated = 0`, and `duplicate = true`. Duplicate restart requests do not
  reboot the device again.
- Accepted non-duplicate ordinary writes publish `config/result` and a non-retained
  `meta/patch` with `source = "config_set"`.
- For an accepted restart, the original `config/ack` uses QoS 0 and
  `config/result` uses QoS 1. A write with restart additionally sends
  `meta/patch` at QoS 1. All carry the request's `message_id`.
- The device waits for the matching broker PUBACK for each QoS 1 reply,
  drains queued publications in order, and allows at least two more seconds
  on that connection for delivery to subscribers before rebooting.
- A send failure, lost connection, or 15-second drain timeout cancels this
  restart. An applied config write survives according to its reported
  persistence mode. After reconnect, use a fresh ID for a standalone restart.
  Independent fault recovery can still reset the device.
- `restart_mode = "hard"` requests a hard reset. Other values, including
  omitted `restart_mode`, are treated as `"soft"`. In MQTT profiles, runtime
  soft restarts are promoted by firmware policy to a hard reset.
- Accepted non-duplicate `Time.*` writes request a fresh NTP sync after command
  responses and queued MQTT publishes drain.
- Accepted `Time.*` writes are live-first. Nodus publishes successful
  `config/result` and `meta/patch` before best-effort TOML persistence; if
  persistence fails from constrained-memory or Python-stack pressure, the
  command remains MQTT-visible as applied and serial logging reports
  `persistence_mode = "volatile"`.
- Accepted `Display.METRIC_1` through `Display.METRIC_6` and
  `Display.Style.METRIC_1` through `Display.Style.METRIC_6` writes are also
  live-first. Nodus publishes successful `config/result` and `meta/patch`
  before best-effort sensor TOML persistence; if persistence fails from
  constrained-memory or Python-stack pressure, the command remains MQTT-visible
  as applied and serial logging reports `persistence_mode = "volatile"`.
- Accepted `Sensor.LOCATION` and `Switch.SWITCH_LOCATION` writes are
  live-first. Nodus publishes successful `config/result` and `meta/patch`
  before best-effort TOML persistence; if persistence fails from
  constrained-memory or Python-stack pressure, the command remains MQTT-visible
  as applied and serial logging reports `persistence_mode = "volatile"`.
- Accepted `Switch.SWITCH_1_LABEL` and `Switch.SWITCH_2_LABEL` writes are
  live-first. Nodus publishes successful `config/result` and `meta/patch`
  before best-effort `switch.toml` persistence; if persistence fails from
  constrained-memory or Python-stack pressure, the command remains MQTT-visible
  as applied and serial logging reports `persistence_mode = "volatile"`.
- Switch-only devices accept `Sensor.LOCATION` as a device-location alias and
  persist it as `Switch.SWITCH_LOCATION`.
- Failed validation or rejected writes publish `config/result` with
  `applied = false` and an error string.
- Empty payloads on `nodus/<device_id>/config/set` are ignored. This allows
  Sensorius retained command cleanup publishes to be received safely after
  reconnect.
- Nodus does not clear `nodus/<device_id>/config/set`; Sensorius owns retained
  command cleanup for commands it publishes retained.

## Switch state ownership and synchronization between UIs

This section defines the required behavior for Sensorius and Nodus implementations.
Firmware agents should review their implementation against the checklist below;
this clarification does not claim that every existing firmware version already
implements the complete flow.

### Device-owned source of truth

- Nodus owns the logical channel state and its `SWITCH_<n>_LAST_STATE` values in
  the device's `/switch.toml`. Sensorius settings files are local shadows, not
  an alternative owner of the Nodus configuration.
- Both MQTT commands and local Nodus web controls must use the same switch
  application/persistence rules. After a durable successful change, the device
  file, in-memory runtime configuration, logical output state, and subsequent
  MQTT reports must agree. Hardware pin readback alone is not independent proof
  of the attached relay/contact state.
- Preserve the existing volatile-operation fallback when the filesystem cannot
  be written, but report `persistence_mode = "volatile"` and the persistence
  failure in the command/HTTP result. A volatile applied change must not be
  described as saved to `/switch.toml`. Missing persistence metadata on older
  firmware means durability is unknown, not proven.
- In-memory configuration must be updated after an accepted MQTT switch change;
  writing the file without updating the runtime copy is insufficient. Retained
  metadata refreshes must use a current device snapshot, not a stale cached
  `last_state` value.

### Manual change from the Sensorius UI

1. Sensorius resolves the stable channel ID and sends one non-retained,
   correlated channel `config/set` command using the existing envelope with
   top-level `reason: "manual"`; annotation support is tracked below.
2. Publication or `config/ack` means requested/accepted, not a confirmed state
   change. Sensorius keeps the last device-confirmed state visible and exposes
   the requested state separately as pending. It does not synthesize a switch
   transition, update its shadow as though the request succeeded, or start the
   manual auto-off countdown merely because MQTT publication succeeded.
3. Nodus applies the logical output, synchronizes runtime configuration, attempts
   the device-file write, and emits the existing correlated `config/result`,
   JSON `event`, retained `state`, and non-retained device `meta/patch` reports.
   Their values must describe the same applied state. Report persistence status
   separately from output application success.
4. Sensorius confirms the state from a matching channel state report, a live
   canonical switch event, or an explicit state patch; a successful result with
   no state report does not by itself replace the displayed state. Matching
   confirmation clears pending and records the actual transition once through
   `log_switch_event`. Rejects and confirmation timeouts remain visible without
   changing the last confirmed state. Repeated same-state requests must not
   restart the confirmation deadline.

### Manual change from the Nodus UI

1. Nodus applies and persists through the same device-owned path and synchronizes
   the in-memory runtime configuration. The local HTTP result reports application
   and persistence outcomes.
2. When MQTT is available, Nodus publishes a JSON channel `event`, retained
   channel `state`, and non-retained device `meta/patch` for the change. Use a
   fresh action `message_id` shared by these correlated JSON reports and
   `source = "manual/web"` on the event and patch. No Sensorius-issued command
   or MQTT command acknowledgment is required for a local web action.
3. Sensorius accepts these unsolicited live reports, updates its confirmed-state
   cache and shadow, records the transition once, and updates the dashboard.
   It must not echo the received state back as another switch command.
4. If MQTT was unavailable, a later reconnect must publish a current retained
   channel state and current metadata. Missed intermediate local events must not
   be invented as historical transitions.

### Snapshot and live-report precedence

- Retained `meta` and `meta/switch` remain authoritative for discovery, identity,
  channel labels, and topic wiring. Their state fields bootstrap an unknown
  channel but must not overwrite a channel state already learned from device
  runtime reports during the ingest session. This protects against older
  firmware publishing stale cached configuration snapshots; it does not transfer
  ownership of state to Sensorius.
- Channel `state` reports accept existing plain `ON`/`OFF` and JSON shapes. Live,
  non-retained `nodus-switch-event/v1` events may also confirm a state change.
  Retained/replayed events and legacy event-only history payloads may update
  history but must not roll the current display backward.
- An explicit non-retained `meta/patch` update to
  `Switch.SWITCH_<n>_LAST_STATE` is a device runtime confirmation. Replaying a
  discovery snapshot is not an explicit state patch.
- A report of the previous state while a different state is requested must not
  silently mark that request confirmed. Reports with distinct channel IDs must
  never affect each other's pending state, labels, or history. Plain `ON`/`OFF`
  state reports confirm an observed value but contain no action correlation ID;
  they do not establish which request caused a transition. Correlated JSON
  events and patches identify the action. Consumers must deduplicate those
  reports so one action does not create multiple history entries.
- Refreshing metadata, receiving events, and rendering either UI must not send
  a new switch command. Startup metadata replay must not create synthetic switch
  events. Keep the existing topic and payload compatibility paths.

### Firmware implementation review checklist

For each supported Nodus firmware, check the local web state handler, MQTT switch
command handler, runtime configuration update, persistence result, and deferred
metadata publisher together. In particular:

For cPyNodus II, the active shallow MQTT entry point is
`features/command_intake.py::process_switch_command_message`; the legacy
`command_handlers.py` entry point delegates to it. Shared runtime-state and
scalar persistence steps live in `features/switch_state.py`. Deferred retained
refresh is implemented by `features/metadata_refresh.py::refresh_saved_metadata`
and receives the live switch service from `app.py`.

Implementation review entry points (under `cpynodus_ii/` or `cpynodus_iii/`):
`features/command_handlers.py::process_switch_command_message`,
`features/web_handlers.py::handle_switch_state_request`,
`features/web_config.py::apply_web_switch_override`, the local
`/set-switch-state` handler in `features/web_runtime.py`,
`features/publish_cycle.py::publish_metadata_refresh_cycle`, and its call site
in `app.py`. Reuse the existing state/event publication helpers while preserving
lazy imports and the shallow command stacks. The cPyNodus III v0.26.288.2 review
found the local web action requesting only metadata refresh, the deferred
refresh call omitting a live switch snapshot, and the MQTT switch handler not
propagating updated runtime configuration. Review cPyNodus II for the same gaps
rather than assuming identical behavior.

- Return/propagate updated runtime configuration after MQTT channel commands.
- Supply a fresh switch snapshot when deferred metadata is constructed.
- Queue state/event/patch publication after a local web change; a full metadata
  refresh alone is not the runtime synchronization flow.
- Preserve constrained heap/pystack behavior, lazy command imports, non-retained
  commands, and existing filesystem fallback semantics.
- Add host tests for both UI origins, stale metadata after a live state change,
  repeated metadata refresh, failed persistence, disconnected/reconnect behavior,
  two channels with opposite states, and duplicate state/event/patch delivery.
- Verify on hardware with broker-visible captures. Check the device file,
  runtime/device UI, physical output, and Sensorius UI separately; host tests
  alone do not establish GPIO correctness or broker delivery.

## Switch `config/set`

Canonical topic:

- `nodus/<channel_id>/config/set`

Canonical switch-control envelope:

```json
{
  "message_id": "cfg-123",
  "reason": "manual",
  "payload": {
    "updates": [
      {
        "section": "Switch",
        "key": "SWITCH_1_LAST_STATE",
        "value": true,
        "name": "switch.toml"
      }
    ]
  },
  "restart": false
}
```

Forward-only rule:

- JSON `config/set` is the canonical switch-control contract.
- Plain `ON` and `OFF` payloads may still be tolerated by firmware, but they
  are not the documented forward contract.

Implemented behavior:

- Switch commands use the already-loaded shallow command path and a flat
  scalar writer for `SWITCH_<n>_LAST_STATE`; they do not enter the general
  configuration handler.
- Empty payloads on `nodus/<channel_id>/config/set` are ignored. This allows
  Sensorius retained command cleanup publishes to be received safely after
  reconnect.
- Nodus publishes channel-scoped `config/ack` after a valid switch command is
  accepted for handling.
- Nodus applies the switch state, publishes channel-scoped `config/result`,
  publishes a JSON `event`, publishes retained `state`, and publishes a
  non-retained device `meta/patch` with `source = "switch_set"`.
- Runtime command handling currently writes retained `state` as raw `ON` or
  `OFF`; startup refresh may write a JSON state snapshot.
- If the filesystem is writable, Nodus persists the channel
  `SWITCH_<n>_LAST_STATE` update into `switch.toml`. If persistence fails, the
  command may still be applied locally. The MQTT `config/result` and local
  HTTP result carry `persistence_mode` (`"persisted"` or `"volatile"`) and
  `persistence_errors` (an array). Application success stays independent:
  `applied = true` in MQTT or `success = true` in HTTP does not imply a saved
  change. Without a writable settings directory, the error is
  `settings_not_writable`. Persistence is attempted before the MQTT result is
  queued, using the flat scalar writer rather than the general config handler.
- Accepted state changes propagate current runtime configuration through the
  inbound batch and steady-state loop. Retained switch snapshots use live state
  when available and current runtime last-state values as fallback.
- Local web actions have fresh `message_id` values. When a connected MQTT
  transport is supplied, the controller defers event/state/patch queuing until
  HTTP dispatch returns; event and patch share the action ID and
  `source = "manual/web"`. A disconnected action or a connection-generation
  change before drain does not replay an event later. Reconnect publishes
  current snapshots. Normal profiles retain their existing split: `nodusweb`
  has no MQTT runtime, and MQTT profiles have no normal web server.
- Nodus does not clear `nodus/<channel_id>/config/set`; Sensorius owns retained
  command cleanup for commands it publishes retained.

### Switch reasons and rule names (shared app/device requirements)

These requirements apply to both Nodus generations and Sensorius. The support
matrix below records current source support, not a claim about deployed devices.

- `reason` is a top-level command-envelope string, outside `payload.updates`.
  Sensorius user toggles send `"manual"`; automation actions send `"auto"`.
  Local Nodus web controls and local automations must supply the same distinction
  to device history. Transport (`mqtt`) and operation (`switch_set`) are separate
  from the action reason; automation ownership alone does not establish cause.
- Named automation commands also carry top-level `rule_name`, containing the
  rule's display name. Preserve the complete name, including colons. Omit this
  field for manual commands or when no rule name is known. It is annotation,
  not a configuration update or an instruction to evaluate a rule on Nodus.
- Keep `reason` exactly `"auto"`; never send `"auto - Cooling"` in that field.
  Both UIs should render a known name as `auto - Cooling`, falling back to
  `auto` when only the reason is known, and `manual` for a manual action.
- Missing or unsupported reasons remain unknown. Do not infer a reason from
  the current automation owner, a matching On/Off value, or the transport.
  Existing unknown historical transitions cannot be classified retroactively.
  A missing rule name must not invalidate a valid automatic action.
- Required receiver behavior is to preserve the reason and available rule name
  with the actual applied transition. A queued publish or ACK is not a
  transition. Match action metadata by channel and `message_id` when available;
  do not transfer annotations between channels or unrelated command IDs.
- Repeated reports of the same recorded transition must preserve its known
  reason, name, and last-change timestamp. Generic state refreshes must not
  create new unknown-origin events. A later opposite transition without a known
  cause remains unknown; it must not inherit the previous action's reason.
- Existing plain `ON`/`OFF` state reports remain valid and carry no reason or
  action ID. Do not require a JSON state conversion or extra publications for
  this annotation. JSON reports that carry action annotations use the same
  top-level `reason` and `rule_name` names alongside existing identity and
  correlation fields. Their absence is not a protocol error or proof of cause.
- The annotation does not change command topics, QoS, retain rules, ACK/result
  semantics, physical channel identity, or persistence-success reporting.

Named automation command example on `nodus/<channel_id>/config/set`:

```json
{
  "message_id": "cfg-auto-123",
  "reason": "auto",
  "rule_name": "Cooling",
  "payload": {
    "updates": [
      {
        "section": "Switch",
        "key": "SWITCH_1_LAST_STATE",
        "value": true,
        "name": "switch.toml"
      }
    ]
  },
  "restart": false
}
```

Current source support reviewed 2026-10-16:

| Project | Implemented | Remaining work |
| --- | --- | --- |
| Sensorius | Sends `reason` and known `rule_name`; accepts these fields in JSON channel state/event reports; preserves its recorded transition annotation and timestamp on repeated reports; displays `auto - <rule name>`. | Verify the app/device flow on deployed firmware. |
| cPyNodus II | Existing state command handling accepts the envelope but does not read `reason` or `rule_name`. | Implement reason/name handling and corresponding history/display support where available; verify on-device. |
| cPyNodus III | Reads `reason: "manual"` / `"auto"` from channel commands and records it in local history. Local web controls and automations supply their reasons. | Read and preserve `rule_name` for named history/display. Current MQTT reports do not echo these annotations; reason/name report support must be implemented before relying on it. Verify on-device. |

Shared acceptance checks: manual toggles from either UI, named automation
commands, unnamed automatic commands, omitted/invalid reasons, rule names with
colons, duplicate state/event/patch delivery after temporary command metadata
expires, mismatched command IDs/channels, and a later unannotated opposite
transition. Validate stored history and both UI labels as well as switch state.
Host tests do not establish physical output behavior or broker delivery.


## `calibration/set`

Canonical topic:

- `nodus/<device_id>/calibration/set`

Canonical Sensorius envelope:

```json
{
  "message_id": "cal-123",
  "action": "apply",
  "payload": {
    "offsets": [
      {
        "key": "Calibration.Device.TEMP_OFFSET",
        "value": 1.5
      }
    ]
  }
}
```

Canonical replies:

- `calibration/ack`
- `calibration/result`
- `meta/patch` with `source = "calibration_set"` for accepted writes

Implemented behavior:

- Offset calibration mutations contain exactly one offset per command. Multi-offset
  mutations are acknowledged and rejected with `single_update_required`.
- Apply, status, soil-session start, and soil-session cancel all use shallow
  handlers and never fall through to the general command handler.
- Nodus publishes `calibration/ack` after a valid calibration envelope is
  accepted for handling.
- For offset calibration, duplicate `message_id` values produce `calibration/ack` and
  `calibration/result` with `applied = true`, `updated = 0`, and no
  `meta/patch`.
- `action = "apply"`, `"set"`, or `"update"` writes accepted calibration
  values, publishes `calibration/result`, and publishes non-retained
  `meta/patch` with `source = "calibration_set"`.
- Soil moisture calibration uses
  `Calibration.Device.SOIL_MOIST_CAL_VAL`. The short alias
  `soil_moisture_offset` maps to that key. Current firmware still accepts the
  legacy `Calibration.Device.SOIL_TEMP_MOIST_VAL` key for deployed files and
  older publishers, but Sensorius should publish the canonical key or alias.
- `Calibration.Device.ALTITUDE_METERS` accepts meters for BME280 and BME680
  published barometric-pressure normalization and SCD30/SCD4x CO2 altitude
  compensation. BME680 also applies the value at driver startup to seed
  sea-level pressure; SCD30/SCD4x apply the value at driver startup.
- `action = "status"` republishes retained
  `nodus/<sensor_id>/event/calibration_status` and publishes a correlated
  `calibration/result`.
- Soil pH session actions publish command-scoped `calibration/result` plus the
  soil calibration event topics described in
  `docs/calibration_mqtt_contract.md`.
- `soil_derived_apply` saves one derived soil setting for one physical probe in
  `sensor_soil.toml` using `payload.section`, `payload.key`, and `payload.value`.
  Firmware advertises it as `soil_derived.version = 1` in retained `meta/config`.
  This action has its own persistence and duplicate replay rules. See the
  [derived soil MQTT contract](calibration_mqtt_contract.md#action-derived-soil-calibration).
- Empty payloads on `nodus/<device_id>/calibration/set` are ignored. This
  allows Sensorius retained command cleanup publishes to be received safely
  after reconnect.
- Nodus does not clear `nodus/<device_id>/calibration/set`; Sensorius owns
  retained command cleanup for commands it publishes retained.

## `fwupdate`

Canonical prepare topic:

- `nodus/<device_id>/fwupdate`

Canonical prepare payload:

```json
{
  "schema": "nodus-fwupdate/v2",
  "message_id": "fw-20260504T193222Z",
  "command": "prepare",
  "package_id": "ota-tagA-to-tagB",
  "session_id": "32-or-more-random-hex-characters",
  "manifest_sha256": "64-lowercase-hex-characters",
  "key_id": "trusted-key-id"
}
```

Canonical replies:

- `nodus/<device_id>/fwupdate/ack`
- `nodus/<device_id>/fwupdate/result`

Implemented behavior:

- Nodus subscribes to `fwupdate` in normal MQTT runtime.
- For accepted `prepare`, Nodus persists private OTA state, publishes `ack`
  and a prepared `result`, publishes offline availability/heartbeat, then
  soft-reboots into temporary OTA mode.
- OTA mode does not run MQTT. Sensorius or the CLI transfers package files
  over HTTP using the endpoints in `docs/ota.md`.
- `/ota/begin` verifies the detached RSA/SHA-256 signature over the exact
  manifest bytes before accepting content. Every mutating HTTP request must
  carry the one-use `X-Nodus-OTA-Session` value established by prepare.
- The receiver requires `target.circuitpython` to match the running
  CircuitPython release. Sensorius forwards the signed manifest unchanged.
  See the [OTA guide](ota.md#manifest).
- cPyNodus II does not accept unsigned v1 manifests after OTA signing is
  installed.
- OTA HTTP mode self-aborts and reboots after five minutes without
  `/ota/begin`, after 15 minutes without accepted staging activity, or after an
  unrecoverable HTTP poll failure.
- Nodus logs `Verifying file...`, `Verified...`, or `Verification failed...`
  around streamed per-file SHA-256 verification. Chunk offset mismatch
  responses include the current device offset for safe client resumption.
- Manifest acceptance includes a free-space check for staging, apply
  temporaries, and backups. Commit applies both `files` and `delete` through a
  durable transaction journal.
- A reset during apply restores the pre-update filesystem before normal
  startup. After commit, phase `boot_pending` is retained until the prior
  profile reaches its health checkpoint. For MQTT profiles, that requires a
  successful MQTT-client send of `fwupdate/result`; another reset before that
  checkpoint rolls the update back. For NodusWeb the checkpoint requires the
  prior station profile, a working network link, and a ready HTTP listener.
- After successful apply and reboot back into the prior profile, Nodus
  publishes a non-retained `fwupdate/result` with `phase = "applied"`,
  `applied = true`, `package_id`, and `prior_profile`.

## `meta/patch`

Canonical non-retained patch payload:

```json
{
  "schema": "nodus-meta-patch/v1",
  "device_id": "co2-ykdvea",
  "timestamp": 946709500,
  "source": "config_set",
  "message_id": "cfg-123",
  "sections": ["Sensor"],
  "updates": [
    {
      "section": "Sensor",
      "key": "LOCATION",
      "value": "OfficeDesk"
    }
  ]
}
```

Patch rules:

- `meta/patch` is the incremental sync stream after startup.
- It does not replace retained startup `meta`.
- Accepted config, switch, and calibration writes should emit `meta/patch`.
- Successfully persisted writes also refresh retained snapshots as described
  under `meta/config`; patches alone cannot synchronize an offline hub.

## Deprecated Doc Shapes

These shapes are deprecated and should not be treated as canonical:

- `nodus/<channel_id>/set`
- switch-control docs centered on plain `ON` and `OFF`
- docs that imply non-retained patches alone synchronize offline subscribers
