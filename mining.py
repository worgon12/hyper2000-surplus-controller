#!/usr/bin/env python3
# ==========================================================
#
# W12 Hyper 2000 + Shelly Pro 3EM + Shelly Plug S surplus controller
#
# On first start, a config.json file is created automatically.
# All device IPs, MQTT settings and thresholds are loaded from config.json.
#
# Files:
#   config.json  -> settings, Shelly IP, MQTT, plug configuration
#   faults.json  -> stored safety faults
#
# Commands:
#   python3 mining.py
#   python3 mining.py --setup
#   python3 mining.py --show-config
#   python3 mining.py --add-plug
#   python3 mining.py --remove-plug "Bitaxe Farm"
#   python3 mining.py --list-faults
#   python3 mining.py --reset-fault "Bitaxe Farm"
#   python3 mining.py --reset-all-faults
# ==========================================================

import time
import json
import os
import sys
import argparse
import requests
import threading
import paho.mqtt.client as mqtt
from datetime import datetime


# ==========================================================
# FILES
# ==========================================================

CONFIG_FILE = "config.json"
FAULT_FILE = "faults.json"


# ==========================================================
# DEFAULT CONFIGURATION
# ==========================================================

DEFAULT_CONFIG = {
    "shelly_3em": {
        "ip": "192.168.178.104",
        "export_is_negative": True,
    },
    "mqtt": {
        "host": "mqtt-eu.zen-iot.com",
        "port": 1883,
        "username": "",
        "password": "",
        "topic": "sd3e32/43223M/#",
    },
    "debug": {
        "pretty_status": True,
        "zendure_mqtt": False,
        "zendure_full_json": False,
        "zendure_numbers": False,
        "zendure_min_interval_seconds": 10,
        "plug_decisions": True,
    },
    "general": {
        "poll_seconds": 5,
        "hyper_data_timeout_seconds": 90,
    },
    "grid": {
        "max_grid_import_w": 50,
        "grid_import_allowed_while_charging": True,
        "max_grid_import_while_charging_w": 500,

        "soft_w": 300,
        "soft_seconds": 180,

        "hard_w": 800,
        "hard_seconds": 45,

        "critical_w": 2000,
        "critical_seconds": 20,

        "shutdown_cooldown_seconds": 900,
    },
    "battery": {
        "full_soc": 98,
        "full_run_soc": 95,
        "full_off_soc": 95,

        "allow_start_soc": 16,
        "force_off_soc": 15,

        "soc_use_abs_if_negative": True,
        "discharge_block_w": 50,
        "full_mode_min_solar_w": 150,
        "default_min_charge_w": 20,
    },
    "plugs": []
}


PLUG_TEMPLATE = {
    "name": "New Miner",
    "ip": "192.168.178.100",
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

    "fault_lock_seconds": None,
}


# ==========================================================
# RUNTIME GLOBALS
# ==========================================================

CONFIG = None
PLUGS = []

SHELLY_3EM_IP = ""
EXPORT_IS_NEGATIVE = True

MQTT_HOST = ""
MQTT_PORT = 1883
MQTT_USERNAME = ""
MQTT_PASSWORD = ""
ZENDURE_TOPIC = ""

DEBUG_PRETTY_STATUS = True
DEBUG_ZENDURE_MQTT = False
DEBUG_ZENDURE_FULL_JSON = False
DEBUG_ZENDURE_NUMBERS = False
DEBUG_ZENDURE_MIN_INTERVAL_SECONDS = 10
DEBUG_PLUG_DECISIONS = True

POLL_SECONDS = 5
HYPER_DATA_TIMEOUT_SECONDS = 90

MAX_GRID_IMPORT_W = 50
GRID_IMPORT_ALLOWED_WHILE_CHARGING = True
MAX_GRID_IMPORT_WHILE_CHARGING_W = 500

GRID_IMPORT_SOFT_W = 300
GRID_IMPORT_SOFT_SECONDS = 180
GRID_IMPORT_HARD_W = 800
GRID_IMPORT_HARD_SECONDS = 45
GRID_IMPORT_CRITICAL_W = 2000
GRID_IMPORT_CRITICAL_SECONDS = 20
GRID_SHUTDOWN_COOLDOWN_SECONDS = 900

BATTERY_FULL_SOC = 98
BATTERY_FULL_RUN_SOC = 95
BATTERY_FULL_OFF_SOC = 95
BATTERY_ALLOW_START_SOC = 16
BATTERY_FORCE_OFF_SOC = 15
SOC_USE_ABS_IF_NEGATIVE = True
BATTERY_DISCHARGE_BLOCK_W = 50
FULL_MODE_MIN_SOLAR_W = 150
DEFAULT_MIN_CHARGE_W = 20

grid_import_since = None
grid_import_level = None
last_grid_shutdown_time = 0
last_grid_decision_reason = "no grid evaluation yet"

zendure_debug_last_print = {}

hyper_lock = threading.Lock()

hyper = {
    "soc": None,
    "battery_charge_power": 0.0,
    "battery_discharge_power": 0.0,
    "solar_input_power": 0.0,
    "battery_mode": None,
    "last_update": 0,
    "last_soc_update": 0,
    "last_charge_update": 0,
    "last_discharge_update": 0,
    "last_solar_update": 0,
    "last_mode_update": 0,
}

plug_state = {}


# ==========================================================
# BASIC HELPERS
# ==========================================================

def log(msg):
    print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}", flush=True)


def get_json(url, timeout=3):
    r = requests.get(url, timeout=timeout)
    r.raise_for_status()
    return r.json()


def format_seconds(seconds):
    try:
        seconds = int(max(0, seconds))
    except Exception:
        return "?"

    if seconds < 60:
        return f"{seconds}s"

    minutes = seconds // 60
    rest = seconds % 60
    return f"{minutes}m {rest:02d}s"


def ask_text(label, default=""):
    if default not in [None, ""]:
        value = input(f"{label} [{default}]: ").strip()
        return value if value else str(default)

    value = input(f"{label}: ").strip()
    return value


def ask_int(label, default=0, min_value=None, max_value=None):
    while True:
        raw = ask_text(label, str(default))

        try:
            value = int(raw)
        except Exception:
            print("Please enter a whole number.")
            continue

        if min_value is not None and value < min_value:
            print(f"Value must be at least {min_value}.")
            continue

        if max_value is not None and value > max_value:
            print(f"Value must be at most {max_value}.")
            continue

        return value


def ask_float(label, default=0.0, min_value=None, max_value=None):
    while True:
        raw = ask_text(label, str(default)).replace(",", ".")

        try:
            value = float(raw)
        except Exception:
            print("Please enter a number.")
            continue

        if min_value is not None and value < min_value:
            print(f"Value must be at least {min_value}.")
            continue

        if max_value is not None and value > max_value:
            print(f"Value must be at most {max_value}.")
            continue

        return value


def ask_bool(label, default=True):
    default_text = "y" if default else "n"

    while True:
        raw = ask_text(f"{label} (y/n)", default_text).lower()

        if raw in ["y", "yes", "j", "ja", "true", "1", ""]:
            return True

        if raw in ["n", "no", "nein", "false", "0"]:
            return False

        print("Please enter y or n.")


def ask_optional_int(label, default=None):
    default_text = "" if default is None else str(default)
    raw = ask_text(label + " empty=None", default_text).strip()

    if raw == "":
        return None

    try:
        return int(raw)
    except Exception:
        print("Invalid value, using None.")
        return None


def deep_merge(default, loaded):
    result = dict(default)

    for key, value in loaded.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = value

    return result


# ==========================================================
# CONFIGURATION
# ==========================================================

def save_config(config):
    tmp_file = CONFIG_FILE + ".tmp"

    with open(tmp_file, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)

    os.replace(tmp_file, CONFIG_FILE)


def load_config():
    if not os.path.exists(CONFIG_FILE):
        print("")
        print("No config.json found.")
        print("Starting first-time setup.")
        print("")
        config = interactive_setup()
        save_config(config)
        print("")
        print("config.json has been created.")
        print("")
        return config

    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            loaded = json.load(f)

        config = deep_merge(DEFAULT_CONFIG, loaded)

        if "plugs" not in config or not isinstance(config["plugs"], list):
            config["plugs"] = []

        return config

    except Exception as e:
        print(f"ERROR: Could not read config.json: {e}")
        sys.exit(1)


