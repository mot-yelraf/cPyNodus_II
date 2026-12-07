# AGENTS.md

Guidance for AI coding agents working in this repository.

## Project Snapshot

- Project: `cPyNodus_II`
- Target platforms:
  - `pico2w`: Raspberry Pi Pico2 W with CircuitPython `9.2.8` verified
  - `xesp32s3`: Seeed Studio XIAO ESP32-S3 Sense with CircuitPython `10.2.1` verified
- Runtime: target-specific CircuitPython builds listed above
- Purpose: firmware for Nodus sensor/switch devices with AP onboarding,
  lightweight local web UI, MQTT integration for Sensorius/WeeWX/Home
  Assistant, calibration, log retrieval, OTA prepare/HTTP transfer, and
  constrained-memory recovery behavior.

This is not a general CPython application. Prefer CircuitPython-compatible APIs
and patterns throughout, and assume constrained board heap pressure is a
primary design constraint.

## Hard Rules

- Do not write to `/Volumes/CIRCUITPY`. The operator owns all copying, editing,
  and deployment on mounted CircuitPython device volumes.
- Before changing startup, network, MQTT, recovery, OTA, config persistence, or
  switch behavior, read the relevant Start Here docs and state which files were
  reviewed.
- For startup, network, MQTT, and recovery issues, default to investigation
  first. Do not edit runtime code until the operator has approved a proposed
  behavior change.
- Serial logs alone are not proof of MQTT success. Broker-visible MQTT output
  is required when validating MQTT behavior.
- Switch, persistence, payload, and metadata changes that execute in an MQTT
  command path are MQTT stability-sensitive changes, even when they do not
  modify the MQTT adapter. Apply the same investigation and approval rules.

## Start Here

Before changing behavior, read the current local contract:

- `docs/README.md`: operator-level feature overview
- `docs/architecture.md`: startup, network, recovery, and runtime structure
- `docs/configuration.md`: TOML files, profile behavior, setup UI/API
- `docs/sensorius_contract.md`: canonical Sensorius MQTT contract
- `docs/mqtt.md`: short topic-family overview and MQTT notes
- `docs/ota.md`: current OTA prepare and HTTP transfer behavior
- `docs/extending.md`: adding sensors or switches

`docs/debug-notes/` contains dated investigation notes. Treat them as archival
context, not as the current runtime contract.

Before changing behavior, the agent must:

1. Run `git status --short`.
2. Read the listed contract docs relevant to the proposed change.
3. Summarize the current contract in a few concrete bullets.
4. State the proposed files and behavioral change.
5. Wait for operator approval before editing stability-sensitive runtime code.

## Current Repository Shape

- `boot.py`: target-specific filesystem/USB guard and ROFS/RWFS setup
- `code.py`: CircuitPython entrypoint and fatal traceback wrapper
- `cpynodus_ii/app.py`: main async runtime orchestration, startup, recovery,
  MQTT lifecycle, and steady state
- `cpynodus_ii/core/`: settings, config models, network stack, MQTT adapter,
  NTP, recovery, reboot/recovery logs
- `cpynodus_ii/features/`: sensor/switch services, publish cycles, command
  intake, web handlers, web config, log transfer, derived metrics
- `cpynodus_ii/hardware/`: CircuitPython hardware adapters for I2C, UART/RS485,
  and switch GPIO
- `cpynodus_ii/ota/`: private OTA state and temporary HTTP-only OTA runtime
- `lib/`: CircuitPython libraries copied to device
- `scripts/`: deploy, OTA package/push, MQTT log retrieval and analysis tools
- `tests/`: host-side pytest coverage
- `testApparatus/`: hardware/integration support routines

## Working Constraints

- Keep code lean. Memory is tight on supported CircuitPython boards.
- Avoid heavy allocations in hot paths and long-lived background state.
- Prefer simple, explicit code over extra abstraction.
- Use CircuitPython and `adafruit_*` APIs where appropriate.
- Avoid CPython-only modules, reflection-heavy patterns, threads, subprocesses,
  and filesystem assumptions that do not hold on CircuitPython.
