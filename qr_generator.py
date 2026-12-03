
"""
qr_generator.py

Generates student QR cards and A4 landscape PDF files.
Preserves class cleanup functionality.
"""

import json
import logging
import os
import shutil
import tempfile

from pathlib import Path

import qrcode
from PIL import Image, ImageDraw, ImageFont


# ==================================================
# CONFIGURATION
# ==================================================

BASE_DIR = Path(__file__).resolve().parent

from config import (
    OUTPUT_DIR,
    QR_FOLDER,
    CARD_FOLDER,
    CARD_WIDTH,
    CARD_QR_TOP,
    QR_SIZE,
)

OUTPUT_DIR = Path(OUTPUT_DIR)
QR_DIR = Path(QR_FOLDER)
CARD_DIR = Path(CARD_FOLDER)

MANIFEST_PATH = OUTPUT_DIR / "qr_manifest.json"
PDF_PATH = OUTPUT_DIR / "student_qr_cards.pdf"

SYSTEM_NAME = "PLICKERS_2.0"

PDF_DPI = 300

# Exact physical QR dimensions
TARGET_QR_SIZE_CM = 14.5

QR_RATIO = QR_SIZE / CARD_WIDTH
CARD_SIZE_CM = TARGET_QR_SIZE_CM / QR_RATIO

# Red marker settings
ORIENTATION_MARKER_SIZE = 72
ORIENTATION_MARKER_GAP = 3

A4_WIDTH_CM = 29.7
A4_HEIGHT_CM = 21.0

logger = logging.getLogger(__name__)


# ==================================================
# VALIDATION
# ==================================================

if CARD_WIDTH <= 0 or QR_SIZE <= 0:
    raise ValueError("CARD_WIDTH and QR_SIZE must be positive.")

if QR_RATIO <= 0:
    raise ValueError("Invalid QR ratio.")

if TARGET_QR_SIZE_CM * 2 > A4_WIDTH_CM:
    raise ValueError("Two QR codes cannot fit on A4 landscape.")

if CARD_QR_TOP <= 0:
    raise ValueError("CARD_QR_TOP must be positive.")


def format_student_qr_id(student_id):
    return f"S{int(student_id):03d}"


# ==================================================
# QR GENERATOR CLASS
# ==================================================

