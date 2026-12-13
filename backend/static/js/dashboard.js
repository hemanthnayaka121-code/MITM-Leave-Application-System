/* Dashboard Chart.js initialization */

document.addEventListener("DOMContentLoaded", () => {
  const dataEl = document.getElementById("dashboardChartData");
  if (!dataEl || typeof Chart === "undefined") return;

  let chartData;
  try {
    chartData = JSON.parse(dataEl.textContent);
  } catch (err) {
    return;
  }

  const monthlyCtx = document.getElementById("monthlyApplicationsChart");
  if (monthlyCtx) {
    new Chart(monthlyCtx, {
      type: "bar",
      data: {
        labels: chartData.month_labels,
        datasets: [
          {
            label: "Applications Submitted",
            data: chartData.month_counts,
            backgroundColor: "#2563eb",
            borderRadius: 6,
            maxBarThickness: 36,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
        },
        scales: {
          y: {
            beginAtZero: true,
            ticks: { precision: 0, color: "#64748b" },
            grid: { color: "#f1f5f9" },
          },
          x: {
            ticks: { color: "#64748b" },
            grid: { display: false },
          },
        },
      },
    });
  }

  const statusCtx = document.getElementById("statusBreakdownChart");
  if (statusCtx) {
    const totalStatus = chartData.status_counts.reduce((acc, v) => acc + v, 0);
    new Chart(statusCtx, {
      type: "doughnut",
      data: {
        labels: totalStatus > 0 ? chartData.status_labels : ["No Applications Yet"],
        datasets: [
          {
            data: totalStatus > 0 ? chartData.status_counts : [1],
            backgroundColor:
              totalStatus > 0
                ? ["#15803d", "#ea580c", "#4338ca", "#b91c1c", "#2563eb", "#94a3b8"]
                : ["#e2e8f0"],
            borderWidth: 2,
            borderColor: "#ffffff",
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: "66%",
        plugins: {
          legend: {
            position: "bottom",
            labels: {
              boxWidth: 12,
              padding: 14,
              color: "#334155",
              font: { size: 12 },
            },
          },
        },
      },
    });
  }

  // Real-time status polling for Mentor & HOD actions
  const refreshBtn = document.getElementById("refreshDashboardBtn");
  const statusIndicator = document.getElementById("liveStatusIndicator");
  const tbody = document.getElementById("liveStep1TableBody");
  const step2LockBadge = document.getElementById("step2LockBadge");
  const hodNameEl = document.getElementById("myHodName");
  const hodIdEl = document.getElementById("myHodId");
  const hodBadgeEl = document.getElementById("myHodStatusBadge");

  function statusClass(val) {
    return "status-" + String(val || "pending").toLowerCase().replace(/\s+/g, "-");
  }

  async function syncDashboardStatus() {
    try {
      const resp = await fetch("/api/dashboard/status", { headers: { Accept: "application/json" } });
      if (!resp.ok) return;
      const payload = await resp.json();

      if (payload.hod) {
        if (hodNameEl) hodNameEl.textContent = payload.hod.full_name;
        if (hodIdEl) hodIdEl.textContent = payload.hod.hod_id;
      }
      if (hodBadgeEl && payload.applications && payload.applications.length > 0) {
        hodBadgeEl.textContent = `HOD: ${payload.applications[0].hod_approval_status}`;
      }
      if (step2LockBadge) {
        if (payload.unlocked_count > 0) {
          step2LockBadge.className = "badge bg-success-subtle text-success border border-success-subtle";
          step2LockBadge.textContent = `Unlocked (${payload.unlocked_count} ready)`;
        } else {
          step2LockBadge.className = "badge bg-warning-subtle text-dark border border-warning-subtle";
          step2LockBadge.textContent = "Locked";
        }
      }
      if (tbody && Array.isArray(payload.applications)) {
        tbody.innerHTML = payload.applications
          .slice(0, 5)
          .map(
            (a) => `
          <tr>
            <td class="fw-semibold">
              <a href="/leave/applications/${a.id}" class="text-decoration-none" style="color: var(--navy-900);">${a.application_code}</a>
              <div class="text-muted" style="font-size: 0.7rem;">${a.status_updated_at || ""}</div>
            </td>
            <td><span class="status-badge ${statusClass(a.mentor_approval_status)}" style="font-size: 0.7rem; padding: 0.16rem 0.5rem;">${a.mentor_approval_status}</span></td>
            <td><span class="status-badge ${statusClass(a.hod_approval_status)}" style="font-size: 0.7rem; padding: 0.16rem 0.5rem;">${a.hod_approval_status}</span></td>
            <td class="small">
              <div>${a.workflow_status_label}</div>
              <span class="badge bg-light text-dark border mt-1" style="font-size: 0.66rem;">${a.detailed_status_badge || a.workflow_status_label}</span>
            </td>
            <td class="text-muted">${a.documents_count} file(s)</td>
          </tr>`
          )
          .join("");
      }
      if (statusIndicator) {
        statusIndicator.textContent = `Synced ${new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`;
      }
    } catch (_err) {}
  }

  if (refreshBtn) {
    refreshBtn.addEventListener("click", syncDashboardStatus);
    setInterval(syncDashboardStatus, 15000);
  }
});
