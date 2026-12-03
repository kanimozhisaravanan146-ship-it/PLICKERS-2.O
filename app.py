
import os
import logging
import sqlite3
import time
from pathlib import Path

import cv2
import numpy as np

from flask import (
    Flask,
    render_template,
    jsonify,
    request,
    send_file
)

import database
from config import OUTPUT_DIR

# Existing project modules
from scanner.camera import Camera
from scanner.multi_card_scanner import MultiCardScanner
from qr_generator import QRGenerator
from services import question_service
from services import response_processor as response_processor_module
from services import result_service as result_service_module
from services import report_service
from services import question_intelligence as question_intelligence_module

# --------------------------------------------------
# APPLICATION CONFIGURATION
# --------------------------------------------------

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(
    __name__,
    template_folder=os.path.join(BASE_DIR, "templates"),
    static_folder=os.path.join(BASE_DIR, "static")
)

app.config["JSON_SORT_KEYS"] = False

logging.basicConfig(level=logging.INFO)

logger = logging.getLogger(__name__)

# Apply additive schema migrations before serving requests.
database.init_db()


def api_error(message, status_code):
    return jsonify({
        "success": False,
        "error": message,
        "message": message
    }), status_code


def question_values(data):
    if not isinstance(data, dict):
        raise ValueError("A JSON question object is required.")

    values = (
        data.get("question_text", data.get("title")),
        data.get("option_a"),
        data.get("option_b"),
        data.get("option_c"),
        data.get("option_d"),
        data.get("correct_answer", data.get("correct"))
    )

    if any(not isinstance(value, str) for value in values):
        raise ValueError("All question fields must be strings.")

    return values


def process_scanned_frame(frame):
    detections = scanner.scan_frame(frame)
    return response_processor.process_multiple_responses(detections)


def reset_scanning_state_after_test_deletion(deleted_tests):
    global active_question_id
    global scanning

    if any(test["status"] == "in_progress" for test in deleted_tests):
        active_question_id = None
        scanning = False
    elif (
        active_question_id is not None
        and database.get_question_by_id(active_question_id) is None
    ):
        active_question_id = None


# --------------------------------------------------
# INITIALIZE EXISTING SERVICES
# --------------------------------------------------

camera = None
scanner = None

question_service = question_service
response_processor = response_processor_module
result_service = result_service_module

active_question_id = None
scanning = False


# --------------------------------------------------
# HOME PAGE
# --------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


# --------------------------------------------------
# QUESTIONS PAGE
# --------------------------------------------------

@app.route("/questions")
def questions():
    return render_template("questions.html")


@app.route("/classes")
def classes_page():
    return render_template("classes.html")


@app.route("/students")
def students_page():
    return render_template("classes.html")


@app.route("/tests")
def tests_page():
    return render_template("tests.html")


@app.route("/results")
def reports_page():
    return render_template("results.html")
@app.route("/question-intelligence")
def question_intelligence_page():
    return render_template("question_intelligence.html")


@app.route("/api/question-intelligence")
def question_intelligence_api():
    try:
        questions = question_intelligence_module.analyze_all_questions()

        return jsonify({
            "success": True,
            "questions": questions
        })

    except Exception as error:
        logger.exception("Question Intelligence analysis failed")
        return api_error("Unable to analyse questions.", 500)


# --------------------------------------------------
# SCANNER PAGE
# --------------------------------------------------

@app.route("/scanner")
def scanner_page():
    return render_template("scanner.html")


# --------------------------------------------------
# STUDENTS API
# --------------------------------------------------

@app.route("/api/students", methods=["GET", "POST"])
def students_api():

    if request.method == "GET":
        try:
            return jsonify(database.get_students())
        except Exception as error:
            logger.exception("Student retrieval failed")
            return api_error(str(error), 500)

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return api_error("A JSON object is required.", 400)

    student_name = data.get("student_name", data.get("name"))
    student_token = data.get("student_token", data.get("student_code"))

    if not isinstance(student_name, str) or not student_name.strip():
        return api_error("Student name is required.", 400)

    if student_token is not None:
        if not isinstance(student_token, str) or not student_token.strip():
            return api_error("Student code must not be empty.", 400)
        student_token = student_token.strip()

    try:
        student_id = database.add_student(
            student_name,
            student_token=student_token
        )
        student = next(
            student for student in database.get_students()
            if student["id"] == student_id
        )
        return jsonify({
            "success": True,
            "student": student
        }), 201
    except ValueError as error:
        return api_error(str(error), 400)
    except sqlite3.IntegrityError:
        return api_error("That student code is already registered.", 409)
    except Exception as error:
        logger.exception("Student registration failed")
        return api_error(str(error), 500)


