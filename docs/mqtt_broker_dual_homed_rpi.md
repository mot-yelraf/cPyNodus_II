# MQTT over Wi-Fi on a dual-homed Raspberry Pi

Use a dedicated MQTT hostname when your Raspberry Pi runs Mosquitto and is
connected to the network over both Ethernet and Wi-Fi. A Pi's ordinary
`.local` name can resolve to either interface. Pico 2 W uses the first IPv4
address its resolver returns and looks up the broker again during recovery.
That can send successive connection attempts to different addresses.
[How Nodus resolves its broker](./configuration.md#mqtt-section)

The setup below gives MQTT its own mDNS name that follows the Pi's Wi-Fi
address. Ethernet can stay connected, and the router needs no changes. The
Pi and Pico must be on a local network that passes mDNS traffic between them.

| Purpose | Example |
| --- | --- |
| Pi's existing name | `sensorius-hub-1.local` |
| Additional MQTT name | `sensorius-hub-1-mqtt.local` |
| Wi-Fi interface and address | `wlan0`, `10.0.0.241` |
| Ethernet interface and address | `eth0`, `10.0.0.242` |

Use a unique MQTT name for each Pi. Replace the example name and interface
below for your installation.

## Prepare the Pi

Run these commands on Raspberry Pi OS:

```bash
sudo apt install avahi-daemon avahi-utils
sudo systemctl enable --now avahi-daemon
ip -4 -br address show wlan0
ip -4 -br address show eth0
sudo ss -ltnp '( sport = :1883 )'
```

Find the Wi-Fi IPv4 address in the `wlan0` output. Check that Mosquitto listens
on it or on all IPv4 addresses (`0.0.0.0`). If Mosquitto listens only on
localhost or the Ethernet address, update its listener to serve the Wi-Fi
address while preserving the broker's authentication and access controls.
Use your configured port in the `ss` command if it differs from `1883`.
[Mosquitto listener settings](https://mosquitto.org/man/mosquitto-conf-5.html)

## Publish the MQTT name at boot

The script checks the current Wi-Fi IPv4 address every five seconds. It
replaces the mDNS registration when the address changes and withdraws the
registration when the address disappears. Avahi publishes a direct address
record for the MQTT name. The usual Pi hostname continues to work for other
services. [Avahi address publisher](https://manpages.debian.org/trixie/avahi-utils/avahi-publish.1.en.html)

```bash
sudo tee /usr/local/bin/publish-nodus-mqtt-name >/dev/null <<'SCRIPT'
#!/bin/bash
interface=wlan0
name=sensorius-hub-1-mqtt.local
published_ip=
publisher_pid=

while true; do
    wifi_ip=$(ip -4 -o addr show dev "$interface" scope global |
        awk 'NR == 1 {split($4, addr, "/"); print addr[1]}')

    if [[ "$wifi_ip" != "$published_ip" ]] ||
        { [[ -n "$publisher_pid" ]] && ! kill -0 "$publisher_pid" 2>/dev/null; }; then
        if [[ -n "$publisher_pid" ]]; then
            kill "$publisher_pid" 2>/dev/null || true
            wait "$publisher_pid" 2>/dev/null || true
        fi
        publisher_pid=
        published_ip=$wifi_ip
        if [[ -n "$wifi_ip" ]]; then
            avahi-publish-address -R "$name" "$wifi_ip" &
            publisher_pid=$!
        fi
    fi
    sleep 5
done
SCRIPT

sudo chmod 755 /usr/local/bin/publish-nodus-mqtt-name
```

The unit below runs under the account used to set it up. Run this block from
your normal Pi login shell.

```bash
sudo tee /etc/systemd/system/nodus-mqtt-name.service >/dev/null <<UNIT
[Unit]
Description=Publish the Nodus MQTT hostname for the Pi Wi-Fi address
Requires=avahi-daemon.service
After=avahi-daemon.service

[Service]
User=$(id -un)
ExecStart=/usr/local/bin/publish-nodus-mqtt-name
Restart=on-failure

[Install]
WantedBy=multi-user.target
UNIT

sudo systemctl daemon-reload
sudo systemctl enable --now nodus-mqtt-name.service
systemctl is-active nodus-mqtt-name.service
journalctl -u nodus-mqtt-name.service -n 20 --no-pager
```

The journal should show `Established under name 'sensorius-hub-1-mqtt.local'`.
From another machine on the Pico's network, check that the name resolves to
the Pi's Wi-Fi IPv4 address. Run one of the following:

```bash
# Linux with avahi-utils
avahi-resolve-host-name -4 sensorius-hub-1-mqtt.local

# macOS. Press Ctrl-C after the answer appears.
dns-sd -G v4 sensorius-hub-1-mqtt.local
```

## Point Nodus at the Wi-Fi broker name

In the device's existing `[MQTT]` section, set:

```toml
BROKER = "sensorius-hub-1-mqtt.local"
```

For Sensorius onboarding, use the same name as `mqtt.broker_host`. Nodus uses
that hostname for lookups and refreshes `BROKER_IP` from the result. Changing
only `BROKER_IP` while using the ordinary Pi hostname leaves the broker
subject to either address being selected again.
[Sensorius onboarding](./sensorius_contract.md#ap-bootstrap)

Restart the Pico with both Pi interfaces active. In the serial log, check that
`mqtt broker_ip` shows the MQTT hostname and the Wi-Fi address and that
`mqtt operational` follows. Confirm a fresh sensor or availability message
at the broker. After a DHCP address change, verify that the alias resolves to
the new Wi-Fi address and that the Pico can reconnect without reprovisioning.

If the hostname resolves correctly but MQTT still times out, compare a
restart with both Pi interfaces active against a restart with Wi-Fi alone.
Hold the MQTT destination fixed and capture CONNECT, CONNACK, and the first
metadata PUBLISH and PUBACK at the broker. On Linux, selecting a destination
address leaves ARP and the reply path under the Pi's routing policy.
[Broker capture procedure](../testApparatus/mqtt_soak_test.md#broker-capture) ·
[Linux ARP and routing behavior](https://docs.kernel.org/6.18/networking/ip-sysctl.html)
