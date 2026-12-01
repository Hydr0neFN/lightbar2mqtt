#!/usr/bin/env python3
"""Drive the FW13 external fans (wired to the lightbar ESP32-C3) over MQTT.

  fanctl.py run      control loop: CPU and DIMM temperature -> fan duty
  fanctl.py status   print fan speed in percent, RPM and temperatures

Configuration comes from the environment, see fanctl.env.example.
"""
import json
import os
import signal
import sys
import threading
import time
from pathlib import Path

HWMON = Path("/sys/class/hwmon")
CPU_CURVE = (50.0, 85.0)   # degrees C: MIN_DUTY at the first value, 100 % at the second
DIMM_CURVE = (45.0, 70.0)  # full speed well below the 83 C dimmguard limit
MIN_DUTY = 30
PERIOD_S = 5               # the ESP goes to 100 % after 30 s without a command
DOWN_STEP = 3              # max duty decrease per period; increases apply at once
CALIBRATE_S = 20           # at start: run at 100 % to learn each fan's top RPM
STALE_S = 15
STALL_S = 15
STATUS = Path(os.environ.get("FANCTL_STATUS", "/run/fanctl/status.json"))


def _read_c(path):
    try:
        return int(path.read_text()) / 1000.0
    except (OSError, ValueError):
        return None


def read_temps(root=HWMON):
    """Return (cpu_c, hottest_dimm_c); a value is None when it cannot be read."""
    cpu, dimms = None, []
    for dev in sorted(root.glob("hwmon*")):
        try:
            name = (dev / "name").read_text().strip()
        except OSError:
            continue
        if name == "k10temp":
            for label in dev.glob("temp*_label"):
                if label.read_text().strip() == "Tctl":
                    cpu = _read_c(dev / label.name.replace("_label", "_input"))
        elif name == "spd5118":
            dimms.append(_read_c(dev / "temp1_input"))
    # One unreadable DIMM sensor hides the maximum, so report the DIMMs as unknown.
    dimm = max(dimms) if dimms and None not in dimms else None
    return cpu, dimm


def curve(temp, points):
    if temp is None:
        return 100
    low, high = points
    if temp <= low:
        return MIN_DUTY
    if temp >= high:
        return 100
    return round(MIN_DUTY + (100 - MIN_DUTY) * (temp - low) / (high - low))


def target_duty(cpu, dimm):
    return max(curve(cpu, CPU_CURVE), curve(dimm, DIMM_CURVE))


def next_duty(previous, target):
    if previous is None or target >= previous:
        return target
    return max(target, previous - DOWN_STEP)


class Fans:
    """State reported by the ESP. Percent is RPM relative to the RPM seen at 100 % duty."""

    def __init__(self, count=2):
        self.count = count  # tach wires that reach the ESP (a fan splitter passes one)
        self.first = None
        self.last = None
        self.state = {}
        self.max_rpm = [0] * count
        self.zero_since = [None] * count

    def on_state(self, state, now):
        rpm = [int(state["rpm%d" % (i + 1)]) for i in range(self.count)]
        duty = int(state["duty"])
        if self.first is None:
            self.first = now
        self.last, self.state = now, state
        for i, value in enumerate(rpm):
            if duty == 100:
                self.max_rpm[i] = max(self.max_rpm[i], value)
            if value > 0 or duty == 0:
                self.zero_since[i] = None
            elif self.zero_since[i] is None:
                self.zero_since[i] = now

    def online(self, now):
        return self.last is not None and now - self.last <= STALE_S

    def calibrating(self, now):
        return self.first is None or now - self.first < CALIBRATE_S

    def report(self, now):
        fans = []
        for i in range(self.count):
            rpm = self.state.get("rpm%d" % (i + 1)) if self.online(now) else None
            percent = None
            if rpm is not None and self.max_rpm[i] and not self.calibrating(now):
                percent = min(100, round(100 * rpm / self.max_rpm[i]))
            stalled = (self.online(now) and self.zero_since[i] is not None
                       and now - self.zero_since[i] >= STALL_S)
            fans.append({"rpm": rpm, "percent": percent, "stalled": stalled})
        return fans


def write_status(data):
    tmp = STATUS.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    os.replace(tmp, STATUS)


DEVICE_ID = "fw13_ext_fans"


def report_payload(data):
    """One flat JSON message for Home Assistant, built from the status dict."""
    out = {"duty": data["duty"], "cpu_c": data["cpu_c"], "dimm_c": data["dimm_c"],
           "esp_online": data["esp_online"], "calibrating": data["calibrating"]}
    for i, fan in enumerate(data["fans"], 1):
        out["fan%d_rpm" % i] = fan["rpm"]
        out["fan%d_percent" % i] = fan["percent"]
        out["fan%d_stalled" % i] = fan["stalled"]
    return json.dumps(out)


