**English** · [繁體中文](README.zh-TW.md)

# lightbar2mqtt

Control a [Xiaomi Mi Computer Monitor Light Bar](https://www.mi.com/global/product/mi-computer-monitor-light-bar/) over MQTT and from Home Assistant. An ESP32 with an nRF24 module imitates the bar's own remote, and keeps listening to the real one.

This is a fork of [ebinf/lightbar2mqtt](https://github.com/ebinf/lightbar2mqtt) (MIT, © 2024 Erik Borowski), kept as a standalone copy. The upstream history is here in full, all 14 commits by Erik Borowski and the other contributors, and `LICENSE` carries both copyright lines. The base project is theirs. My additions are a BME280 + SCD41 room sensor on the same board, a PlatformIO build, an ESP32-C3 port, OTA updates and the fixes below.

```mermaid
flowchart LR
    HA["Home Assistant"] <-->|MQTT| E["ESP32 + nRF24"]
    E -->|"2.4 GHz"| B["Light bar"]
    R["Original remote"] -->|"2.4 GHz"| E
    R -.->|"only if the serials match"| B
```

Give the bar the same serial as your remote and both can control it, but Home Assistant will not hear about what the remote did. Give it a different serial and pair it: the ESP32 becomes the only thing that changes the bar, and the remote turns into six extra Home Assistant triggers.

A command is one JSON message:

```text
lightbar2mqtt/l2m_<MAC>/0x<serial>/command
{"state": "ON", "brightness": 15, "color_temp": 153}
```

## The first ON was getting lost

A bar that has been switched off puts its receiver to sleep. The first packet wakes it and is not executed. Home Assistant had already flipped to "on", so the next toggle lit the lamp while the screen said "off".

Repeating the packet for longer did not help, because every repeat carries the same package id and the bar drops duplicates. Version 0.3.3 wakes it with a command that changes nothing, waits a second, and then sends ON as a new packet. Sending ON twice would have switched it off again whenever the first one did land.

```mermaid
sequenceDiagram
    participant E as ESP32
    participant B as Light bar (off, asleep)
    Note over E,B: Before: a longer burst
    E->>B: ON, one package id, repeated for 1.5 s
    Note right of B: first copy wakes it, the rest are duplicates
    Note over E,B: 0.3.3
    E->>B: dim by 0 steps (does nothing)
    E->>E: wait 1 s
    E->>B: ON, a new package id
    Note right of B: lights up
```

## Two more faults

**The Wi-Fi link kept dropping.** Ping swung between 4 ms and 157 ms and the board reconnected to the broker several hundred times a day. The ESP32 default, modem sleep, parks the radio between beacons. This board runs from a cable, so sleep is now off; the MQTT keepalive is 60 s instead of 15 s, and Home Assistant discovery messages are streamed, because at 650 to 900 bytes they did not fit the 256-byte publish buffer and were dropped silently.

**Removing a remote listener never compared anything.** The comparison was `nullptr == nullptr`, so it always removed the first one. More on both in [docs/fixes.md](docs/fixes.md).

## Build / run

You need:

- the light bar, model MJGJD**01**YL (without BLE/Wi-Fi). The MJGJD**02**YL will not work
- an ESP32 or ESP32-C3, and an nRF24 module (tested with nRF24L01)
- optionally a BME280 and/or a Sensirion SCD4x on one I2C bus

On an ESP32-C3 with PlatformIO:

```sh
cp config-example-c3.h config.h
pio run -e esp32-c3-pro-mini -t upload
```

Edit `config.h` before the upload. **The C3 example turns OTA on with the password `CHANGE_ME`**: set your own, or delete the line. `platformio.ini` has no environment for a plain ESP32; use `config-example.h` and the Arduino IDE, as in [Setup](docs/setup.md).

Then open the serial monitor at 115200 baud and press or turn the remote. The board prints the remote's serial; put it in `config.h` and upload again.

| Topic | |
|---|---|
| Wiring, Arduino IDE steps, pairing | [setup.md](docs/setup.md) |
| MQTT topics, payloads, Home Assistant | [mqtt-topics.md](docs/mqtt-topics.md) |
| Room sensors | [environment-sensors.md](docs/environment-sensors.md) |
| PlatformIO build | [platformio-build.md](docs/platformio-build.md) |
| ESP32-C3 pins | [esp32-c3-port.md](docs/esp32-c3-port.md) |
| OTA updates | [ota-updates.md](docs/ota-updates.md) |
| The Wi-Fi and listener fixes | [fixes.md](docs/fixes.md) |

## Limits and open items

- The bar never reports its state. The project assumes it is on when the ESP32 starts. If Home Assistant shows the opposite of reality, turn the device on in Home Assistant and power-cycle the bar.
- Some presses on the remote are missed, so do not build an automation that needs every one; a second or third try normally works. This is one more reason to decouple the remote.
- Each switch-on keeps the main loop busy for about 1.4 s, and remote presses in that window can be lost.
- The SCD41's self-calibration takes the lowest CO2 it sees over about 7 days to be outdoor air. In a room that never airs out, or a board that keeps rebooting, read the trend and not the number.
- Listener removal is right for one listener per remote. A second one would need a real identity, such as a token returned by `registerCommandListener()`.
- `[env:wifitest]` skips the radio and cannot talk to the bar. Never flash it for real use.

## Credits

This project is heavily based on the reverse engineering work done by [lamperez](https://github.com/lamperez). Take a look at their [repository](https://github.com/lamperez/xiaomi-lightbar-nrf24) for more on the protocol, the reverse engineering process and a Python version running on Raspberry Pi. It is licensed under the GNU General Public License v3.0.

I also took some inspiration from [Ben Allen](https://github.com/benallen-dev) and their [repository](https://github.com/benallen-dev/xiaomi-lightbar), licensed under the MIT license.

This project would not have been possible without the work of these amazing people. Thank you.

## Contributing

If you find a bug or have an idea for a new feature, feel free to open an issue or create a pull request.

## License

MIT, see [LICENSE](LICENSE). It carries the original 2024 copyright and this fork's 2026 copyright for the additions.