class QRGenerator:

    def __init__(self):
        QR_DIR.mkdir(parents=True, exist_ok=True)
        CARD_DIR.mkdir(parents=True, exist_ok=True)
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # --------------------------------------------------
    # GENERATE QR CODE
    # --------------------------------------------------

    def generate_qr(self, student_token, student_id, size):

        if not isinstance(student_token, str) or not student_token.strip():
            raise ValueError("Student token cannot be empty.")

        student_id = int(student_id)

        if student_id <= 0:
            raise ValueError("Student ID must be positive.")

        qr_identifier = format_student_qr_id(student_id)

        qr_path = QR_DIR / f"student_{student_id:04d}.png"

        qr = qrcode.QRCode(
            version=1,
            error_correction=qrcode.constants.ERROR_CORRECT_L,
            box_size=12,
            border=4
        )

        qr.add_data(qr_identifier)
        qr.make(fit=False)

        qr_image = qr.make_image(
            fill_color="black",
            back_color="white"
        ).convert("RGB")

        qr_image = qr_image.resize(
            (size, size),
            Image.Resampling.NEAREST
        )

        qr_image.save(
            qr_path,
            dpi=(PDF_DPI, PDF_DPI)
        )

        return qr_image, qr_path

    # --------------------------------------------------
    # RED ORIENTATION MARKER
    # --------------------------------------------------

    def generate_orientation_marker(self, size):

        marker = Image.new(
            "RGB",
            (size, size),
            "white"
        )

        draw = ImageDraw.Draw(marker)

        draw.ellipse(
            (0, 0, size - 1, size - 1),
            fill=(255, 0, 0)
        )

        return marker

    # --------------------------------------------------
    # FONT
    # --------------------------------------------------

    @staticmethod
    def get_font(size):

        try:
            return ImageFont.truetype("arial.ttf", size)

        except OSError:
            return ImageFont.load_default()

    # --------------------------------------------------
    # GENERATE INDIVIDUAL CARD
    # --------------------------------------------------

    def generate_card(self, student, card_number):

        student_id = int(student["id"])
        student_name = student["student_name"]
        student_token = student["student_token"]

        card_width = round(
            CARD_SIZE_CM / 2.54 * PDF_DPI
        )

        card_height = card_width

        scale = card_width / CARD_WIDTH

        qr_size = round(QR_SIZE * scale)

        marker_size = round(
            ORIENTATION_MARKER_SIZE * scale
        )

        marker_gap = max(
            1,
            round(ORIENTATION_MARKER_GAP * scale)
        )

        qr_top = round(CARD_QR_TOP * scale)

        qr_identifier = format_student_qr_id(student_id)

        qr_image, qr_path = self.generate_qr(
            student_token,
            student_id,
            qr_size
        )

        marker_image = self.generate_orientation_marker(
            marker_size
        )

        card = Image.new(
            "RGB",
            (card_width, card_height),
            "white"
        )

        draw = ImageDraw.Draw(card)

        # Red marker above QR
        marker_x = (card_width - marker_size) // 2

        marker_y = (
            qr_top - marker_size - marker_gap
        )

        if marker_y < 0:
            raise ValueError(
                "Marker position is invalid. Adjust CARD_QR_TOP."
            )

        card.paste(
            marker_image,
            (marker_x, marker_y)
        )

        # QR position
        qr_x = (card_width - qr_size) // 2

        card.paste(
            qr_image,
            (qr_x, qr_top)
        )

        # Student QR ID below QR
        label_font = self.get_font(
            max(1, round(30 * scale))
        )

        text_box = draw.textbbox(
            (0, 0),
            qr_identifier,
            font=label_font
        )

        text_width = text_box[2] - text_box[0]

        label_x = (card_width - text_width) // 2

        label_y = card_height - round(48 * scale)

        draw.text(
            (label_x, label_y),
            qr_identifier,
            fill="black",
            font=label_font
        )

        card_path = CARD_DIR / f"student_{student_id:04d}.png"

        card.save(
            card_path,
            dpi=(PDF_DPI, PDF_DPI)
        )

        qr_image.close()
        marker_image.close()

        return {
            "card_number": card_number,
            "student_id": student_id,
            "student_qr_id": qr_identifier,
            "student_name": student_name,
            "student_token": student_token,
            "qr_path": str(qr_path),
            "card_path": str(card_path)
        }

    # --------------------------------------------------
    # GENERATE ALL CARDS AND MANIFEST
    # --------------------------------------------------

    def generate_cards(self, students):

        if not isinstance(students, list) or not students:
            raise ValueError(
                "At least one registered student is required."
            )

        normalized_students = []

        seen_ids = set()
        seen_tokens = set()

        for student in students:

            student_id = int(student["id"])
            student_name = student["student_name"]
            student_token = student["student_token"]

            if student_id <= 0:
                raise ValueError("Invalid student ID.")

            if not isinstance(student_name, str):
                raise ValueError("Invalid student name.")

            if not isinstance(student_token, str) or not student_token.strip():
                raise ValueError("Invalid student token.")

            if student_id in seen_ids:
                raise ValueError("Duplicate student ID.")

            if student_token in seen_tokens:
                raise ValueError("Duplicate student token.")

            seen_ids.add(student_id)
            seen_tokens.add(student_token)

            normalized_students.append({
                "id": student_id,
                "student_name": student_name,
                "student_token": student_token,
                "student_code": student.get("student_code")
            })

        normalized_students.sort(
            key=lambda item: item["id"]
        )

        manifest = {}
        results = []

        for number, student in enumerate(
            normalized_students,
            start=1
        ):

            result = self.generate_card(
                student,
                number
            )

            results.append(result)

            qr_identifier = result["student_qr_id"]

            manifest[qr_identifier] = {
                "student_id": student["id"],
                "student_name": student["student_name"],
                "student_token": student["student_token"],
                "student_code": student["student_code"],
                "system": SYSTEM_NAME
            }

        with open(
            MANIFEST_PATH,
            "w",
            encoding="utf-8"
        ) as file:

            json.dump(
                manifest,
                file,
                indent=4,
                ensure_ascii=False
            )

        return results

    # --------------------------------------------------
    # GENERATE PDF
    # --------------------------------------------------

    def generate_pdf(self, students, pdf_path=None, size_cm=None):

        # Accept the old API argument for compatibility.
        # QR physical size remains fixed at 14.5 cm.
        if size_cm is not None:
            try:
                requested_size = float(size_cm)
                if requested_size != TARGET_QR_SIZE_CM:
                    logger.warning(
                        "Ignoring requested size_cm=%s. "
                        "QR size is fixed at %s cm.",
                        size_cm,
                        TARGET_QR_SIZE_CM
                    )
            except (TypeError, ValueError):
                logger.warning(
                    "Ignoring invalid size_cm argument: %s",
                    size_cm
                )

        cards = self.generate_cards(students)

        target_path = (
            Path(pdf_path)
            if pdf_path
            else PDF_PATH
        )

        target_path.parent.mkdir(
            parents=True,
            exist_ok=True
        )

        self._write_pdf(
            cards,
            target_path
        )

        return target_path

    # --------------------------------------------------
    # CLASS CLEANUP PLAN
    # --------------------------------------------------

    @staticmethod
    def get_class_cleanup_plan(
        class_id,
        student_ids,
        shared_student_ids=()
    ):

        class_id = int(class_id)

        shared_ids = {
            int(student_id)
            for student_id in shared_student_ids
        }

        exclusive_ids = {
            int(student_id)
            for student_id in student_ids
        } - shared_ids

        paths = set()

        for directory in (OUTPUT_DIR, CARD_DIR, QR_DIR):

            for pattern in (
                f"class_{class_id}_*",
                f".class_{class_id}_*"
            ):

                paths.update(directory.glob(pattern))

        for directory in (CARD_DIR, QR_DIR):
            paths.add(directory / f"class_{class_id}")

        paths.add(OUTPUT_DIR / f"class_{class_id}")

        for student_id in exclusive_ids:

            stem = f"student_{student_id:04d}"

            for directory in (CARD_DIR, QR_DIR):

                paths.add(directory / f"{stem}.png")
                paths.update(directory.glob(f"{stem}_*.png"))
                paths.update(directory.glob(f"{stem}.png.*"))
                paths.update(directory.glob(f"{stem}_*.png.*"))

        return {
            "student_ids": exclusive_ids,
            "paths": sorted(paths, key=str)
        }

    # --------------------------------------------------
    # CLEANUP CLASS FILES
    # --------------------------------------------------

    @staticmethod
    def cleanup_class_generated_files(class_id, cleanup_plan):

        for path in cleanup_plan["paths"]:

            try:

                if path.is_symlink() or path.is_file():
                    path.unlink()

                elif path.is_dir():
                    shutil.rmtree(path)

            except FileNotFoundError:
                pass

        QRGenerator._remove_class_manifest_entries(
            class_id,
            cleanup_plan["student_ids"]
        )

    # --------------------------------------------------
    # REMOVE CLASS ENTRIES FROM MANIFEST
    # --------------------------------------------------

    @staticmethod
    def _remove_class_manifest_entries(class_id, student_ids):

        try:

            with open(
                MANIFEST_PATH,
                "r",
                encoding="utf-8"
            ) as file:

                manifest = json.load(file)

        except FileNotFoundError:
            return

        except json.JSONDecodeError:

            logger.warning(
                "QR manifest is invalid; leaving it unchanged: %s",
                MANIFEST_PATH
            )

            return

        if not isinstance(manifest, dict):

            logger.warning(
                "QR manifest is not an object; leaving it unchanged: %s",
                MANIFEST_PATH
            )

            return

        student_ids = set(student_ids)

        retained = {}
        changed = False

        for token, entry in manifest.items():

            if not isinstance(entry, dict):
                retained[token] = entry
                continue

            try:
                entry_student_id = int(entry.get("student_id"))

            except (TypeError, ValueError):
                entry_student_id = None

            entry_class_id = entry.get("class_id")

            belongs_to_class = (
                entry_class_id is not None
                and str(entry_class_id) == str(class_id)
            )

            belongs_to_exclusive_student = (
                entry_student_id in student_ids
                and (
                    entry_class_id is None
                    or str(entry_class_id) == str(class_id)
                )
            )

            if belongs_to_class or belongs_to_exclusive_student:
                changed = True
                continue

            retained[token] = entry

        if not changed:
            return

        temporary_path = None

        try:

            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=str(MANIFEST_PATH.parent),
                prefix=f"{MANIFEST_PATH.name}.",
                suffix=".tmp",
                delete=False
            ) as file:

                temporary_path = Path(file.name)

                json.dump(
                    retained,
                    file,
                    indent=4
                )

                file.write("\n")

            os.replace(
                temporary_path,
                MANIFEST_PATH
            )

            temporary_path = None

        finally:

            if temporary_path is not None:

                try:
                    temporary_path.unlink()

                except FileNotFoundError:
                    pass

    # --------------------------------------------------
    # WRITE A4 LANDSCAPE PDF
    # TWO CARDS PER PAGE
    # --------------------------------------------------

    @staticmethod
    def _write_pdf(cards, target_path):

        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.units import cm
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfgen import canvas

        page_width, page_height = landscape(A4)

        pdf = canvas.Canvas(
            str(target_path),
            pagesize=landscape(A4)
        )

        # Exact QR width in PDF points
        qr_width_pt = TARGET_QR_SIZE_CM * cm

        for page_start in range(0, len(cards), 2):

            for position in range(2):

                card_index = page_start + position

                if card_index >= len(cards):
                    break

                card = cards[card_index]

                with Image.open(card["card_path"]) as source_image:

                    image = source_image.convert("RGB")

                    scale = image.width / CARD_WIDTH

                    qr_size_px = round(
                        QR_SIZE * scale
                    )

                    qr_top_px = round(
                        CARD_QR_TOP * scale
                    )

                    marker_size_px = round(
                        ORIENTATION_MARKER_SIZE * scale
                    )

                    marker_gap_px = max(
                        1,
                        round(ORIENTATION_MARKER_GAP * scale)
                    )

                    qr_x = (
                        image.width - qr_size_px
                    ) // 2

                    marker_y = (
                        qr_top_px
                        - marker_size_px
                        - marker_gap_px
                    )

                    # Crop includes marker and QR.
                    # QR itself remains exactly 14.5 x 14.5 cm.
                    crop = image.crop((
                        qr_x,
                        marker_y,
                        qr_x + qr_size_px,
                        qr_top_px + qr_size_px
                    ))

                    crop_height_pt = (
                        crop.height / qr_size_px
                    ) * qr_width_pt

                    # Two equal columns
                    column_center = (
                        position + 0.5
                    ) * (page_width / 2)

                    x_position = (
                        column_center - qr_width_pt / 2
                    )

                    total_height = (
                        crop_height_pt + 1.0 * cm
                    )

                    bottom_position = (
                        page_height - total_height
                    ) / 2

                    # Student ID below QR
                    pdf.setFont(
                        "Helvetica-Bold",
                        14
                    )

                    pdf.drawCentredString(
                        column_center,
                        bottom_position + 0.2 * cm,
                        card["student_qr_id"]
                    )

                    pdf.drawImage(
                        ImageReader(crop),
                        x_position,
                        bottom_position + 0.8 * cm,
                        width=qr_width_pt,
                        height=crop_height_pt
                    )

                    crop.close()
                    image.close()

            pdf.showPage()

        pdf.save()


# ==================================================
# MAIN PROGRAM
# ==================================================

if __name__ == "__main__":

    import database

    database.init_db()

    students = database.get_students()

    if not students:

        print("No registered students found.")

    else:

        generator = QRGenerator()

        pdf_path = generator.generate_pdf(students)

        print("----------------------------------")
        print("QR GENERATION COMPLETED")
        print("----------------------------------")
        print(f"Total students : {len(students)}")
        print(
            f"QR size        : "
            f"{TARGET_QR_SIZE_CM} x {TARGET_QR_SIZE_CM} cm"
        )
        print("Paper          : A4 Landscape")
        print("Cards per page : 2")
        print(f"PDF location   : {pdf_path}")
        print(f"Manifest       : {MANIFEST_PATH}")
        print("----------------------------------")
