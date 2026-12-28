# Architecture

## Direction

`cPyNodus_II` implements Nodus behavior from a narrower, easier-to-verify core
than the earlier flat-module firmware.

The architecture is split into three layers:

- `core`: transport, startup planning, settings, scheduling primitives
- `features`: sensor, switch, config, calibration, onboarding behavior
- entrypoints: `boot.py`, `safemode.py`, `code.py`, and `cpynodus_ii.app`

## Constraints

- `pico2w`: Raspberry Pi Pico2 W with CircuitPython 9.2.8 is verified
- `xesp32s3`: Seeed Studio XIAO ESP32-S3 Sense with CircuitPython 10.2.1 is verified
- MQTT transport must remain small and measurable
- Feature code should not own socket lifecycle
- Hot paths should minimize allocations and long-lived task retention

## Rebuild strategy

1. Characterize existing `cPyNodus` behavior.
2. Write tests that pin that behavior.
3. Implement the smallest slice needed to satisfy those tests.
4. Soak test on hardware before adding the next slice.

## AP vs normal mode

- AP mode is used when credentials are missing/invalid or station join fails.
- AP mode hosts minimal routes at `192.168.4.1:8000`, including `/setup`,
  `/config`, `/itaot-meta`, and `/itaot-init`.
- Normal mode connects to Wi-Fi and configures socket artifacts. `nodusweb`
  publishes the configured Nodus hostname through mDNS immediately; MQTT
  profiles do not start mDNS and keep broker access IP-literal.
- Normal-mode web routes are started only for `ACTIVE_PROFILE = "nodusweb"`;
  MQTT profiles run headless after provisioning.
- The initial `/` page imports only the compact status renderer. Configuration
  and automation renderers are imported on their independent routes after a
  garbage-collection pass and route-specific free-heap admission check.
- Settings are split into Network (`/setup`), Time (`/time-setup`), Profile &
  MQTT (`/mqtt-setup`), and Sensor Display (`/display-setup`). Each response
  builds only its own payload and form, and each save submits only those
  fields. `/setup` remains the Network entry point in AP and NodusWeb modes.
- The web poll loop treats malformed browser/TLS probes reported as
  `Unparseable raw_request` as recoverable and continues serving requests.
  TLS ClientHello probes sent to the plain HTTP port are discarded silently;
  other malformed requests remain visible in recovery diagnostics.
- Accepted sockets use nonblocking request reads with a 250 ms header window
  and a 500 ms declared-body window. TLS is identified from its record prefix
  and closed immediately. Response writes apply both CircuitPython
  `setblocking(False)` and `settimeout(0)` controls to the accepted client
  socket and use 256-byte chunks with a 25 ms cooperative
  pause between successful chunks, a one-second no-progress limit, and a
  five-second absolute deadline. A response failure immediately closes that
  client without blocking, logs the route, response progress, elapsed time,
  and heap state, then collects garbage. Two consecutive response timeouts restart only the HTTP
  listener on the current socket pool. Client-socket bad descriptors are logged with request-stage
  context and discarded. An unscoped bad descriptor restarts the listener.
  After a failed bind or listener restart, the web runtime retries at five-second
  intervals using the current socket pool.
  Unexpected poll failures move the web
  controller to `error`; periodic web health logging reports its phase, server
  presence, route count, and errors.
- A broken pipe scoped to a response send closes and collects that client
  without disabling HTTP polling. Other unexpected errors retain the existing
  controller-error behavior. Declared request bodies above 4096 bytes are
  closed before additional body reads and do not disable the listener.
- After every successfully sent HTTP response, the web controller collects
  garbage before accepting another request. On Pico2 W this promptly releases
  closed client-socket resources that can otherwise remain unavailable until a
  later periodic collection.
- Response transmission and final client close both remain nonblocking,
  preventing a stopped client or the Pico2 W TCP close path from holding
  `server.poll()`.
- Pico2 W hardware requires the explicit zero timeout in addition to
  `setblocking(False)` for response writes; using only the blocking flag can
  leave `send()` under the server's positive native timeout.
- Configuration rendering explicitly collects page-specific temporary objects
  after constructing the body and again before allocating the contiguous final
  document. The response still uses a fixed content length and bounded
  256-byte socket writes.
- Settings rendering joins and releases only the requested page's field
  fragments before wrapping the body. Profile options exist only on the MQTT
  page, and display rows only on Sensor Display. A guarded `MemoryError`
  reports its route, failing stage, and free heap.