def apply_config(config):
    global CONFIG
    global PLUGS

    global SHELLY_3EM_IP
    global EXPORT_IS_NEGATIVE

    global MQTT_HOST
    global MQTT_PORT
    global MQTT_USERNAME
    global MQTT_PASSWORD
    global ZENDURE_TOPIC

    global DEBUG_PRETTY_STATUS
    global DEBUG_ZENDURE_MQTT
    global DEBUG_ZENDURE_FULL_JSON
    global DEBUG_ZENDURE_NUMBERS
    global DEBUG_ZENDURE_MIN_INTERVAL_SECONDS
    global DEBUG_PLUG_DECISIONS

    global POLL_SECONDS
    global HYPER_DATA_TIMEOUT_SECONDS

    global MAX_GRID_IMPORT_W
    global GRID_IMPORT_ALLOWED_WHILE_CHARGING
    global MAX_GRID_IMPORT_WHILE_CHARGING_W
    global GRID_IMPORT_SOFT_W
    global GRID_IMPORT_SOFT_SECONDS
    global GRID_IMPORT_HARD_W
    global GRID_IMPORT_HARD_SECONDS
    global GRID_IMPORT_CRITICAL_W
    global GRID_IMPORT_CRITICAL_SECONDS
    global GRID_SHUTDOWN_COOLDOWN_SECONDS

    global BATTERY_FULL_SOC
    global BATTERY_FULL_RUN_SOC
    global BATTERY_FULL_OFF_SOC
    global BATTERY_ALLOW_START_SOC
    global BATTERY_FORCE_OFF_SOC
    global SOC_USE_ABS_IF_NEGATIVE
    global BATTERY_DISCHARGE_BLOCK_W
    global FULL_MODE_MIN_SOLAR_W
    global DEFAULT_MIN_CHARGE_W

    CONFIG = config

    shelly = config["shelly_3em"]
    SHELLY_3EM_IP = shelly.get("ip", "192.168.178.104")
    EXPORT_IS_NEGATIVE = bool(shelly.get("export_is_negative", True))

    mqtt_cfg = config["mqtt"]
    MQTT_HOST = mqtt_cfg.get("host", "mqtt-eu.zen-iot.com")
    MQTT_PORT = int(mqtt_cfg.get("port", 1883))
    MQTT_USERNAME = mqtt_cfg.get("username", "")
    MQTT_PASSWORD = mqtt_cfg.get("password", "")
    ZENDURE_TOPIC = mqtt_cfg.get("topic", "#")

    debug = config["debug"]
    DEBUG_PRETTY_STATUS = bool(debug.get("pretty_status", True))
    DEBUG_ZENDURE_MQTT = bool(debug.get("zendure_mqtt", False))
    DEBUG_ZENDURE_FULL_JSON = bool(debug.get("zendure_full_json", False))
    DEBUG_ZENDURE_NUMBERS = bool(debug.get("zendure_numbers", False))
    DEBUG_ZENDURE_MIN_INTERVAL_SECONDS = int(debug.get("zendure_min_interval_seconds", 10))
    DEBUG_PLUG_DECISIONS = bool(debug.get("plug_decisions", True))

    general = config["general"]
    POLL_SECONDS = int(general.get("poll_seconds", 5))
    HYPER_DATA_TIMEOUT_SECONDS = int(general.get("hyper_data_timeout_seconds", 90))

    grid = config["grid"]
    MAX_GRID_IMPORT_W = float(grid.get("max_grid_import_w", 50))
    GRID_IMPORT_ALLOWED_WHILE_CHARGING = bool(grid.get("grid_import_allowed_while_charging", True))
    MAX_GRID_IMPORT_WHILE_CHARGING_W = float(grid.get("max_grid_import_while_charging_w", 500))

    GRID_IMPORT_SOFT_W = float(grid.get("soft_w", 300))
    GRID_IMPORT_SOFT_SECONDS = int(grid.get("soft_seconds", 180))

    GRID_IMPORT_HARD_W = float(grid.get("hard_w", 800))
    GRID_IMPORT_HARD_SECONDS = int(grid.get("hard_seconds", 45))

    GRID_IMPORT_CRITICAL_W = float(grid.get("critical_w", 2000))
    GRID_IMPORT_CRITICAL_SECONDS = int(grid.get("critical_seconds", 20))

    GRID_SHUTDOWN_COOLDOWN_SECONDS = int(grid.get("shutdown_cooldown_seconds", 900))

    battery = config["battery"]
    BATTERY_FULL_SOC = float(battery.get("full_soc", 98))
    BATTERY_FULL_RUN_SOC = float(battery.get("full_run_soc", 95))
    BATTERY_FULL_OFF_SOC = float(battery.get("full_off_soc", 95))

    BATTERY_ALLOW_START_SOC = float(battery.get("allow_start_soc", 16))
    BATTERY_FORCE_OFF_SOC = float(battery.get("force_off_soc", 15))

    SOC_USE_ABS_IF_NEGATIVE = bool(battery.get("soc_use_abs_if_negative", True))
    BATTERY_DISCHARGE_BLOCK_W = float(battery.get("discharge_block_w", 50))
    FULL_MODE_MIN_SOLAR_W = float(battery.get("full_mode_min_solar_w", 150))
    DEFAULT_MIN_CHARGE_W = float(battery.get("default_min_charge_w", 20))

    PLUGS = config.get("plugs", [])
    normalize_plug_config()
    init_plug_state()


def normalize_plug_config():
    global PLUGS

    cleaned = []

    for index, plug in enumerate(PLUGS, start=1):
        merged = dict(PLUG_TEMPLATE)
        merged.update(plug)

        merged["name"] = str(merged.get("name", f"Plug {index}"))
        merged["ip"] = str(merged.get("ip", ""))
        merged["priority"] = int(merged.get("priority", index))

        merged["on_solar_w"] = float(merged.get("on_solar_w", 400))
        merged["off_solar_w"] = float(merged.get("off_solar_w", 300))
        merged["min_charge_w"] = float(merged.get("min_charge_w", 20))

        merged["fallback_watts"] = float(merged.get("fallback_watts", 0))

        merged["min_on_seconds"] = int(merged.get("min_on_seconds", 300))
        merged["min_off_seconds"] = int(merged.get("min_off_seconds", 180))
        merged["startup_protect_seconds"] = int(merged.get("startup_protect_seconds", 180))

        merged["power_min_w"] = float(merged.get("power_min_w", 0))
        merged["power_max_w"] = float(merged.get("power_max_w", 9999))
        merged["power_grace_seconds"] = int(merged.get("power_grace_seconds", 180))

        if merged.get("fault_lock_seconds", None) in ["", "None", "none", None]:
            merged["fault_lock_seconds"] = None
        else:
            merged["fault_lock_seconds"] = int(merged["fault_lock_seconds"])

        if merged["ip"]:
            cleaned.append(merged)

    PLUGS = cleaned
    CONFIG["plugs"] = PLUGS


def init_plug_state():
    global plug_state

    plug_state = {}

    for plug in PLUGS:
        plug_state[plug["ip"]] = {
            "is_on": None,
            "last_change": 0,
            "last_power_w": 0.0,

            "fault": False,
            "fault_reason": "",
            "fault_since": 0,
            "locked_until": None,

            "last_decision": "",
            "last_decision_target": None,
            "last_decision_time": 0,
        }


