
import json
import logging
import math
import os
import tempfile
import zlib
from pathlib import Path

import cv2
import qrcode

from PIL import Image, ImageDraw, ImageFont


# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent

try:
    from config import OUTPUT_DIR, QR_FOLDER, CARD_FOLDER

    QR_DIR = Path(QR_FOLDER)
    CARD_DIR = Path(CARD_FOLDER)

except ImportError:
    OUTPUT_DIR = BASE_DIR / "output"
    QR_DIR = OUTPUT_DIR / "qr_codes"
    CARD_DIR = OUTPUT_DIR / "cards"

OUTPUT_DIR = Path(OUTPUT_DIR)
MANIFEST_PATH = OUTPUT_DIR / "qr_manifest.json"
PDF_PATH = OUTPUT_DIR / "student_qr_cards.pdf"

SYSTEM_NAME = "PLICKERS_2.0"

ORIENTATION_MARKER_SIZE = 72
ORIENTATION_MARKER_GAP = 5
QR_TOP = 320
PDF_DPI = 300

from config import (
    CARD_DEFAULT_SIZE_CM,
    CARD_QR_TOP,
    CARD_MIN_SIZE_CM,
    CARD_WIDTH,
    CARD_HEIGHT,
    QR_SIZE
)

QR_TOP = CARD_QR_TOP

logger = logging.getLogger(__name__)


def format_student_qr_id(student_id):
    return f"S{int(student_id):03d}"


# --------------------------------------------------
# QR GENERATOR CLASS
# --------------------------------------------------

