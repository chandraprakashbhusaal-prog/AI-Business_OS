import tempfile
import unittest
from pathlib import Path

from PIL import Image

import sys

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "AI_ML_LAB"))

from poster_generator.generator import generate_poster_content
from poster_generator.layouts import ASPECT_RATIOS, LAYOUTS
from poster_generator.renderer import PosterRenderer


class PosterGeneratorTests(unittest.TestCase):
    def test_missing_optional_poster_information_is_not_invented(self):
        poster = generate_poster_content(
            category="hiring",
            description="Hiring a Python intern",
            company_name="",
            location="",
            contact="",
        )
        self.assertEqual(poster["company_name"], "")
        self.assertEqual(poster["location"], "")
        self.assertEqual(poster["contact"], "")

    def test_all_layouts_and_supported_sizes_render(self):
        poster = {
            "headline": "A long professional headline that wraps cleanly",
            "subtitle": "Clear campaign subtitle",
            "description": "A practical description that should remain inside the poster frame.",
            "company_name": "Test Company",
            "location": "Kathmandu",
            "contact": "hello@example.test",
            "call_to_action": "Learn more",
            "highlights": ["Fast", "Reliable", "Professional"],
            "suggested_colors": ["#102A43", "#2F80ED", "#F5A623"],
        }
        with tempfile.TemporaryDirectory() as temp:
            output_dir = Path(temp)
            renderer = PosterRenderer(output_dir / "assets")
            for layout in LAYOUTS:
                for aspect, (width, height) in ASPECT_RATIOS.items():
                    output = renderer.render(
                        output_dir / f"{layout}-{aspect}.png",
                        poster,
                        layout=layout,
                        aspect=aspect,
                        export_format="png",
                    )
                    with Image.open(output) as image:
                        self.assertEqual(image.size, (width, height))


if __name__ == "__main__":
    unittest.main()
