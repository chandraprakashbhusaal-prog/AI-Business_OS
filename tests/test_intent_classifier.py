"""Contract checks around the existing fitted intent model."""
from pathlib import Path
import sys
import unittest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))
import app as app_module  # noqa: E402


class IntentClassifierTests(unittest.TestCase):
    def test_supported_request_returns_known_label_and_bounded_score(self):
        intent, score = app_module.classify_command(
            "Write a Facebook post announcing our new product"
        )
        self.assertIn(intent, app_module.label_to_index)
        self.assertGreaterEqual(score, 0)
        self.assertLessEqual(score, 100)

    def test_out_of_vocabulary_request_is_unknown(self):
        intent, score = app_module.classify_command(
            "qxzv plorm blivv trask wumpf"
        )
        self.assertEqual(intent, "UNKNOWN")
        self.assertEqual(score, 0)


if __name__ == "__main__":
    unittest.main()
