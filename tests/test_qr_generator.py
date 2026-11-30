import re
import tempfile
import unittest
from pathlib import Path

import cv2
from PIL import Image
from unittest.mock import patch

import app as app_module
import database
import qr_generator
from scanner.marker_detector import MarkerDetector
from scanner.multi_card_scanner import MultiCardScanner


class QRGeneratorTests(unittest.TestCase):

    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        output = Path(self.temporary_directory.name) / "output"
        output.mkdir(parents=True)
        self.patches = [
            patch("database.DATABASE_PATH", output / "test.db"),
            patch("qr_generator.OUTPUT_DIR", output),
            patch("qr_generator.QR_DIR", output / "qr_codes"),
            patch("qr_generator.CARD_DIR", output / "cards"),
            patch("qr_generator.MANIFEST_PATH", output / "qr_manifest.json"),
            patch("qr_generator.PDF_PATH", output / "student_qr_cards.pdf")
        ]
        for patcher in self.patches:
            patcher.start()

        database.init_db()
        app_module.app.config.update(TESTING=True)
        self.client = app_module.app.test_client()

    def tearDown(self):
        for patcher in reversed(self.patches):
            patcher.stop()
        self.temporary_directory.cleanup()

    def test_pdf_download_uses_student_token_and_scanner_marker(self):
        student_id = database.add_student(
            "Ada Lovelace",
            student_token="ada-token"
        )

        response = self.client.get("/cards.pdf")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "application/pdf")
        self.assertTrue(response.data.startswith(b"%PDF"))
        response.close()

        qr_path = qr_generator.QR_DIR / f"student_{student_id:04d}.png"
        card_path = qr_generator.CARD_DIR / f"student_{student_id:04d}.png"
        self.assertTrue(qr_path.is_file())
        self.assertTrue(card_path.is_file())

        qr_image = cv2.imread(str(qr_path))
        payload, _, _ = cv2.QRCodeDetector().detectAndDecode(qr_image)
        self.assertEqual(payload, "ROTQR:ada-token")

        with Image.open(card_path) as card:
            marker_x = (qr_generator.CARD_WIDTH - qr_generator.ORIENTATION_MARKER_SIZE) // 2
            marker_y = (
                qr_generator.QR_TOP
                - qr_generator.ORIENTATION_MARKER_SIZE
                - qr_generator.ORIENTATION_MARKER_GAP
            )
            marker_center = (
                marker_x + qr_generator.ORIENTATION_MARKER_SIZE // 2,
                marker_y + qr_generator.ORIENTATION_MARKER_SIZE // 2
            )
            self.assertEqual(card.getpixel(marker_center), (255, 0, 0))

        marker_radius = qr_generator.ORIENTATION_MARKER_SIZE / 2
        self.assertGreaterEqual(marker_radius, MarkerDetector().min_radius)
        self.assertLessEqual(marker_radius, MarkerDetector().max_radius)

        qr_center_y = qr_generator.QR_TOP + qr_generator.QR_SIZE / 2
        marker_center_y = marker_y + qr_generator.ORIENTATION_MARKER_SIZE / 2
        marker_distance = qr_center_y - marker_center_y
        self.assertLessEqual(
            marker_distance,
            MultiCardScanner().max_marker_distance
        )

    def test_pdf_places_five_cards_on_two_a4_pages(self):
        for index in range(5):
            database.add_student(
                f"Student {index + 1}",
                student_token=f"token-{index + 1}"
            )

        pdf_path = qr_generator.QRGenerator().generate_pdf(
            database.get_students()
        )
        pdf_data = pdf_path.read_bytes()
        page_count = len(re.findall(rb"/Type\s*/Page\b", pdf_data))
        media_box = re.search(rb"/MediaBox\s*\[([^]]+)\]", pdf_data)

        self.assertEqual(page_count, 2)
        self.assertIsNotNone(media_box)
        dimensions = [float(value) for value in media_box.group(1).split()[2:]]
        self.assertAlmostEqual(dimensions[0], 595.2)
        self.assertAlmostEqual(dimensions[1], 841.92)

    def test_pdf_download_requires_registered_students(self):
        response = self.client.get("/cards.pdf")

        self.assertEqual(response.status_code, 404)
        self.assertTrue(response.is_json)
        self.assertIn("error", response.json)


if __name__ == "__main__":
    unittest.main()
