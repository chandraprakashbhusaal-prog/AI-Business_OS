"""Tests for optional backend integration with trained classification models."""
import csv
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND.parent / "AI_ML_LAB"))

import ml_task_models  # noqa: E402
from classification.ml_toolkit import train_and_evaluate  # noqa: E402


class BackendModelIntegrationTests(unittest.TestCase):
    def _train(self, model_dir: Path) -> None:
        rows = []
        templates = {
            "product": ["new laptop with fast delivery", "shop the latest monitor", "compare desk models"],
            "service": ["book our design team", "specialists help with setup", "schedule a consultation"],
            "promotion": ["save 15 percent this week", "limited time offer", "get free shipping when you order"],
            "hiring": ["we are hiring a developer", "open position: analyst", "our team needs a designer"],
        }
        for label, options in templates.items():
            for index in range(12):
                rows.append({
                    "text": f"{options[index % len(options)]} reference-{label}-{index}",
                    "category": label,
                })
        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=["text", "category"])
            writer.writeheader()
            writer.writerows(rows)
            data_path = Path(handle.name)
        try:
            train_and_evaluate("content_category", data_path, model_dir)
        finally:
            data_path.unlink(missing_ok=True)

    def test_payload_is_explicit_when_no_model_exists(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            with patch.object(ml_task_models, "MODELS_DIR", Path(temporary_directory)), \
                 patch.object(ml_task_models, "_cache", {}):
                payload = ml_task_models.classification_payload(
                    "content_category", ["new laptop with fast delivery"], ["text"]
                )
        self.assertFalse(payload["available"])
        self.assertEqual(payload["source"], "fallback")
        self.assertEqual(payload["predictions"], [])

    def test_trained_model_is_used_when_available(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            model_dir = Path(temporary_directory) / "models"
            self._train(model_dir)
            with patch.object(ml_task_models, "MODELS_DIR", model_dir), \
                 patch.object(ml_task_models, "_cache", {}):
                payload = ml_task_models.classification_payload(
                    "content_category", ["new laptop with fast delivery"], ["text"]
                )
                self.assertTrue(payload["available"])
                self.assertEqual(payload["source"], "trained_model")
                self.assertEqual(payload["predictions"][0]["label"], "product")
                self.assertGreaterEqual(payload["predictions"][0]["confidence"], 0.0)


if __name__ == "__main__":
    unittest.main()