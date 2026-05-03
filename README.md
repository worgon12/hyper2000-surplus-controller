# ⚡ Hyper 2000 Shelly Surplus Mining Controller

![Python](https://img.shields.io/badge/Python-3.x-blue)
![Platform](https://img.shields.io/badge/Platform-Raspberry%20Pi%20%7C%20Linux-green)
![MQTT](https://img.shields.io/badge/MQTT-Zendure-orange)
![Shelly](https://img.shields.io/badge/Shelly-Pro%203EM%20%7C%20Plug%20S-yellow)
![Status](https://img.shields.io/badge/Status-Active-brightgreen)

A Python-based surplus power controller for automatically switching miners or other consumers on and off based on **PV production**, **Zendure Hyper 2000 battery state**, and **Shelly Pro 3EM grid import/export data**.

This project is designed for solar-powered mining setups where mining devices should only run when enough PV surplus is available. It helps protect the battery, avoid unnecessary grid import, prevent rapid on/off switching, and store safety faults across restarts.

---

## 📌 Table of Contents

- [Overview](#-overview)
- [Features](#-features)
- [Supported Hardware](#-supported-hardware)
- [How It Works](#-how-it-works)
- [Files](#-files)
- [Important Security Note](#-important-security-note)
- [Requirements](#-requirements)
- [Installation](#-installation)
- [First-Time Setup](#-first-time-setup)
- [Useful Commands](#-useful-commands)
- [Example Plug Logic](#-example-plug-logic)
- [Plug Priority](#-plug-priority)
- [Grid Import Protection](#-grid-import-protection)
- [Battery Protection](#-battery-protection)
- [Safety Logic](#-safety-logic)
- [Safety Faults](#-safety-faults)
- [Zendure MQTT Credentials](#-zendure-mqtt-credentials)
- [How to Get Zendure appKey and Secret](#-how-to-get-zendure-appkey-and-secret)
- [Zendure MQTT Topic](#-zendure-mqtt-topic)
- [Finding the Correct Zendure Topic](#-finding-the-correct-zendure-topic)
- [Example config.json](#-example-configjson)
- [Running as a systemd Service](#-running-as-a-systemd-service)
- [Troubleshooting](#-troubleshooting)
- [Recommended .gitignore](#-recommended-gitignore)
- [Disclaimer](#-disclaimer)
- [License](#-license)

---

## 🔍 Overview

The controller connects to:

| Device | Purpose |
|---|---|
| **Zendure Hyper 2000** | Provides PV, battery SOC and charge/discharge data via MQTT |
| **Shelly Pro 3EM** | Measures real grid import/export |
| **Shelly Plug S** | Switches miners or consumers on and off |

The script automatically decides when each configured Shelly Plug S should be turned on or off.

Typical use cases:

- Start a **Bitaxe farm** when PV power is high enough
- Start additional miners when more solar surplus is available
- Stop miners when the battery is too low
- Stop miners when sustained grid import is detected
- Avoid fast switching caused by short household load peaks
- Keep safety faults stored across restarts

---

## ✨ Features

- ✅ Interactive first-time setup
- ✅ Automatic `config.json` creation
- ✅ External configuration file for all settings
- ✅ Add or remove Shelly Plug S devices later
- ✅ Persistent safety fault storage in `faults.json`
- ✅ Pretty terminal / journal dashboard
- ✅ Zendure MQTT data parsing
- ✅ Shelly Pro 3EM grid import protection
- ✅ Soft / hard / critical grid import hysteresis
- ✅ Cooldown after grid-based shutdown
- ✅ Startup protection for miners
- ✅ Per-plug power monitoring
- ✅ Overload protection
- ✅ Underpower protection after startup grace time
- ✅ Priority-based shutdown
- ✅ Designed for Raspberry Pi or Linux systems

---

## 🔌 Supported Hardware

| Hardware | Supported |
|---|---|
| Zendure Hyper 2000 | ✅ Yes |
| Shelly Pro 3EM | ✅ Yes |
| Shelly Plug S | ✅ Yes |
| Bitaxe miners | ✅ Yes |
| Avalon Nano miners | ✅ Yes |
| CPU miners | ✅ Yes |
| Other low/medium-power consumers | ⚠️ Should work if compatible |

Other Zendure or Shelly devices may work if their MQTT/API data is compatible, but they are not guaranteed.

---

## ⚙️ How It Works

The script reads:

1. **PV and battery data** from Zendure MQTT
2. **Real grid import/export** from Shelly Pro 3EM
3. **Power draw and switch state** from Shelly Plug S devices

Based on this data, it decides whether every configured plug should be turned on or off.

Main control goal:

```text
Use solar surplus first.
Protect the battery.
Avoid unnecessary grid import.
Avoid fast miner switching.
```

---

## 📁 Files

| File | Description |
|---|---|
| `mining.py` | Main controller script |
| `config.json` | Created automatically during setup |
| `faults.json` | Created automatically when safety faults occur |

### `config.json`

Contains:

- Shelly Pro 3EM IP
- Zendure MQTT credentials
- MQTT topic
- Grid import thresholds
- Battery thresholds
- Shelly Plug S configuration

### `faults.json`

Stores persistent safety faults.

If a plug has a serious fault, it remains locked until you reset it manually.

---


## 📦 Requirements

Python 3 is required.

Install the required Python packages:

```bash
pip3 install requests paho-mqtt
```

On Raspberry Pi OS:

```bash
sudo apt update
sudo apt install python3 python3-pip -y
pip3 install requests paho-mqtt
```

---

## 🚀 Installation

Clone the repository:

```bash
git clone https://github.com/YOUR_USERNAME/YOUR_REPOSITORY.git
cd YOUR_REPOSITORY
```

Install dependencies:

```bash
pip3 install requests paho-mqtt
```

Run the controller:

```bash
python3 mining.py
```

On first start, the script automatically launches the interactive setup and creates `config.json`.

---

## 🧭 First-Time Setup

Start the script:

```bash
python3 mining.py
```

Or manually start setup:

```bash
python3 mining.py --setup
```

You will be asked for:

| Setting | Description |
|---|---|
| Shelly Pro 3EM IP | IP address of your Shelly Pro 3EM |
| Export negative | Whether export is shown as negative value |
| Zendure MQTT host | Usually `mqtt-eu.zen-iot.com` |
| Zendure MQTT port | Usually `1883` |
| MQTT username / appKey | Your Zendure `appKey` |
| MQTT password / secret | Your Zendure `secret` |
| MQTT topic | Zendure topic / topic prefix |
| Grid thresholds | Soft / hard / critical import limits |
| Plug count | Number of Shelly Plug S devices |
| Plug settings | IP, priority, PV thresholds and power limits |

The setup supports default values.

If the default values are correct, just press **Enter** or answer:

```text
y
```

---

## 🛠️ Useful Commands

| Command | Description |
|---|---|
| `python3 mining.py` | Run the controller |
| `python3 mining.py --setup` | Run setup again and rewrite `config.json` |
| `python3 mining.py --show-config` | Show current config |
| `python3 mining.py --add-plug` | Add another Shelly Plug S |
| `python3 mining.py --remove-plug "Bitaxe Farm"` | Remove a plug by name |
| `python3 mining.py --list-faults` | List stored safety faults |
| `python3 mining.py --reset-fault "Bitaxe Farm"` | Reset one plug fault |
| `python3 mining.py --reset-all-faults` | Reset all faults |

---

## 🧩 Example Plug Logic

Each Shelly Plug S has its own thresholds.

Example:

```json
{
  "name": "Bitaxe Farm",
  "ip": "192.168.178.145",
  "priority": 1,
  "on_solar_w": 400,
  "off_solar_w": 300,
  "min_charge_w": 20,
  "power_min_w": 80,
  "power_max_w": 180
}
```

This means:

| Setting | Meaning |
|---|---|
| `on_solar_w: 400` | Plug may start when PV power is at least 400 W |
| `off_solar_w: 300` | Plug stays on until PV drops below 300 W |
| `min_charge_w: 20` | At least 20 W battery charging power is required if battery is not nearly full/full |
| `power_min_w: 80` | Underpower fault if power is below 80 W after startup grace time |
| `power_max_w: 180` | Overload fault if power exceeds 180 W |

---

## 🏷️ Plug Priority

Priority controls shutdown order.

| Priority | Meaning |
|---|---|
| Lower number | More important, stays on longer |
| Higher number | Less important, turns off first |

Example:

```text
Priority 1: Bitaxe Farm
Priority 2: Avalon Nano
Priority 3: CPU Miner
```

If sustained grid import occurs, priority `3` turns off first.

---

## ⚡ Grid Import Protection

The script uses Shelly Pro 3EM to detect real grid import.

Default values:

```json
"grid": {
  "soft_w": 300,
  "soft_seconds": 180,

  "hard_w": 800,
  "hard_seconds": 45,

  "critical_w": 2000,
  "critical_seconds": 20,

  "shutdown_cooldown_seconds": 900
}
```

Meaning:

| Grid Import | Duration | Action |
|---|---:|---|
| 300 W | 180 seconds | Reduce miners |
| 800 W | 45 seconds | Reduce miners faster |
| 2000 W | 20 seconds | Reduce miners quickly |

This prevents miners from switching off immediately when a washing machine, oven, dishwasher or other household device briefly draws high power.

After a grid-based shutdown, the script waits before starting miners again.

Default cooldown:

```text
900 seconds = 15 minutes
```

---

## 🔋 Battery Protection

The controller protects the battery from being drained by miners.

Default battery settings:

```json
"battery": {
  "full_soc": 98,
  "full_run_soc": 95,
  "full_off_soc": 95,

  "allow_start_soc": 16,
  "force_off_soc": 15,

  "default_min_charge_w": 20
}
```

Default behavior:

| Condition | Action |
|---|---|
| SOC >= 16% | Start allowed |
| SOC <= 15% | Forced shutdown |
| Battery nearly full/full | Miners may continue or start based on PV power |
| Battery is discharging | Miners are switched off |
| Battery is charging | Miners may start if PV and charge thresholds are met |

---

## 🛡️ Safety Logic

Each plug is monitored for power draw.

### Overload Protection

If a plug draws more than `power_max_w`, it is switched off immediately and locked.

Example:

```json
"power_max_w": 180
```

If the plug draws more than **180 W**, a safety fault is stored.

### Underpower Protection

If a plug draws less than `power_min_w`, it is only treated as a fault after `power_grace_seconds`.

This is important for miners that need time to boot.

Example:

```json
"power_min_w": 80,
"power_grace_seconds": 180
```

This means the plug must draw at least **80 W** after **180 seconds**.

### Startup Protection

`startup_protect_seconds` prevents normal PV/battery logic from turning off a miner immediately after startup.

Example:

```json
"startup_protect_seconds": 180
```

Safety shutdowns still work.

---

## 🚨 Safety Faults

If a safety fault occurs, the plug is disabled and stored in `faults.json`.

Examples of safety faults:

| Fault | Meaning |
|---|---|
| Plug unreachable | Shelly Plug S could not be reached |
| No power data | No power value received from Shelly Plug |
| Overload detected | Plug exceeded `power_max_w` |
| Underpower detected | Plug stayed below `power_min_w` after grace time |
| Could not switch plug | Switching command failed |

Show faults:

```bash
python3 mining.py --list-faults
```

Reset one fault:

```bash
python3 mining.py --reset-fault "Bitaxe Farm"
```

Reset all faults:

```bash
python3 mining.py --reset-all-faults
```

---

## 🌐 Zendure MQTT Credentials

To use Zendure MQTT, you need:

| Value | Used As |
|---|---|
| `appKey` | MQTT username |
| `secret` | MQTT password |
| MQTT broker URL | MQTT host |
| MQTT port | MQTT port |
| MQTT topic / prefix | MQTT subscription topic |

Default Zendure MQTT broker for EU setups:

```text
mqtt-eu.zen-iot.com
```

Default port:

```text
1883
```

---

## 🔑 How to Get Zendure appKey and Secret

You need:

- The serial number of your Zendure device
- The email address of your Zendure account
- `curl`

Example request for the EU endpoint:

```bash
curl -i -X POST \
  -H "Content-Type: application/json" \
  -d '{"snNumber":"YOUR_DEVICE_SERIAL","account":"YOUR_ZENDURE_EMAIL"}' \
  "https://app.zendure.tech/eu/developer/api/apply"
```

Alternative endpoint reported by some users:

```bash
curl -i -X POST \
  -H "Content-Type: application/json" \
  -d '{"snNumber":"YOUR_DEVICE_SERIAL","account":"YOUR_ZENDURE_EMAIL"}' \
  "https://app.zendure.tech/v2/developer/api/apply"
```

Replace `YOUR_DEVICE_SERIAL` with your Zendure device serial number.

Replace `YOUR_ZENDURE_EMAIL` with the email address of your Zendure account.

The response should contain values similar to:

```json
{
  "appKey": "your_app_key",
  "secret": "your_secret",
  "mqttUrl": "mqtt-eu.zen-iot.com",
  "port": 1883
}
```

Use these values in the setup:

```text
MQTT Host: mqtt-eu.zen-iot.com
MQTT Port: 1883
MQTT Username / appKey: your_app_key
MQTT Password / secret: your_secret
```

---

## 📡 Zendure MQTT Topic

A typical Zendure topic can look like:

```text
APPKEY/DEVICE_ID/#
```

or:

```text
APPKEY/+/state
```

If you are unsure, start with:

```text
#
```

Then use MQTT Explorer or enable Zendure MQTT debug output to find the correct topic.

> [!TIP]
> For normal operation, avoid subscribing to `#` permanently if not needed.

---

## 🔎 Finding the Correct Zendure Topic

You can use **MQTT Explorer** to inspect available topics.

Use:

| Field | Value |
|---|---|
| Host | `mqtt-eu.zen-iot.com` |
| Port | `1883` |
| Username | your `appKey` |
| Password | your `secret` |
| Topic | `#` |

Look for topics containing your device ID or state payloads.

Useful values in Zendure payloads may include:

```text
solarInputPower
solarPower1
solarPower2
electricLevel
packData
packState
outputHomePower
outputPackPower
packInputPower
```

---

## 🧾 Example `config.json`

```json
{
  "shelly_3em": {
    "ip": "192.168.178.104",
    "export_is_negative": true
  },
  "mqtt": {
    "host": "mqtt-eu.zen-iot.com",
    "port": 1883,
    "username": "YOUR_APP_KEY",
    "password": "YOUR_SECRET",
    "topic": "YOUR_APP_KEY/YOUR_DEVICE_ID/#"
  },
  "debug": {
    "pretty_status": true,
    "zendure_mqtt": false,
    "zendure_full_json": false,
    "zendure_numbers": false,
    "zendure_min_interval_seconds": 10,
    "plug_decisions": true
  },
  "general": {
    "poll_seconds": 5,
    "hyper_data_timeout_seconds": 90
  },
  "grid": {
    "max_grid_import_w": 50,
    "grid_import_allowed_while_charging": true,
    "max_grid_import_while_charging_w": 500,
    "soft_w": 300,
    "soft_seconds": 180,
    "hard_w": 800,
    "hard_seconds": 45,
    "critical_w": 2000,
    "critical_seconds": 20,
    "shutdown_cooldown_seconds": 900
  },
  "battery": {
    "full_soc": 98,
    "full_run_soc": 95,
    "full_off_soc": 95,
    "allow_start_soc": 16,
    "force_off_soc": 15,
    "soc_use_abs_if_negative": true,
    "discharge_block_w": 50,
    "full_mode_min_solar_w": 150,
    "default_min_charge_w": 20
  },
  "plugs": [
    {
      "name": "Bitaxe Farm",
      "ip": "192.168.178.145",
      "priority": 1,
      "on_solar_w": 400,
      "off_solar_w": 300,
      "min_charge_w": 20,
      "fallback_watts": 130,
      "min_on_seconds": 300,
      "min_off_seconds": 180,
      "startup_protect_seconds": 180,
      "power_min_w": 80,
      "power_max_w": 180,
      "power_grace_seconds": 180,
      "fault_lock_seconds": null
    },
    {
      "name": "Avalon Nano",
      "ip": "192.168.178.151",
      "priority": 2,
      "on_solar_w": 650,
      "off_solar_w": 500,
      "min_charge_w": 20,
      "fallback_watts": 135,
      "min_on_seconds": 300,
      "min_off_seconds": 180,
      "startup_protect_seconds": 180,
      "power_min_w": 50,
      "power_max_w": 200,
      "power_grace_seconds": 180,
      "fault_lock_seconds": null
    }
  ]
}
```

---

## 🧰 Running as a systemd Service

Create a service file:

```bash
sudo nano /etc/systemd/system/mining.service
```

Example service:

```ini
[Unit]
Description=Hyper 2000 Shelly Surplus Mining Controller
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=pi
WorkingDirectory=/home/pi/mining
ExecStart=/usr/bin/python3 /home/pi/mining/mining.py
Restart=always
RestartSec=10
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
```

Adjust this path if your project is in another folder:

```text
/home/pi/mining
```

Reload systemd:

```bash
sudo systemctl daemon-reload
```

Enable autostart:

```bash
sudo systemctl enable mining.service
```

Start service:

```bash
sudo systemctl start mining.service
```

Show logs:

```bash
journalctl -u mining.service -f
```

Restart service:

```bash
sudo systemctl restart mining.service
```

Stop service:

```bash
sudo systemctl stop mining.service
```

---

## 🧪 Troubleshooting

### No `config.json` Found

This is normal on first start.

The script will start the interactive setup automatically.

You can also run:

```bash
python3 mining.py --setup
```

### MQTT Connected but No Data

Check:

- `appKey` is correct
- `secret` is correct
- MQTT topic is correct
- Zendure device is online
- MQTT host is correct
- Device serial/account request was successful

For debugging, temporarily enable Zendure MQTT debug in `config.json`:

```json
"zendure_mqtt": true,
"zendure_numbers": true
```

Then restart the script.

### Plug Is Disabled / Fault

List faults:

```bash
python3 mining.py --list-faults
```

Reset the affected plug:

```bash
python3 mining.py --reset-fault "Plug Name"
```

### Plug Not Reachable

Check:

- Shelly Plug S is powered
- IP address is correct
- Raspberry Pi can reach the plug
- Shelly Plug S is in the same network

Test:

```bash
ping 192.168.178.145
curl http://192.168.178.145/rpc/Switch.GetStatus?id=0
```

### Shelly Pro 3EM Not Reachable

Test:

```bash
ping 192.168.178.104
curl http://192.168.178.104/rpc/Shelly.GetStatus
```

### Miners Do Not Start

Check:

- SOC is above `allow_start_soc`
- Battery is charging or nearly full/full
- PV power is above `on_solar_w`
- No grid cooldown is active
- No safety fault is active
- Shelly Plug S IP is correct

### Miners Switch Off During Grid Import

This is expected if grid import stays above the configured thresholds long enough.

Adjust these values carefully:

```json
"soft_w": 300,
"soft_seconds": 180,
"hard_w": 800,
"hard_seconds": 45,
"critical_w": 2000,
"critical_seconds": 20
```

> [!CAUTION]
> Do not set grid import limits too high unless you fully understand the consequences.


---

## ⚠️ Disclaimer

This project controls electrical consumers through Shelly Plug S devices.

Use it at your own risk.

Make sure your wiring, plugs, power supplies and connected devices are rated for the actual load.

The script includes software safety checks, but it does not replace proper electrical protection, fuses, certified wiring or safe installation practices.

The author is not responsible for damage, data loss, hardware failure, electrical problems, incorrect configuration, or misuse.

---

## 📜 License

This project is licensed under the MIT License.

See the [LICENSE](LICENSE) file for details.