@app.route("/api/classes", methods=["GET", "POST"])
def classes_api():
    if request.method == "GET":
        try:
            include_archived = request.args.get("include_archived") == "1"
            return jsonify(database.get_classes(include_archived))
        except Exception as error:
            logger.exception("Class retrieval failed")
            return api_error(str(error), 500)

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return api_error("A JSON class object is required.", 400)
    try:
        class_id = database.create_class(
            data.get("class_name"),
            data.get("section"),
            data.get("academic_year")
        )
        return jsonify({"success": True, "class": database.get_class(class_id)}), 201
    except ValueError as error:
        return api_error(str(error), 400)
    except sqlite3.IntegrityError:
        return api_error("That class, section, and academic year already exist.", 409)
    except Exception as error:
        logger.exception("Class creation failed")
        return api_error(str(error), 500)


@app.route("/api/classes/<int:class_id>", methods=["PATCH", "DELETE"])
def class_detail_api(class_id):
    if request.method == "DELETE":
        try:
            students = database.get_students()
            class_student_ids = [
                student["id"]
                for student in students
                if student["class_id"] == class_id
            ]
            shared_student_ids = {
                student["id"]
                for student in students
                if student["class_id"] not in (None, class_id)
            }
            cleanup_plan = QRGenerator.get_class_cleanup_plan(
                class_id,
                class_student_ids,
                shared_student_ids
            )
            if not database.delete_class(class_id):
                return api_error("Class not found.", 404)
            QRGenerator.cleanup_class_generated_files(
                class_id,
                cleanup_plan
            )
            return jsonify({"success": True})
        except ValueError as error:
            return api_error(str(error), 409)
        except Exception as error:
            logger.exception("Class deletion failed")
            return api_error(str(error), 500)

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return api_error("A JSON class object is required.", 400)
    try:
        updated = database.update_class(
            class_id,
            data.get("class_name"),
            data.get("section"),
            data.get("academic_year")
        )
        if not updated:
            return api_error("Class not found.", 404)
        return jsonify({"success": True, "class": database.get_class(class_id)})
    except ValueError as error:
        return api_error(str(error), 400)
    except sqlite3.IntegrityError:
        return api_error("That class, section, and academic year already exist.", 409)
    except Exception as error:
        logger.exception("Class update failed")
        return api_error(str(error), 500)


@app.route("/api/classes/<int:class_id>/archive", methods=["POST"])
def archive_class_api(class_id):
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return api_error("A JSON archive object is required.", 400)
    archived = data.get("archived", True)
    if not isinstance(archived, bool):
        return api_error("Archived must be true or false.", 400)
    try:
        if not database.set_class_archived(class_id, archived):
            return api_error("Class not found.", 404)
        return jsonify({"success": True, "class": database.get_class(class_id)})
    except Exception as error:
        logger.exception("Class archive update failed")
        return api_error(str(error), 500)


@app.route(
    "/api/classes/<int:class_id>/students",
    methods=["GET", "POST"]
)
def class_students_api(class_id):
    classroom = database.get_class(class_id)
    if classroom is None:
        return api_error("Class not found.", 404)
    if request.method == "GET":
        search = request.args.get("search", "").strip().casefold()
        students = database.get_students(class_id)
        if search:
            students = [
                student for student in students
                if search in student["student_name"].casefold()
                or search in (student["student_code"] or "").casefold()
            ]
        return jsonify(students)

    if classroom["is_archived"]:
        return api_error("Restore this class before adding students.", 409)

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return api_error("A JSON student object is required.", 400)
    try:
        student_id = database.add_student(
            data.get("student_name"),
            class_id=class_id,
            student_code=data.get("student_code", data.get("student_token"))
        )
        student = next(
            item for item in database.get_students(class_id)
            if item["id"] == student_id
        )
        return jsonify({"success": True, "student": student}), 201
    except ValueError as error:
        return api_error(str(error), 400)
    except sqlite3.IntegrityError:
        return api_error("That student code is already registered in this class.", 409)
    except Exception as error:
        logger.exception("Student registration in class failed")
        return api_error(str(error), 500)


