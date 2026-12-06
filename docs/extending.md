# Extending cPyNodus_II

Configuration selects the sensor, the hardware adapter opens the bus, and the
sensor service starts the driver and returns readings under stable Nodus metric
names. The same snapshots feed NodusWeb and the MQTT publish path.

Before editing, follow the contract review in [AGENTS.md](../AGENTS.md#start-here).
Factory auto-detection changes startup and configuration persistence. Obtain
operator approval for that behavior before editing the runtime. The operator
handles deployment and changes to the mounted device volume.

## Add a Manually Configured I2C Sensor

Use the existing single-sensor AHT10/AHT20 path (`DEVICE = "aht"`) as the
reference for a new driver.

1. **Stage the driver.** Add the CircuitPython driver and any missing dependencies
   to `LIB_MANIFEST` in [scripts/nodus_mpy.sh](../scripts/nodus_mpy.sh).
   AHTx0 uses `adafruit_ahtx0.mpy`. Check the selected bundles in the sibling
   `mcu_libs` checkout and build each supported target with
   `scripts/nodus_mpy.sh --target <target>`. The verified defaults are Pico2 W
   with CircuitPython 9.2.8 and XIAO ESP32-S3 Sense with 10.2.1. Confirm the
   driver and dependencies are present under `build/firmware/<target>/lib/`.

2. **Configure the device.** Have the operator copy the matching board template
   to the live root `sensor_i2c.toml` and set the applicable sections. This
   excerpt configures AHTx0 on the first Pico2 W I2C bus.

   ```toml
   [Sensor]
   DEVICE = "aht"

   [I2Cbus]
   I2C_BUS = 0
   I2C_SCL = "GP1"
   I2C_SDA = "GP0"
   I2C_ADDR = 56 # 0x38

   [Display]
   METRIC_1 = "Temperature"
   METRIC_2 = "Rel-Humidity"
   ```

   Use `SCL` and `SDA` for the XIAO default bus. On the second Pico2 W bus,
   use `I2C_BUS = 1`, SCL `GP3`, and SDA `GP2`. See the [board pinouts](pinout.md).
   Keep the board templates generic. Add new schema keys or supported device
   comments when needed. Put sensor-specific values in the live file or in
   factory detection defaults.

3. **Reuse config loading and binding.** `Settings._detect_sensor()` in
   [settings.py](../cpynodus_ii/core/settings.py) loads a nonempty I2C `DEVICE`
   and the bus settings into `DetectedSensor`.
   [plan_sensor_initialization()](../cpynodus_ii/features/sensor.py) checks the
   pins and address, and [bind_sensor_hardware()](../cpynodus_ii/hardware/sensor_adapter.py)
   opens the bus. A new driver on an existing bus with the same config fields
   can reuse these steps. Extend the loader and the models in
   [config.py](../cpynodus_ii/core/config.py) if the sensor needs new fields,
   such as calibration values under `[Calibration.Device]`.

4. **Start the driver and read a snapshot.** In
   [sensor_service.py](../cpynodus_ii/features/sensor_service.py), add the device
   branch in `_start_i2c_sensor_service()`. Follow AHTx0's lazy `_load_module()`
   call, missing-driver error, and constructor using the bound transport and
   configured address. Put the matching read branch in
   `_read_ready_sensor_snapshot()`. The public `read_sensor_snapshot()`
   handles failure reporting. AHTx0 applies temperature and humidity offsets,
   omits unavailable values with `_compact_metrics()`, and returns through
   `_ready_sensor_snapshot()`, which reports an error for an empty result.
   Keep bus fallback and teardown in the existing service path.
   Use [derived_metrics.py](../cpynodus_ii/features/derived_metrics.py) when
   calculated values are needed.

5. **Check the public metrics.** Document stable names and units in
   [Supported Sensor Types and Metrics](README.md#supported-sensor-types-and-metrics)
   and update the [configuration reference](configuration.md) for the new
   `DEVICE` and any new fields. Check display defaults and the MQTT data payload
   for the new keys. For Home Assistant, check units, device class, and state class
   in `build_homeassistant_discovery_plan()` in
   [payloads.py](../cpynodus_ii/features/payloads.py). Update
   `DetectedSensor.hardware` if the concrete hardware family should appear in
   retained `meta` and `/itaot-meta`. Keep externally visible changes aligned
   with the [Sensorius contract](sensorius_contract.md).

## Add Factory Auto-Detection

Add this step when the operator expects factory bootstrap to recognize the
new hardware and write its live configuration.

1. In [settings.py](../cpynodus_ii/core/settings.py), extend
   `Settings._detect_factory_sensor()` to identify the device and return its
   bus, pins, and address. A single AHTx0 at `0x38` maps to `aht`. Two on the
   Pico2 W factory buses map to `apvpd_aht` before single-device matching.
   Check detection priority and address conflicts. For example, `0x10` already
   maps to `lux` (VEML7700). Shared addresses need a reliable way to distinguish
   the hardware or an explicitly configured device.
2. Add factory display defaults in `_FACTORY_SENSOR_DISPLAY_DEFAULTS`.
   `_bootstrap_i2c_sensor()` uses the board template, writes the detection
   result, and fills blank display slots. Bootstrap also seeds device identity.
3. Extend [test_settings_bootstrap.py](../tests/test_settings_bootstrap.py) with
   fake bus scans for target detection and a check of the generated live TOML.
   Cover existing detection paths affected by an address or priority change.
   For hardware validation, have the operator use a clean test filesystem
   without live sensor or switch TOML files so factory detection runs.

## Extend RS485 or Add a UART Sensor

For a **variant of the existing soil sensor**, use `DEVICE = "soil"` in
`sensor_soil.toml`. Follow the [Soil RS485 configuration](configuration.md#soil-rs485-channels)
for `SOIL_VARIANT`, address, baud, register map, and scales. Use the existing
configuration fields if they can describe the probe. For changes in how values
are decoded, follow `SoilModbusClient` and the existing read and scaling logic in
[soil_sensor_service.py](../cpynodus_ii/features/soil_sensor_service.py). If
factory detection is in scope, review `_probe_soil_rs485()` and
`_bootstrap_soil_sensor()` in settings. Preserve the single-channel metric names
and dual-channel `CH1`/`CH2` prefixes.

For a **distinct Modbus device type**, plan how settings select the device and
how the service dispatches reads. The current settings loader selects the RS485
path for `DEVICE = "soil"`, and the RS485 service dispatch calls the soil service.
Reuse the UART binding and Modbus client where the protocol fits. A new
non-Modbus UART interface also needs explicit support in `DetectedSensor`,
`plan_sensor_initialization()`, `build_sensor_runtime()`,
`bind_sensor_hardware()`, and the service startup and snapshot dispatch.

## Validate the Sensor Extension

1. Run focused host tests using fake drivers and buses. Use
   [test_feature_services.py](../tests/test_feature_services.py) for startup,
   expected readings, missing drivers, read failures or empty metrics, and
   driver and bus cleanup. Use
   [test_feature_initialization.py](../tests/test_feature_initialization.py) for
   initialization and [test_hardware_adapters.py](../tests/test_hardware_adapters.py)
   for bus binding. Use [test_runtime_config.py](../tests/test_runtime_config.py)
   for new config fields and [test_publish_cycle.py](../tests/test_publish_cycle.py)
   for MQTT data or Home Assistant discovery changes. Then run `pytest tests`.
2. Have the operator run the applicable diagnostic with the normal firmware
   stopped. [test_i2c_sensor.py](../testApparatus/test_i2c_sensor.py) can confirm
   bus and address and sample supported drivers. Extend its sampling path if
   needed for a new driver. [test_soil_sensor.py](../testApparatus/test_soil_sensor.py)
   can probe register layouts on the Pico2 W dual-channel RS485 hat.
3. After operator deployment, record the board, CircuitPython and firmware
   versions, profile, and test duration. Verify startup, check readings and units
   over several publish intervals, and record available heap. Check the display
   in NodusWeb if applicable. For MQTT, capture the expected broker-visible
   topic and payload, including discovery or retained metadata where changed.
   Report host results and device observations separately.

## When to Change Configuration Docs

Update `docs/configuration.md` whenever you add or change:

- a TOML section
- a TOML key
- a valid `DEVICE` value
- a metric name users are expected to put in `[Display]`
- a calibration field
- a register map or scaling rule

Also update the relevant template:

- I2C sensors: `boards/<target>/templates/sensor_i2c.toml.def`
- soil/Modbus sensors: `boards/<target>/templates/sensor_soil.toml.def`

## Add a New Switch or Relay Type

Switch support is intentionally simpler than sensor support. Runtime switch
state lives in `cpynodus_ii/features/switch_service.py`, while hardware pin
binding lives in `cpynodus_ii/hardware/switch_adapter.py`.

For a new switch behavior:

1. Add any needed settings to `boards/<target>/templates/switch.toml.def`.
2. Load them in `cpynodus_ii/core/settings.py`.
3. Implement control/state behavior in the switch service or adapter.
4. Update MQTT payload or discovery behavior if the public contract changes.
5. Update `docs/configuration.md` and this document.
6. Add host tests for the new behavior.

Do not silently change existing switch topics or config keys. Deployed devices
and Sensorius may already depend on them.

## CircuitPython Tips

- Use CircuitPython-compatible drivers and APIs only.
- Keep imports and objects small; board memory is limited.
- Avoid large inline JSON, HTML, or lookup tables.
- Prefer simple property reads over complex background workers.
- Add short docstrings to public functions and classes.
- Do not use CPython-only modules.
- Test with fake modules on the host, then test on real hardware.
