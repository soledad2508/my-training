import gzip
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

from sync import IntervalsSync


class LapDataTests(unittest.TestCase):
    def test_lap_type_detection(self):
        self.assertTrue(IntervalsSync._is_lap_interval({"type": "LAP"}))
        self.assertTrue(IntervalsSync._is_lap_interval({"type": "AUTO_LAP"}))
        self.assertTrue(IntervalsSync._is_lap_interval({"type": "MANUAL-LAP"}))
        self.assertFalse(IntervalsSync._is_lap_interval({"type": "WORK"}))
        self.assertFalse(IntervalsSync._is_lap_interval({"type": "REST"}))

    @patch("sync.requests.get")
    def test_fetch_activity_intervals_reads_icu_laps(self, mock_get):
        raw_lap = {"start_index": 0, "end_index": 60, "name": "Device Lap 1"}
        response = Mock()
        response.json.return_value = {
            "icu_intervals": [{"type": "WORK"}],
            "icu_laps": [raw_lap],
        }
        mock_get.return_value = response

        sync = IntervalsSync.__new__(IntervalsSync)
        sync.intervals_auth = "test-auth"
        got = sync._fetch_activity_intervals("i123456")

        self.assertEqual(got["intervals"], [{"type": "WORK"}])
        self.assertEqual(got["laps"], [raw_lap])

    def test_parse_fit_lap_messages_reads_gzip_fit_lap_records(self):
        lap_frame = SimpleNamespace(
            frame_type=4,
            name="lap",
            fields=[
                SimpleNamespace(name="total_distance", value=1000.0),
                SimpleNamespace(name="total_timer_time", value=300.0),
            ],
        )
        other_frame = SimpleNamespace(frame_type=4, name="record", fields=[])
        class FakeFitReader:
            def __init__(self, source):
                self.source = source
            def __enter__(self):
                return iter([other_frame, lap_frame])
            def __exit__(self, exc_type, exc, tb):
                return False

        fake_fitdecode = SimpleNamespace(FitReader=FakeFitReader, FIT_FRAME_DATA=4)
        sync = IntervalsSync.__new__(IntervalsSync)
        with patch.dict("sys.modules", {"fitdecode": fake_fitdecode}):
            got = sync._parse_fit_lap_messages(gzip.compress(b"fake-fit-payload"))

        self.assertEqual(got, [{"total_distance": 1000.0, "total_timer_time": 300.0}])

    def test_format_fit_lap_metrics_preserves_native_summary(self):
        got = IntervalsSync._format_fit_lap_metrics([
            {
                "start_time": datetime(2026, 12, 6, 4, 16, 51, tzinfo=timezone.utc),
                "timestamp": datetime(2026, 12, 6, 4, 16, 51, tzinfo=timezone.utc),
                "total_distance": 1000.0,
                "total_elapsed_time": 300.0,
                "total_timer_time": 298.0,
                "avg_speed": 3.3333333,
                "avg_heart_rate": 155,
                "max_heart_rate": 166,
                "avg_cadence": 88,
                "avg_power": 220,
                "total_ascent": 4,
            }
        ])
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["source"], "original_fit")
        self.assertEqual(got[0]["distance_m"], 1000.0)
        self.assertEqual(got[0]["duration_secs"], 300.0)
        self.assertEqual(got[0]["end_time"], "2026-12-06T04:21:51+00:00")
        self.assertEqual(got[0]["avg_pace_sec_per_km"], 300.0)
        self.assertEqual(got[0]["moving_time_secs"], 298.0)
        self.assertEqual(got[0]["avg_pace_sec_per_km"], 300.0)
        self.assertEqual(got[0]["avg_hr"], 155)
        self.assertEqual(got[0]["avg_power"], 220)
        self.assertEqual(got[0]["elevation_gain_m"], 4)

    @patch.object(IntervalsSync, "_parse_fit_lap_messages", return_value=[{"total_distance": 1000}])
    @patch("sync.requests.get")
    def test_fetch_original_fit_laps_uses_original_file_endpoint(self, mock_get, mock_parse):
        response = Mock()
        response.content = b"fit-payload"
        mock_get.return_value = response

        sync = IntervalsSync.__new__(IntervalsSync)
        sync.intervals_auth = "test-auth"
        got = sync._fetch_original_fit_laps("i123456")

        self.assertEqual(got, [{"total_distance": 1000}])
        self.assertIn("/activity/i123456/file", mock_get.call_args.args[0])
        mock_parse.assert_called_once_with(b"fit-payload")

    def test_original_laps_are_aggregated_from_streams(self):
        laps = [
            {"start_index": 0, "end_index": 2, "name": "Lap 1"},
            {"start_index": 2, "end_index": 4, "name": "Lap 2"},
        ]
        streams = {
            "time": [0, 1, 2, 3, 4],
            "distance": [0, 2, 4, 6, 8],
            "velocity_smooth": [2, 2, 2, 2, 2],
            "heartrate": [100, 110, 120, 130, 140],
            "cadence": [80, 82, 84, 86, 88],
            "watts": [200, 210, 220, 230, 240],
            "altitude": [10, 11, 12, 11, 13],
        }
        got = IntervalsSync.__new__(IntervalsSync)._compute_lap_metrics(laps, streams)
        self.assertEqual(len(got), 2)
        self.assertEqual(got[0]["lap_number"], 1)
        self.assertEqual(got[0]["distance_m"], 4)
        self.assertEqual(got[0]["duration_secs"], 2)
        self.assertEqual(got[0]["avg_pace_sec_per_km"], 500)
        self.assertEqual(got[0]["avg_hr"], 105)
        self.assertEqual(got[1]["avg_hr"], 125)
        # Elevation includes the end-boundary sample for each lap, while
        # HR/cadence/power retain their existing end-exclusive sample window.
        self.assertEqual(got[0]["elevation_gain_m"], 2)
        self.assertEqual(got[1]["elevation_gain_m"], 2)

    def test_lap_boundaries_survive_when_streams_are_missing(self):
        got = IntervalsSync.__new__(IntervalsSync)._compute_lap_metrics(
            [{"start_index": 10, "end_index": 70, "name": "Easy"}], {}
        )
        self.assertEqual(len(got), 1)
        self.assertNotIn("duration_secs", got[0])
        self.assertEqual(got[0]["name"], "Easy")
        self.assertNotIn("avg_hr", got[0])
        self.assertNotIn("distance_m", got[0])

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