def interactive_plug_setup(index=1):
    print("")
    print(f"--- Configure Shelly Plug S #{index} ---")

    plug = dict(PLUG_TEMPLATE)

    plug["name"] = ask_text("Name", plug["name"])
    plug["ip"] = ask_text("Shelly Plug S IP", plug["ip"])
    plug["priority"] = ask_int("Priority 1=stays on longest, higher number=turns off first", index, 1)

    print("")
    print("PV / battery start values:")
    plug["on_solar_w"] = ask_float("Start at PV watts", plug["on_solar_w"], 0)
    plug["off_solar_w"] = ask_float("Turn off below PV watts", plug["off_solar_w"], 0)
    plug["min_charge_w"] = ask_float("Minimum battery charge power watts", plug["min_charge_w"], 0)

    print("")
    print("Consumer power:")
    plug["fallback_watts"] = ask_float("Typical power draw watts", plug["fallback_watts"], 0)
    plug["power_min_w"] = ask_float("Minimum allowed plug power watts", plug["power_min_w"], 0)
    plug["power_max_w"] = ask_float("Maximum allowed plug power watts", plug["power_max_w"], 0)

    print("")
    print("Timing:")
    plug["min_on_seconds"] = ask_int("Minimum runtime after turning on seconds", plug["min_on_seconds"], 0)
    plug["min_off_seconds"] = ask_int("Minimum off time after turning off seconds", plug["min_off_seconds"], 0)
    plug["startup_protect_seconds"] = ask_int("Startup protection after turning on seconds", plug["startup_protect_seconds"], 0)
    plug["power_grace_seconds"] = ask_int("Startup grace time before underpower check seconds", plug["power_grace_seconds"], 0)

    print("")
    print("Safety fault lock:")
    print("Leave empty = permanently locked until manually reset.")
    plug["fault_lock_seconds"] = ask_optional_int("Safety fault lock time seconds", None)

    return plug


def interactive_setup():
    config = json.loads(json.dumps(DEFAULT_CONFIG))

    print("============================================================")
    print("First-time setup for mining surplus controller")
    print("============================================================")
    print("")

    print("--- Shelly Pro 3EM ---")
    config["shelly_3em"]["ip"] = ask_text(
        "Shelly Pro 3EM IP",
        config["shelly_3em"]["ip"]
    )

    config["shelly_3em"]["export_is_negative"] = ask_bool(
        "Is grid export negative on your Shelly?",
        config["shelly_3em"]["export_is_negative"]
    )

    print("")
    print("--- Zendure MQTT ---")
    print("")
    print("Default Zendure MQTT:")
    print(f"  Host: {config['mqtt']['host']}")
    print(f"  Port: {config['mqtt']['port']}")
    print("")

    use_default_mqtt = ask_bool(
        "Use default Zendure MQTT host/port?",
        True
    )

    if use_default_mqtt:
        print("MQTT host/port will be used.")
    else:
        config["mqtt"]["host"] = ask_text(
            "MQTT Host",
            config["mqtt"]["host"]
        )

        config["mqtt"]["port"] = ask_int(
            "MQTT Port",
            config["mqtt"]["port"],
            1,
            65535
        )

    print("")
    print("Zendure credentials:")
    config["mqtt"]["username"] = ask_text(
        "MQTT Username / appKey",
        config["mqtt"]["username"]
    )

    config["mqtt"]["password"] = ask_text(
        "MQTT Password / secret",
        config["mqtt"]["password"]
    )

    print("")
    print("Zendure MQTT topic:")
    print(f"  Default topic: {config['mqtt']['topic']}")
    print("")

    use_default_topic = ask_bool(
        "Use default Zendure topic?",
        True
    )

    if use_default_topic:
        print("Default Zendure topic will be used.")
    else:
        config["mqtt"]["topic"] = ask_text(
            "Zendure MQTT Topic",
            config["mqtt"]["topic"]
        )

    print("")
    print("--- Grid import protection ---")
    print("")
    print("Recommended values:")
    print(f"  Soft:     {config['grid']['soft_w']} W for {config['grid']['soft_seconds']} s")
    print(f"  Hard:     {config['grid']['hard_w']} W for {config['grid']['hard_seconds']} s")
    print(f"  Critical: {config['grid']['critical_w']} W for {config['grid']['critical_seconds']} s")
    print(f"  Cooldown: {config['grid']['shutdown_cooldown_seconds']} s")
    print("")

    use_default_grid = ask_bool(
        "Use recommended grid import protection values?",
        True
    )

    if use_default_grid:
        print("Recommended grid import protection values will be used.")
    else:
        config["grid"]["soft_w"] = ask_float(
            "Soft grid import watts",
            config["grid"]["soft_w"],
            0
        )

        config["grid"]["soft_seconds"] = ask_int(
            "Soft delay seconds",
            config["grid"]["soft_seconds"],
            0
        )

        config["grid"]["hard_w"] = ask_float(
            "Hard grid import watts",
            config["grid"]["hard_w"],
            0
        )

        config["grid"]["hard_seconds"] = ask_int(
            "Hard delay seconds",
            config["grid"]["hard_seconds"],
            0
        )

        config["grid"]["critical_w"] = ask_float(
            "Critical grid import watts",
            config["grid"]["critical_w"],
            0
        )

        config["grid"]["critical_seconds"] = ask_int(
            "Critical delay seconds",
            config["grid"]["critical_seconds"],
            0
        )

        config["grid"]["shutdown_cooldown_seconds"] = ask_int(
            "Cooldown after grid shutdown seconds",
            config["grid"]["shutdown_cooldown_seconds"],
            0
        )

    print("")
    print("--- Shelly Plug S consumers ---")
    count = ask_int("How many Shelly Plug S devices are in use?", 1, 0)

    plugs = []

    for i in range(1, count + 1):
        plugs.append(interactive_plug_setup(i))

    config["plugs"] = plugs

    return config


def show_config():
    config = load_config()
    print(json.dumps(config, indent=2, ensure_ascii=False))


def add_plug_interactive():
    config = load_config()
    count = len(config.get("plugs", [])) + 1
    plug = interactive_plug_setup(count)
    config.setdefault("plugs", []).append(plug)
    save_config(config)
    print("")
    print(f"Plug added: {plug['name']} ({plug['ip']})")


def remove_plug_by_name(name):
    config = load_config()
    plugs = config.get("plugs", [])

    before = len(plugs)
    plugs = [p for p in plugs if str(p.get("name", "")).lower() != name.lower()]
    after = len(plugs)

    if before == after:
        print(f"No plug found with name: {name}")
        print("Existing plugs:")
        for p in config.get("plugs", []):
            print(f"- {p.get('name')} ({p.get('ip')})")
        sys.exit(1)

    config["plugs"] = plugs
    save_config(config)
    print(f"Plug removed: {name}")


# ==========================================================
# FAULT FILE
# ==========================================================

def load_fault_file():
    if not os.path.exists(FAULT_FILE):
        return {}

    try:
        with open(FAULT_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)

        if isinstance(data, dict):
            return data

    except Exception as e:
        log(f"WARNING: Could not read fault file: {e}")

    return {}


