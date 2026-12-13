/* Global UI initialization: Lucide icons, responsive sidebar drawer, form loading states */

document.addEventListener("DOMContentLoaded", () => {
  if (window.lucide) {
    window.lucide.createIcons();
  }

  // Mobile sidebar drawer toggle
  const sidebar = document.getElementById("portalSidebar");
  const backdrop = document.getElementById("sidebarBackdrop");
  const openBtn = document.getElementById("sidebarToggleBtn");
  const closeBtn = document.getElementById("sidebarCloseBtn");

  function openSidebar() {
    if (sidebar) sidebar.classList.add("open");
    if (backdrop) backdrop.classList.add("show");
  }

  function closeSidebar() {
    if (sidebar) sidebar.classList.remove("open");
    if (backdrop) backdrop.classList.remove("show");
  }

  if (openBtn) openBtn.addEventListener("click", openSidebar);
  if (closeBtn) closeBtn.addEventListener("click", closeSidebar);
  if (backdrop) backdrop.addEventListener("click", closeSidebar);

  // Loading indicator on standard form submissions
  document.querySelectorAll("form[data-loading='true']").forEach((form) => {
    form.addEventListener("submit", (event) => {
      if (!form.checkValidity()) {
        event.preventDefault();
        event.stopPropagation();
        form.classList.add("was-validated");
        return;
      }
      form.classList.add("is-submitting");
      const submitBtn = form.querySelector("button[type='submit'][data-loading-btn]");
      if (submitBtn) {
        submitBtn.disabled = true;
        const loadingText = submitBtn.getAttribute("data-loading-text") || "Processing...";
        submitBtn.dataset.originalHtml = submitBtn.innerHTML;
        submitBtn.innerHTML = `<span class="spinner-border spinner-border-sm me-2" role="status" aria-hidden="true"></span>${loadingText}`;
      }
    });
  });

  // Auto-dismiss non-persistent alerts after 6 seconds
  document.querySelectorAll(".alert[data-autohide='true']").forEach((alertEl) => {
    setTimeout(() => {
      const bsAlert = bootstrap.Alert.getOrCreateInstance(alertEl);
      bsAlert.close();
    }, 6000);
  });
});
