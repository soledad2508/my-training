import unittest

from sync import IntervalsSync


class LapDataTests(unittest.TestCase):
    def test_lap_type_detection(self):
        self.assertTrue(IntervalsSync._is_lap_interval({"type": "LAP"}))
        self.assertTrue(IntervalsSync._is_lap_interval({"type": "AUTO_LAP"}))
        self.assertTrue(IntervalsSync._is_lap_interval({"type": "MANUAL-LAP"}))
        self.assertFalse(IntervalsSync._is_lap_interval({"type": "WORK"}))
        self.assertFalse(IntervalsSync._is_lap_interval({"type": "REST"}))

    def test_split_metrics_are_normalized(self):
        raw = {
            "type": "LAP",
            "start_index": 0,
            "end_index": 599,
            "start_time": 0,
            "end_time": 300,
            "distance": 1000,
            "elapsed_time": 300,
            "moving_time": 298,
            "average_speed": 3.3333333,
            "average_heartrate": 155,
            "min_heartrate": 130,
            "max_heartrate": 166,
            "average_cadence": 88,
            "average_watts": 220,
            "weighted_average_watts": 225,
            "max_watts": 310,
            "total_elevation_gain": 4.5,
            "average_gradient": 0.0125,
        }
        got = IntervalsSync._format_interval_segment(raw)
        self.assertEqual(got["distance_m"], 1000)
        self.assertEqual(got["duration_secs"], 300)
        self.assertEqual(got["avg_hr"], 155)
        self.assertEqual(got["avg_cadence"], 88)
        self.assertEqual(got["avg_power"], 220)
        self.assertEqual(got["avg_speed_kmh"], 12.0)
        self.assertEqual(got["avg_pace_sec_per_km"], 300.0)
        self.assertEqual(got["avg_gradient_pct"], 1.25)
        self.assertEqual(got["min_hr"], 130)
        self.assertEqual(got["max_hr"], 166)


if __name__ == "__main__":
    unittest.main()