def save_fault_file(data):
    tmp_file = FAULT_FILE + ".tmp"

    with open(tmp_file, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

    os.replace(tmp_file, FAULT_FILE)


def load_persistent_faults():
    data = load_fault_file()

    for plug in PLUGS:
        name = plug["name"]
        ip = plug["ip"]
        state = plug_state[ip]

        if name in data:
            fault = data[name]

            state["fault"] = True
            state["fault_reason"] = fault.get("reason", "Persistent safety fault")
            state["fault_since"] = fault.get("since", 0)
            state["locked_until"] = fault.get("locked_until", None)

            log(f"{name}: persistent safety fault loaded -> {state['fault_reason']}")


def persist_fault(plug, reason, locked_until):
    data = load_fault_file()

    data[plug["name"]] = {
        "name": plug["name"],
        "ip": plug["ip"],
        "reason": reason,
        "since": time.time(),
        "since_text": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "locked_until": locked_until,
        "permanent": locked_until is None,
    }

    save_fault_file(data)


def remove_persistent_fault(plug):
    data = load_fault_file()

    if plug["name"] in data:
        del data[plug["name"]]
        save_fault_file(data)


def plug_by_name(name):
    for plug in PLUGS:
        if plug["name"].lower() == name.lower():
            return plug
    return None


def reset_fault_by_name(name):
    config = load_config()
    apply_config(config)

    plug = plug_by_name(name)

    if not plug:
        print(f"Plug not found: {name}")
        print("Known plugs:")
        for p in PLUGS:
            print(f"- {p['name']}")
        sys.exit(1)

    remove_persistent_fault(plug)

    state = plug_state[plug["ip"]]
    state["fault"] = False
    state["fault_reason"] = ""
    state["fault_since"] = 0
    state["locked_until"] = None

    print(f"Fault reset for: {plug['name']}")


def reset_all_faults():
    save_fault_file({})
    print("All safety faults have been reset.")


def print_faults():
    data = load_fault_file()

    if not data:
        print("No stored safety faults.")
        return

    print("Stored safety faults:")

    for name, fault in data.items():
        print("")
        print(f"Plug: {name}")
        print(f"IP: {fault.get('ip')}")
        print(f"Reason: {fault.get('reason')}")
        print(f"Since: {fault.get('since_text')}")
        print(f"Permanent: {fault.get('permanent')}")


# ==========================================================
# SHELLY 3EM
# ==========================================================

def get_grid_power_w():
    data = get_json(f"http://{SHELLY_3EM_IP}/rpc/Shelly.GetStatus")

    if "em:0" in data and "total_act_power" in data["em:0"]:
        return float(data["em:0"]["total_act_power"])

    if "em:0" in data:
        em = data["em:0"]
        total = 0.0
        found = False

        for key in ["a_act_power", "b_act_power", "c_act_power"]:
            if key in em:
                total += float(em[key])
                found = True

        if found:
            return total

    raise RuntimeError("Shelly Pro 3EM: grid power not found")


def is_grid_importing():
    grid = get_grid_power_w()

    if EXPORT_IS_NEGATIVE:
        return grid > MAX_GRID_IMPORT_W, grid

    return grid < -MAX_GRID_IMPORT_W, grid


def grid_import_shutdown_reason(importing, grid_power, snapshot):
    global grid_import_since
    global grid_import_level
    global last_grid_decision_reason

    now = time.time()

    if not importing:
        grid_import_since = None
        grid_import_level = None
        last_grid_decision_reason = "OK, no grid import"
        return False, last_grid_decision_reason

    mode = snapshot.get("battery_mode")
    charge = snapshot.get("battery_charge_power", 0.0)

    if GRID_IMPORT_ALLOWED_WHILE_CHARGING:
        if (mode == "charging" or charge > 0) and charge > 0:
            if abs(grid_power) <= MAX_GRID_IMPORT_WHILE_CHARGING_W:
                grid_import_since = None
                grid_import_level = None
                last_grid_decision_reason = (
                    f"Grid import {grid_power:.1f} W tolerated "
                    f"because battery is charging: {charge:.1f} W"
                )
                return False, last_grid_decision_reason

    if grid_power >= GRID_IMPORT_CRITICAL_W:
        level = "critical"
        required_seconds = GRID_IMPORT_CRITICAL_SECONDS
        limit = GRID_IMPORT_CRITICAL_W
        text = "critical grid import"
    elif grid_power >= GRID_IMPORT_HARD_W:
        level = "hard"
        required_seconds = GRID_IMPORT_HARD_SECONDS
        limit = GRID_IMPORT_HARD_W
        text = "high grid import"
    elif grid_power >= GRID_IMPORT_SOFT_W:
        level = "soft"
        required_seconds = GRID_IMPORT_SOFT_SECONDS
        limit = GRID_IMPORT_SOFT_W
        text = "light grid import"
    else:
        grid_import_since = None
        grid_import_level = None
        last_grid_decision_reason = (
            f"Grid import {grid_power:.1f} W below soft limit {GRID_IMPORT_SOFT_W:.1f} W"
        )
        return False, last_grid_decision_reason

    if grid_import_level != level:
        grid_import_since = now
        grid_import_level = level

    if grid_import_since is None:
        grid_import_since = now
        grid_import_level = level

    elapsed = now - grid_import_since
    remaining = required_seconds - elapsed

    if elapsed >= required_seconds:
        last_grid_decision_reason = (
            f"{text}: {grid_power:.1f} W >= {limit:.1f} W "
            f"for {elapsed:.0f}s. Shutdown delay {required_seconds}s reached."
        )
        return True, last_grid_decision_reason

    last_grid_decision_reason = (
        f"{text}: {grid_power:.1f} W >= {limit:.1f} W "
        f"for {elapsed:.0f}s/{required_seconds}s. "
        f"{format_seconds(remaining)} until miner reduction."
    )
    return False, last_grid_decision_reason


# ==========================================================
# SHELLY PLUG S
# ==========================================================

def get_plug_is_on(ip):
    try:
        data = get_json(f"http://{ip}/rpc/Switch.GetStatus?id=0")
        return bool(data.get("output", False))
    except Exception:
        pass

    data = get_json(f"http://{ip}/relay/0")
    return bool(data.get("ison", False))


def get_plug_power_w(ip):
    try:
        data = get_json(f"http://{ip}/rpc/Switch.GetStatus?id=0")
        if "apower" in data:
            return float(data["apower"])
    except Exception:
        pass

    try:
        data = get_json(f"http://{ip}/meter/0")
        if "power" in data:
            return float(data["power"])
    except Exception:
        pass

    return None


def set_plug(ip, on):
    try:
        get_json(f"http://{ip}/rpc/Switch.Set?id=0&on={'true' if on else 'false'}")
        return
    except Exception:
        pass

    get_json(f"http://{ip}/relay/0?turn={'on' if on else 'off'}")


def can_switch(plug, target_on):
    state = plug_state[plug["ip"]]
    now = time.time()

    if state["last_change"] == 0:
        return True

    elapsed = now - state["last_change"]

    if target_on:
        return elapsed >= plug["min_off_seconds"]

    return elapsed >= plug["min_on_seconds"]


def switch_wait_remaining_seconds(plug, target_on):
    state = plug_state[plug["ip"]]
    last_change = state.get("last_change", 0)

    if last_change <= 0:
        return 0

    elapsed = time.time() - last_change

    if target_on:
        wait = plug.get("min_off_seconds", 0)
    else:
        wait = plug.get("min_on_seconds", 0)

    remaining = wait - elapsed

    if remaining < 0:
        return 0

    return remaining


def plug_is_locked(plug):
    state = plug_state[plug["ip"]]
    locked_until = state.get("locked_until", None)

    if state.get("fault"):
        return True

    if locked_until is None:
        return False

    return time.time() < locked_until


def in_startup_protection(plug):
    state = plug_state[plug["ip"]]

    if not state.get("is_on"):
        return False

    protect = plug.get("startup_protect_seconds", 0)

    if protect <= 0:
        return False

    last_change = state.get("last_change", 0)

    if last_change <= 0:
        return False

    return time.time() - last_change < protect


def startup_protection_remaining_seconds(plug):
    state = plug_state[plug["ip"]]
    protect = plug.get("startup_protect_seconds", 0)
    last_change = state.get("last_change", 0)

    if protect <= 0 or last_change <= 0:
        return 0

    remaining = protect - (time.time() - last_change)

    if remaining < 0:
        return 0

    return remaining


def set_plug_fault(plug, reason):
    ip = plug["ip"]
    state = plug_state[ip]
    now = time.time()

    if state.get("fault"):
        return

    lock_seconds = plug.get("fault_lock_seconds", None)

    if lock_seconds is None:
        locked_until = None
        lock_text = "permanently locked"
    else:
        locked_until = now + lock_seconds
        lock_text = f"locked for {lock_seconds}s"

    state["fault"] = True
    state["fault_reason"] = reason
    state["fault_since"] = now
    state["locked_until"] = locked_until
    state["is_on"] = False

    persist_fault(plug, reason, locked_until)

    log(f"SAFETY FAULT: {plug['name']} -> {reason} | {lock_text}")

    try:
        set_plug(ip, False)
        state["last_change"] = now
        log(f"{plug['name']} was switched OFF due to safety fault")
    except Exception as e:
        log(f"CRITICAL: Could not switch off {plug['name']}: {e}")


def switch_plug(plug, on, reason="", force=False):
    ip = plug["ip"]
    state = plug_state[ip]

    if state.get("fault"):
        if on:
            log(f"{plug['name']}: start blocked due to safety fault: {state.get('fault_reason')}")
        return False

    if on and plug_is_locked(plug):
        log(f"{plug['name']}: start blocked by fault lock")
        return False

    if state["is_on"] == on:
        return False

    if not force:
        if not can_switch(plug, on):
            log(f"{plug['name']}: switching blocked by minimum runtime/offtime | {reason}")
            return False

    try:
        set_plug(ip, on)
    except Exception as e:
        set_plug_fault(plug, f"Plug unreachable while switching: {e}")
        return False

    state["is_on"] = on
    state["last_change"] = time.time()

    if force:
        log(f"{plug['name']} -> {'ON' if on else 'OFF'} | FORCE | {reason}")
    else:
        log(f"{plug['name']} -> {'ON' if on else 'OFF'} | {reason}")

    return True


def sync_plug_states():
    for plug in PLUGS:
        ip = plug["ip"]
        state = plug_state[ip]

        if state.get("fault"):
            log(f"{plug['name']}: skipped, safety fault active")
            continue

        try:
            is_on = get_plug_is_on(ip)
            state["is_on"] = is_on

            power = get_plug_power_w(ip)
            if power is not None:
                state["last_power_w"] = power

            log(f"{plug['name']}: {'ON' if is_on else 'OFF'} | {state['last_power_w']:.1f} W")

        except Exception as e:
            set_plug_fault(plug, f"Plug unreachable during startup/sync: {e}")


def update_plug_power_values():
    for plug in PLUGS:
        ip = plug["ip"]
        state = plug_state[ip]

        if state.get("fault"):
            continue

        try:
            power = get_plug_power_w(ip)
            if power is not None:
                state["last_power_w"] = power
            else:
                if state.get("is_on"):
                    set_plug_fault(plug, "No power data from Shelly Plug")
        except Exception as e:
            set_plug_fault(plug, f"Plug unreachable during power query: {e}")


# ==========================================================
# SAFETY MONITORING
# ==========================================================

def clear_expired_faults():
    now = time.time()

    for plug in PLUGS:
        state = plug_state[plug["ip"]]

        if not state.get("fault"):
            continue

        locked_until = state.get("locked_until", None)

        if locked_until is None:
            continue

        if now >= locked_until:
            log(f"{plug['name']}: fault lock expired")
            state["fault"] = False
            state["fault_reason"] = ""
            state["fault_since"] = 0
            state["locked_until"] = None
            remove_persistent_fault(plug)


def check_plug_power_safety():
    now = time.time()

    for plug in PLUGS:
        ip = plug["ip"]
        state = plug_state[ip]

        if state.get("fault"):
            continue

        if not state.get("is_on"):
            continue

        elapsed_since_switch = now - state.get("last_change", 0)
        grace = plug.get("power_grace_seconds", 30)

        try:
            power = get_plug_power_w(ip)
        except Exception as e:
            set_plug_fault(plug, f"Plug unreachable during safety check: {e}")
            continue

        if power is None:
            set_plug_fault(plug, "No power data from Shelly Plug")
            continue

        state["last_power_w"] = power

        power_max = plug.get("power_max_w")
        power_min = plug.get("power_min_w")

        if power_max is not None and power > power_max:
            set_plug_fault(plug, f"Overload detected: {power:.1f} W > allowed {power_max:.1f} W")
            continue

        if elapsed_since_switch >= grace:
            if power_min is not None and power < power_min:
                set_plug_fault(
                    plug,
                    f"Underpower detected: {power:.1f} W < expected {power_min:.1f} W "
                    f"after {grace}s startup grace time"
                )
                continue


# ==========================================================
# ZENDURE MQTT PARSING
# ==========================================================

def collect_numbers(data, prefix=""):
    found = {}

    if isinstance(data, dict):
        for key, value in data.items():
            path = f"{prefix}.{key}" if prefix else str(key)

            if isinstance(value, (int, float)):
                found[path] = value
            elif isinstance(value, str):
                try:
                    value_clean = value.strip()
                    if value_clean.replace(".", "", 1).replace("-", "", 1).isdigit():
                        found[path] = float(value_clean)
                except Exception:
                    pass
            elif isinstance(value, (dict, list)):
                found.update(collect_numbers(value, path))

    elif isinstance(data, list):
        for index, item in enumerate(data):
            path = f"{prefix}[{index}]"
            found.update(collect_numbers(item, path))

    return found


def debug_zendure_message(topic, payload, data, soc, charge_power, discharge_power, solar_power, detected_mode):
    if not DEBUG_ZENDURE_MQTT:
        return

    now = time.time()
    last = zendure_debug_last_print.get(topic, 0)

    if now - last < DEBUG_ZENDURE_MIN_INTERVAL_SECONDS:
        return

    zendure_debug_last_print[topic] = now

    log("========== ZENDURE MQTT DEBUG ==========")
    log(f"Topic: {topic}")
    log(f"RAW payload short: {payload[:500]}")
    log(
        "Detected: "
        f"mode={detected_mode} | "
        f"SOC={soc} | "
        f"battery_charge={charge_power} | "
        f"battery_discharge={discharge_power} | "
        f"solar={solar_power}"
    )

    if DEBUG_ZENDURE_NUMBERS:
        numbers = collect_numbers(data)
        for key, value in numbers.items():
            log(f"  {key} = {value}")

    if DEBUG_ZENDURE_FULL_JSON:
        try:
            print(json.dumps(data, indent=2, ensure_ascii=False), flush=True)
        except Exception:
            log(f"RAW payload: {payload}")

    log("======== END ZENDURE MQTT DEBUG ========")


def find_number(data, keys):
    if isinstance(data, dict):
        for key in keys:
            if key in data:
                try:
                    return float(data[key])
                except Exception:
                    pass

        for value in data.values():
            found = find_number(value, keys)
            if found is not None:
                return found

    elif isinstance(data, list):
        for item in data:
            found = find_number(item, keys)
            if found is not None:
                return found

    return None


def normalize_soc(soc_raw):
    if soc_raw is None:
        return None

    if 0 <= soc_raw <= 100:
        return soc_raw

    if SOC_USE_ABS_IF_NEGATIVE and -100 <= soc_raw < 0:
        fixed = abs(soc_raw)
        log(f"Negative Zendure SOC received ({soc_raw}), using {fixed}%")
        return fixed

    log(f"Ignoring invalid Zendure SOC value: {soc_raw}")
    return None


def find_pack_soc(data):
    pack_data = None

    if isinstance(data, dict):
        if isinstance(data.get("packData"), list):
            pack_data = data.get("packData")
        elif isinstance(data.get("properties"), dict) and isinstance(data["properties"].get("packData"), list):
            pack_data = data["properties"].get("packData")

    if not isinstance(pack_data, list) or not pack_data:
        return None

    soc_values = []

    for pack in pack_data:
        if not isinstance(pack, dict):
            continue

        for key in ["socLevel", "soc", "batterySoc", "electricLevel", "batteryLevel"]:
            if key in pack:
                try:
                    value = float(pack[key])
                    if 0 <= value <= 100:
                        soc_values.append(value)
                except Exception:
                    pass

    if soc_values:
        return sum(soc_values) / len(soc_values)

    return None


def find_in_properties(data, keys):
    if isinstance(data, dict):
        props = data.get("properties")

        if isinstance(props, dict):
            for key in keys:
                if key in props:
                    try:
                        return float(props[key])
                    except Exception:
                        pass

    return find_number(data, keys)


def find_battery_mode(data):
    pack_state = find_in_properties(data, ["packState"])

    if pack_state is not None:
        try:
            pack_state = int(pack_state)

            if pack_state == 0:
                return "idle"
            if pack_state == 1:
                return "charging"
            if pack_state == 2:
                return "discharging"

        except Exception:
            pass

    remain_out_time = find_in_properties(data, [
        "remainOutTime",
        "remainingOutTime",
        "dischargeRemainTime",
    ])

    remain_input_time = find_in_properties(data, [
        "remainInputTime",
        "remainingInputTime",
        "chargeRemainTime",
    ])

    if remain_out_time is not None:
        return "discharging"

    if remain_input_time is not None:
        return "charging"

    return None


def find_battery_powers(data, current_mode=None, current_solar_power=0.0):
    detected_mode = find_battery_mode(data)
    mode = detected_mode or current_mode

    pack_input = find_in_properties(data, [
        "packInputPower",
        "inputPackPower",
        "batteryInputPower",
        "chargePower",
        "packChargePower",
    ])

    pack_output = find_in_properties(data, [
        "outputPackPower",
        "packOutputPower",
        "batteryOutputPower",
        "dischargePower",
        "packDischargePower",
    ])

    output_home = find_in_properties(data, [
        "outputHomePower",
        "acOutputPower",
        "homeOutputPower",
        "hyperOutputPower",
        "outputPower",
    ])

    charge_power = None
    discharge_power = None
    solar = float(current_solar_power or 0.0)

    if mode == "idle":
        return 0.0, 0.0, detected_mode

    if mode is None:
        if pack_output is not None and solar > 0:
            if output_home is not None:
                try:
                    if solar >= float(output_home):
                        return abs(pack_output), 0.0, "charging"
                except Exception:
                    pass

            return abs(pack_output), 0.0, "charging"

        if pack_input is not None and solar > 0:
            return abs(pack_input), 0.0, "charging"

    if mode == "charging":
        candidates = []

        if pack_input is not None:
            candidates.append(abs(pack_input))
        if pack_output is not None:
            candidates.append(abs(pack_output))

        if candidates:
            charge_power = max(candidates)

        return charge_power, 0.0, detected_mode

    if mode == "discharging":
        candidates = []

        if output_home is not None:
            try:
                calculated_battery = float(output_home) - solar
                if calculated_battery > 0:
                    candidates.append(calculated_battery)
            except Exception:
                pass

        if pack_output is not None:
            candidates.append(abs(pack_output))

        if pack_input is not None and not candidates:
            candidates.append(abs(pack_input))

        if candidates:
            discharge_power = max(candidates)

        return 0.0, discharge_power, detected_mode

    if pack_input is not None:
        return abs(pack_input), 0.0, "charging"

    if pack_output is not None and solar > 0:
        return abs(pack_output), 0.0, "charging"

    if output_home is not None:
        try:
            calculated_battery = float(output_home) - solar
            if calculated_battery > 0:
                return 0.0, calculated_battery, "discharging"
        except Exception:
            pass

    return charge_power, discharge_power, detected_mode


def find_solar_power(data):
    props = data.get("properties") if isinstance(data, dict) else None

    if isinstance(props, dict):
        if "solarInputPower" in props:
            try:
                return float(props["solarInputPower"])
            except Exception:
                pass

        total = 0.0
        found = False

        for key in ["solarPower1", "solarPower2", "solarPower3", "solarPower4"]:
            if key in props:
                try:
                    total += float(props[key])
                    found = True
                except Exception:
                    pass

        if found:
            return total

    if isinstance(data, dict):
        if "solarInputPower" in data:
            try:
                return float(data["solarInputPower"])
            except Exception:
                pass

        total = 0.0
        found = False

        for key in ["solarPower1", "solarPower2", "solarPower3", "solarPower4"]:
            if key in data:
                try:
                    total += float(data[key])
                    found = True
                except Exception:
                    pass

        if found:
            return total

    return find_number(data, [
        "solarInputPower",
        "solarPower1",
        "solarPower2",
        "solarPower3",
        "solarPower4",
        "pvPower",
        "solarPower",
    ])


# ==========================================================
# MQTT
# ==========================================================

def on_connect(client, userdata, flags, rc):
    if rc == 0:
        topic = ZENDURE_TOPIC if ZENDURE_TOPIC else f"{MQTT_USERNAME}/#"
        log("Connected to Zendure MQTT")
        client.subscribe(topic)
        log(f"Subscribed Zendure topic: {topic}")
    else:
        log(f"MQTT connection failed: rc={rc}")


def on_disconnect(client, userdata, rc):
    log(f"MQTT disconnected: rc={rc}")


def on_message(client, userdata, msg):
    try:
        payload = msg.payload.decode("utf-8", errors="ignore")

        try:
            data = json.loads(payload)
        except Exception:
            log(f"MQTT RAW non-JSON | Topic={msg.topic} | Payload={payload[:500]}")
            return

        pack_soc = find_pack_soc(data)

        if pack_soc is not None:
            soc = pack_soc
        else:
            soc_raw = find_number(data, [
                "electricLevel",
                "soc",
                "batterySoc",
                "packSoc",
                "socLevel",
                "batteryLevel",
            ])
            soc = normalize_soc(soc_raw)

        solar_power = find_solar_power(data)

        with hyper_lock:
            current_mode = hyper.get("battery_mode")
            current_solar_power = hyper.get("solar_input_power", 0.0)

        if solar_power is not None:
            current_solar_power = solar_power

        charge_power, discharge_power, detected_mode = find_battery_powers(
            data=data,
            current_mode=current_mode,
            current_solar_power=current_solar_power,
        )

        debug_zendure_message(
            topic=msg.topic,
            payload=payload,
            data=data,
            soc=soc,
            charge_power=charge_power,
            discharge_power=discharge_power,
            solar_power=solar_power,
            detected_mode=detected_mode or current_mode,
        )

        changed = False

        with hyper_lock:
            if detected_mode is not None:
                hyper["battery_mode"] = detected_mode
                hyper["last_mode_update"] = time.time()
                changed = True

                if detected_mode == "charging":
                    hyper["battery_discharge_power"] = 0.0
                    hyper["last_discharge_update"] = time.time()

                elif detected_mode == "idle":
                    hyper["battery_charge_power"] = 0.0
                    hyper["battery_discharge_power"] = 0.0
                    hyper["last_charge_update"] = time.time()
                    hyper["last_discharge_update"] = time.time()

                elif detected_mode == "discharging":
                    if charge_power is None or charge_power <= 0:
                        hyper["battery_charge_power"] = 0.0
                        hyper["last_charge_update"] = time.time()

            if soc is not None:
                hyper["soc"] = soc
                hyper["last_soc_update"] = time.time()
                changed = True

            if charge_power is not None:
                hyper["battery_charge_power"] = max(0.0, charge_power)
                hyper["last_charge_update"] = time.time()
                changed = True

                if charge_power > 0:
                    hyper["battery_discharge_power"] = 0.0
                    hyper["last_discharge_update"] = time.time()

            if discharge_power is not None:
                current_charge = hyper.get("battery_charge_power", 0.0)

                if current_charge <= 0:
                    hyper["battery_discharge_power"] = max(0.0, abs(discharge_power))
                    hyper["last_discharge_update"] = time.time()
                    changed = True

            if solar_power is not None:
                hyper["solar_input_power"] = max(0.0, solar_power)
                hyper["last_solar_update"] = time.time()
                changed = True

            if changed:
                hyper["last_update"] = time.time()

        if changed and not DEBUG_PRETTY_STATUS:
            with hyper_lock:
                soc_log = hyper["soc"]
                charge_log = hyper["battery_charge_power"]
                discharge_log = hyper["battery_discharge_power"]
                solar_log = hyper["solar_input_power"]
                mode_log = hyper["battery_mode"]

            log(
                f"Hyper detected: mode={mode_log}, "
                f"SOC={soc_log} %, "
                f"battery_charge={charge_log:.1f} W, "
                f"battery_discharge={discharge_log:.1f} W, "
                f"solar={solar_log:.1f} W"
            )

    except Exception as e:
        log(f"MQTT payload error: {e}")


def start_mqtt():
    try:
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1)
    except Exception:
        client = mqtt.Client()

    client.username_pw_set(MQTT_USERNAME, MQTT_PASSWORD)
    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=5, max_delay=60)

    client.connect(MQTT_HOST, MQTT_PORT, 60)
    client.loop_start()

    return client


