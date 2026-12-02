"use strict";

(() => {
    const video = document.getElementById("video");
    if (!video) return;
    const canvas = document.getElementById("canvas");
    const startButton = document.getElementById("startCamera");
    const pauseButton = document.getElementById("pauseCamera");
    const stopButton = document.getElementById("stopCamera");
    const statusText = document.getElementById("scannerStatus");
    const scanLog = document.getElementById("scanLog");
    const seenStudentIds = new Set();
    const scanInterval = 400;
    let cameraStream = null;
    let scanning = false;
    let scanBusy = false;
    let scanTimer = null;
    let sessionTimer = null;
    let context = null;

    async function api(url, options = {}) {
        const response = await fetch(url, options);
        let data;
        try {
            data = await response.json();
        } catch {
            throw new Error("The server returned an invalid response.");
        }
        if (!response.ok) throw new Error(data.error || data.message || "Server request failed.");
        return data;
    }

    function setCameraStatus(text, active = false) {
        statusText.textContent = text;
        document.getElementById("cameraStatusLabel").textContent =
            cameraStream ? (scanning ? "Scanning" : "Camera paused") : "Camera stopped";
        document.getElementById("cameraIndicator").classList.toggle("camera-live", active);
        document.getElementById("scanIndicator").textContent =
            scanning ? "Scanning" : cameraStream ? "Paused" : "Standby";
        document.getElementById("scanIndicator").classList.toggle("is-scanning", scanning);
        document.querySelector(".camera-card").classList.toggle("scanning-active", scanning);
    }

    function addLog(message, type = "") {
        const placeholder = scanLog.querySelector(".activity-empty");
        if (placeholder) placeholder.remove();
        const item = document.createElement("li");
        item.className = type;
        item.textContent = `${new Date().toLocaleTimeString()} · ${message}`;
        scanLog.prepend(item);
        while (scanLog.children.length > 12) scanLog.lastElementChild.remove();
        document.getElementById("activityPulse").classList.add("pulse-on");
        window.setTimeout(() => document.getElementById("activityPulse").classList.remove("pulse-on"), 450);
    }

    async function updateProgress() {
        if (!context || !context.question) return;
        try {
            let summary;
            if (context.test) {
                const result = await api(`/api/tests/${context.test.id}/results`);
                const report = result.report;
                const currentAnswers = report.students.map(student =>
                    student.answers[context.test.current_position - 1]
                );
                const answered = currentAnswers.filter(answer =>
                    answer && answer.status !== "unanswered"
                ).length;
                const correct = currentAnswers.filter(answer =>
                    answer && answer.status === "correct"
                ).length;
                summary = {
                    total_students: report.students.length,
                    submitted: answered,
                    correct,
                    unanswered: report.students.length - answered
                };
            } else {
                const result = await api(`/api/results?question_id=${encodeURIComponent(context.question.id)}`);
                summary = result.summary;
            }
            const total = Number(summary.total_students) || 0;
            const submitted = Number(summary.submitted) || 0;
            const percentage = total ? Math.round(submitted / total * 100) : 0;
            document.getElementById("responsesCount").textContent = submitted;
            document.getElementById("correctCount").textContent = Number(summary.correct) || 0;
            document.getElementById("unansweredCount").textContent =
                summary.unanswered === undefined ? Math.max(0, total - submitted) : summary.unanswered;
            document.getElementById("progressText").textContent = `${percentage}% of class · ${total} students`;
            document.getElementById("progressBar").style.width = `${percentage}%`;
            document.getElementById("detectedCount").textContent = Math.max(seenStudentIds.size, submitted);
            // Automatically stop when every student has responded
if (total > 0 && submitted >= total && scanning) {
    stopCamera();

    startButton.disabled = true;
    startButton.textContent = "All students responded";

    setCameraStatus(
        `Scanning completed! All ${total} students have submitted their answers.`,
        false
    );

    addLog(`Class scanning completed: ${submitted}/${total} responses received.`);
}
        } catch (error) {
            setCameraStatus(`Unable to refresh response progress: ${error.message}`, false);
        }
    }

    async function updateSession() {
        try {
            const result = await api("/api/active-question");
            context = { question: result.question, test: result.test };
            const classLabel = document.getElementById("activeClass");
            const testLabel = document.getElementById("activeTest");
            const questionLabel = document.getElementById("activeQuestion");
            if (result.test) {
                classLabel.textContent = `${result.test.class_name} — ${result.test.section}`;
                testLabel.textContent = result.test.test_name;
                questionLabel.textContent = result.question
                    ? `Q${result.test.current_position}: ${result.question.question_text}`
                    : "No active question";
            } else if (result.question) {
                classLabel.textContent = "Legacy question session";
                testLabel.textContent = "Standalone question";
                questionLabel.textContent = `Q${result.question.id}: ${result.question.question_text}`;
            } else {
                classLabel.textContent = "No active test";
                testLabel.textContent = "Start a test from the Tests page";
                questionLabel.textContent = "No question active";
            }
            await updateProgress();
        } catch (error) {
            setCameraStatus(`Unable to load session: ${error.message}`, false);
        }
    }

    function processScanResult(result) {
        const student = result.student_name || "Unknown student";
        const answer = result.answer || "—";
        if (result.student_id !== undefined) seenStudentIds.add(Number(result.student_id));
        if (result.status === "recorded") {
            addLog(`${student}: answer ${answer} recorded (${result.is_correct ? "correct" : "wrong"})`, "scan-success");
        } else if (result.status === "duplicate") {
            addLog(`${student} already responded to this question.`, "scan-duplicate");
        } else if (result.status === "wrong_class") {
            addLog(`${student} is not on this test's class roster.`, "scan-error");
        } else if (result.status === "unknown_student") {
            addLog("Unknown student QR detected.", "scan-error");
        } else if (result.status === "invalid_qr" || result.status === "invalid_answer") {
            addLog("QR or answer orientation could not be validated.", "scan-error");
        } else if (result.status === "error") {
            addLog(result.message || "The response could not be processed.", "scan-error");
        }
    }

    async function scanFrame() {
        if (!scanning || scanBusy) return;
        scanBusy = true;
        try {
            if (video.readyState >= video.HAVE_CURRENT_DATA && video.videoWidth > 0) {
                canvas.width = video.videoWidth;
                canvas.height = video.videoHeight;
                canvas.getContext("2d", { willReadFrequently: true })
                    .drawImage(video, 0, 0, canvas.width, canvas.height);
                const blob = await new Promise(resolve =>
                    canvas.toBlob(resolve, "image/jpeg", 0.75)
                );
                if (!blob) throw new Error("Could not capture a camera frame.");
                const formData = new FormData();
                formData.append("frame", blob, "classroom.jpg");
                const result = await api("/api/scan-frame", { method: "POST", body: formData });
                if (Array.isArray(result.results)) result.results.forEach(processScanResult);
                if (result.status === "no_question") {
                    setCameraStatus("No question is active. Start a test before scanning answers.", true);
                } else if (result.status === "ok") {
                    setCameraStatus(result.results.length
                        ? `${result.detected} scan result(s) processed.`
                        : "Camera live · Looking for student QR cards…", true);
                }
            }
        } catch (error) {
            setCameraStatus(`Scanner error: ${error.message}`, true);
            addLog(error.message, "scan-error");
        } finally {
            scanBusy = false;
            if (scanning) scanTimer = window.setTimeout(scanFrame, scanInterval);
        }
    }

    async function startCamera() {
        if (cameraStream) {
            scanning = true;
            startButton.disabled = true;
            startButton.textContent = "Start scanning";
            pauseButton.disabled = false;
            stopButton.disabled = false;
            setCameraStatus("Scanning active. Responses are saved against the current question.", true);
            scanFrame();
            return;
        }
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
            setCameraStatus("Camera access is unavailable in this browser. Use localhost or HTTPS.", false);
            return;
        }
        try {
            setCameraStatus("Requesting camera permission…", false);
            cameraStream = await navigator.mediaDevices.getUserMedia({
                video: { facingMode: "environment", width: { ideal: 1280 }, height: { ideal: 720 } },
                audio: false
            });
            video.srcObject = cameraStream;
            await video.play();
            await updateSession();
            scanning = true;
            startButton.disabled = true;
            pauseButton.disabled = false;
            stopButton.disabled = false;
            setCameraStatus("Scanning active. Responses are saved against the current question.", true);
            scanFrame();
            sessionTimer = window.setInterval(updateSession, 2500);
        } catch (error) {
            stopCamera();
            setCameraStatus(`Unable to start camera: ${error.message}`, false);
        }
    }

    function pauseCamera() {
        if (!cameraStream) return;
        scanning = false;
        window.clearTimeout(scanTimer);
        startButton.disabled = false;
        startButton.textContent = "Resume scanning";
        pauseButton.disabled = true;
        setCameraStatus("Scanning paused. The camera preview remains active.", false);
    }

    function stopCamera() {
        scanning = false;
        window.clearTimeout(scanTimer);
        window.clearInterval(sessionTimer);
        if (cameraStream) cameraStream.getTracks().forEach(track => track.stop());
        cameraStream = null;
        video.srcObject = null;
        startButton.disabled = false;
        startButton.textContent = "Start scanning";
        pauseButton.disabled = true;
        stopButton.disabled = true;
        setCameraStatus("Camera stopped.", false);
    }

    startButton.addEventListener("click", startCamera);
    pauseButton.addEventListener("click", pauseCamera);
    stopButton.addEventListener("click", stopCamera);
    window.addEventListener("pagehide", stopCamera);
    updateSession();
})();