- Avoid large inline HTML or JSON blobs.
- Add module docstring with one line short description and a more detailed description below
- Add short docstrings to public functions and classes.
- Do not use concatenated multiline f-strings; use a single f-string or
  `.format(...)`.
- Preserve constrained-memory behavior unless there is a strong measured reason
  to change it.
- Treat web UI, MQTT reconnect logic, network startup, recovery, OTA, and config
  persistence as stability-sensitive areas.
- Do not silently change public config keys, MQTT topics, retained payload
  shapes, recovery semantics, or switch persistence behavior.

Feature code should not own socket lifecycle. Network ownership belongs in
`cpynodus_ii/core/network.py`, with MQTT socket/client behavior kept behind the
MQTT adapter and app-level recovery flow.

## OTA Package Creation

When the operator requests an OTA package:

- Build target-specific compiled artifacts first with `scripts/nodus_mpy.sh`
  for the requested board and its verified CircuitPython version.
- Package importable firmware modules under `cpynodus_ii/` only as `.mpy`.
  Never include the corresponding `cpynodus_ii/**/*.py` source files in an OTA
  package.
- Add each replaced module's matching `cpynodus_ii/**/*.py` path to the
  manifest `delete` list so a device cannot retain both `.py` and `.mpy`
  versions after the update.
- Include root CircuitPython source entrypoints such as `boot.py` or `code.py`
  only when the operator explicitly requests them or the requested commit range
  requires them; do not treat them as importable package modules.
- Before delivering the package, inspect `manifest.json` and fail the build if
  any `cpynodus_ii/**/*.py` path appears in `files`, if an expected `.mpy`
  artifact is missing, or if a matching source-module deletion is absent.
- If the current OTA tooling cannot build a compliant MPY-only package from the
  requested refs, stop and report that tooling gap. Do not fall back to a
  source `.py` OTA package.

## MQTT Change Review and Regression Investigation

### MQTT packet-size checks

- Review the on-wire size whenever a change affects MQTT topics, payloads,
  serialization, or QoS. Measure the complete packet using the firmware's
  encoder or size helper. Include the fixed header with encoded Remaining
  Length, the topic length prefix, UTF-8 topic and payload bytes, and the
  packet identifier when QoS requires it.
- Keep the Pico 2 W retained startup `meta` PUBLISH at or below 1,460 bytes
  for supported configurations covered by the startup size tests. This is a
  limit based on observed Pico 2 W TCP behavior. The regression reproduced
  with a 1,468-byte packet where a 1,456-byte packet worked. Leave room for
  longer hostnames, topic prefixes, credentials, and optional fields. Use the
  existing `meta/switch` and `meta/config` snapshots for their documented
  fields and avoid duplicating values in compact `meta`.
- When changing startup metadata, update the packet-size coverage in
  `tests/test_feature_payloads.py` or `tests/test_metadata_snapshot.py`.
  Include a realistic configuration with a sensor, two switch channels,
  and populated connection settings. Before claiming a startup or recovery
  fix, confirm fresh metadata and subsequent traffic at the broker. For a
  QoS 1 timeout investigation, correlate serial with a broker-side TCP capture
  to check complete packet delivery and the matching PUBACK.

Before changing an MQTT command path, including switch behavior:

- Compare the proposed path with the existing working path. Review allocations,
  lazy imports, Python stack depth, persistence ordering, payload sizes,
  publication count/order/QoS, deferred metadata work, and queue-drain timing.
  Include downstream work triggered after the command handler returns.
- Keep the shallow command path lean. Configuration-object replacement,
  shared helper extraction, and extra reporting are not automatically safe on
  Pico2 W merely because host tests pass. State their resource and timing
  implications before proposing them.
- State the exact files, intended behavior, MQTT-visible differences, and
  validation plan before requesting runtime-edit approval. Approval to
  investigate does not authorize a runtime behavior change.

For MQTT failures, including failures observed during or after switch commands:

- Use `testApparatus/` first to isolate the mechanism.
- Review `docs/debug-notes/` for prior failed paths before proposing runtime
  changes.
