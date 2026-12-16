"""Tests for the reproducible classification toolkit (synthetic harness data)."""
import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "AI_ML_LAB"))

from classification.ml_toolkit import (  # noqa: E402
    TASKS,
    load_labeled_data,
    train_and_evaluate,
)


class ClassificationToolkitTests(unittest.TestCase):
    def _write_dataset(self, path: Path, rows: list[dict[str, str]]) -> None:
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=["text", "category"])
            writer.writeheader()
            writer.writerows(rows)

    def test_trains_and_saves_versioned_model_with_baseline(self):
        rows = []
        templates = {
            "product": ["new {item} with fast delivery", "shop the latest {item}", "compare {item} models"],
            "service": ["book our {service} team", "our specialists help with {task}", "schedule a consultation"],
            "promotion": ["save {percent} on {item} this week", "limited-time offer", "get {bonus} when you order"],
            "hiring": ["we are hiring a {role}", "open position: {role}", "our team needs a {role}"],
        }
        items = ["laptop", "desk", "lamp", "monitor"]
        services = ["design", "support", "training"]
        tasks = ["setup", "repair", "planning"]
        roles = ["Developer", "Designer", "Analyst"]
        index = 0
        for label in templates:
            for _ in range(12):
                index += 1
                if label == "product":
                    text = templates[label][index % 3].format(item=items[index % 4], percent="15", bonus="free shipping")
                elif label == "service":
                    text = templates[label][index % 3].format(service=services[index % 3], task=tasks[index % 3])
                elif label == "promotion":
                    text = templates[label][index % 3].format(item=items[index % 4], percent="15", bonus="free shipping")
                else:
                    text = templates[label][index % 3].format(role=roles[index % 3])
                rows.append({"text": f"{text} reference-{index}", "category": label})

        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            data_path = root / "content.csv"
            model_dir = root / "models"
            self._write_dataset(data_path, rows)
            metrics = train_and_evaluate("content_category", data_path, model_dir)

            self.assertEqual(metrics["dataset"]["rows_before_split"], len(rows))
            self.assertEqual(len(metrics["dataset"]["classes"]), 4)
            self.assertIn("test", metrics)
            self.assertIn("baseline", metrics)
            self.assertEqual(len(metrics["test"]["confusion_matrix"]), 4)
            model_path = Path(metrics["model_path"])
            metadata_path = Path(metrics["metadata_path"])
            self.assertTrue(model_path.exists())
            self.assertTrue(metadata_path.exists())
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            self.assertEqual(metadata["dataset"]["sha256"], __import__("hashlib").sha256(data_path.read_bytes()).hexdigest())
            self.assertIn("trained_at", metadata)

    def test_rejects_data_with_too_few_examples_per_class(self):
        rows = [
            {"text": "alpha product one", "category": "product"},
            {"text": "beta product two", "category": "product"},
            {"text": "gamma service one", "category": "service"},
            {"text": "delta service two", "category": "service"},
        ]
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            data_path = root / "small.csv"
            model_dir = root / "models"
            self._write_dataset(data_path, rows)
            with self.assertRaises(ValueError):
                train_and_evaluate("content_category", data_path, model_dir)
            self.assertFalse(list(model_dir.glob("*.joblib")))

    def test_task_contracts_are_declared(self):
        self.assertEqual(set(TASKS), {
            "content_category",
            "comment_classification",
            "security_event_classification",
            "candidate_matching",
        })


if __name__ == "__main__":
    unittest.main()