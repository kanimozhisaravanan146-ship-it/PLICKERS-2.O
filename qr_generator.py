
import json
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
ORIENTATION_MARKER_GAP = 10
QR_TOP = 400
PDF_DPI = 300

from config import (
    CARD_WIDTH,
    CARD_HEIGHT,
    QR_SIZE
)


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

    def generate_qr(self, student_token, student_id):

        if not isinstance(student_token, str) or not student_token.strip():
            raise ValueError("Student token cannot be empty.")

        qr_path = QR_DIR / f"student_{student_id:04d}.png"
        if qr_path.is_file():
            cached = cv2.imread(str(qr_path))
            if cached is not None:
                try:
                    payload, _, _ = cv2.QRCodeDetector().detectAndDecode(cached)
                except cv2.error:
                    payload = None
                if payload == f"ROTQR:{student_token}":
                    with Image.open(qr_path) as existing:
                        return existing.convert("RGB"), qr_path

        qr_content = f"ROTQR:{student_token}"
        qr = qrcode.QRCode(
            version=None,
            error_correction=qrcode.constants.ERROR_CORRECT_H,
            box_size=12,
            border=4
        )

        qr.add_data(qr_content)
        qr.make(fit=True)

        qr_image = qr.make_image(
            fill_color="black",
            back_color="white"
        ).convert("RGB")

        qr_image = qr_image.resize(
            (QR_SIZE, QR_SIZE),
            Image.Resampling.NEAREST
        )

        qr_image.save(qr_path)

        return qr_image, qr_path

    # --------------------------------------------------
    # GENERATE RED ORIENTATION MARKER
    # --------------------------------------------------

    def generate_orientation_marker(self):
        marker_image = Image.new(
            "RGB",
            (ORIENTATION_MARKER_SIZE, ORIENTATION_MARKER_SIZE),
            "white"
        )
        draw = ImageDraw.Draw(marker_image)
        draw.ellipse(
            (0, 0, ORIENTATION_MARKER_SIZE - 1, ORIENTATION_MARKER_SIZE - 1),
            fill=(255, 0, 0)
        )
        return marker_image

    # --------------------------------------------------
    # GENERATE PRINTABLE CARD
    # --------------------------------------------------

    def generate_card(self, student, card_number):

        student_id = student["id"]
        student_name = student["student_name"]
        student_token = student["student_token"]
        student_code = student.get("student_code")

        qr_image, qr_path = self.generate_qr(student_token, student_id)

        marker_image = self.generate_orientation_marker()

        card = Image.new(
            "RGB",
            (CARD_WIDTH, CARD_HEIGHT),
            "white"
        )

        draw = ImageDraw.Draw(card)

        try:
            title_font = ImageFont.truetype(
                "arial.ttf", 48
            )

            text_font = ImageFont.truetype(
                "arial.ttf", 30
            )

        except OSError:

            title_font = ImageFont.load_default()
            text_font = ImageFont.load_default()

        def draw_centered(text, y, font):
            text_box = draw.textbbox((0, 0), text, font=font)
            text_width = text_box[2] - text_box[0]
            draw.text(
                ((CARD_WIDTH - text_width) // 2, y),
                text,
                fill="black",
                font=font
            )

        # Title
        title = "PLICKERS 2.0"
        draw_centered(title, 25, title_font)
        draw_centered(f"STUDENT ID: {student_id}", 90, text_font)

        name_font = text_font
        if student_name:
            while True:
                name_box = draw.textbbox(
                    (0, 0),
                    student_name,
                    font=name_font
                )
                if name_box[2] - name_box[0] <= CARD_WIDTH - 80:
                    break

                font_size = getattr(name_font, "size", 0)
                if font_size <= 18:
                    break

                try:
                    name_font = ImageFont.truetype(
                        "arial.ttf",
                        font_size - 2
                    )
                except OSError:
                    name_font = ImageFont.load_default()
                    break

            draw_centered(student_name, 135, name_font)

        if student_code:
            draw_centered(f"STUDENT CODE: {student_code}", 175, text_font)

        # The red circle stays within 300 px of the QR centre for the scanner.
        marker_x = (CARD_WIDTH - ORIENTATION_MARKER_SIZE) // 2
        marker_y = QR_TOP - ORIENTATION_MARKER_SIZE - ORIENTATION_MARKER_GAP

        card.paste(
            marker_image,
            (marker_x, marker_y)
        )

        # QR code below the orientation marker.
        qr_x = (CARD_WIDTH - QR_SIZE) // 2
        qr_y = QR_TOP

        card.paste(
            qr_image,
            (qr_x, qr_y)
        )

        # Card number for human reference.
        draw_centered(f"CARD {card_number:03d}", 930, text_font)

        # Orientation instructions.
        draw_centered("Rotate card to select your answer", 990, text_font)
        draw_centered("TOP A | RIGHT B | BOTTOM C | LEFT D", 1050, text_font)

        # Save printable card.
        card_path = CARD_DIR / f"student_{student_id:04d}.png"

        card.save(card_path)

        return {
            "card_number": card_number,
            "student_id": student_id,
            "student_name": student_name,
            "student_token": student_token,
            "qr_path": str(qr_path),
            "card_path": str(card_path)
        }

    # --------------------------------------------------
    # GENERATE ANY NUMBER OF CARDS
    # --------------------------------------------------

    def generate_cards(self, students):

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
            result = self.generate_card(student, number)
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

    def generate_pdf(self, students, pdf_path=None):
        cards = self.generate_cards(students)
        page_width = round(210 / 25.4 * PDF_DPI)
        page_height = round(297 / 25.4 * PDF_DPI)
        margin = round(10 / 25.4 * PDF_DPI)
        gutter = round(5 / 25.4 * PDF_DPI)
        card_width = (page_width - 2 * margin - gutter) // 2
        card_height = round(card_width * CARD_HEIGHT / CARD_WIDTH)
        row_gap = gutter
        grid_height = 2 * card_height + row_gap
        top = (page_height - grid_height) // 2
        pages = []

        for first in range(0, len(cards), 4):
            page = Image.new("RGB", (page_width, page_height), "white")
            page_draw = ImageDraw.Draw(page)

            for slot, card_info in enumerate(cards[first:first + 4]):
                row, column = divmod(slot, 2)
                x = margin + column * (card_width + gutter)
                y = top + row * (card_height + row_gap)

                with Image.open(card_info["card_path"]) as card_image:
                    resized = card_image.convert("RGB").resize(
                        (card_width, card_height),
                        Image.Resampling.LANCZOS
                    )
                    page.paste(resized, (x, y))

                page_draw.rectangle(
                    (x, y, x + card_width - 1, y + card_height - 1),
                    outline=(160, 160, 160),
                    width=2
                )

            pages.append(page)

        target_path = Path(pdf_path) if pdf_path else PDF_PATH
        target_path.parent.mkdir(parents=True, exist_ok=True)
        pages[0].save(
            target_path,
            format="PDF",
            resolution=PDF_DPI,
            save_all=True,
            append_images=pages[1:]
        )
        return target_path


# --------------------------------------------------
# MAIN PROGRAM
# --------------------------------------------------

if __name__ == "__main__":
    import database

    database.init_db()
    students = database.get_students()
    pdf_path = QRGenerator().generate_pdf(students)
    print(f"Generated {len(students)} student cards: {pdf_path}")
