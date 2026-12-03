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
            patch("app.OUTPUT_DIR", output),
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

    def test_pdf_download_uses_short_student_id_and_scanner_marker(self):
        student_id = database.add_student(
            "Ada Lovelace",
            student_token="ada-token"
        )

        response = self.client.get("/cards.pdf")

        try:
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.mimetype, "application/pdf")
            self.assertTrue(response.data.startswith(b"%PDF-1.4"))
        finally:
            response.close()

        qr_path = qr_generator.QR_DIR / f"student_{student_id:04d}.png"
        card_path = qr_generator.CARD_DIR / f"student_{student_id:04d}.png"
        self.assertTrue(qr_path.is_file())
        self.assertTrue(card_path.is_file())

        qr_image = cv2.imread(str(qr_path))
        payload, _, _ = cv2.QRCodeDetector().detectAndDecode(qr_image)
        self.assertEqual(payload, f"S{student_id:03d}")
        expected_qr_side = round(
            round(15 / 2.54 * qr_generator.PDF_DPI)
            * qr_generator.QR_SIZE
            / qr_generator.CARD_WIDTH
        )
        self.assertEqual(qr_image.shape[:2], (expected_qr_side, expected_qr_side))

        with Image.open(card_path) as card:
            expected_side = round(15 / 2.54 * qr_generator.PDF_DPI)
            self.assertEqual(card.size, (expected_side, expected_side))
            self.assertAlmostEqual(card.info["dpi"][0], qr_generator.PDF_DPI, places=1)
            scale = card.width / qr_generator.CARD_WIDTH
            marker_size = round(qr_generator.ORIENTATION_MARKER_SIZE * scale)
            marker_x = (card.width - marker_size) // 2
            marker_y = (
                round(qr_generator.QR_TOP * scale)
                - marker_size
                - round(qr_generator.ORIENTATION_MARKER_GAP * scale)
            )
            marker_center = (
                marker_x + marker_size // 2,
                marker_y + marker_size // 2
            )
            self.assertEqual(card.getpixel(marker_center), (255, 0, 0))

        marker_radius = qr_generator.ORIENTATION_MARKER_SIZE / 2
        self.assertGreaterEqual(marker_radius, MarkerDetector().min_radius)
        if MarkerDetector().max_radius is not None:
            self.assertLessEqual(marker_radius, MarkerDetector().max_radius)

        qr_center_y = qr_generator.QR_TOP + qr_generator.QR_SIZE / 2
        marker_center_y = marker_y + qr_generator.ORIENTATION_MARKER_SIZE / 2
        marker_distance = qr_center_y - marker_center_y
        self.assertLessEqual(
            marker_distance,
            max(
                MultiCardScanner().max_marker_distance,
                qr_generator.QR_SIZE * 0.75
            )
        )

    def test_pdf_places_each_card_on_its_own_15_cm_page_by_default(self):
        for index in range(5):
            database.add_student(
                f"Student {index + 1}",
                student_token=f"token-{index + 1}"
            )

        pdf_path = qr_generator.QRGenerator().generate_pdf(
            database.get_students()
        )
        with pdf_path.open("rb") as pdf_file:
            pdf_data = pdf_file.read()
        page_count = len(re.findall(rb"/Type\s*/Page\b", pdf_data))
        media_box = re.search(
            rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)\s*\]",
            pdf_data
        )

        self.assertEqual(page_count, 5)
        self.assertIsNotNone(media_box)
        dimensions = [float(value) for value in media_box.groups()]
        expected_side = 15 / 2.54 * 72
        self.assertAlmostEqual(dimensions[0], expected_side, places=3)
        self.assertAlmostEqual(dimensions[1], expected_side, places=3)

    def test_pdf_download_requires_registered_students(self):
        response = self.client.get("/cards.pdf")

        self.assertEqual(response.status_code, 404)
        self.assertTrue(response.is_json)
        self.assertIn("error", response.json)

    def test_configurable_card_sizes_create_square_single_card_pages(self):
        student_id = database.add_student(
            "Ada Lovelace",
            student_token="ada-token"
        )
        student = database.get_students()[0]

        for size_cm in (8, 10, 12, 15):
            pdf_path = qr_generator.QRGenerator().generate_pdf(
                [student],
                pdf_path=Path(self.temporary_directory.name) / f"{size_cm}.pdf",
                size_cm=size_cm
            )
            with pdf_path.open("rb") as pdf_file:
                data = pdf_file.read()
            xref_offset = int(re.search(rb"startxref\n(\d+)", data).group(1))
            xref_lines = data[xref_offset:].splitlines()
            object_count = int(xref_lines[1].split()[1])
            self.assertEqual(xref_lines[0], b"xref")
            for object_id in range(1, object_count):
                object_offset = int(xref_lines[object_id + 2][:10])
                self.assertTrue(
                    data[object_offset:].startswith(
                        f"{object_id} 0 obj\n".encode("ascii")
                    )
                )
            media_box = re.search(
                rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)\s*\]",
                data
            )
            self.assertIsNotNone(media_box)
            page_width, page_height = map(float, media_box.groups())
            self.assertAlmostEqual(page_width, size_cm / 2.54 * 72, places=2)
            self.assertAlmostEqual(page_height, page_width, places=2)
            self.assertEqual(
                len(re.findall(rb"/Type\s*/Page\b", data)),
                1
            )
            qr_image = cv2.imread(
                str(qr_generator.QR_DIR / f"student_{student_id:04d}.png")
            )
            payload, _, _ = cv2.QRCodeDetector().detectAndDecode(qr_image)
            self.assertEqual(payload, f"S{student_id:03d}")

        with self.assertRaises(ValueError):
            qr_generator.QRGenerator().generate_pdf(
                [student],
                pdf_path=Path(self.temporary_directory.name) / "too-large.pdf",
                size_cm=15.1
            )

    def test_class_card_pdf_supports_custom_size_and_single_student(self):
        class_id = database.create_class("Class 10", "A", "2026-27")
        first_id = database.add_student(
            "Ada",
            class_id=class_id,
            student_code="STU001"
        )
        database.add_student(
            "Grace",
            class_id=class_id,
            student_code="STU002"
        )

        response = self.client.get(
            f"/classes/{class_id}/cards.pdf",
            query_string={"size_cm": 15, "student_id": first_id}
        )

        try:
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.data.startswith(b"%PDF-1.4"))
            media_box = re.search(
                rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)\s*\]",
                response.data
            )
            self.assertIsNotNone(media_box)
            page_width, page_height = map(float, media_box.groups())
            expected_side = 15 / 2.54 * 72
            self.assertAlmostEqual(page_width, expected_side, places=3)
            self.assertAlmostEqual(page_height, expected_side, places=3)
            self.assertEqual(
                len(re.findall(rb"/Type\s*/Page\b", response.data)),
                1
            )
        finally:
            response.close()

        outside = self.client.get(
            f"/classes/{class_id}/cards.pdf",
            query_string={"student_id": 999}
        )
        self.assertEqual(outside.status_code, 404)

        invalid_size = self.client.get(
            f"/classes/{class_id}/cards.pdf",
            query_string={"size_cm": 51}
        )
        self.assertEqual(invalid_size.status_code, 400)

    def test_card_generation_handles_dynamic_class_sizes(self):
        class_id = database.create_class("Class 11", "A", "2026-27")
        for index in range(40):
            database.add_student(
                f"Student {index + 1}",
                class_id=class_id,
                student_code=f"STU{index + 1:03d}"
            )

        students = database.get_students(class_id)
        cards = qr_generator.QRGenerator().generate_cards(students)

        self.assertEqual(len(cards), 40)
        self.assertEqual(
            len({card["student_token"] for card in cards}),
            40
        )
        self.assertEqual(
            [card["student_qr_id"] for card in cards],
            [f"S{student_id:03d}" for student_id in range(1, 41)]
        )


if __name__ == "__main__":
    unittest.main()