@app.route(
    "/api/classes/<int:class_id>/students/import",
    methods=["POST"]
)
def import_class_students(class_id):
    data = request.get_json(silent=True)
    students = data.get("students") if isinstance(data, dict) else None
    if not isinstance(students, list) or not students:
        return api_error("A non-empty students list is required.", 400)
    if len(students) > 1000:
        return api_error("A maximum of 1,000 students can be imported.", 400)
    try:
        imported = database.import_students(class_id, students)
        return jsonify({
            "success": True,
            "imported": imported,
            "message": f"{imported} students imported."
        }), 201
    except ValueError as error:
        return api_error(str(error), 400)
    except sqlite3.IntegrityError:
        return api_error("A student code is already registered in this class.", 409)
    except Exception as error:
        logger.exception("Student import failed")
        return api_error(str(error), 500)


@app.route(
    "/api/classes/<int:class_id>/students/<int:student_id>",
    methods=["PATCH", "DELETE"]
)
def class_student_detail_api(class_id, student_id):
    try:
        if request.method == "DELETE":
            if not database.remove_student_from_class(student_id, class_id):
                return api_error("Student not found in this class.", 404)
            return jsonify({"success": True})
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return api_error("A JSON student object is required.", 400)
        if not database.update_student(
            student_id,
            class_id,
            data.get("student_name"),
            data.get("student_code")
        ):
            return api_error("Student not found in this class.", 404)
        return jsonify({"success": True})
    except ValueError as error:
        return api_error(str(error), 400)
    except sqlite3.IntegrityError:
        return api_error("That student code is already registered in this class.", 409)
    except Exception as error:
        logger.exception("Student update failed")
        return api_error(str(error), 500)


@app.route("/classes/<int:class_id>/cards.pdf")
def class_cards_pdf(class_id):
    classroom = database.get_class(class_id)
    if classroom is None:
        return api_error("Class not found.", 404)
    students = database.get_students(class_id)
    if not students:
        return api_error("Add at least one student before generating cards.", 404)
    try:
        size_arg = request.args.get("size_cm")
        try:
            size_cm = float(size_arg) if size_arg is not None else None
        except ValueError:
            return api_error("Card side must be a number between 8 and 15 cm.", 400)

        student_arg = request.args.get("student_id")
        if student_arg is not None:
            try:
                student_id = int(student_arg)
            except ValueError:
                return api_error("Student ID must be an integer.", 400)
            selected = [student for student in students if student["id"] == student_id]
            if not selected:
                return api_error("Student is not in this class.", 404)
            students = selected

        suffix = f"_{size_cm:g}cm" if size_cm is not None else ""
        pdf_path = (
            Path(OUTPUT_DIR) / "cards" /
            f"class_{class_id}_student_qr_cards{suffix}.pdf"
        )
        generated = QRGenerator().generate_pdf(
            students,
            pdf_path=pdf_path,
            size_cm=size_cm
        )
        filename = (
            f"{classroom['class_name']}_{classroom['section']}"
            f"{suffix}_qr_cards.pdf"
        ).replace(" ", "_")
        return send_file(
            generated,
            mimetype="application/pdf",
            as_attachment=True,
            download_name=filename
        )
    except ValueError as error:
        return api_error(str(error), 400)
    except Exception as error:
        logger.exception("Class student card PDF generation failed")
        return api_error(str(error), 500)


@app.route("/api/dashboard")
def dashboard_api():
    try:
        with database.get_connection() as connection:
            counts = connection.execute("""
                SELECT
                    (SELECT COUNT(*) FROM classes WHERE is_archived = 0) AS classes,
                    (SELECT COUNT(*) FROM students WHERE class_id IS NOT NULL) AS students,
                    (SELECT COUNT(*) FROM questions) AS questions,
                    (SELECT COUNT(*) FROM tests WHERE status = 'completed') AS tests
            """).fetchone()
        recent_tests = database.get_tests()[:5]
        recent = []
        for test in recent_tests:
            result = {
                "id": test["id"],
                "test_name": test["test_name"],
                "class_name": test["class_name"],
                "section": test["section"],
                "status": test["status"],
                "created_at": test["created_at"]
            }
            if test["status"] == "completed":
                result["summary"] = database.get_test_report(test["id"])["summary"]
            recent.append(result)
        return jsonify({"success": True, "counts": dict(counts), "recent_tests": recent})
    except Exception as error:
        logger.exception("Dashboard data retrieval failed")
        return api_error(str(error), 500)


