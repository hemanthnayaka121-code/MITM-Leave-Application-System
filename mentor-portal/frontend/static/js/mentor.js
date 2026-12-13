document.addEventListener("DOMContentLoaded", () => {
  if (window.lucide) {
    window.lucide.createIcons();
  }

  // Responsive sidebar toggle
  const sidebar = document.getElementById("portalSidebar");
  const backdrop = document.getElementById("sidebarBackdrop");
  const openBtn = document.getElementById("sidebarToggleBtn");
  const closeBtn = document.getElementById("sidebarCloseBtn");

  const closeSidebar = () => {
    sidebar?.classList.remove("open");
    backdrop?.classList.remove("show");
  };

  openBtn?.addEventListener("click", () => {
    sidebar?.classList.add("open");
    backdrop?.classList.add("show");
  });
  closeBtn?.addEventListener("click", closeSidebar);
  backdrop?.addEventListener("click", closeSidebar);

  // Copy Mentor ID button(s)
  document.querySelectorAll("[data-copy-mentor-id]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const mentorId = btn.getAttribute("data-copy-mentor-id") || "";
      if (!mentorId) return;
      try {
        await navigator.clipboard.writeText(mentorId);
      } catch (_err) {
        const tmp = document.createElement("input");
        tmp.value = mentorId;
        document.body.appendChild(tmp);
        tmp.select();
        document.execCommand("copy");
        tmp.remove();
      }
      const label = btn.querySelector("[data-copy-label]") || btn;
      const original = label.textContent;
      label.textContent = "Copied!";
      btn.classList.add("btn-success");
      setTimeout(() => {
        label.textContent = original;
        btn.classList.remove("btn-success");
      }, 1800);
    });
  });

  // Auto-dismiss success/info flash alerts
  document.querySelectorAll(".alert[data-autohide='true']").forEach((el) => {
    setTimeout(() => {
      const bsAlert = bootstrap.Alert.getOrCreateInstance(el);
      bsAlert.close();
    }, 5000);
  });

  // Dashboard Chart.js rendering
  const chartDataEl = document.getElementById("mentorDashboardChartData");
  if (chartDataEl && window.Chart) {
    const data = JSON.parse(chartDataEl.textContent || "{}");
    const monthlyCtx = document.getElementById("mentorMonthlyChart");
    if (monthlyCtx) {
      new Chart(monthlyCtx, {
        type: "bar",
        data: {
          labels: data.month_labels || [],
          datasets: [
            {
              label: "Total Requests",
              data: data.month_counts || [],
              backgroundColor: "rgba(37, 99, 235, 0.85)",
              borderRadius: 6,
            },
            {
              label: "Approved",
              data: data.month_approved_counts || [],
              backgroundColor: "rgba(21, 128, 61, 0.85)",
              borderRadius: 6,
            },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: { legend: { position: "bottom" } },
          scales: {
            y: { beginAtZero: true, ticks: { precision: 0 } },
          },
        },
      });
    }

    const statusCtx = document.getElementById("mentorStatusChart");
    if (statusCtx) {
      new Chart(statusCtx, {
        type: "doughnut",
        data: {
          labels: data.status_labels || [],
          datasets: [
            {
              data: data.status_counts || [],
              backgroundColor: [
                "#ea580c",
                "#2563eb",
                "#16a34a",
                "#dc2626",
                "#7c3aed",
                "#64748b",
              ],
              borderWidth: 2,
              borderColor: "#ffffff",
            },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          cutout: "66%",
          plugins: { legend: { position: "bottom", labels: { boxWidth: 12 } } },
        },
      });
    }
  }
});
