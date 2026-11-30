
import os
import logging
import sqlite3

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

# Existing project modules
from scanner.camera import Camera
from scanner.multi_card_scanner import MultiCardScanner
from qr_generator import QRGenerator
from services import question_service
from services import response_processor as response_processor_module
from services import result_service as result_service_module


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


# --------------------------------------------------
# ACTIVE QUESTION API
# --------------------------------------------------

@app.route("/api/active-question", methods=["GET"])
def get_active_question():

    try:
        question = question_service.get_active_question()
        return jsonify({
            "success": True,
            "question": question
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

        results = process_scanned_frame(frame)

        return jsonify({
            "success": True,
            "status": "ok",
            "detected": len(results),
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

    try:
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
