import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import app as app_module
import database
import qr_generator
from services import report_service, response_processor


class ClassroomWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.output = self.root / "output"
        self.output.mkdir()
        self.patches = [
            patch("database.DATABASE_PATH", self.root / "test.db"),
            patch("app.OUTPUT_DIR", self.output),
            patch("services.report_service.OUTPUT_DIR", self.output),
            patch("qr_generator.OUTPUT_DIR", self.output),
            patch("qr_generator.QR_DIR", self.output / "qr_codes"),
            patch("qr_generator.CARD_DIR", self.output / "cards"),
            patch("qr_generator.MANIFEST_PATH", self.output / "qr_manifest.json"),
            patch("qr_generator.PDF_PATH", self.output / "student_qr_cards.pdf")
        ]
        for patcher in self.patches:
            patcher.start()
        database.init_db()
        self.original_scanner = app_module.scanner
        self.original_camera = app_module.camera
        self.original_active_question = app_module.active_question_id
        self.original_scanning = app_module.scanning
        app_module.scanner = None
        app_module.camera = None
        app_module.active_question_id = None
        app_module.scanning = False
        app_module.app.config.update(TESTING=True)
        self.client = app_module.app.test_client()

    def tearDown(self):
        app_module.scanner = self.original_scanner
        app_module.camera = self.original_camera
        app_module.active_question_id = self.original_active_question
        app_module.scanning = self.original_scanning
        for patcher in reversed(self.patches):
            patcher.stop()
        self.temporary_directory.cleanup()

    def create_class(self):
        response = self.client.post("/api/classes", json={
            "class_name": "Class 10",
            "section": "A",
            "academic_year": "2026-27"
        })
        self.assertEqual(response.status_code, 201)
        return response.json["class"]["id"]

    def add_student(self, class_id, code, name):
        response = self.client.post(
            f"/api/classes/{class_id}/students",
            json={"student_code": code, "student_name": name}
        )
        self.assertEqual(response.status_code, 201)
        return response.json["student"]

    def add_question(self, text, answer):
        response = self.client.post("/api/questions", json={
            "question_text": text,
            "option_a": "One",
            "option_b": "Two",
            "option_c": "Three",
            "option_d": "Four",
            "correct_answer": answer
        })
        self.assertEqual(response.status_code, 201)
        return response.json["question"]["id"]

    def create_test(self, class_id, title, question_ids):
        response = self.client.post("/api/tests", json={
            "class_id": class_id,
            "test_name": title,
            "question_ids": question_ids
        })
        self.assertEqual(response.status_code, 201)
        return response.json["test"]["id"]

    def test_class_roster_manual_import_search_and_duplicate_validation(self):
        class_id = self.create_class()
        self.add_student(class_id, "STU001", "Ada Lovelace")
        duplicate = self.client.post(
            f"/api/classes/{class_id}/students",
            json={"student_code": "stu001", "student_name": "Duplicate"}
        )
        self.assertEqual(duplicate.status_code, 409)

        imported = self.client.post(
            f"/api/classes/{class_id}/students/import",
            json={"students": [
                {"student_code": "STU002", "student_name": "Grace Hopper"},
                {"student_code": "STU003", "student_name": "Katherine Johnson"}
            ]}
        )
        self.assertEqual(imported.status_code, 201)
        self.assertEqual(imported.json["imported"], 2)

        invalid_import = self.client.post(
            f"/api/classes/{class_id}/students/import",
            json={"students": [
                {"student_code": "STU004", "student_name": "First"},
                {"student_code": "stu004", "student_name": "Duplicate"}
            ]}
        )
        self.assertEqual(invalid_import.status_code, 400)
        self.assertEqual(len(database.get_students(class_id)), 3)

        search = self.client.get(
            f"/api/classes/{class_id}/students?search=grace"
        )
        self.assertEqual([row["student_code"] for row in search.json], ["STU002"])

    def test_class_archive_restore_and_safe_delete(self):
        class_id = self.create_class()
        archived = self.client.post(
            f"/api/classes/{class_id}/archive",
            json={"archived": True}
        )
        self.assertEqual(archived.status_code, 200)
        self.assertEqual(self.client.get("/api/classes").json, [])
        self.assertTrue(
            self.client.get("/api/classes?include_archived=1").json[0]["is_archived"]
        )
        restored = self.client.post(
            f"/api/classes/{class_id}/archive",
            json={"archived": False}
        )
        self.assertEqual(restored.status_code, 200)
        self.assertEqual(self.client.delete(f"/api/classes/{class_id}").status_code, 200)

    def test_class_delete_cleans_only_its_generated_files(self):
        first_class_id = self.create_class()
        second_class_response = self.client.post("/api/classes", json={
            "class_name": "Class 9",
            "section": "B",
            "academic_year": "2026-27"
        })
        self.assertEqual(second_class_response.status_code, 201)
        second_class_id = second_class_response.json["class"]["id"]
        first_student = self.add_student(first_class_id, "STU001", "Ada")
        second_student = self.add_student(second_class_id, "STU002", "Grace")

        for class_id in (first_class_id, second_class_id):
            response = self.client.get(f"/classes/{class_id}/cards.pdf")
            self.assertEqual(response.status_code, 200)
            response.close()
        custom_size_response = self.client.get(
            f"/classes/{first_class_id}/cards.pdf?size_cm=12"
        )
        self.assertEqual(custom_size_response.status_code, 200)
        custom_size_response.close()

        first_pdf = (
            self.output / "cards" /
            f"class_{first_class_id}_student_qr_cards.pdf"
        )
        first_custom_pdf = (
            self.output / "cards" /
            f"class_{first_class_id}_student_qr_cards_12cm.pdf"
        )
        second_pdf = (
            self.output / "cards" /
            f"class_{second_class_id}_student_qr_cards.pdf"
        )
        first_card = (
            self.output / "cards" /
            f"student_{first_student['id']:04d}.png"
        )
        second_card = (
            self.output / "cards" /
            f"student_{second_student['id']:04d}.png"
        )
        first_qr = (
            self.output / "qr_codes" /
            f"student_{first_student['id']:04d}.png"
        )
        second_qr = (
            self.output / "qr_codes" /
            f"student_{second_student['id']:04d}.png"
        )
        for path in (
            first_pdf, first_custom_pdf, second_pdf,
            first_card, second_card, first_qr, second_qr
        ):
            self.assertTrue(path.is_file())

        manifest_path = self.output / "qr_manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest[first_student["student_token"]]["class_id"] = first_class_id
        manifest[second_student["student_token"]]["class_id"] = second_class_id
        manifest["shared-student-reference"] = {
            "student_id": first_student["id"],
            "class_id": second_class_id
        }
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

        report_path = self.output / "reports" / "keep.pdf"
        report_path.parent.mkdir(parents=True)
        report_path.write_bytes(b"unrelated report")

        deleted = self.client.delete(f"/api/classes/{first_class_id}")

        self.assertEqual(deleted.status_code, 200)
        for path in (first_pdf, first_custom_pdf, first_card, first_qr):
            self.assertFalse(path.exists())
        for path in (second_pdf, second_card, second_qr, report_path):
            self.assertTrue(path.is_file())
        remaining_manifest = json.loads(
            manifest_path.read_text(encoding="utf-8")
        )
        self.assertNotIn(first_student["student_token"], remaining_manifest)
        self.assertIn(second_student["student_token"], remaining_manifest)
        self.assertIn("shared-student-reference", remaining_manifest)

        retained_student = database.get_student_by_id(first_student["id"])
        self.assertIsNotNone(retained_student)
        self.assertIsNone(retained_student["class_id"])
        payload, _, _ = cv2.QRCodeDetector().detectAndDecode(
            cv2.imread(str(second_qr))
        )
        self.assertEqual(payload, f"S{second_student['id']:03d}")
        second_class_cards = self.client.get(
            f"/classes/{second_class_id}/cards.pdf"
        )
        self.assertEqual(second_class_cards.status_code, 200)
        second_class_cards.close()

    def test_class_cleanup_preserves_shared_student_files(self):
        qr_generator.QRGenerator()
        exclusive_student_id = 50
        shared_student_id = 51
        class_pdf = (
            self.output / "cards" /
            "class_4_student_qr_cards_12cm.pdf"
        )
        class_pdf.write_bytes(b"class PDF")

        for student_id in (exclusive_student_id, shared_student_id):
            (self.output / "cards" / f"student_{student_id:04d}.png").write_bytes(
                b"card"
            )
            (self.output / "qr_codes" / f"student_{student_id:04d}.png").write_bytes(
                b"QR"
            )

        cleanup_plan = qr_generator.QRGenerator.get_class_cleanup_plan(
            4,
            [exclusive_student_id, shared_student_id],
            [shared_student_id]
        )
        qr_generator.QRGenerator.cleanup_class_generated_files(
            4,
            cleanup_plan
        )

        self.assertFalse(class_pdf.exists())
        self.assertFalse(
            (self.output / "cards" / "student_0050.png").exists()
        )
        self.assertFalse(
            (self.output / "qr_codes" / "student_0050.png").exists()
        )
        self.assertTrue(
            (self.output / "cards" / "student_0051.png").is_file()
        )
        self.assertTrue(
            (self.output / "qr_codes" / "student_0051.png").is_file()
        )

    def test_teacher_controlled_test_scoring_and_repeat_question(self):
        class_id = self.create_class()
        first = self.add_student(class_id, "STU001", "Ada")
        second = self.add_student(class_id, "STU002", "Grace")
        other_class = self.client.post("/api/classes", json={
            "class_name": "Class 9",
            "section": "B",
            "academic_year": "2026-27"
        }).json["class"]["id"]
        outsider = self.add_student(other_class, "STU099", "Outside student")
        q1 = self.add_question("Question one?", "A")
        q2 = self.add_question("Question two?", "B")
        test_id = self.create_test(class_id, "Unit test", [q1, q2])
        details = self.client.get(f"/api/tests/{test_id}")
        self.assertEqual(
            [question["id"] for question in details.json["test"]["questions"]],
            [q1, q2]
        )

        started = self.client.post(f"/api/tests/{test_id}/start")
        self.assertEqual(started.status_code, 200)
        self.assertEqual(
            response_processor.process_response(outsider["student_token"], "A")["status"],
            "wrong_class"
        )
        self.assertEqual(
            self.client.get("/api/active-question").json["question"]["id"],
            q1
        )
        self.assertEqual(
            response_processor.process_response(first["student_token"], "A")["status"],
            "recorded"
        )
        self.assertEqual(
            response_processor.process_response(first["student_token"], "A")["status"],
            "duplicate"
        )
        self.assertEqual(
            response_processor.process_response(second["student_token"], "D")["status"],
            "recorded"
        )

        advanced = self.client.post(f"/api/tests/{test_id}/next")
        self.assertEqual(advanced.status_code, 200)
        self.assertEqual(advanced.json["test"]["question"]["id"], q2)
        self.assertEqual(
            response_processor.process_response(first["student_token"], "B")["status"],
            "recorded"
        )
        self.assertEqual(
            self.client.post(f"/api/tests/{test_id}/next").status_code,
            409
        )

        finished = self.client.post(f"/api/tests/{test_id}/finish")
        self.assertEqual(finished.status_code, 200)
        report = finished.json["report"]
        self.assertEqual(report["summary"]["total_students"], 2)
        self.assertEqual(report["summary"]["total_correct"], 2)
        self.assertEqual(report["summary"]["total_wrong"], 1)
        self.assertEqual(report["summary"]["total_unanswered"], 1)
        self.assertEqual(report["summary"]["class_accuracy"], 50.0)
        self.assertEqual(report["students"][0]["score"], "2/2")

        repeat_test = self.create_test(class_id, "Repeat", [q1])
        self.assertEqual(self.client.post(f"/api/tests/{repeat_test}/start").status_code, 200)
        self.assertEqual(
            response_processor.process_response(first["student_token"], "A")["status"],
            "recorded"
        )

    def test_class_qr_pdf_is_class_scoped_and_report_exports_download(self):
        class_id = self.create_class()
        student = self.add_student(class_id, "STU001", "Ada Lovelace")
        cards = self.client.get(f"/classes/{class_id}/cards.pdf")
        self.assertEqual(cards.status_code, 200)
        self.assertTrue(cards.data.startswith(b"%PDF"))
        cards.close()
        qr_path = self.output / "qr_codes" / f"student_{student['id']:04d}.png"
        qr_image = cv2.imread(str(qr_path))
        payload, _, _ = cv2.QRCodeDetector().detectAndDecode(qr_image)
        self.assertEqual(payload, f"S{student['id']:03d}")
        original_mtime = qr_path.stat().st_mtime_ns
        again = self.client.get(f"/classes/{class_id}/cards.pdf")
        self.assertEqual(again.status_code, 200)
        again.close()
        self.assertEqual(qr_path.stat().st_mtime_ns, original_mtime)

        question_id = self.add_question("Capital?", "A")
        test_id = self.create_test(class_id, "Export test", [question_id])
        self.assertEqual(self.client.post(f"/api/tests/{test_id}/start").status_code, 200)
        response_processor.process_response(
            f"S{student['id']:03d}",
            "A",
            identifier_type="student_id"
        )
        self.assertEqual(self.client.post(f"/api/tests/{test_id}/finish").status_code, 200)

        pdf = self.client.get(f"/reports/{test_id}.pdf")
        self.assertEqual(pdf.status_code, 200)
        self.assertEqual(pdf.mimetype, "application/pdf")
        self.assertTrue(pdf.data.startswith(b"%PDF"))
        pdf.close()

        excel = self.client.get(f"/reports/{test_id}.xlsx")
        self.assertEqual(excel.status_code, 200)
        self.assertIn("spreadsheetml", excel.mimetype)
        self.assertTrue(excel.data.startswith(b"PK"))
        excel.close()


if __name__ == "__main__":
    unittest.main()