def discovery_messages(topic, tachs):
    """(config topic, payload) pairs: Home Assistant entities fed by <topic>/fan/report."""
    device = {"ids": DEVICE_ID, "name": "FW13 External Fans", "mf": "DarkFlash", "mdl": "S101 x2"}
    base = {"avty_t": topic + "/fan/fanctl_status", "stat_t": topic + "/fan/report", "dev": device}

    def entity(kind, key, name, **extra):
        cfg = dict(base, name=name, uniq_id="%s_%s" % (DEVICE_ID, key), **extra)
        if kind == "sensor":
            cfg["val_tpl"] = "{{ value_json.%s }}" % key
        else:
            cfg["val_tpl"] = "{{ value_json.%s }}" % key
            cfg.update(pl_on="True", pl_off="False")
        return ("homeassistant/%s/%s/%s/config" % (kind, DEVICE_ID, key), json.dumps(cfg))

    messages = []
    for i in range(1, tachs + 1):
        messages.append(entity("sensor", "fan%d_percent" % i, "Fan %d speed" % i, unit_of_meas="%",
                               icon="mdi:fan", stat_cla="measurement"))
        messages.append(entity("sensor", "fan%d_rpm" % i, "Fan %d rpm" % i, unit_of_meas="rpm",
                               icon="mdi:fan", stat_cla="measurement", ent_cat="diagnostic"))
        messages.append(entity("binary_sensor", "fan%d_stalled" % i, "Fan %d stalled" % i,
                               dev_cla="problem"))
    messages.append(entity("sensor", "duty", "Fan duty", unit_of_meas="%", icon="mdi:fan-speed-2",
                           stat_cla="measurement"))
    messages.append(entity("sensor", "cpu_c", "FW13 CPU temperature", dev_cla="temperature",
                           unit_of_meas="\u00b0C", stat_cla="measurement"))
    messages.append(entity("sensor", "dimm_c", "FW13 DIMM temperature", dev_cla="temperature",
                           unit_of_meas="\u00b0C", stat_cla="measurement"))
    return messages


def run():
    import paho.mqtt.client as mqtt

    topic = os.environ["FAN_TOPIC"].rstrip("/")
    fans = Fans(int(os.environ.get("FAN_TACHS", "1")))
    lock, stop = threading.Lock(), threading.Event()

    def on_connect(client, *_):
        client.subscribe(topic + "/fan/state")
        for config_topic, payload in discovery_messages(topic, fans.count):
            client.publish(config_topic, payload, qos=1, retain=True)
        client.publish(topic + "/fan/fanctl_status", "online", qos=1, retain=True)

    def on_message(_client, _userdata, message):
        try:
            with lock:
                fans.on_state(json.loads(message.payload), time.monotonic())
        except (ValueError, KeyError, TypeError):
            print("bad state payload: %r" % message.payload[:100], flush=True)

    try:
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    except AttributeError:  # paho-mqtt 1.x
        client = mqtt.Client()
    if os.environ.get("MQTT_USER"):
        client.username_pw_set(os.environ["MQTT_USER"], os.environ.get("MQTT_PASSWORD"))
    client.will_set(topic + "/fan/fanctl_status", "offline", qos=1, retain=True)
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect_async(os.environ["MQTT_HOST"], int(os.environ.get("MQTT_PORT", "1883")))
    client.loop_start()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())

    duty = None
    while not stop.is_set():
        cpu, dimm = read_temps()
        now = time.monotonic()
        with lock:
            calibrating = fans.calibrating(now)
        duty = next_duty(duty, 100 if calibrating else target_duty(cpu, dimm))
        if client.is_connected():
            client.publish(topic + "/fan/set", str(duty), qos=0, retain=False)
        with lock:
            now = time.monotonic()
            data = {"time": time.time(), "cpu_c": cpu, "dimm_c": dimm, "duty": duty,
                    "esp_online": fans.online(now), "calibrating": calibrating,
                    "failsafe": fans.state.get("failsafe"), "fans": fans.report(now)}
        write_status(data)
        if client.is_connected():
            client.publish(topic + "/fan/report", report_payload(data), qos=0, retain=False)
        stop.wait(PERIOD_S)

    if client.is_connected():  # leave the fans at full speed
        client.publish(topic + "/fan/fanctl_status", "offline", qos=1, retain=True)
        client.publish(topic + "/fan/set", "100", qos=0, retain=False).wait_for_publish(2)
    client.disconnect()
    client.loop_stop()


def format_status(data, now):
    if now - data["time"] > STALE_S:
        return "fanctl is not running (status is %d s old)" % (now - data["time"])
    lines = []
    if not data["esp_online"]:
        lines.append("ESP offline: no fan report")
    for i, fan in enumerate(data["fans"], 1):
        percent = "--" if fan["percent"] is None else "%d" % fan["percent"]
        rpm = "--" if fan["rpm"] is None else "%d" % fan["rpm"]
        lines.append("FAN%d  %3s %%  %5s rpm%s" % (i, percent, rpm, "  STALLED" if fan["stalled"] else ""))
    temp = lambda v: "--" if v is None else "%.1f C" % v
    lines.append("duty %d %%  CPU %s  DIMM %s%s" % (
        data["duty"], temp(data["cpu_c"]), temp(data["dimm_c"]),
        "  (calibrating)" if data["calibrating"] else ""))
    return "\n".join(lines)


def main(argv):
    if argv[1:] == ["run"]:
        run()
    elif argv[1:] == ["status"]:
        try:
            data = json.loads(STATUS.read_text())
        except (OSError, ValueError):
            print("fanctl is not running (no status file %s)" % STATUS)
            return 1
        print(format_status(data, time.time()))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
