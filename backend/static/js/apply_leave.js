/* Apply for Leave interactive logic:
 * - Duration & date auto-calculation
 * - Predefined reason formal sentence generator
 * - Multiple file upload queue with image previews, remove & replace, size/type validation
 * - Live formal leave letter preview modal + PDF preview/download + Print
 */

document.addEventListener("DOMContentLoaded", () => {
  const form = document.getElementById("leaveApplyForm");
  if (!form) return;

  const studentMeta = JSON.parse(document.getElementById("studentMetaJson").textContent);
  const categoriesList = JSON.parse(document.getElementById("docCategoriesJson").textContent);

  const leaveTypeEl = document.getElementById("leaveType");
  const durationEl = document.getElementById("leaveDuration");
  const startDateEl = document.getElementById("startDate");
  const endDateEl = document.getElementById("endDate");
  const halfDayGroupEl = document.getElementById("halfDaySessionGroup");
  const halfDayEl = document.getElementById("halfDaySession");
  const totalDaysDisplayEl = document.getElementById("totalDaysDisplay");
  const dateHintEl = document.getElementById("dateCalculationHint");

  const predefinedReasonEl = document.getElementById("predefinedReason");
  const reasonTextEl = document.getElementById("reasonText");
  const letterSubjectEl = document.getElementById("letterSubject");
  const letterRecipientEl = document.getElementById("letterRecipient");
  const letterBodyEl = document.getElementById("letterBody");
  const regenerateLetterBtn = document.getElementById("regenerateLetterBtn");

  // Track whether student manually edited letterBody
  let letterManuallyEdited = Boolean(letterBodyEl.value.trim());
  letterBodyEl.addEventListener("input", () => {
    letterManuallyEdited = true;
  });

  function formatReadableDate(iso) {
    if (!iso) return "—";
    const parts = iso.split("-");
    if (parts.length !== 3) return iso;
    const d = new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]));
    return d.toLocaleDateString("en-GB", { day: "2-digit", month: "long", year: "numeric" });
  }

  function syncDatesAndDays() {
    const duration = durationEl.value;
    const startVal = startDateEl.value;

    if (duration === "Half Day") {
      halfDayGroupEl.classList.remove("d-none");
      halfDayEl.required = true;
    } else {
      halfDayGroupEl.classList.add("d-none");
      halfDayEl.required = false;
    }

    if (["Full Day", "Half Day", "Permission for Late Arrival", "Early Departure"].includes(duration)) {
      if (startVal) {
        endDateEl.value = startVal;
      }
      endDateEl.readOnly = true;
      endDateEl.classList.add("bg-light");
    } else {
      endDateEl.readOnly = false;
      endDateEl.classList.remove("bg-light");
      if (startVal && (!endDateEl.value || endDateEl.value < startVal)) {
        endDateEl.value = startVal;
      }
    }

    const endVal = endDateEl.value;
    if (!startVal || !endVal) {
      totalDaysDisplayEl.textContent = "0 Days";
      return 0;
    }

    const sDate = new Date(startVal + "T00:00:00");
    const eDate = new Date(endVal + "T00:00:00");
    if (eDate < sDate) {
      totalDaysDisplayEl.textContent = "Invalid range";
      dateHintEl.textContent = "End date cannot be earlier than start date.";
      dateHintEl.classList.add("text-danger");
      return 0;
    }

    dateHintEl.classList.remove("text-danger");
    if (duration === "Half Day") {
      totalDaysDisplayEl.textContent = "0.5 Day";
      dateHintEl.textContent = `Half Day (${halfDayEl.value || "Select session"})`;
      return 0.5;
    }
    if (["Permission for Late Arrival", "Early Departure"].includes(duration)) {
      totalDaysDisplayEl.textContent = "0.5 Day";
      dateHintEl.textContent = `${duration} permission on single date`;
      return 0.5;
    }
    if (duration === "Full Day") {
      totalDaysDisplayEl.textContent = "1 Day";
      dateHintEl.textContent = "Single full academic day";
      return 1;
    }

    const diffDays = Math.round((eDate - sDate) / (1000 * 60 * 60 * 24)) + 1;
    totalDaysDisplayEl.textContent = diffDays === 1 ? "1 Day" : `${diffDays} Days`;
    dateHintEl.textContent =
      diffDays < 2
        ? "Select an end date after start date for Multiple Days leave."
        : `Calculated across ${diffDays} calendar day(s)`;
    return diffDays;
  }

  function composeLetterBody() {
    const leaveType = leaveTypeEl.value || "Leave";
    const duration = durationEl.value || "Full Day";
    const startVal = startDateEl.value;
    const endVal = endDateEl.value || startVal;
    const days = syncDatesAndDays();
    const sessionVal = duration === "Half Day" ? halfDayEl.value : "";

    let datePhrase = startVal ? `on ${formatReadableDate(startVal)}` : "on the requested date";
    if (startVal && endVal && startVal !== endVal) {
      datePhrase = `from ${formatReadableDate(startVal)} to ${formatReadableDate(endVal)}`;
    }
    if (sessionVal) {
      datePhrase += ` (${sessionVal} session)`;
    }

    const reason =
      reasonTextEl.value.trim() ||
      "Due to unavoidable circumstances, I will be unable to attend regular classes during this period.";
    const daysText = days === 0.5 ? "0.5 day" : `${days || 1} day(s)`;

    return (
      `I am ${studentMeta.full_name} (USN: ${studentMeta.usn}), a student of ${studentMeta.semester} Semester, ` +
      `Section ${studentMeta.section} in the Department of ${studentMeta.department}. ` +
      `I am writing to formally request ${leaveType} (${duration}) ${datePhrase} for a total of ${daysText}.\n\n` +
      `${reason}`
    );
  }

  function refreshAutoLetterIfUntouched() {
    if (!letterManuallyEdited) {
      letterBodyEl.value = composeLetterBody();
    }
  }

  predefinedReasonEl.addEventListener("change", () => {
    const selectedOpt = predefinedReasonEl.options[predefinedReasonEl.selectedIndex];
    const sentence = selectedOpt ? selectedOpt.getAttribute("data-sentence") : "";
    if (sentence) {
      reasonTextEl.value = sentence;
      if (!letterSubjectEl.value.trim() || letterSubjectEl.value.startsWith("Request for")) {
        const lt = leaveTypeEl.value || "Leave";
        letterSubjectEl.value = `Request for ${lt}`;
      }
      refreshAutoLetterIfUntouched();
    }
  });

  [leaveTypeEl, durationEl, startDateEl, endDateEl, halfDayEl, reasonTextEl].forEach((el) => {
    el.addEventListener("change", () => {
      syncDatesAndDays();
      refreshAutoLetterIfUntouched();
    });
  });

  reasonTextEl.addEventListener("input", refreshAutoLetterIfUntouched);

  if (regenerateLetterBtn) {
    regenerateLetterBtn.addEventListener("click", () => {
      letterManuallyEdited = false;
      letterBodyEl.value = composeLetterBody();
    });
  }

  syncDatesAndDays();
  if (!letterBodyEl.value.trim()) {
    letterBodyEl.value = composeLetterBody();
  }

  // ---------- Supporting Documents Queue (Multi-upload, Preview, Remove, Replace) ----------
  const fileInputEl = document.getElementById("documentFileInput");
  const dropzoneEl = document.getElementById("uploadDropzone");
  const docQueueEl = document.getElementById("documentQueue");
  const docErrorAlertEl = document.getElementById("docClientError");
  const replaceInputEl = document.getElementById("replaceFileInput");

  const ALLOWED_EXTS = ["pdf", "jpg", "jpeg", "png"];
  const MAX_FILE_BYTES = 5 * 1024 * 1024;
  let queuedDocs = []; // { file, category, previewUrl }
  let replaceTargetIdx = null;

  function showDocError(msg) {
    if (!msg) {
      docErrorAlertEl.classList.add("d-none");
      docErrorAlertEl.textContent = "";
      return;
    }
    docErrorAlertEl.textContent = msg;
    docErrorAlertEl.classList.remove("d-none");
  }

  function validateFile(file) {
    const name = file.name || "";
    const ext = name.includes(".") ? name.split(".").pop().toLowerCase() : "";
    if (!ALLOWED_EXTS.includes(ext)) {
      return `Unsupported file '${name}'. Allowed formats: PDF, JPG, JPEG, PNG.`;
    }
    if (file.size <= 0) {
      return `File '${name}' is empty.`;
    }
    if (file.size > MAX_FILE_BYTES) {
      return `File '${name}' exceeds the 5 MB per-file limit.`;
    }
    return null;
  }

  function inferCategory(leaveType) {
    const map = {
      "Medical / Sick Leave": "Medical Certificate",
      "Medical Leave": "Medical Certificate",
      "Technical Event / Hackathon": "Hackathon Invitation",
      "Hackathon / Competition": "Hackathon Invitation",
      "Workshop / Seminar": "Workshop Certificate",
      "Other Academic Events": "Event Participation Proof",
      "Sports Event": "Event Participation Proof",
    };
    return map[leaveType] || "Other Document";
  }

  function formatBytes(bytes) {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  function syncHiddenFileInput() {
    const dt = new DataTransfer();
    queuedDocs.forEach((item) => dt.items.add(item.file));
    fileInputEl.files = dt.files;
  }

  function renderDocQueue() {
    docQueueEl.innerHTML = "";
    if (queuedDocs.length === 0) {
      docQueueEl.innerHTML = `<div class="text-muted small py-2">No supporting documents attached yet.</div>`;
      return;
    }

    queuedDocs.forEach((item, idx) => {
      const row = document.createElement("div");
      row.className = "doc-queue-item flex-wrap flex-md-nowrap";

      const thumbHtml = item.previewUrl
        ? `<img src="${item.previewUrl}" alt="Preview">`
        : `<i data-lucide="file-text"></i>`;

      const optionsHtml = categoriesList
        .map(
          (cat) =>
            `<option value="${cat}" ${cat === item.category ? "selected" : ""}>${cat}</option>`
        )
        .join("");

      row.innerHTML = `
        <div class="doc-thumb">${thumbHtml}</div>
        <div class="flex-grow-1 min-w-0">
          <div class="fw-semibold text-truncate small">${item.file.name}</div>
          <div class="text-muted" style="font-size: 0.78rem;">${formatBytes(item.file.size)}</div>
        </div>
        <div style="min-width: 190px;">
          <select name="document_categories" class="form-select form-select-sm doc-cat-select" data-idx="${idx}">
            ${optionsHtml}
          </select>
        </div>
        <div class="d-flex gap-1">
          <button type="button" class="btn btn-sm btn-outline-secondary replace-doc-btn" data-idx="${idx}" title="Replace file">
            Replace
          </button>
          <button type="button" class="btn btn-sm btn-outline-danger remove-doc-btn" data-idx="${idx}" title="Remove file">
            Remove
          </button>
        </div>
      `;
      docQueueEl.appendChild(row);
    });

    if (window.lucide) window.lucide.createIcons();

    docQueueEl.querySelectorAll(".doc-cat-select").forEach((sel) => {
      sel.addEventListener("change", (e) => {
        const i = Number(e.target.dataset.idx);
        queuedDocs[i].category = e.target.value;
      });
    });

    docQueueEl.querySelectorAll(".remove-doc-btn").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        const i = Number(e.currentTarget.dataset.idx);
        if (queuedDocs[i].previewUrl) URL.revokeObjectURL(queuedDocs[i].previewUrl);
        queuedDocs.splice(i, 1);
        syncHiddenFileInput();
        renderDocQueue();
      });
    });

    docQueueEl.querySelectorAll(".replace-doc-btn").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        replaceTargetIdx = Number(e.currentTarget.dataset.idx);
        replaceInputEl.value = "";
        replaceInputEl.click();
      });
    });
  }

  function addFilesToQueue(fileList) {
    showDocError(null);
    const errors = [];
    Array.from(fileList).forEach((file) => {
      const err = validateFile(file);
      if (err) {
        errors.push(err);
        return;
      }
      const isImg = file.type.startsWith("image/") || /\.(jpg|jpeg|png)$/i.test(file.name);
      const previewUrl = isImg ? URL.createObjectURL(file) : null;
      queuedDocs.push({
        file,
        category: inferCategory(leaveTypeEl.value),
        previewUrl,
      });
    });
    if (errors.length) {
      showDocError(errors.join(" "));
    }
    syncHiddenFileInput();
    renderDocQueue();
  }

  dropzoneEl.addEventListener("click", () => fileInputEl.click());
  dropzoneEl.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropzoneEl.classList.add("dragover");
  });
  dropzoneEl.addEventListener("dragleave", () => dropzoneEl.classList.remove("dragover"));
  dropzoneEl.addEventListener("drop", (e) => {
    e.preventDefault();
    dropzoneEl.classList.remove("dragover");
    if (e.dataTransfer && e.dataTransfer.files.length) {
      addFilesToQueue(e.dataTransfer.files);
    }
  });

  fileInputEl.addEventListener("change", (e) => {
    if (e.target.files.length) {
      // Merge newly picked files with existing queue
      const picked = Array.from(e.target.files);
      addFilesToQueue(picked);
    }
  });

  replaceInputEl.addEventListener("change", (e) => {
    if (replaceTargetIdx === null || !e.target.files.length) return;
    showDocError(null);
    const newFile = e.target.files[0];
    const err = validateFile(newFile);
    if (err) {
      showDocError(err);
      return;
    }
    const existing = queuedDocs[replaceTargetIdx];
    if (existing.previewUrl) URL.revokeObjectURL(existing.previewUrl);
    const isImg = newFile.type.startsWith("image/") || /\.(jpg|jpeg|png)$/i.test(newFile.name);
    queuedDocs[replaceTargetIdx] = {
      file: newFile,
      category: existing.category,
      previewUrl: isImg ? URL.createObjectURL(newFile) : null,
    };
    replaceTargetIdx = null;
    syncHiddenFileInput();
    renderDocQueue();
  });

  renderDocQueue();

  // ---------- Live Leave Letter Preview Modal, Print & Draft PDF Download ----------
  const previewModalEl = document.getElementById("letterPreviewModal");
  const previewBtn = document.getElementById("previewLetterBtn");
  const downloadDraftPdfBtn = document.getElementById("downloadDraftPdfBtn");
  const printPreviewBtn = document.getElementById("printLetterPreviewBtn");
  const modalDownloadPdfBtn = document.getElementById("modalDownloadPdfBtn");

  function populateLetterModal() {
    const startVal = startDateEl.value;
    const endVal = endDateEl.value || startVal;
    const duration = durationEl.value || "Full Day";
    const session = duration === "Half Day" ? ` (${halfDayEl.value})` : "";
    let dateText = formatReadableDate(startVal);
    if (startVal && endVal && startVal !== endVal) {
      dateText = `${formatReadableDate(startVal)} to ${formatReadableDate(endVal)}`;
    }
    dateText += session;

    document.getElementById("pvAppDate").textContent = new Date().toLocaleDateString("en-GB", {
      day: "2-digit",
      month: "long",
      year: "numeric",
    });
    document.getElementById("pvRecipient").textContent =
      letterRecipientEl.value.trim() || "The Class Mentor";
    document.getElementById("pvSubject").textContent =
      letterSubjectEl.value.trim() || "Request for Leave";
    document.getElementById("pvLeaveType").textContent = leaveTypeEl.value || "—";
    document.getElementById("pvLeaveDates").textContent = dateText;
    document.getElementById("pvTotalDays").textContent = totalDaysDisplayEl.textContent;
    document.getElementById("pvReason").textContent = reasonTextEl.value.trim() || "—";

    const bodyContainer = document.getElementById("pvLetterBody");
    bodyContainer.innerHTML = "";
    const paragraphs = (letterBodyEl.value.trim() || composeLetterBody())
      .split("\n")
      .map((p) => p.trim())
      .filter(Boolean);
    paragraphs.forEach((p) => {
      const pEl = document.createElement("p");
      pEl.className = "mb-2";
      pEl.textContent = p;
      bodyContainer.appendChild(pEl);
    });
  }

  if (previewBtn && previewModalEl) {
    previewBtn.addEventListener("click", () => {
      populateLetterModal();
      const modal = bootstrap.Modal.getOrCreateInstance(previewModalEl);
      modal.show();
    });
  }

  function submitDraftPdf(download) {
    const pdfForm = document.getElementById("draftPdfForm");
    if (!pdfForm) return;
    pdfForm.querySelector("[name='leave_type']").value = leaveTypeEl.value;
    pdfForm.querySelector("[name='leave_duration']").value = durationEl.value;
    pdfForm.querySelector("[name='start_date']").value = startDateEl.value;
    pdfForm.querySelector("[name='end_date']").value = endDateEl.value;
    pdfForm.querySelector("[name='half_day_session']").value = halfDayEl.value;
    pdfForm.querySelector("[name='reason_text']").value = reasonTextEl.value;
    pdfForm.querySelector("[name='letter_recipient']").value = letterRecipientEl.value;
    pdfForm.querySelector("[name='letter_subject']").value = letterSubjectEl.value;
    pdfForm.querySelector("[name='letter_body']").value = letterBodyEl.value;
    pdfForm.querySelector("[name='download']").value = download ? "1" : "0";
    pdfForm.target = download ? "_self" : "_blank";
    pdfForm.submit();
  }

  if (downloadDraftPdfBtn) {
    downloadDraftPdfBtn.addEventListener("click", () => submitDraftPdf(true));
  }
  if (modalDownloadPdfBtn) {
    modalDownloadPdfBtn.addEventListener("click", () => submitDraftPdf(true));
  }
  if (printPreviewBtn) {
    printPreviewBtn.addEventListener("click", () => {
      populateLetterModal();
      window.print();
    });
  }
});