# ==========================================================
# CONTROL LOGIC
# ==========================================================

def get_hyper_snapshot():
    with hyper_lock:
        return dict(hyper)


def hyper_data_valid(snapshot):
    return time.time() - snapshot["last_update"] <= HYPER_DATA_TIMEOUT_SECONDS


def battery_too_low(snapshot):
    soc = snapshot["soc"]
    return soc is not None and soc <= BATTERY_FORCE_OFF_SOC


def battery_start_allowed(snapshot):
    soc = snapshot["soc"]

    if soc is None:
        return False

    return soc >= BATTERY_ALLOW_START_SOC


def battery_is_full_or_nearly_full(snapshot):
    soc = snapshot.get("soc")
    return soc is not None and soc >= BATTERY_FULL_RUN_SOC


def battery_is_charging_or_full(snapshot):
    soc = snapshot.get("soc")
    mode = snapshot.get("battery_mode")
    charge = snapshot.get("battery_charge_power", 0.0)

    if soc is not None and soc >= BATTERY_FULL_RUN_SOC:
        return True

    if mode == "charging":
        return True

    if charge >= DEFAULT_MIN_CHARGE_W:
        return True

    return False


def battery_is_discharging(snapshot):
    mode = snapshot.get("battery_mode")
    charge = snapshot.get("battery_charge_power", 0.0)
    solar = snapshot.get("solar_input_power", 0.0)

    if mode == "charging":
        return False

    if charge > 0:
        return False

    if battery_is_full_or_nearly_full(snapshot) and solar >= FULL_MODE_MIN_SOLAR_W:
        return False

    return mode == "discharging"


