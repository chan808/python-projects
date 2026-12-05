import tempfile
import unittest
from pathlib import Path

from utils.image_downloader import get_image_output_dir


class ImageOutputPathTest(unittest.TestCase):
    def test_untrusted_reference_cannot_escape_image_root(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            desktop = Path(temp_dir) / "Desktop"
            destination = get_image_output_dir(
                "../brand",
                "../../outside/CON",
                desktop_dir=desktop,
            )
            root = (desktop / "Brand_Product_Images").resolve()

            self.assertIn(root, destination.parents)
            self.assertEqual(destination.parent.parent, root)
            self.assertNotIn("..", destination.parts)

    def test_safe_reference_keeps_human_readable_directory_name(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            destination = get_image_output_dir(
                "celine",
                "10L033DPV.38NO",
                desktop_dir=Path(temp_dir),
            )

            self.assertEqual(destination.name, "10L033DPV.38NO")
            self.assertEqual(destination.parent.name, "celine")


if __name__ == "__main__":
    unittest.main()