- When the operator reports previously working behavior, treat recent relevant
  changes as the leading regression hypothesis. Review committed and
  uncommitted differences and establish the known-working baseline and deployed
  artifact provenance; a version string alone does not prove source equality.
- Separate observations from hypotheses. A send timeout, `Socket not managed`,
  `ENOMEM`, or native-socket-poison reset identifies an observed failure, not
  its initiating cause. A later availability or metadata publish failure does
  not exonerate earlier switch-command work. One successful toggle does not
  establish repeated-toggle stability.
- Prefer a controlled baseline-versus-candidate comparison using the same
  board, CircuitPython version, profile, broker, filesystem mode, command
  sequence, and pacing. Change one suspected mechanism at a time. If the
  baseline or hardware is unavailable, state that limitation and leave the
  cause unconfirmed.
- Do not compensate for a suspected command-path regression by changing MQTT
  timeouts, startup order, reconnect policy, or reboot depth without a separate
  evidence-based proposal and explicit operator approval.
- Do not reintroduce primer, startup conditioning, MQTT startup reorder, or
  soft-reload recovery behavior without explicit operator approval and
  broker-visible validation.
- Treat serial-side `published=1`, queued publish drain, or successful local
  API return as insufficient unless the broker capture shows the expected
  topic and payload.
- For switch validation, correlate fresh command IDs with broker-visible
  ACK/result/event/state/patch output and serial timing/recovery events. Check
  persistence claims separately from application success, and physical relay
  behavior separately from reported state. Follow safe repeated ON/OFF
  commands through deferred metadata work and subsequent availability cycles;
  document command count, pacing, missing confirmations, and any recovery.
- Host pytest results cannot establish CircuitPython heap/stack headroom,
  socket health, or broker delivery. Report host checks and hardware/broker
  checks separately, and do not call a regression fixed until the relevant
  on-device sequence has been validated. The operator owns deployment and
  approval of live relay actions.

## Network and Recovery Rules

The current network startup path is important. Do not reorder it casually:

1. Load settings and perform factory/profile reset work.
2. Handle soft-reload cleanup markers and warm-start radio cleanup.
3. Check private OTA state before normal profile startup.
4. Build the `NetworkStack`.
5. Fall back to AP recovery before feature services start if station join fails.
6. Refresh/persist `MQTT.BROKER_IP` when needed and writable.
7. Build MQTT from the current socket pool/SSL context.
8. Run MQTT preflight/probe logic before MiniMQTT owns the socket.
9. Start sensor, switch, web, NTP, and MQTT loops from the resolved plan.

Soft reboot means `supervisor.reload()`. It is the fast recovery path for
app-level MQTT/socket issues when cleanup can close MQTT, stop services, tear
down station networking, set the warm-start cleanup marker, and rebuild cleanly
on the next run.

Hard reset means `microcontroller.reset()`. It is used when board radio/socket
state may outlive a Python reload, including AP idle timeout, Wi-Fi recovery
timeout, Wi-Fi after-ready failure, MQTT recovery timeout, repeated MQTT
connect failures, MQTT memory allocation failures, and repeated
sensor-not-found errors.

Any change to startup or recovery should include focused tests and a clear
hardware validation note when behavior touches RF, sockets, or reboot depth.

## Configuration and Docs

Default config templates:

- `boards/settings.toml.def` -> `settings.toml`
- `boards/<target>/templates/sensor_i2c.toml.def` -> `sensor_i2c.toml`
- `boards/<target>/templates/sensor_soil.toml.def` -> `sensor_soil.toml`
- `boards/<target>/templates/switch.toml.def` -> `switch.toml`

When changing config schema or adding settings:

- Update the relevant `*.toml.def` template.
- Update `docs/configuration.md`.
- Update MQTT/Sensorius docs if the key is externally visible.
- Keep runtime behavior, templates, and docs aligned.

When adding a sensor:

