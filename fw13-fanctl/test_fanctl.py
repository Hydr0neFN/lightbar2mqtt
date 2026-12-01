import tempfile
import unittest
from pathlib import Path

import fanctl


def sensor(root, index, name, value, label=None):
    dev = root / ("hwmon%d" % index)
    dev.mkdir()
    (dev / "name").write_text(name + "\n")
    (dev / "temp1_input").write_text(value)
    if label:
        (dev / "temp1_label").write_text(label + "\n")


class Temps(unittest.TestCase):
    def test_reads_cpu_and_hottest_dimm(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            sensor(root, 0, "k10temp", "61000", "Tctl")
            sensor(root, 1, "spd5118", "41000")
            sensor(root, 2, "spd5118", "47500")
            self.assertEqual(fanctl.read_temps(root), (61.0, 47.5))

    def test_unreadable_dimm_is_unknown(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            sensor(root, 0, "spd5118", "41000")
            sensor(root, 1, "spd5118", "")
            self.assertEqual(fanctl.read_temps(root), (None, None))


class Curve(unittest.TestCase):
    def test_limits(self):
        self.assertEqual(fanctl.target_duty(30, 30), 30)
        self.assertEqual(fanctl.target_duty(85, 30), 100)
        self.assertEqual(fanctl.target_duty(30, 70), 100)
        self.assertEqual(fanctl.target_duty(67.5, 30), 65)

    def test_missing_sensor_is_full_speed(self):
        self.assertEqual(fanctl.target_duty(None, 30), 100)
        self.assertEqual(fanctl.target_duty(30, None), 100)

    def test_ramp(self):
        self.assertEqual(fanctl.next_duty(40, 90), 90)
        self.assertEqual(fanctl.next_duty(90, 40), 87)
        self.assertEqual(fanctl.next_duty(41, 40), 40)


class HomeAssistant(unittest.TestCase):
    def test_discovery_and_report(self):
        import json
        messages = fanctl.discovery_messages("lightbar2mqtt/x", 1)
        topics = [t for t, _ in messages]
        self.assertIn("homeassistant/sensor/fw13_ext_fans/fan1_percent/config", topics)
        self.assertIn("homeassistant/binary_sensor/fw13_ext_fans/fan1_stalled/config", topics)
        self.assertEqual(len(topics), len(set(topics)))
        for _, payload in messages:
            cfg = json.loads(payload)
            self.assertEqual(cfg["stat_t"], "lightbar2mqtt/x/fan/report")
        data = {"duty": 40, "cpu_c": 55.0, "dimm_c": None, "esp_online": True, "calibrating": False,
                "fans": [{"rpm": 900, "percent": 45, "stalled": False}]}
        out = json.loads(fanctl.report_payload(data))
        self.assertEqual((out["fan1_percent"], out["dimm_c"], out["fan1_stalled"]), (45, None, False))


class FanState(unittest.TestCase):
    def test_percent_after_calibration(self):
        fans = fanctl.Fans()
        fans.on_state({"duty": 100, "rpm1": 2000, "rpm2": 1500}, 0)
        fans.on_state({"duty": 50, "rpm1": 1000, "rpm2": 900}, 30)
        self.assertEqual([f["percent"] for f in fans.report(30)], [50, 60])

    def test_single_tach(self):
        fans = fanctl.Fans(1)
        fans.on_state({"duty": 100, "rpm1": 2000, "rpm2": 0}, 0)
        fans.on_state({"duty": 50, "rpm1": 1000, "rpm2": 0}, 30)
        report = fans.report(30)
        self.assertEqual(len(report), 1)
        self.assertEqual(report[0]["percent"], 50)
        self.assertFalse(report[0]["stalled"])

    def test_stall_and_offline(self):
        fans = fanctl.Fans()
        fans.on_state({"duty": 50, "rpm1": 0, "rpm2": 900}, 0)
        fans.on_state({"duty": 50, "rpm1": 0, "rpm2": 900}, 20)
        self.assertEqual([f["stalled"] for f in fans.report(20)], [True, False])
        self.assertFalse(fans.online(60))
        self.assertIsNone(fans.report(60)[1]["rpm"])

    def test_status_text(self):
        data = {"time": 100, "esp_online": True, "duty": 40, "cpu_c": 55.0, "dimm_c": None,
                "calibrating": False, "fans": [{"rpm": 900, "percent": 45, "stalled": False}]}
        self.assertIn("45 %", fanctl.format_status(data, 101))
        self.assertIn("not running", fanctl.format_status(data, 200))


if __name__ == "__main__":
    unittest.main()
