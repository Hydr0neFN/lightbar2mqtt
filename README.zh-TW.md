[English](README.md) · **繁體中文**

# lightbar2mqtt

用 MQTT 和 Home Assistant 控制 [Xiaomi Mi 電腦螢幕掛燈](https://www.mi.com/global/product/mi-computer-monitor-light-bar/)。ESP32 接一顆 nRF24，假裝成掛燈的原廠遙控器，同時繼續聽真正那支遙控器。

本專案 fork 自 [ebinf/lightbar2mqtt](https://github.com/ebinf/lightbar2mqtt)（MIT，© 2024 Erik Borowski），以獨立 repo 的形式存放。上游歷史完整保留，Erik Borowski 與其他貢獻者的 14 個 commit 都在，`LICENSE` 也列了兩行著作權。基礎功能是他們寫的；我加的是同一片板子上的 BME280 + SCD41 室內感測器、PlatformIO 建置、ESP32-C3 移植、OTA 更新，以及下面幾項修正。

```mermaid
flowchart LR
    HA["Home Assistant"] <-->|MQTT| E["ESP32 + nRF24"]
    E -->|"2.4 GHz"| B["燈條"]
    R["原廠遙控器"] -->|"2.4 GHz"| E
    R -.->|"序號相同時才會"| B
```

掛燈的序號設成和遙控器一樣，兩邊都能控制，可是遙控器做了什麼 Home Assistant 不會知道。設成不同的序號再配對，就只有 ESP32 能改變掛燈狀態，遙控器則變成 Home Assistant 裡多出來的六種觸發。

一個指令就是一則 JSON：

```text
lightbar2mqtt/l2m_<MAC>/0x<serial>/command
{"state": "ON", "brightness": 15, "color_temp": 153}
```

## 第一下開燈老是不見

掛燈關掉之後，接收端會進入睡眠。第一個封包只把它叫醒，指令不會執行。Home Assistant 這時已經顯示「開」，下一次切換才真的點亮，畫面卻寫著「關」。

把封包重送的時間拉長也沒有用，因為每次重送的封包 id 都一樣，掛燈會當成重複丟掉。0.3.3 的做法是先送一個不改變任何東西的指令把它叫醒，等一秒，再用新的封包送開燈。直接送兩次開燈行不通：第一下如果成功，第二下又把它關掉了。

```mermaid
sequenceDiagram
    participant E as ESP32
    participant B as 燈條（關著、睡著）
    Note over E,B: 舊版：拉長重送時間
    E->>B: 開燈，同一個封包 id 連送 1.5 秒
    Note right of B: 第一個封包只把它叫醒，其餘算重複
    Note over E,B: 0.3.3
    E->>B: 亮度調 0 階（什麼都不做）
    E->>E: 等 1 秒
    E->>B: 開燈，換新的封包 id
    Note right of B: 燈亮
```

## 另外兩個毛病

**Wi-Fi 一直斷。** ping 在 4 到 157 ms 之間跳，一天要重連 broker 好幾百次。原因是 ESP32 預設開著 modem sleep，兩個 beacon 之間會把無線電停掉。這片板子是插電的，所以直接關掉省電；MQTT keepalive 從 15 秒改成 60 秒；Home Assistant 的探索訊息有 650 到 900 bytes，塞不進 256 bytes 的發布緩衝區，原本會無聲無息地丟掉，現在改用串流方式送。

**移除遙控器監聽器時根本沒在比對。** 比的是 `nullptr == nullptr`，所以永遠移掉第一個。兩件事的細節在 [docs/fixes.zh-TW.md](docs/fixes.zh-TW.md)。

## 建置與執行

需要準備：

- 掛燈本體，型號 MJGJD**01**YL（不含藍牙／Wi-Fi 的版本）。MJGJD**02**YL 不能用
- ESP32 或 ESP32-C3，加一個 nRF24 模組（用 nRF24L01 測過）
- 選配：同一組 I2C 上的 BME280 和／或 Sensirion SCD4x

ESP32-C3 搭配 PlatformIO：

```sh
cp config-example-c3.h config.h
pio run -e esp32-c3-pro-mini -t upload
```

上傳前先改 `config.h`。**C3 的範例設定預設開著 OTA，密碼是 `CHANGE_ME`**，請換成自己的，或整行刪掉。`platformio.ini` 沒有一般 ESP32 的環境；一般 ESP32 請用 `config-example.h` 配 Arduino IDE，步驟見[安裝設定](docs/setup.zh-TW.md)。

接著打開 115200 baud 的序列埠監看，按一下或轉一下遙控器。板子會印出遙控器序號，填進 `config.h` 再上傳一次。

| 主題 | |
|---|---|
| 接線、Arduino IDE 步驟、配對 | [setup.zh-TW.md](docs/setup.zh-TW.md) |
| MQTT 主題、訊息內容、Home Assistant | [mqtt-topics.zh-TW.md](docs/mqtt-topics.zh-TW.md) |
| 室內感測器 | [environment-sensors.zh-TW.md](docs/environment-sensors.zh-TW.md) |
| PlatformIO 建置 | [platformio-build.zh-TW.md](docs/platformio-build.zh-TW.md) |
| ESP32-C3 腳位 | [esp32-c3-port.zh-TW.md](docs/esp32-c3-port.zh-TW.md) |
| OTA 更新 | [ota-updates.zh-TW.md](docs/ota-updates.zh-TW.md) |
| Wi-Fi 與監聽器修正 | [fixes.zh-TW.md](docs/fixes.zh-TW.md) |

## 限制與未解項目

- 掛燈不會回報狀態。程式假設 ESP32 啟動時燈是開的。Home Assistant 顯示和實際相反時，在 Home Assistant 把裝置打開，再幫掛燈斷電重插。
- 遙控器的操作偶爾會漏接，不要做「每一下都得收到」的自動化；通常按第二、三次就會成功。這也是把遙控器拆開的另一個理由。
- 每次開燈，主迴圈會忙大約 1.4 秒，這段時間按遙控器可能收不到。
- SCD41 的自動校正會把大約 7 天內看到的最低 CO2 當成室外空氣。房間如果從不通風，或板子一直重開機，看趨勢就好，絕對數值不要太認真。
- 移除監聽器的功能，只有在「每支遙控器一個監聽器」時才正確。要掛第二個，得有真正的識別方式，例如讓 `registerCommandListener()` 回傳一個 token。
- `[env:wifitest]` 會跳過無線模組，沒辦法和掛燈通訊，正式使用不要燒這個版本。

## 致謝

本專案很大一部分是靠 [lamperez](https://github.com/lamperez) 的逆向工程成果做出來的。通訊協定、逆向過程，以及跑在 Raspberry Pi 上的 Python 版本，請看他的 [repo](https://github.com/lamperez/xiaomi-lightbar-nrf24)（GNU GPL v3.0）。

也參考了 [Ben Allen](https://github.com/benallen-dev) 的 [repo](https://github.com/benallen-dev/xiaomi-lightbar)（MIT）。

沒有這幾位的成果，就不會有這個專案，謝謝。

## 參與貢獻

發現 bug 或有新功能的想法，歡迎開 issue 或送 pull request。

## 授權

MIT，見 [LICENSE](LICENSE)。裡面同時列出 2024 年的原始著作權，以及本 fork 2026 年新增部分的著作權。