@app.route("/cards.pdf", methods=["GET"])
def cards_pdf():

    try:
        students = database.get_students()

        if not students:
            return api_error(
                "Register at least one student before generating cards.",
                404
            )

        pdf_path = QRGenerator().generate_pdf(students)
        return send_file(
            pdf_path,
            mimetype="application/pdf",
            as_attachment=True,
            download_name="plickers_student_qr_cards.pdf"
        )
    except ValueError as error:
        return api_error(str(error), 400)
    except Exception as error:
        logger.exception("Student card PDF generation failed")
        return api_error(str(error), 500)


# --------------------------------------------------
# QUESTIONS API
# --------------------------------------------------

@app.route("/api/questions", methods=["GET", "POST"])
def questions_api():

    if request.method == "GET":
        try:
            return jsonify(question_service.get_all_questions())
        except Exception as error:
            logger.exception("Question retrieval failed")
            return api_error(str(error), 500)

    data = request.get_json(silent=True)

    try:
        values = question_values(data)
        question_id = question_service.create_question(*values)
        question = question_service.get_question_by_id(question_id)
        return jsonify({
            "success": True,
            "question": question
        }), 201
    except ValueError as error:
        return api_error(str(error), 400)
    except Exception as error:
        logger.exception("Question creation failed")
        return api_error(str(error), 500)


@app.route("/api/questions/import", methods=["POST"])
def import_questions():

    data = request.get_json(silent=True)
    questions = data.get("questions") if isinstance(data, dict) else None

    if not isinstance(questions, list) or not questions:
        return api_error("A non-empty questions list is required.", 400)

    if len(questions) > 500:
        return api_error("A maximum of 500 questions can be imported.", 400)

    try:
        values_list = [question_values(question) for question in questions]
        for values in values_list:
            if any(not value.strip() for value in values[:5]):
                raise ValueError("Question text and all four options are required.")
            if values[5].strip().upper() not in ("A", "B", "C", "D"):
                raise ValueError("Correct answer must be A, B, C, or D.")
        for values in values_list:
            question_service.create_question(*values)
    except ValueError as error:
        return api_error(str(error), 400)
    except Exception as error:
        logger.exception("Question import failed")
        return api_error(str(error), 500)

    return jsonify({
        "ok": True,
        "imported": len(values_list),
        "message": "Questions imported successfully."
    }), 201


@app.route("/api/questions/<int:question_id>", methods=["PATCH", "DELETE"])
def question_detail_api(question_id):
    if request.method == "DELETE":
        try:
            if not database.delete_question(question_id):
                return api_error("Question not found.", 404)
            return jsonify({"success": True})
        except ValueError as error:
            return api_error(str(error), 409)
        except Exception as error:
            logger.exception("Question deletion failed")
            return api_error(str(error), 500)

    data = request.get_json(silent=True)
    try:
        values = question_values(data)
        if not database.update_question(question_id, *values):
            return api_error("Question not found.", 404)
        return jsonify({
            "success": True,
            "question": question_service.get_question_by_id(question_id)
        })
    except ValueError as error:
        return api_error(str(error), 400)
    except Exception as error:
        logger.exception("Question update failed")
        return api_error(str(error), 500)