- Status, Config, and Automation renderer modules are mutually exclusive in
  the module cache. Before rendering one page family, the runtime removes the
  other page-specific modules from `sys.modules` and the features package,
  then collects. Shared compact UI helpers remain resident.
- A page-specific renderer exception returns HTTP 500 and logs that page's
  failure without moving the web controller out of `ready`. Guarded heap
  exhaustion continues to return HTTP 503.
- In `nodusweb`, sensor acquisition runs from the shallow main loop on a
  60-second cadence. The web controller receives only the latest successful
  snapshot; HTTP request handlers never call sensor drivers. This avoids Pico2
  W Python-stack exhaustion in the deeper HTTP dispatch/response call path.
- Status refreshes and switch requests share one browser-side in-flight guard.
  Refreshes schedule their successor after completion, with a 12-second abort
  timer. Hidden pages pause polling; page departure aborts the active request.
  Aborting a browser request does not undo a device-side switch command.

## Filesystem transaction boundaries

Before factory bootstrap interprets missing configuration as a new device,
writable startup restores retained TOML backups from interrupted rotations.
Factory bootstrap verifies template fields and staged output. It records
staged sensor and switch files before installing either one so a later
writable boot can finish both. A factory configuration error stops startup
before the network stack is created.
Writers close their handles before a flat commit helper synchronizes, rotates,
and installs files. No new asynchronous writer, callback layer, or recursive
persistence path is introduced. See [configuration recovery](./configuration.md#filesystem-write-recovery).
Software-requested hard resets and soft reloads attempt a filesystem sync while
preserving the existing recovery decisions and reboot depth. Physical power-loss
validation remains separate from host tests.

## Network Startup Path

The current network startup path is intentional and stability-sensitive:

1. Load settings and perform factory/profile reset work before network objects
   are created.
2. Consume any soft-reload cleanup marker and cycle station/AP state before
   rebuilding Wi-Fi artifacts on warm starts.
3. Check private OTA state before normal profile startup so OTA mode can join
   Wi-Fi with the smallest possible runtime surface.
4. Build the `NetworkStack` once from the resolved runtime config. Station
   startup uses a preconnect scan and targeted connect hints when possible.
5. Fall back to AP recovery before starting feature services when station join
   fails.
6. Resolve `MQTT.BROKER_IP` from `MQTT.BROKER` when MQTT is enabled, before the
   MQTT adapter is built. A successful resolution uses the first unique address
   as the runtime target without opening extra broker verification sockets. The
   normal MQTT preflight/connect path is the reachability check. On RWFS, after
   MQTT connects successfully, Nodus makes a best-effort scalar TOML update for
   the runtime `BROKER_IP`. A failed resolution keeps any existing broker IP
   target as the MiniMQTT target. On Pico 2 W CircuitPython, hostname
   resolution may expose only one address for a multi-interface broker host;
   current firmware does not keep a configured alternate broker target.
7. Create the MQTT adapter from the network stack's current socket pool and SSL
   context, then run MQTT preflight/probe logic before MiniMQTT owns the socket.
8. Start sensor, switch, web, NTP, and MQTT loops from that single startup
   plan. NTP sync is attempted once normal network/socket artifacts are ready;
   MQTT startup publish and subscription queues do not block the first NTP
   attempt.
9. Keep mDNS out of MQTT profiles. Hostname publishing is limited to
   `nodusweb` and temporary OTA HTTP mode so the long-lived MQTT socket path
   does not share constrained board radio/socket state, especially on Pico2 W,
   with an mDNS server.

This ordering matters on supported boards, and especially on Pico2 W. Socket
pools, SSL contexts, mDNS/DNS, and MiniMQTT state are tied to the current radio
mode. Starting features before the network phase is known can leave stale
sockets, partial AP/station state, or feature-owned network objects that
recovery cannot replace cleanly. Keeping network ownership in `core.network`
lets recovery rebuild socket artifacts, reset station mode, manage HTTP-mode
mDNS, tear down mDNS, or enter AP mode without sensor, switch, web, or
calibration code trying to manage the radio directly.

## Profiles

- `sensorius` is the networked profile used by Sensorius onboarding and management.
  - MQTT is enabled.
  - NTP sync is started.
  - Broker settings come from `[MQTT]`.
  - Runtime metadata and sensor data are published over MQTT.
  - Webserver startup is intentionally skipped in this profile.
- `weewx` is a networked MQTT profile.
  - MQTT is enabled.
  - NTP sync is started.
  - Broker settings come from `[MQTT]`.
  - Webserver startup is intentionally skipped in this profile.
- `homeassistant` is a networked MQTT profile.
  - MQTT is enabled.
  - NTP sync is started.
  - Broker settings come from `[MQTT]`.
  - Home Assistant behavior is further configured in `[HomeAssistant]`.
  - Webserver startup is intentionally skipped in this profile.
  - Devices are expected to be provisioned through AP/nodusweb mode before switching into this profile.
- `uwn` uses the shared MQTT startup plan and `[MQTT]` broker settings.
  - NTP sync starts in station mode, and the normal-mode webserver is disabled.
  - The existing MQTT publish cycle supplies Nodus sensor data to Universal
    Weather Node's generic JSON network-sensor input.
- `nodusweb` is the default local-only profile.
  - Webserver startup is started in this profile.
  - NTP sync is started after normal network bring-up.
  - MQTT startup is skipped; the device will run without an MQTT broker.
  - When a switch is present, the local automation evaluator consumes the
    latest shallow-loop sensor sample on a five-second gate. It adds no task,
    sensor poll, socket, or MQTT path.

## Current Feature Slices

- Factory bootstrap creates `settings.toml` plus only the detected live sensor
  and switch TOML files from the deployed `boards/` templates.
- I2C sensors support `aht`, `apvpd_aht`, `apvpd`, `aqi`, `avpd`, `co2`, and
  `lux`.
- Soil sensors use `sensor_soil.toml` and support one or two RS485 channels
  through `[Modbus.CH1]` and `[Modbus.CH2]`.
- Switch runtime supports up to two GPIO relay channels, gated by `switch.toml`
  plus populated and grounded per-channel `SWITCH_N_ENABLE_PIN` entries.
- MQTT runtime supports startup `meta`, split `meta/switch`, heartbeat,
  availability, sensor data, device `config/set`, switch `config/set`,
  calibration commands, log transfer, and OTA prepare.
- MQTT device config, calibration, and channel switch mutations are dispatched
  through lazy shallow handlers. Sensorius mutations carry one scalar key per
  command; persistence streams one TOML file through a transactional temporary
  file and does not load or serialize a full TOML document.
- OTA uses signed `nodus-fwupdate/v2` MQTT state only to request prepare mode.
  The temporary HTTP-only runtime authenticates the exact signed manifest and
  one-use session before accepting package bytes.
- Recovery logic handles AP idle timeout, Wi-Fi reassociation windows, MQTT
  rebuild/reconnect windows, repeated MQTT connect failures, low-memory MQTT
  failures, and repeated sensor-not-found errors.

## Recovery and Reboot Semantics

Recovery is deliberately layered so transient faults do not immediately reboot
the device:

- Wi-Fi recovery first retries reassociation. After repeated scan-miss or
  unknown-station failures, recovery resets station mode, rebuilds socket
  artifacts, and retries with a short reconnect window. If a previously good
  Wi-Fi link cannot recover within the bounded window, the runtime escalates.
- MQTT recovery first closes or rebuilds the MQTT client and refreshes socket
  artifacts while the station link is still healthy. Plain broker outages are
  paced more slowly after the initial recovery window so Nodus does not spin on
  an offline broker.
- MQTT CONNECT alone is not a recovery checkpoint. A connection generation is
  operational only after its startup publishes and device/switch subscriptions
  drain successfully. Recovery elapsed time and failure counters remain active
  across connections that time out waiting for SUBACK.
- The MQTT CONNECT packet carries a retained offline Last Will on the device
  heartbeat topic. Raw preflight probes deliberately omit the Will so closing a
  successful probe cannot create a false offline event.
- The raw SUBACK wait accepts and delivers at most eight interleaved MQTT
  packets, including retained PUBLISH messages. This prevents retained command
  delivery from being misclassified as an unexpected SUBACK while keeping the
  constrained startup path bounded.
- The raw PUBACK wait accepts at most eight interleaved QoS 0/1 PUBLISH or
  PINGRESP packets before the matching ACK. PUBLISH messages enter the existing
  receive queue for normal shallow command dispatch; QoS 1 messages receive
  their protocol PUBACK. No feature handler executes inside the reader.
  Bodies are capped at 4096 bytes before allocation. An absolute one-second
  deadline is checked before and after native reads and is not renewed by
  partial reads or interleaved packets. Native calls cannot be preempted if
  they overrun. Socket timeout configuration/restoration stays on the existing
  caller path; malformed packets and failed waits enter existing recovery.
- Pre-operational MQTT recovery is bounded. Slow startup publishes, errno 119
  socket-progress failures, errno 116 CONNECT/SUBACK timeouts, and associated
  errno 12 allocation failures share the same recovery episode. The first
  failure rebuilds MQTT, the second also cycles station/radio state and rebuilds
  socket artifacts, and the third requests a soft reload so the warm-start
  cleanup and conditioning path can run. An NVM counter permits at most two of
  those targeted warm reloads. Continued failure after warm attempt two uses
  hard reset. The counter clears only at the operational-generation checkpoint
  or on a true power-on.
  Pending startup publications are reused across those connection generations
  instead of appending duplicate retained identity and data work. Each reconnect
  uses a clean MQTT session, so device command subscriptions are rebuilt in full,
  including topics whose SUBACK succeeded on the previous connection. Switch
  subscriptions are scheduled again after pending publications and device
  subscriptions drain. An empty subscription queue from the previous session
  does not establish readiness on the new session.
- A QoS 1 startup publish that times out waiting for PUBACK enters this ladder
  immediately. Errno 12 reported by either TCP preflight or raw MQTT CONNECT
  advances the same in-memory startup-failure count rather than remaining an
  unclassified reconnect.
- Retained startup publishes are paced by 350 ms. During the current hardware
  diagnostic period, retained device `meta`, `meta/config`, and `meta/switch` use QoS 1 and
  wait for PUBACK. Raw sends emit at most four slow-chunk records per packet,
  and only for chunks taking at least 250 ms; records include topic, packet and
  chunk sizes, chunk number, returned byte count, and elapsed time.
- A publish taking at least five seconds is treated as a stalled MQTT
  operation even when the socket eventually reports that it accepted every
  byte. This catches poisoned Pico 2 W sessions whose blocking sends return
  just below the CYW43 stack's approximately ten-second boundary and routes
  them into the existing MQTT recovery ladder.
- A stalled MQTT publish followed by `Socket not managed` or `Out of sockets`
  during client close is treated as native socket corruption. The runtime hard
  resets immediately instead of reconnecting on socket state that has already
  lost ownership consistency. On a failed raw QoS 1 publish, the adapter
  measures the send separately from the PUBACK wait so a timeout after a
  stalled send still reaches this recovery path.
- MQTT preflight distinguishes several cases before MiniMQTT connect:
  TCP failure, raw MQTT CONNACK timeout, and socket-progress/stuck-socket
  patterns. Those cases can trigger socket refresh, station reset, adapter
  rebuild, a targeted `wifi.radio.enabled` power cycle, or escalation depending
  on elapsed time and failure count.
- Sensor-not-found recovery tries bounded reinitialization before rebooting.
  NodusWeb uses its existing 60-second sample to advance this recovery window.
- Raw MQTT poll and SUBACK reads reject packet bodies over 4,096 bytes and
  reads that finish outside a one-second window. Interleaved packets share the
  SUBACK deadline.

Soft reboot means `supervisor.reload()`. Before a soft recovery reload, Nodus
tries to stop the web runtime, close or disconnect MQTT, stop feature services,
tear down station networking, collect garbage, and set a warm-start cleanup
marker. On the next startup, the marker causes station/AP state to be cycled
before normal network initialization. This is the quick recovery path for
app-level socket or MiniMQTT state that can be cleared without power-cycling the
microcontroller.

Hard reset means `microcontroller.reset()`. It is used when the failure may
live below the Python app or when the runtime needs the radio/socket stack
fully reset. Current hard-reset recovery reasons are:

- AP idle timeout
- Wi-Fi recovery timeout
- Wi-Fi after-ready failure
- MQTT recovery timeout
- repeated MQTT connect failures
- stalled MQTT publish with invalid native socket ownership
- MQTT client memory allocation failures
- repeated sensor-not-found errors

CircuitPython hard faults occur below the Python exception boundary and enter
safe mode without running `boot.py` or `code.py`. Root `safemode.py` permits at
most two automatic resets for `SafeModeReason.HARD_FAULT`, tracked in NVM. The
normal runtime clears that attempt count only after 60 seconds of stable
execution. Other safe-mode reasons remain stopped for operator inspection.

For repeated MQTT connect failures, Nodus also uses an NVM marker to avoid an
immediate hard-reset loop. The first persistent stuck-socket/CONNACK failure can
reset the MCU; if the same marker is still present too soon on the next boot,
the runtime defers another hard reset and keeps recovery bounded.

The soft reload path still matters even with hard resets in the policy. It is
faster, preserves the ability to log and shut down cleanly, and is appropriate
when recovery has enough confidence that a clean app reload plus warm-start
radio cleanup will clear the socket issue. Hard reset is reserved for the cases
where field behavior suggests board radio/socket state may outlive a normal
reload. This has been especially important on Pico2 W.

Recovery decisions write directly to the bounded log writer after the MQTT
adapter returns. A planned reset records its depth and reason. Fatal exceptions
use the traceback writer. Both files carry the same per-boot identifier and
monotonic uptime. The failure-record fields are documented in `docs/README.md`.

`tests/test_app_reboot_logging.py` measures the firmware call depth from the
MQTT recovery handler through diagnostic formatting, append, and rotation.
For board validation, correlate the serial capture and both logs across a
reconnect during the MQTT soak described in `testApparatus/mqtt_soak_test.md`.
Check the next scheduled publish at the broker and the serial capture for
`pystack exhausted`.

## Operator halt

Device MQTT `config/set` with `halt = true` and NodusWeb `POST /halt` share an
app-owned halt path. Handlers request halt; they do not close sockets or
interrupt file operations. File writers and request/command handlers run
synchronously, so the app enters halt after the active transaction returns,
including closes and final renames. Command intake stops at the accepted halt,
and steady state skips remaining background work. Web halt is checked after
`server.poll()` returns, allowing the response send/close attempt to finish;
it takes precedence over a pending web reboot and recovery evaluation.

Halt disables auto-reload, stops HTTP and sensors, calls `os.sync()`, attempts
MQTT completion/offline publications, closes MQTT, and tears down networking.
MQTT draining stops after 32 sends or eight seconds between operations; an
individual operation retains its existing socket timeout, so eight seconds is
not an absolute shutdown deadline. No reconnect or recovery is run during halt.
The app holds the switch service and GPIO handles without deinitialization,
then uses `time.sleep(1)` indefinitely outside the async scheduler. No halt
marker or switch state is written. Normal startup resumes on power cycle.

Serial `halt phase=halted filesystem_sync=ok relays=held` is the local
completion indication. Sync failure is reported as `filesystem_sync=failed`.
The HTTP response acknowledges a request, while a successful MQTT halted
result indicates application file sync is complete. Hardware verification of
file integrity, relay levels, and broker-visible replies is still required;
see `testApparatus/halt_validation.md`.

## Developer Note: MQTT-First Onboarding and Runtime Metadata (2026-02-24)

- Add Device provisioning uses `POST /itaot-init` only for AP bootstrap (Wi-Fi + MQTT seed + reboot).
- After reboot, onboarding and config apply are MQTT-authoritative:
  - `nodus/<device_id>/onboard/hello`
  - `nodus/<device_id>/config/set`
  - `nodus/<device_id>/config/ack`
  - `nodus/<device_id>/config/result`
- Nodus TOML files are the source of truth for accepted device configuration.
- Retained `nodus/<device_id>/meta` is the compact authoritative startup snapshot and is published on successful MQTT startup/reconnect.
- The current Nodus station IPv4 in retained `meta.network.ipv4addr` comes from
  the active `NetworkStack` at publish time. It is runtime state only and is not
  part of TOML configuration persistence.
- Retained `nodus/<device_id>/meta/switch` carries switch channel control topics,
  physical pins, and override settings in the startup identity batch.
- Retained `nodus/<device_id>/meta/config`, advertised by `meta.config_topic`,
  carries full calibration, display, Time, and HomeAssistant snapshots. Keeping
  these outside compact `meta` preserves its tested Pico2 W packet-size guard.
- After startup, accepted runtime config writes emit correlated non-retained
  `nodus/<device_id>/meta/patch`. Successfully persisted changes also mark
  retained metadata dirty. The steady-state coordinator only marks pending
  topics in the live app; snapshot allocation runs from the main loop after
  that coordinator and command stack return. It builds and serializes one
  snapshot after command replies/subscriptions drain, releases its dictionary,
  and queues one UTF-8 buffer. The next snapshot waits for queue drain. Failed
  snapshot builds remain pending; MQTT send retries use the existing adapter.
  Volatile writes do not claim to update the saved configuration snapshot.
- Runtime liveness and device materialization should come from MQTT heartbeat/availability/data topics.
- `GET /itaot-meta` remains as optional fallback metadata for user-initiated enrichment, not background polling.
- `nodusweb` remains the only normal-mode profile that starts the built-in web server.
