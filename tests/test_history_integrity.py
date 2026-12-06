import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from sync import IntervalsSync


class HistoryIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.sync = IntervalsSync.__new__(IntervalsSync)
        self.sync.data_dir = Path(self.temp_dir.name)
        self.sync.debug = False
        self.sync._cached_script_hash = "test-script-hash"

    def tearDown(self):
        self.temp_dir.cleanup()

    def valid_history(self):
        return {
            "generated_at": datetime.now().isoformat(),
            "script_hash": "test-script-hash",
            "daily_90d": [{"total_hours": 1.5, "total_tss": 60, "activity_count": 1}],
            "weekly_180d": [{"total_hours": 8, "total_distance_km": 50, "activity_count": 5}],
            "monthly_1y": [{"total_hours": 30, "total_distance_km": 200, "total_tss": 500,
                            "activity_count": 20, "longest_ride_hours": 3}],
        }

    def test_sanitizer_zeroes_only_invalid_metrics_and_preserves_activity(self):
        activities = [
            {"id": 1, "moving_time": -100, "distance": 5000, "icu_training_load": 75},
            {"id": 2, "moving_time": 3600, "distance": 42959000, "icu_training_load": 80},
            {"id": 3, "moving_time": 7200, "distance": 12000, "icu_training_load": 90},
        ]
        cleaned, report = self.sync._sanitize_history_activities(activities)

        self.assertEqual(len(cleaned), 3)
        self.assertEqual(cleaned[0]["moving_time"], 0)
        self.assertEqual(cleaned[0]["distance"], 5000)
        self.assertEqual(cleaned[0]["icu_training_load"], 75)
        self.assertEqual(cleaned[1]["distance"], 0)
        self.assertEqual(cleaned[2]["moving_time"], 7200)
        self.assertEqual(report["invalid_moving_time"], 1)
        self.assertEqual(report["invalid_distance"], 1)
        self.assertEqual(report["activities_with_invalid_metrics"], 2)
        self.assertEqual(activities[0]["moving_time"], -100, "input records must not be mutated")

    def test_sanitizer_rejects_non_object_activity(self):
        with self.assertRaises(ValueError):
            self.sync._sanitize_history_activities([None])

    def test_validator_rejects_negative_and_non_finite_aggregates(self):
        bad = self.valid_history()
        bad["monthly_1y"][0]["total_hours"] = -286629.14
        with self.assertRaisesRegex(ValueError, "non-negative"):
            self.sync._validate_history_payload(bad)

        bad = self.valid_history()
        bad["weekly_180d"][0]["total_distance_km"] = float("inf")
        with self.assertRaisesRegex(ValueError, "non-negative|non-finite"):
            self.sync._validate_history_payload(bad)

    def test_atomic_save_keeps_previous_file_when_validation_fails(self):
        path = self.sync.data_dir / "history.json"
        path.write_text('{"known_good": true}', encoding="utf-8")
        bad = self.valid_history()
        bad["monthly_1y"] = [{"total_hours": -1}]

        with self.assertRaises(ValueError):
            self.sync._save_history_atomically(bad)

        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"known_good": True})
        self.assertFalse(path.with_name("history.json.tmp").exists())

    def test_stale_history_refreshes_without_midnight_gate(self):
        history = self.valid_history()
        history["generated_at"] = (datetime.now() - timedelta(days=29)).isoformat()
        (self.sync.data_dir / "history.json").write_text(json.dumps(history), encoding="utf-8")

        self.assertTrue(self.sync.should_generate_history())

    def test_retry_cooldown_suppresses_repeated_refresh_attempts(self):
        history = self.valid_history()
        history["generated_at"] = (datetime.now() - timedelta(days=29)).isoformat()
        (self.sync.data_dir / "history.json").write_text(json.dumps(history), encoding="utf-8")
        state = {"last_attempt_at": (datetime.now() - timedelta(hours=1)).isoformat()}
        (self.sync.data_dir / self.sync.HISTORY_REFRESH_STATE_FILE).write_text(json.dumps(state), encoding="utf-8")

        self.assertFalse(self.sync.should_generate_history())


if __name__ == "__main__":
    unittest.main()