@app.route("/api/tests", methods=["GET", "POST", "DELETE"])
def tests_api():
    if request.method == "GET":
        class_id = request.args.get("class_id")
        if class_id is not None:
            try:
                class_id = int(class_id)
            except ValueError:
                return api_error("Class ID must be an integer.", 400)
        try:
            return jsonify(database.get_tests(class_id))
        except Exception as error:
            logger.exception("Test retrieval failed")
            return api_error(str(error), 500)

    if request.method == "DELETE":
        class_id_arg = request.args.get("class_id")
        if class_id_arg is None:
            return api_error("Class ID is required.", 400)
        try:
            class_id = int(class_id_arg)
        except ValueError:
            return api_error("Class ID must be an integer.", 400)
        try:
            deleted_tests = database.delete_tests_for_class(class_id)
            if deleted_tests is None:
                return api_error("Class not found.", 404)
            reset_scanning_state_after_test_deletion(deleted_tests)
            report_service.delete_test_reports(
                test["id"] for test in deleted_tests
            )
            return jsonify({
                "success": True,
                "deleted_count": len(deleted_tests)
            })
        except ValueError as error:
            return api_error(str(error), 409)
        except Exception as error:
            logger.exception("Class tests deletion failed")
            return api_error(str(error), 500)

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return api_error("A JSON test object is required.", 400)
    try:
        class_id = int(data.get("class_id"))
        question_ids = data.get("question_ids")
        test_id = database.create_test(
            class_id,
            data.get("test_name"),
            question_ids
        )
        return jsonify({
            "success": True,
            "test": database.get_test(test_id)
        }), 201
    except (TypeError, ValueError) as error:
        return api_error(str(error) or "Class ID must be an integer.", 400)
    except sqlite3.IntegrityError:
        return api_error("The test could not be saved due to invalid references.", 400)
    except Exception as error:
        logger.exception("Test creation failed")
        return api_error(str(error), 500)


@app.route("/api/tests/<int:test_id>", methods=["GET", "DELETE"])
def test_detail_api(test_id):
    if request.method == "DELETE":
        try:
            deleted_test = database.delete_test(test_id)
            if deleted_test is None:
                return api_error("Test not found.", 404)
            reset_scanning_state_after_test_deletion([deleted_test])
            report_service.delete_test_reports([test_id])
            return jsonify({
                "success": True,
                "deleted_test_id": test_id
            })
        except ValueError as error:
            return api_error(str(error), 409)
        except Exception as error:
            logger.exception("Test deletion failed")
            return api_error(str(error), 500)

    try:
        test = database.get_test(test_id)
        if test is None:
            return api_error("Test not found.", 404)
        return jsonify({"success": True, "test": test})
    except Exception as error:
        logger.exception("Test retrieval failed")
        return api_error(str(error), 500)


@app.route("/api/tests/<int:test_id>/start", methods=["POST"])
def start_test_api(test_id):
    global active_question_id
    try:
        test = database.start_test(test_id)
        active_question_id = test["questions"][0]["id"]
        return jsonify({"success": True, "test": test})
    except ValueError as error:
        return api_error(str(error), 409)
    except sqlite3.IntegrityError:
        return api_error("Another test is already in progress.", 409)
    except Exception as error:
        logger.exception("Test start failed")
        return api_error(str(error), 500)


@app.route("/api/tests/<int:test_id>/next", methods=["POST"])
def next_test_question_api(test_id):
    global active_question_id
    try:
        test = database.advance_test(test_id)
        active_question_id = test["question"]["id"]
        return jsonify({"success": True, "test": test})
    except ValueError as error:
        return api_error(str(error), 409)
    except Exception as error:
        logger.exception("Test question advancement failed")
        return api_error(str(error), 500)


@app.route("/api/tests/<int:test_id>/finish", methods=["POST"])
def finish_test_api(test_id):
    global active_question_id
    try:
        test = database.finish_test(test_id)
        active_question_id = None
        return jsonify({
            "success": True,
            "test": test,
            "report": database.get_test_report(test_id)
        })
    except ValueError as error:
        return api_error(str(error), 409)
    except Exception as error:
        logger.exception("Test finish failed")
        return api_error(str(error), 500)


@app.route("/api/tests/<int:test_id>/results", methods=["GET"])
def test_results_api(test_id):
    try:
        return jsonify({
            "success": True,
            "report": database.get_test_report(test_id)
        })
    except ValueError as error:
        return api_error(str(error), 404)
    except Exception as error:
        logger.exception("Test results retrieval failed")
        return api_error(str(error), 500)


@app.route("/reports/<int:test_id>.pdf")
def download_test_pdf_report(test_id):
    try:
        path = report_service.generate_pdf_report(test_id)
        return send_file(
            path,
            mimetype="application/pdf",
            as_attachment=True,
            download_name=f"plickers_test_{test_id}_report.pdf"
        )
    except ValueError as error:
        return api_error(str(error), 409)
    except Exception as error:
        logger.exception("PDF report generation failed")
        return api_error(str(error), 500)