def grid_cooldown_remaining_seconds():
    if last_grid_shutdown_time <= 0:
        return 0

    remaining = GRID_SHUTDOWN_COOLDOWN_SECONDS - (time.time() - last_grid_shutdown_time)

    if remaining < 0:
        return 0

    return remaining


def should_plug_be_on(plug, snapshot):
    soc = snapshot["soc"]
    charge = snapshot["battery_charge_power"]
    discharge = snapshot.get("battery_discharge_power", 0.0)
    solar = snapshot["solar_input_power"]
    ip = plug["ip"]
    state = plug_state[ip]
    currently_on = state["is_on"]

    on_solar_w = plug.get("on_solar_w", 999999)
    off_solar_w = plug.get("off_solar_w", on_solar_w)
    min_charge_w = plug.get("min_charge_w", DEFAULT_MIN_CHARGE_W)

    if state.get("fault"):
        return False, "persistent safety fault active"

    if soc is None:
        return False, "SOC unknown"

    if soc <= BATTERY_FORCE_OFF_SOC:
        return False, f"battery too low: {soc}%"

    if battery_is_discharging(snapshot):
        return False, (
            f"battery is really discharging: "
            f"mode={snapshot.get('battery_mode')}, "
            f"charge={charge:.1f} W, "
            f"discharge={discharge:.1f} W"
        )

    battery_full = battery_is_full_or_nearly_full(snapshot)
    charging_or_full = battery_is_charging_or_full(snapshot)

    if currently_on:
        if in_startup_protection(plug):
            remaining = startup_protection_remaining_seconds(plug)
            return True, (
                f"startup protection active: {remaining:.0f}s remaining, "
                f"solar={solar:.1f} W, charge={charge:.1f} W, SOC={soc}%"
            )

        if battery_full and solar >= off_solar_w:
            return True, (
                f"battery nearly full/full and PV sufficient: "
                f"SOC={soc}%, solar={solar:.1f} W >= {off_solar_w:.1f} W"
            )

        if charging_or_full and solar >= off_solar_w and charge >= min_charge_w:
            return True, (
                f"PV and battery charge power sufficient: "
                f"solar={solar:.1f} W >= {off_solar_w:.1f} W, "
                f"charge={charge:.1f} W"
            )

        return False, (
            f"PV/charge below OFF threshold: "
            f"solar={solar:.1f} W, charge={charge:.1f} W, SOC={soc}%"
        )

    cooldown_remaining = grid_cooldown_remaining_seconds()

    if cooldown_remaining > 0:
        return False, f"cooldown after grid import active: {format_seconds(cooldown_remaining)} remaining"

    if not battery_start_allowed(snapshot):
        return False, f"battery not high enough yet: {soc}%"

    if battery_full:
        if solar >= on_solar_w:
            return True, (
                f"battery nearly full/full, PV above ON threshold: "
                f"SOC={soc}%, solar={solar:.1f} W >= {on_solar_w:.1f} W"
            )

        return False, (
            f"battery nearly full/full, but PV too low: "
            f"solar={solar:.1f} W < {on_solar_w:.1f} W"
        )

    if solar >= on_solar_w and charging_or_full and charge >= min_charge_w:
        return True, (
            f"PV above ON threshold and battery is charging: "
            f"solar={solar:.1f} W >= {on_solar_w:.1f} W, "
            f"charge={charge:.1f} W"
        )

    return False, (
        f"start condition not met: "
        f"solar={solar:.1f} W/{on_solar_w:.1f} W, "
        f"charge={charge:.1f} W, "
        f"mode={snapshot.get('battery_mode')}, SOC={soc}%"
    )