- Follow the [sensor extension guide](docs/extending.md#add-a-manually-configured-i2c-sensor).
  Identify the target boards and whether the device is configured manually,
  needs factory auto-detection, or extends an existing soil probe variant.
- For factory auto-detection, review the detection order, address conflicts,
  default display metrics, and generated live TOML. Obtain operator approval
  for the startup and persistence changes before editing the runtime.
- Stage new CircuitPython drivers and their dependencies for each supported
  target using `scripts/nodus_mpy.sh`.
- Add any needed config keys to the relevant board-specific
  `sensor_i2c.toml.def` or `sensor_soil.toml.def`.
- Update config loading in `cpynodus_ii/core/settings.py` and config models in
  `cpynodus_ii/core/config.py` when needed.
- Implement startup/read behavior in `cpynodus_ii/features/sensor_service.py`
  and hardware binding in `cpynodus_ii/hardware/sensor_adapter.py` when needed.
- Keep metric names stable and document them in `docs/README.md`,
  `docs/configuration.md`, and `docs/extending.md`. Check units, display
  defaults, MQTT payloads, and discovery metadata where applicable.
- Add focused host tests for successful reads, driver and read failures, and
  cleanup. Cover generated configuration when adding auto-detection. Have the
  operator deploy for hardware checks and capture broker-visible output for
  MQTT validation.

When adding or changing switches:

- Keep `switch.toml` as the normal-runtime switch gate.
- Add any needed config keys to the relevant board-specific `switch.toml.def`.
- Implement control/state behavior in `cpynodus_ii/features/switch_service.py`
  and GPIO binding in `cpynodus_ii/hardware/switch_adapter.py`.
- Update MQTT payload/discovery behavior only deliberately, with
  `docs/sensorius_contract.md`, `docs/mqtt.md`, and tests updated.
- Do not break existing channel `config/set`, `config/ack`, `config/result`,
  `event`, `state`, or availability topics without an explicit migration plan.

## Testing and Verification

Host-side verification uses `pytest`. It does not execute on-device
CircuitPython firmware.

### Web UI Browser Verification

- On the VS Code agent surface, do not attempt in-app Browser discovery or use
  the `browser:control-in-app-browser` skill. The in-app Browser is unavailable
  there; `IAB failed` and `No browser is available` are expected and do not
  justify retries, extension installation, or browser-data resets.
- Use paced, sequential `curl` requests as the default live-device web test.
  `curl` is sufficient for reachability, HTTP status, response-size, timing,
  endpoint-content, timeout, and listener-availability checks. Use a bounded
  request such as:
  `curl -sS --max-time 15 -o /dev/null -w 'status=%{http_code} bytes=%{size_download} connect=%{time_connect} start=%{time_starttransfer} total=%{time_total}\n' http://<device-ip>:8000/setup`.
- Correlate each live request with the active serial capture, normally
  `~/cu.usb*.log`. Check the boot version/profile first, then inspect render
  begin/ready heap values, `ETIMEDOUT`, `web_response_send_timeout`, timeout
  cleanup, listener restart, periodic GC, and web-health events. A browser or
  `curl` success alone is not enough to characterize device-side behavior.
- For a read-only NodusWeb sweep, request `/`, `/setup` twice, `/calibration`,
  `/switch-setup`, `/automations-ui`, `/info`, and `/current-data` one at a
  time. Allow each response and serial event to settle before the next request.
  Use repeated `/current-data` requests only as an explicit socket-release or
  listener-availability stress check, and report that pacing separately.
- In VS Code, use terminal-based Playwright with its bundled Chromium/headless
  shell only when DOM inspection, form interaction, responsive layout, or
  screenshots are actually required. Do not launch
  `/Applications/Google Chrome.app` directly with `--headless`, because doing
  so can trigger macOS GUI-registration crashes and user-facing crash dialogs.
- Safari-specific rendering remains an operator/manual validation unless an
  approved Safari-control surface is explicitly available. Do not claim that
  terminal Chromium verifies Safari behavior.
- In station mode, a web-enabled device is normally available at
  `http://<Network.HOSTNAME>.local:<Network.HTTPPORT>/setup`. In AP mode,
  connect to the device AP and use `http://192.168.4.1:8000/setup`.
- Normal MQTT profiles in cPyNodus II are intentionally headless. Do not treat
  an unavailable normal-runtime web UI as a defect unless the active profile
  is `nodusweb`, the device is in AP mode, or temporary OTA HTTP mode is
  expected.
- CircuitPython web servers are resource constrained. Use generous navigation
  and response timeouts, avoid parallel page loads or rapid polling, wait for
  the page to settle after each action, and retry a slow request only after the
  device has had time to recover.
- Begin with read-only inspection. Do not click Save, Restart, OTA, switch
  controls, or other state-changing actions unless the task explicitly
  authorizes them.
- For visual verification, use a viewport large enough to show the intended
  layout and capture expandable sections independently when documenting them.
  Report which browser surface was used and anything left unverified.

For changes, run applicable tests before claiming verification:

- General host-side verification: `pytest tests`
- Config/settings:
  `pytest tests/test_runtime_config.py tests/test_settings_bootstrap.py tests/test_persistence.py`
- MQTT/command behavior:
  `pytest tests/test_mqtt_client_adapter.py tests/test_command_intake.py tests/test_publish_cycle.py`
- Web routes/config:
  `pytest tests/test_web_routes.py tests/test_web_config.py tests/test_web_runtime.py tests/test_web_services.py`
- Network/recovery:
  `pytest tests/test_network_stack.py tests/test_recovery_policy.py tests/test_app_startup.py`
- OTA:
  `pytest tests/test_ota_state.py tests/test_ota_http.py tests/test_ota_package.py tests/test_ota_runtime.py`
- Docs-only edits: at minimum run `git diff --check`.

If hardware integration behavior changes, also run or document the relevant
manual routines under `testApparatus/`.

Manual behaviors worth validating when relevant:

- Missing SSID falls back to AP mode.
- Saving onboarding settings triggers reboot and Wi-Fi join.
- Sensor data publishes at the configured interval.
- Switch commands are honored and persisted.
- `switch.toml` remains the normal-runtime switch gate.
- Temporary network loss triggers recovery without corrupting config.
- Persistent Wi-Fi/MQTT faults escalate through the intended soft or hard
  reboot path.
- OTA prepare enters temporary HTTP-only mode only when the app filesystem is
  writable.

If you report verification, state exactly which test routines ran and whether
they passed.

## Tooling

- Primary lint config lives in `pyproject.toml`.
- Ruff settings:
  - line length `88`
  - target version `py38`
  - enabled rules `E`, `F`, `I`
- Prefer `rg` for code and docs searches.
- Use existing local patterns before adding abstractions.

## Versioning Rule

Update `cpynodus_ii/__init__.py::__version__` only when changing runtime code
that affects firmware behavior on-device.

Do not bump the version for docs-only changes, test-only changes, comments,
formatting, or other non-runtime repository edits.

If a change touches both runtime code and docs/tests, bump the version once,
using:

`v0.<year>.<doy>.<x>`

- `<year>`: 2-digit year
- `<doy>`: 3-digit day of year
- `<x>`: per-day incrementing patch counter

Rule:

1. Read the current version from `__init__.py`.
2. If `<year>` and `<doy>` match today, increment `<x>` by 1.
3. If the day changed, reset `<x>` to `1`.
4. Preserve zero padding.
5. Only update the version string, not unrelated lines.

Example:

- `v0.26.057.2` -> `v0.26.057.3` on the same day
- `v0.26.057.2` -> `v0.26.058.1` on the next day

## Practical Agent Defaults

- Start with `git status --short` and avoid overwriting user changes.
- Read existing code and tests before refactoring.
- Prefer targeted edits over broad rewrites.
- Keep docs, tests, templates, and runtime behavior in sync.
- Do not write to `/Volumes/CIRCUITPY`; the user is responsible for copying,
  editing, and deploying files on that mounted device volume.
- For docs-only work, do not bump the firmware version.
- For runtime work, add or update focused tests in the touched area.
- Keep final reports concrete: files changed, tests run, tests passed/failed,
  and any hardware validation still needed.