@app.route("/reports/<int:test_id>.xlsx")
def download_test_excel_report(test_id):
    try:
        path = report_service.generate_excel_report(test_id)
        return send_file(
            path,
            mimetype=(
                "application/vnd.openxmlformats-officedocument."
                "spreadsheetml.sheet"
            ),
            as_attachment=True,
            download_name=f"plickers_test_{test_id}_report.xlsx"
        )
    except ValueError as error:
        return api_error(str(error), 409)
    except Exception as error:
        logger.exception("Excel report generation failed")
        return api_error(str(error), 500)


# --------------------------------------------------
# ACTIVE QUESTION API
# --------------------------------------------------

@app.route("/api/active-question", methods=["GET"])
def get_active_question():

    try:
        question = question_service.get_active_question()
        active_test = database.get_active_test()
        return jsonify({
            "success": True,
            "question": question,
            "test": active_test
        })
    except Exception as error:
        logger.exception("Active question retrieval failed")
        return api_error(str(error), 500)


# --------------------------------------------------
# CAMERA INITIALIZATION
# --------------------------------------------------

@app.route("/api/camera/start", methods=["POST"])
def start_camera():

    global camera
    global scanner

    try:

        if camera is None:

            new_camera = Camera()

            if not new_camera.start():
                return api_error("Unable to start the camera.", 503)

            camera = new_camera

        if scanner is None:
            scanner = MultiCardScanner()

        return jsonify({
            "success": True,
            "message": "Camera initialized"
        })

    except Exception as error:

        logger.exception("Camera initialization failed")

        camera = None
        scanner = None

        return api_error(str(error), 500)


# --------------------------------------------------
# STOP CAMERA
# --------------------------------------------------

@app.route("/api/camera/stop", methods=["POST"])
def stop_camera():

    global camera
    global scanner
    global scanning

    scanning = False

    try:

        if camera is not None:
            camera.stop()

        camera = None
        scanner = None

        return jsonify({
            "success": True,
            "message": "Camera stopped"
        })

    except Exception as error:

        logger.exception("Camera stop failed")

        return api_error(str(error), 500)


# --------------------------------------------------
# PROCESS A BROWSER-CAPTURED FRAME
# --------------------------------------------------

@app.route("/api/scan-frame", methods=["POST"])
def scan_frame():

    global scanner

    uploaded_frame = request.files.get("frame")

    if uploaded_frame is None:
        return api_error("A camera frame is required.", 400)

    image_bytes = uploaded_frame.read()

    if not image_bytes:
        return api_error("The uploaded camera frame is empty.", 400)

    try:
        frame = cv2.imdecode(
            np.frombuffer(image_bytes, dtype=np.uint8),
            cv2.IMREAD_COLOR
        )

        if frame is None:
            return api_error("The uploaded frame is not a valid image.", 400)

        if question_service.get_active_question() is None:
            return jsonify({
                "success": True,
                "status": "no_question",
                "results": []
            })

        if scanner is None:
            scanner = MultiCardScanner()

        processing_started = time.perf_counter()
        results = process_scanned_frame(frame)
        processing_ms = round(
            (time.perf_counter() - processing_started) * 1000,
            1
        )

        return jsonify({
            "success": True,
            "status": "ok",
            "detected": len(results),
            "processing_ms": processing_ms,
            "results": results
        })
    except Exception as error:
        logger.exception("Camera frame processing failed")
        return api_error(str(error), 500)


# --------------------------------------------------
# ACTIVATE QUESTION
# --------------------------------------------------

@app.route("/api/questions/activate", methods=["POST"])
def activate_question():

    global active_question_id

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return api_error("A JSON object with question_id is required.", 400)

    question_id = data.get("question_id")

    if question_id is None:

        return api_error("Question ID is required.", 400)

    if database.get_active_test() is not None:
        return api_error("Use Next Question to progress the active test.", 409)

    try:
        question_id = int(question_id)
    except (TypeError, ValueError):
        return api_error("Question ID must be an integer.", 400)

    try:
        question_service.activate_question(question_id)
        active_question_id = question_id
        return jsonify({
            "success": True,
            "question_id": question_id
        })
    except ValueError as error:
        return api_error(str(error), 404)
    except Exception as error:

        logger.exception("Question activation failed")

        return api_error(str(error), 500)