class QRGenerator:

    def __init__(self):

        QR_DIR.mkdir(parents=True, exist_ok=True)
        CARD_DIR.mkdir(parents=True, exist_ok=True)
        MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)

    # --------------------------------------------------
    # GENERATE QR CODE
    # --------------------------------------------------

    def generate_qr(self, student_token, student_id, size=QR_SIZE):

        if not isinstance(student_token, str) or not student_token.strip():
            raise ValueError("Student token cannot be empty.")
        if isinstance(student_id, bool):
            raise ValueError("Student ID must be a positive integer.")
        try:
            student_id = int(student_id)
        except (TypeError, ValueError):
            raise ValueError("Student ID must be a positive integer.") from None
        if student_id <= 0:
            raise ValueError("Student ID must be a positive integer.")
        if not isinstance(size, int) or size <= 0:
            raise ValueError("QR image size must be a positive integer.")

        qr_identifier = format_student_qr_id(student_id)
        qr_path = QR_DIR / f"student_{student_id:04d}.png"
        if qr_path.is_file():
            cached = cv2.imread(str(qr_path))
            if cached is not None:
                try:
                    payload, _, _ = cv2.QRCodeDetector().detectAndDecode(cached)
                except cv2.error:
                    payload = None
                if payload == qr_identifier and cached.shape[:2] == (size, size):
                    with Image.open(qr_path) as existing:
                        return existing.convert("RGB"), qr_path

        qr = qrcode.QRCode(
            version=None,
            error_correction=qrcode.constants.ERROR_CORRECT_H,
            box_size=12,
            border=4
        )

        qr.add_data(qr_identifier)
        qr.make(fit=True)

        qr_image = qr.make_image(
            fill_color="black",
            back_color="white"
        ).convert("RGB")

        qr_image = qr_image.resize(
            (size, size),
            Image.Resampling.NEAREST
        )

        qr_image.save(qr_path)

        return qr_image, qr_path

    # --------------------------------------------------
    # GENERATE RED ORIENTATION MARKER
    # --------------------------------------------------

    def generate_orientation_marker(self, size=ORIENTATION_MARKER_SIZE):
        marker_image = Image.new(
            "RGB",
            (size, size),
            "white"
        )
        draw = ImageDraw.Draw(marker_image)
        draw.ellipse(
            (0, 0, size - 1, size - 1),
            fill=(255, 0, 0)
        )
        return marker_image

    # --------------------------------------------------
    # GENERATE PRINTABLE CARD
    # --------------------------------------------------

    def generate_card(self, student, card_number, card_size_cm=None):
        student_id = student["id"]
        student_name = student["student_name"]
        student_token = student["student_token"]
        card_size_cm = self._normalize_card_size(card_size_cm)
        card_width = round(card_size_cm / 2.54 * PDF_DPI)
        card_height = card_width
        scale = card_width / CARD_WIDTH
        qr_size = round(QR_SIZE * scale)
        marker_size = max(1, round(ORIENTATION_MARKER_SIZE * scale))
        qr_top = round(QR_TOP * scale)
        marker_gap = max(1, round(ORIENTATION_MARKER_GAP * scale))
        qr_identifier = format_student_qr_id(student_id)
        qr_image, qr_path = self.generate_qr(
            student_token,
            student_id,
            size=qr_size
        )
        marker_image = self.generate_orientation_marker(marker_size)
        card = Image.new("RGB", (card_width, card_height), "white")
        draw = ImageDraw.Draw(card)

        try:
            label_font = ImageFont.truetype(
                "arial.ttf",
                max(1, round(30 * scale))
            )
        except OSError:
            label_font = ImageFont.load_default()

        def draw_centered(text, y, font):
            text_box = draw.textbbox((0, 0), text, font=font)
            text_width = text_box[2] - text_box[0]
            draw.text(
                ((card_width - text_width) // 2, y),
                text,
                fill="black",
                font=font
            )

        marker_x = (card_width - marker_size) // 2
        marker_y = qr_top - marker_size - marker_gap
        card.paste(marker_image, (marker_x, marker_y))
        qr_x = (card_width - qr_size) // 2
        card.paste(qr_image, (qr_x, qr_top))

        label = qr_identifier
        while True:
            label_box = draw.textbbox((0, 0), label, font=label_font)
            if label_box[2] - label_box[0] <= card_width - round(40 * scale):
                break
            font_size = getattr(label_font, "size", 0)
            if font_size <= max(1, round(14 * scale)):
                break
            try:
                label_font = ImageFont.truetype(
                    "arial.ttf",
                    font_size - max(1, round(2 * scale))
                )
            except OSError:
                label_font = ImageFont.load_default()
                break

        draw_centered(
            label,
            card_height - round(48 * scale),
            label_font
        )

        card_path = CARD_DIR / f"student_{student_id:04d}.png"
        card.save(card_path, dpi=(PDF_DPI, PDF_DPI))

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
    # GENERATE ANY NUMBER OF CARDS
    # --------------------------------------------------

    def generate_cards(self, students, card_size_cm=None):

        if not isinstance(students, list) or not students:
            raise ValueError("At least one registered student is required.")

        normalized_students = []
        seen_ids = set()
        seen_tokens = set()

        for student in students:
            if not isinstance(student, dict):
                raise ValueError("Student records must be dictionaries.")

            try:
                student_id = int(student["id"])
                student_name = student.get("student_name", "")
                student_token = student["student_token"]
                student_code = student.get("student_code")
            except (KeyError, TypeError, ValueError):
                raise ValueError(
                    "Each student must have an ID and QR token."
                ) from None

            if student_id <= 0:
                raise ValueError("Student IDs must be positive integers.")
            if not isinstance(student_name, str):
                raise ValueError("Student names must be strings.")
            if not isinstance(student_token, str) or not student_token.strip():
                raise ValueError("Each student must have a QR token.")
            if student_id in seen_ids or student_token in seen_tokens:
                raise ValueError("Student IDs and QR tokens must be unique.")

            seen_ids.add(student_id)
            seen_tokens.add(student_token)
            normalized_students.append({
                "id": student_id,
                "student_name": student_name,
                "student_token": student_token,
                "student_code": student_code
            })

        card_size_cm = self._normalize_card_size(card_size_cm)
        results = []
        try:
            with open(MANIFEST_PATH, "r", encoding="utf-8") as file:
                manifest = json.load(file)
        except (OSError, ValueError):
            manifest = {}

        for number, student in enumerate(
            sorted(normalized_students, key=lambda item: item["id"]),
            start=1
        ):
            result = self.generate_card(student, number, card_size_cm)
            results.append(result)
            manifest[student["student_token"]] = {
                "student_id": student["id"],
                "student_name": student["student_name"],
                "student_code": student.get("student_code"),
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
                indent=4
            )

        return results

    @staticmethod
    def _normalize_card_size(card_size_cm):
        if card_size_cm is None:
            return CARD_DEFAULT_SIZE_CM
        try:
            size = float(card_size_cm)
        except (TypeError, ValueError):
            raise ValueError(
                f"Card side must be a number between {CARD_MIN_SIZE_CM} and 15 cm."
            ) from None
        if not math.isfinite(size) or not CARD_MIN_SIZE_CM <= size <= 15:
            raise ValueError(
                f"Card side must be between {CARD_MIN_SIZE_CM} and 15 cm."
            )
        return size

    def generate_pdf(self, students, pdf_path=None, size_cm=None):
        size_cm = self._normalize_card_size(size_cm)
        cards = self.generate_cards(students, card_size_cm=size_cm)
        target_path = Path(pdf_path) if pdf_path else PDF_PATH
        target_path.parent.mkdir(parents=True, exist_ok=True)
        self._write_individual_card_pdf(cards, target_path, size_cm)
        return target_path

    @staticmethod
    def get_class_cleanup_plan(
        class_id,
        student_ids,
        shared_student_ids=()
    ):
        class_id = int(class_id)
        shared_ids = {int(student_id) for student_id in shared_student_ids}
        exclusive_ids = {
            int(student_id) for student_id in student_ids
        } - shared_ids

        class_pdf_pattern = f"class_{class_id}_student_qr_cards*.pdf"
        paths = list(CARD_DIR.glob(class_pdf_pattern))
        for student_id in exclusive_ids:
            paths.extend((
                CARD_DIR / f"student_{student_id:04d}.png",
                QR_DIR / f"student_{student_id:04d}.png"
            ))

        return {
            "student_ids": exclusive_ids,
            "paths": paths
        }

    @staticmethod
    def cleanup_class_generated_files(class_id, cleanup_plan):
        for path in cleanup_plan["paths"]:
            if not path.is_file():
                continue
            try:
                path.unlink()
            except FileNotFoundError:
                pass

        QRGenerator._remove_class_manifest_entries(
            class_id,
            cleanup_plan["student_ids"]
        )

    @staticmethod
    def _remove_class_manifest_entries(class_id, student_ids):
        try:
            with open(MANIFEST_PATH, "r", encoding="utf-8") as file:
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
                json.dump(retained, file, indent=4)
                file.write("\n")
            os.replace(temporary_path, MANIFEST_PATH)
            temporary_path = None
        finally:
            if temporary_path is not None:
                try:
                    temporary_path.unlink()
                except FileNotFoundError:
                    pass
    
    @staticmethod
    def _write_individual_card_pdf(cards, target_path, size_cm):

        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.units import cm
        from reportlab.pdfgen import canvas
        from reportlab.lib.utils import ImageReader
        page_width_pt, page_height_pt = landscape(A4)

        pdf = canvas.Canvas(
            str(target_path),
            pagesize=landscape(A4)
        )

        qr_physical_cm = (QR_SIZE / CARD_WIDTH) * size_cm
        qr_width_pt = qr_physical_cm * cm

        for page_start in range(0, len(cards), 2):

            for position in range(2):

                card_index = page_start + position

                if card_index >= len(cards):
                    break

                card = cards[card_index]

                with Image.open(card["card_path"]) as image:
                    image = image.convert("RGB")

                    scale = image.width / CARD_WIDTH
                    qr_size_px = round(QR_SIZE * scale)
                    qr_top_px = round(QR_TOP * scale)

                    marker_size_px = round(
                        ORIENTATION_MARKER_SIZE * scale
                    )
                    marker_gap_px = round(
                        ORIENTATION_MARKER_GAP * scale
                    )

                    qr_x = (image.width - qr_size_px) // 2

                    marker_y = (
                        qr_top_px - marker_size_px - marker_gap_px
                    )

                    card_image = image.crop((
                        qr_x,
                        marker_y,
                        qr_x + qr_size_px,
                        qr_top_px + qr_size_px
                    ))

                crop_height_pt = (
                    card_image.height / qr_size_px
                ) * qr_width_pt

                column_center = (
                    position + 0.5
                ) * (page_width_pt / 2)

                x_position = column_center - qr_width_pt / 2

                total_height = crop_height_pt + 1.0 * cm

                bottom_position = (
                    page_height_pt - total_height
                ) / 2

                pdf.setFont("Helvetica-Bold", 16)

                pdf.drawCentredString(
                    column_center,
                    bottom_position + 0.2 * cm,
                    card["student_qr_id"]
                )

                pdf.drawImage(
                    ImageReader(card_image),
                    x_position,
                    bottom_position + 0.8 * cm,
                    width=qr_width_pt,
                    height=crop_height_pt
                )

                card_image.close()

            pdf.showPage()

        pdf.save()
# --------------------------------------------------
# MAIN PROGRAM
# --------------------------------------------------

if __name__ == "__main__":
    import database

    database.init_db()
    students = database.get_students()
    pdf_path = QRGenerator().generate_pdf(students)
    print(f"Generated {len(students)} student cards: {pdf_path}")
