
# PLICKERS-2.0
### Dynamic QR-Based Classroom Assessment System

## 1. Project Overview

PLICKERS-2.0 is a QR-based classroom assessment system designed to make classroom tests faster and easier.

The system allows teachers to conduct multiple-choice assessments by scanning students' QR cards using a single camera.

Unlike traditional individual QR scanning systems, PLICKERS-2.0 focuses on batch scanning, allowing multiple students to be identified in a single camera frame.

## 2. Problem Statement

Traditional classroom assessment systems may require teachers to scan students' response cards individually.

This process consumes time, especially when handling a large number of students.

PLICKERS-2.0 aims to overcome this limitation through multi-card QR detection and batch response processing.

## 3. Objectives

- Generate unique QR codes for students.
- Support a dynamic number of students.
- Detect multiple QR cards in a single camera frame.
- Identify student responses using marker orientation.
- Process and validate student answers.
- Store assessment results.
- Provide a teacher-friendly dashboard.

## 4. Key Features

### Dynamic QR Identification
Each student has a unique QR code for identification.

### Batch Scanning
The teacher can scan multiple student cards in one camera frame instead of scanning each card individually.

### Red Marker Orientation
The red marker acts as the reference point for identifying the selected answer.

Answer mapping:

| Marker Direction | Answer |
|---|---|
| Top | A |
| Right | B |
| Bottom | C |
| Left | D |

### Question Management
Teachers can manage questions and correct answers.

### Response Processing
Detected student responses are processed and validated.

### Result Management
Assessment results can be retrieved and displayed.

## 5. Technology Stack

| Component | Technology |
|---|---|
| Programming Language | Python |
| Backend Framework | Flask |
| Computer Vision | OpenCV |
| QR Code Generation | qrcode |
| Image Processing | NumPy |
| Frontend | HTML, CSS, JavaScript |
| Testing | Pytest |
| Database | SQLite (`rotqr.db`) |

## 6. Project Structure

```text
PLICKERS-2.0/
│
├── scanner/
│   ├── __init__.py
│   ├── answer_decoder.py
│   ├── camera.py
│   ├── marker_detector.py
│   ├── multi_card_scanner.py
│   ├── qr_detector.py
│   └── scan_validation.py
│
├── services/
│   ├── __init__.py
│   ├── question_service.py
│   ├── report_service.py
│   ├── response_processor.py
│   └── result_service.py
│
├── static/
│   ├── app_shell.js
│   ├── class_management.js
│   ├── dashboard_home.js
│   ├── dashboard.js
│   ├── question_bank.js
│   ├── question_import.js
│   ├── reports.js
│   ├── scanner.js
│   ├── test_workflow.js
│   └── style.css
│
├── templates/
│   ├── base.html
│   ├── classes.html
│   ├── index.html
│   ├── questions.html
│   ├── results.html
│   ├── scanner.html
│   └── tests.html
│
├── tests/
│   ├── test_answer_decoder.py
│   ├── test_api_routes.py
│   ├── test_classroom_workflow.py
│   ├── test_marker_detector.py
│   ├── test_qr_generator.py
│   ├── test_qr_detector.py
│   ├── test_question_import.py
│   └── test_response_processor.py
│
├── app.py
├── config.py
├── database.py
├── qr_generator.py
├── requirements.txt
├── README.md
└── .gitignore
```

## 7. Installation and Setup

### Step 1: Clone the Repository

```bash
git clone <YOUR_GITHUB_REPOSITORY_URL>
```

### Step 2: Navigate to the Project

```bash
cd PLICKERS-2.0
```

### Step 3: Create a Virtual Environment

```bash
python -m venv venv
```

### Step 4: Activate the Environment

Windows:

```bash
venv\Scripts\activate
```

### Step 5: Install Dependencies

```bash
pip install -r requirements.txt
```

### Step 6: Run the Application

```bash
python app.py
```

Open the application in your browser:

```text
http://127.0.0.1:5000
```

## 8. Testing

The project uses Pytest for testing individual modules.

Run all tests:

```bash
python -m pytest tests -v
```

Run a specific test:

```bash
python -m pytest tests/test_answer_decoder.py -v
```

## 9. Expected Outcome

PLICKERS-2.0 aims to provide a faster classroom assessment workflow by identifying multiple students and processing their answers through a single batch-scanning process.

The system is designed to support a dynamic number of students without restricting the classroom to a fixed student count.

## 10. Classroom Management and Assessment Workflow

The current Flask app also includes a local, single-teacher workflow for:

- Managing classes and sections, with archive/restore.
- Adding, editing, searching, and importing class rosters from CSV/XLSX.
- Generating class-scoped A4 QR-card PDFs using the existing `ROTQR:` payload
  and red orientation marker. Existing QR image files are reused.
- Managing and importing multiple-choice questions.
- Assigning an ordered question set to a class test.
- Starting, reviewing, and manually advancing one active question at a time.
- Keeping responses unique per student, question, and test.
- Reviewing completed results and downloading PDF and Excel reports.

The app does not currently have user accounts; each local application
installation is treated as one teacher's workspace.

### Database migration

The SQLite module uses the project-root `rotqr.db` file. Back it up before the
first start after upgrading:

```powershell
Copy-Item rotqr.db rotqr.db.backup
```

Initialize or apply the additive schema migration:

```powershell
.\.venv\Scripts\python.exe database.py
```

The migration adds class and test tables, class/student associations, test
roster snapshots, and test-scoped responses. Existing students, questions,
responses, and QR tokens are preserved. If the old database has students but
no classes, they are placed in a `Legacy Class` roster so their records remain
available. Existing global question and response routes remain supported.

Generated QR cards are written under `output\cards`; report files are written
under `output\reports`.

### Run the complete workflow

1. Install dependencies and initialize the database:

   ```powershell
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   .\.venv\Scripts\python.exe database.py
   ```
2. Start the server:

   ```powershell
   .\.venv\Scripts\python.exe app.py
   ```
3. Open `http://127.0.0.1:5000`.
4. Create a class, then add students manually or preview and confirm a roster
   import using the downloadable CSV template.
5. Download that class's student QR-card PDF. These cards keep the existing
   scanner payload and marker format.
6. Create or import questions. Imports require question text, all four
   options, and a correct-answer column.
7. Open **Tests**, choose a class, select questions in order, and save the test.
8. Start the test, then open **Scanner** and allow camera access. Scan cards
   for the active question; responses from students outside the test roster
   are rejected.
9. Review the current question results, manually choose **Next question**,
   and repeat. Finish the test to lock the session.
10. Open **Results & Reports** and download the completed test as PDF or XLSX.

Run the integration tests for class, test, QR, and export behavior with:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_classroom_workflow.py -v
```

## 11. Future Enhancements

- Improve multi-card detection accuracy.
- Optimize scanning speed.
- Add detailed assessment analytics.
- Support exportable student reports.
- Improve duplicate-response handling.

---

**Project:** PLICKERS-2.0  
**Category:** Educational Technology / Computer Vision  
**Backend:** Python Flask