def save_plug_decision(plug, should_on, reason):
    state = plug_state[plug["ip"]]
    state["last_decision"] = reason
    state["last_decision_target"] = should_on
    state["last_decision_time"] = time.time()


def emergency_grid_import_shutdown(grid_power, reason=""):
    global last_grid_shutdown_time

    last_grid_shutdown_time = time.time()

    log(f"Grid import detected: {grid_power:.1f} W -> switching off lowest priority first")

    if reason:
        log(f"Grid import reason: {reason}")

    for plug in sorted(PLUGS, key=lambda p: p["priority"], reverse=True):
        state = plug_state[plug["ip"]]

        if state.get("fault"):
            continue

        if state.get("is_on"):
            switch_plug(
                plug,
                False,
                f"Miner reduced due to sustained grid import {grid_power:.1f} W",
                force=True
            )
            return

    log("No active plug is on, nothing to switch off.")


def turn_all_off(reason):
    for plug in sorted(PLUGS, key=lambda p: p["priority"], reverse=True):
        state = plug_state[plug["ip"]]

        if state.get("fault"):
            continue

        try:
            switch_plug(plug, False, reason, force=True)
        except Exception as e:
            set_plug_fault(plug, f"Plug unreachable while switching off: {e}")


# ==========================================================
# STATUS OUTPUT
# ==========================================================

def hyper_data_age_text(snapshot):
    last_update = snapshot.get("last_update", 0)

    if last_update <= 0:
        return "unknown"

    return format_seconds(time.time() - last_update)


def plug_status_text(plug):
    state = plug_state[plug["ip"]]

    if state.get("fault"):
        return "DISABLED / FAULT"

    if state.get("is_on"):
        return "ON"

    return "OFF"


def battery_rating_text(snapshot):
    if battery_is_full_or_nearly_full(snapshot):
        return "nearly full/full"

    if battery_is_charging_or_full(snapshot):
        return "charging / start allowed"

    if battery_is_discharging(snapshot):
        return "discharging"

    return "not ready to start"


def grid_rating_text(shutdown_by_grid, grid_reason):
    if shutdown_by_grid:
        return "REDUCE MINERS"

    return grid_reason


