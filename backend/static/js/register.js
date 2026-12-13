/* Automatic USN Lookup & Mentor Identification on Student Registration */

document.addEventListener("DOMContentLoaded", () => {
  const usnInput = document.getElementById("usn");
  const lookupBtn = document.getElementById("lookupUsnBtn");
  const errorBox = document.getElementById("usnLookupError");
  const recordCard = document.getElementById("menteeRecordCard");
  const nameEl = document.getElementById("fetchedStudentName");
  const semEl = document.getElementById("fetchedSemester");
  const deptEl = document.getElementById("fetchedDepartment");
  const mentorEl = document.getElementById("fetchedMentorDisplay");

  if (!usnInput) return;

  async function lookupUsn() {
    const usn = (usnInput.value || "").trim().toUpperCase();
    usnInput.value = usn;

    if (!usn || usn.length < 5) {
      recordCard?.classList.add("d-none");
      errorBox?.classList.add("d-none");
      return;
    }

    try {
      const resp = await fetch(`/api/students/lookup-usn/${encodeURIComponent(usn)}`, {
        headers: { Accept: "application/json" },
      });
      const data = await resp.json();

      if (resp.ok && data.found && !data.already_registered && data.student) {
        if (errorBox) errorBox.classList.add("d-none");
        if (nameEl) nameEl.textContent = data.student.full_name || "-";
        if (semEl) semEl.textContent = `${data.student.semester} Semester`;
        if (deptEl) deptEl.textContent = data.student.department || "-";
        if (mentorEl) {
          mentorEl.textContent = data.student.mentor_name
            ? `${data.student.mentor_name} (${data.student.mentor_id})`
            : data.student.mentor_id;
        }
        recordCard?.classList.remove("d-none");
      } else {
        recordCard?.classList.add("d-none");
        if (errorBox) {
          errorBox.textContent =
            data.error || "Your student record is not available. Please contact your assigned mentor.";
          errorBox.classList.remove("d-none");
        }
      }
    } catch (_err) {
      recordCard?.classList.add("d-none");
      if (errorBox) {
        errorBox.textContent = "Unable to verify USN right now. Please try again.";
        errorBox.classList.remove("d-none");
      }
    }
  }

  usnInput.addEventListener("input", () => {
    usnInput.value = usnInput.value.toUpperCase();
  });

  usnInput.addEventListener("blur", lookupUsn);
  lookupBtn?.addEventListener("click", lookupUsn);

  if (usnInput.value.trim().length >= 5) {
    lookupUsn();
  }
});