# --------------------------------------------------
# START BATCH SCANNING
# --------------------------------------------------

@app.route("/api/scan/start", methods=["POST"])
def start_scanning():

    global scanning
    global active_question_id

    if camera is None or scanner is None:

        return api_error("Start the camera first.", 400)

    try:
        active_question = question_service.get_active_question()
    except Exception as error:
        logger.exception("Active question lookup failed")
        return api_error(str(error), 500)

    if active_question is None:

        return api_error("Activate a question first.", 400)

    active_question_id = active_question["id"]
    scanning = True

    return jsonify({
        "success": True,
        "message": "Batch scanning started",
        "question_id": active_question_id
    })


# --------------------------------------------------
# STOP BATCH SCANNING
# --------------------------------------------------

@app.route("/api/scan/stop", methods=["POST"])
def stop_scanning():

    global scanning

    scanning = False

    return jsonify({
        "success": True,
        "message": "Batch scanning stopped"
    })


# --------------------------------------------------
# PROCESS BATCH OF QR CARDS
# --------------------------------------------------

@app.route("/api/scan/process", methods=["POST"])
def process_batch():

    if not scanning or scanner is None:

        return jsonify({
            "success": False,
            "message": "Scanner is not active"
        }), 400

    try:

        if camera is None:
            return api_error("Start the camera first.", 400)

        frame = camera.read_frame()

        if frame is None:
            return api_error("Unable to capture a camera frame.", 503)

        processed_results = process_scanned_frame(frame)

        return jsonify({
            "success": True,
            "question_id": active_question_id,
            "total_detected": len(processed_results),
            "total_processed": len(processed_results),
            "results": processed_results
        })

    except Exception as error:

        logger.exception("Batch scanning failed")

        return api_error(str(error), 500)


# --------------------------------------------------
# GET QUESTION RESULTS
# --------------------------------------------------

@app.route("/api/results", methods=["GET"])
def get_results():

    question_id = request.args.get("question_id")
    test_id = request.args.get("test_id")

    try:
        if test_id:
            try:
                test_id = int(test_id)
            except ValueError:
                return api_error("Test ID must be an integer.", 400)
            report = database.get_test_report(test_id)
            active_test = database.get_active_test()
            return jsonify({
                "success": True,
                "test": report,
                "question": active_test.get("question")
                if active_test and active_test["id"] == test_id else None,
                "summary": report["summary"],
                "students": report["students"]
            })
        if question_id:
            try:
                question_id = int(question_id)
            except ValueError:
                return api_error("Question ID must be an integer.", 400)

            question = question_service.get_question_by_id(question_id)
            summary = result_service.get_question_summary(question_id)
            students = result_service.get_student_wise_results(question_id)
        else:
            dashboard_results = result_service.get_results_for_dashboard()

            if not dashboard_results["success"]:
                return jsonify({
                    "success": True,
                    "question": None,
                    "summary": None,
                    "students": []
                })

            question = dashboard_results["question"]
            summary = dashboard_results["summary"]
            students = dashboard_results["students"]

        return jsonify({
            "success": True,
            "question": question,
            "summary": summary,
            "students": students
        })
    except ValueError as error:
        return api_error(str(error), 404)
    except Exception as error:

        logger.exception("Result retrieval failed")

        return api_error(str(error), 500)


# --------------------------------------------------
# APPLICATION STATUS
# --------------------------------------------------

@app.route("/api/status", methods=["GET"])
def application_status():

    return jsonify({
        "application": "PLICKERS-2.0",
        "camera_initialized": camera is not None,
        "scanning": scanning,
        "active_question": active_question_id,
        "student_capacity": "Dynamic"
    })


# --------------------------------------------------
# RUN APPLICATION
# --------------------------------------------------

if __name__ == "__main__":

    print("=" * 45)
    print("          PLICKERS-2.0")
    print("=" * 45)
    print("Dynamic QR Batch Scanning")
    print("Multi-Student Detection")
    print("Custom Red Marker Orientation")
    print("=" * 45)

    app.run(
        host="127.0.0.1",
        port=5000,
        debug=False,
        threaded=True
    )