def build_pretty_status(snapshot, grid_power, shutdown_by_grid, grid_reason):
    lines = []

    mode = snapshot.get("battery_mode")
    soc = snapshot.get("soc")
    solar = snapshot.get("solar_input_power", 0.0)
    charge = snapshot.get("battery_charge_power", 0.0)
    discharge = snapshot.get("battery_discharge_power", 0.0)
    cooldown_remaining = grid_cooldown_remaining_seconds()

    lines.append("")
    lines.append("============================================================")
    lines.append("==================== MQTT / HYPER 2000 ====================")
    lines.append("============================================================")
    lines.append(f"Mode:                 {mode}")
    lines.append(f"SOC:                  {soc} %")
    lines.append(f"Solar:                {solar:.1f} W")
    lines.append(f"Battery charging:     {charge:.1f} W")
    lines.append(f"Battery discharging:  {discharge:.1f} W")
    lines.append(f"Grid Shelly 3EM:      {grid_power:.1f} W")
    lines.append(f"Grid rating:          {grid_rating_text(shutdown_by_grid, grid_reason)}")
    lines.append(f"Battery rating:       {battery_rating_text(snapshot)}")
    lines.append(f"Hyper data age:       {hyper_data_age_text(snapshot)}")

    if cooldown_remaining > 0:
        lines.append(f"Start cooldown:       active, {format_seconds(cooldown_remaining)} remaining")
    else:
        lines.append("Start cooldown:       inactive")

    if grid_import_since is not None and grid_import_level is not None:
        elapsed = time.time() - grid_import_since
        lines.append(f"Grid timer:           level={grid_import_level}, active for {format_seconds(elapsed)}")
    else:
        lines.append("Grid timer:           inactive")

    lines.append("")
    lines.append("============================================================")
    lines.append("===================== MINING / PLUGS ======================")
    lines.append("============================================================")

    for index, plug in enumerate(PLUGS, start=1):
        ip = plug["ip"]
        state = plug_state[ip]
        status = plug_status_text(plug)
        power = state.get("last_power_w", 0.0)

        lines.append("")
        lines.append(f"{index}. {plug['name']}")
        lines.append(f"   Status:             {status}")
        lines.append(f"   Power draw:         {power:.1f} W")
        lines.append(f"   IP:                 {ip}")
        lines.append(f"   Priority:           {plug.get('priority')}")
        lines.append(
            f"   PV thresholds:      ON at {plug.get('on_solar_w')} W / "
            f"OFF below {plug.get('off_solar_w')} W"
        )
        lines.append(
            f"   Power limits:       {plug.get('power_min_w')} - "
            f"{plug.get('power_max_w')} W"
        )
        lines.append(f"   Startup grace:      {format_seconds(plug.get('power_grace_seconds', 0))}")

        if state.get("fault"):
            lines.append(f"   Fault reason:       {state.get('fault_reason', '-')}")
            locked_until = state.get("locked_until")

            if locked_until is None:
                lines.append("   Lock:               permanent until manually reset")
            else:
                remaining = locked_until - time.time()
                lines.append(f"   Lock:               {format_seconds(remaining)} remaining")

        if state.get("is_on"):
            if in_startup_protection(plug):
                lines.append(
                    f"   Startup lock:       active, "
                    f"{format_seconds(startup_protection_remaining_seconds(plug))} remaining"
                )
            else:
                lines.append("   Startup lock:       inactive")

            off_wait = switch_wait_remaining_seconds(plug, False)
            if off_wait > 0:
                lines.append(f"   Switch wait:        minON {format_seconds(off_wait)} remaining")
            else:
                lines.append("   Switch wait:        OFF allowed")
        else:
            on_wait = switch_wait_remaining_seconds(plug, True)
            if on_wait > 0:
                lines.append(f"   Switch wait:        minOFF {format_seconds(on_wait)} remaining")
            else:
                lines.append("   Switch wait:        ON allowed")

        decision = state.get("last_decision", "")
        decision_target = state.get("last_decision_target", None)

        if DEBUG_PLUG_DECISIONS and decision:
            if decision_target is True:
                target_text = "ON"
            elif decision_target is False:
                target_text = "OFF"
            else:
                target_text = "unknown"

            lines.append(f"   Last decision:      {target_text}")
            lines.append(f"   Reason:             {decision}")

    lines.append("")
    lines.append("============================================================")
    lines.append("")

    return "\n".join(lines)


def print_status(snapshot, grid_power, shutdown_by_grid, grid_reason):
    if DEBUG_PRETTY_STATUS:
        print(
            build_pretty_status(
                snapshot=snapshot,
                grid_power=grid_power,
                shutdown_by_grid=shutdown_by_grid,
                grid_reason=grid_reason,
            ),
            flush=True
        )
        return

    active = []

    for plug in PLUGS:
        state = plug_state[plug["ip"]]

        if state.get("fault"):
            status = "DISABLED/FAULT"
        else:
            status = "ON" if state.get("is_on") else "OFF"

        active.append(
            f"{plug['name']}={status}"
            f"({state.get('last_power_w', 0.0):.1f}W)"
        )

    log(
        f"Status: mode={snapshot.get('battery_mode')}, "
        f"SOC={snapshot['soc']} %, "
        f"charge={snapshot['battery_charge_power']:.1f} W, "
        f"discharge={snapshot.get('battery_discharge_power', 0.0):.1f} W, "
        f"solar={snapshot['solar_input_power']:.1f} W, "
        f"grid={grid_power:.1f} W | "
        + " | ".join(active)
    )


# ==========================================================
# MAIN CONTROL LOOP
# ==========================================================

def control_loop():
    if not PLUGS:
        log("No plugs configured. Start with --setup or --add-plug.")
        return

    PLUGS.sort(key=lambda p: p["priority"])

    load_persistent_faults()
    sync_plug_states()

    while True:
        try:
            clear_expired_faults()
            check_plug_power_safety()
            update_plug_power_values()

            snapshot = get_hyper_snapshot()

            if not hyper_data_valid(snapshot):
                log("No current Hyper data -> safety: switching all reachable plugs OFF")
                turn_all_off("Hyper data missing")
                time.sleep(POLL_SECONDS)
                continue

            importing, grid_power = is_grid_importing()

            shutdown_by_grid, grid_reason = grid_import_shutdown_reason(
                importing=importing,
                grid_power=grid_power,
                snapshot=snapshot,
            )

            for plug in PLUGS:
                state = plug_state[plug["ip"]]

                if state.get("fault"):
                    continue

                should_on, reason = should_plug_be_on(plug, snapshot)
                save_plug_decision(plug, should_on, reason)

            print_status(
                snapshot=snapshot,
                grid_power=grid_power,
                shutdown_by_grid=shutdown_by_grid,
                grid_reason=grid_reason,
            )

            if shutdown_by_grid:
                emergency_grid_import_shutdown(grid_power, grid_reason)
                time.sleep(POLL_SECONDS)
                continue

            if battery_too_low(snapshot):
                turn_all_off("Battery below minimum threshold")
                time.sleep(POLL_SECONDS)
                continue

            if battery_is_discharging(snapshot):
                turn_all_off("Battery is really discharging, miners will be switched off")
                time.sleep(POLL_SECONDS)
                continue

            for plug in PLUGS:
                state = plug_state[plug["ip"]]

                if state.get("fault"):
                    continue

                should_on = state.get("last_decision_target", False)
                reason = state.get("last_decision", "")
                switch_plug(plug, should_on, reason)

            time.sleep(POLL_SECONDS)

        except KeyboardInterrupt:
            log("Stopped by user.")
            break

        except Exception as e:
            log(f"ERROR: {e}")
            time.sleep(POLL_SECONDS)


# ==========================================================
# ARGUMENTS / START
# ==========================================================

def parse_args():
    parser = argparse.ArgumentParser(
        description="Hyper 2000 + Shelly Plug S surplus controller"
    )

    parser.add_argument(
        "--setup",
        action="store_true",
        help="Run interactive setup and rewrite config.json",
    )

    parser.add_argument(
        "--show-config",
        action="store_true",
        help="Show current config.json",
    )

    parser.add_argument(
        "--add-plug",
        action="store_true",
        help="Interactively add another Shelly Plug S",
    )

    parser.add_argument(
        "--remove-plug",
        help='Remove plug by name, e.g. --remove-plug "Bitaxe Farm"',
    )

    parser.add_argument(
        "--reset-fault",
        help='Reset safety fault for one plug, e.g. --reset-fault "Bitaxe Farm"',
    )

    parser.add_argument(
        "--reset-all-faults",
        action="store_true",
        help="Reset all stored safety faults",
    )

    parser.add_argument(
        "--list-faults",
        action="store_true",
        help="Show stored safety faults",
    )

    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()

    if args.setup:
        new_config = interactive_setup()
        save_config(new_config)
        print("")
        print("config.json has been rewritten.")
        sys.exit(0)

    if args.show_config:
        show_config()
        sys.exit(0)

    if args.add_plug:
        add_plug_interactive()
        sys.exit(0)

    if args.remove_plug:
        remove_plug_by_name(args.remove_plug)
        sys.exit(0)

    if args.list_faults:
        print_faults()
        sys.exit(0)

    if args.reset_all_faults:
        reset_all_faults()
        sys.exit(0)

    if args.reset_fault:
        reset_fault_by_name(args.reset_fault)
        sys.exit(0)

    config = load_config()
    apply_config(config)

    log("Starting Hyper 2000 + Shelly Plug S surplus controller")
    mqtt_client = start_mqtt()
    control_loop()