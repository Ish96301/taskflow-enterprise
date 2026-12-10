
/* TaskFlow Shared Frontend Client */
const TaskFlow = {
  getToken() {
    return sessionStorage.getItem("taskflow_token");
  },

  getUser() {
    try {
      return JSON.parse(
        sessionStorage.getItem("taskflow_user") || "null"
      );
    } catch {
      return null;
    }
  },

  setSession(token, user) {
    sessionStorage.setItem("taskflow_token", token);
    sessionStorage.setItem("taskflow_user", JSON.stringify(user));
  },

  clearSession() {
    sessionStorage.removeItem("taskflow_token");
    sessionStorage.removeItem("taskflow_user");
  },


  toast(message, type = "info") {
    const container = document.getElementById("toastContainer");
    if (!container) return;
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = message;
    container.appendChild(el);
    setTimeout(() => el.remove(), 3500);
  },

  async api(path, options = {}) {
    const token = this.getToken();
    const headers = {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    };
    if (token) {
      headers["Authorization"] = `Bearer ${token}`;
    }
    const resp = await fetch(`/api/v1${path}`, { ...options, headers });
    if (resp.status === 401 && !path.startsWith("/auth/login")) {
      this.clearSession();
      window.location.href = "/login";
      throw new Error("Session expired");
    }
    if (!resp.ok) {
      let detail = `Request failed (${resp.status})`;
      try {
        const err = await resp.json();
        detail = err.detail || detail;
      } catch { }
      throw new Error(detail);
    }
    if (resp.status === 204) return null;
    const ct = resp.headers.get("content-type") || "";
    if (ct.includes("application/json")) return resp.json();
    return resp.text();
  },

  connectRealtime() {
    const token = this.getToken();
    if (!token || this._ws) return;
    const proto = window.location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${window.location.host}/api/v1/ws?token=${encodeURIComponent(token)}`);
    this._ws = ws;

    ws.onmessage = (evt) => {
      try {
        const msg = JSON.parse(evt.data);
        this.loadNotifications();
        if (msg.event === "project_assigned" || msg.event === "project_updated") {
          this.toast(`Project update: ${msg.data.name || "Workspace updated"}`, "info");
        } else if (msg.event === "task_assigned" || msg.event === "task_updated") {
          this.toast("Task assignment/status updated in real time", "info");
        }
        window.dispatchEvent(new CustomEvent("taskflow:realtime", { detail: msg }));
      } catch { }
    };

    ws.onclose = () => {
      this._ws = null;
      setTimeout(() => this.connectRealtime(), 4000);
    };
  },

  async logout() {
    try {
      await fetch("/api/v1/auth/logout", { method: "POST" });
    } catch { }
    this.clearSession();
    window.location.href = "/login";
  },

  applyRoleVisibility(user) {
    if (!user) return;
    document.querySelectorAll("[data-roles]").forEach((el) => {
      const allowed = el.getAttribute("data-roles").split(",").map((s) => s.trim());
      if (!allowed.includes(user.role)) {
        el.style.display = "none";
      }
    });
  },

  async loadNotifications() {
    try {
      const countRes = await this.api("/notifications/unread-count");
      const badge = document.getElementById("notifBadge");
      if (badge) {
        if (countRes.unread_count > 0) {
          badge.textContent = countRes.unread_count;
          badge.classList.add("visible");
        } else {
          badge.classList.remove("visible");
        }
      }
      const listEl = document.getElementById("notifList");
      if (listEl) {
        const items = await this.api("/notifications?limit=15");
        if (!items.length) {
          listEl.innerHTML = `<div style="padding:16px;color:#64748b;text-align:center;">No notifications yet.</div>`;
          return;
        }
        listEl.innerHTML = items
          .map(
            (n) => `
          <div class="notif-item ${n.is_read ? "" : "unread"}" onclick="TaskFlow.markNotifRead('${n.id}')">
            <div class="notif-item-title">${this.esc(n.title)}</div>
            <div class="notif-item-msg">${this.esc(n.message)}</div>
          </div>`
          )
          .join("");
      }
    } catch { }
  },

  async markNotifRead(id) {
    try {
      await this.api(`/notifications/${id}/read`, { method: "POST" });
      await this.loadNotifications();
    } catch { }
  },

  async markAllNotifsRead() {
    try {
      await this.api("/notifications/read-all", { method: "POST" });
      await this.loadNotifications();
    } catch { }
  },

  esc(str) {
    if (str === null || str === undefined) return "";
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  },

  initials(name) {
    if (!name) return "U";
    return name
      .split(" ")
      .map((p) => p[0])
      .join("")
      .slice(0, 2)
      .toUpperCase();
  },

  async loadDashboardHistory(containerId = "dashboardHistorySection", category = "all") {
    const container = document.getElementById(containerId);
    if (!container) return;
    try {
      const data = await this.api(`/analytics/activity-history?category=${encodeURIComponent(category)}`);
      const btnStyle = (cat) =>
        cat === category ? "btn btn-sm btn-primary" : "btn btn-sm btn-secondary";

      const activitiesHtml = (data.activities || []).length
        ? data.activities
          .map(
            (a) => `
          <tr>
            <td style="white-space:nowrap;font-size:12px;color:#64748b;">${a.created_at ? new Date(a.created_at).toLocaleString() : "-"}</td>
            <td><strong>${this.esc(a.actor_name)}</strong></td>
            <td><span class="badge badge-active">${this.esc(a.entity_type || "system")}</span></td>
            <td>${this.esc(a.details)}</td>
          </tr>`
          )
          .join("")
        : `<tr><td colspan="4" style="text-align:center;color:#64748b;">No activity records found.</td></tr>`;

      container.innerHTML = `
        <div class="card" style="margin-top:22px;">
          <div class="card-header" style="flex-wrap:wrap;gap:10px;">
            <div>
              <span class="card-title">Complete Activity &amp; Project History</span>
              <div style="font-size:12px;color:#64748b;">Persistent audit log of project assignments, task updates, and user actions</div>
            </div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;">
              <button class="${btnStyle("all")}" onclick="TaskFlow.loadDashboardHistory('${containerId}','all')">All</button>
              <button class="${btnStyle("project")}" onclick="TaskFlow.loadDashboardHistory('${containerId}','project')">Projects</button>
              <button class="${btnStyle("task")}" onclick="TaskFlow.loadDashboardHistory('${containerId}','task')">Tasks</button>
              <button class="${btnStyle("user")}" onclick="TaskFlow.loadDashboardHistory('${containerId}','user')">Users</button>
            </div>
          </div>
          <div class="table-wrap" style="max-height:360px;overflow-y:auto;">
            <table class="data-table">
              <thead><tr><th>Date &amp; Time</th><th>User</th><th>Category</th><th>Activity Details</th></tr></thead>
              <tbody>${activitiesHtml}</tbody>
            </table>
          </div>
        </div>`;
    } catch { }
  },
};

document.addEventListener("DOMContentLoaded", () => {
  if (window.location.pathname === "/login") return;
  const token = TaskFlow.getToken();
  const user = TaskFlow.getUser();
  if (!token || !user) {
    window.location.href = "/login";
    return;
  }

  const nameEl = document.getElementById("sidebarUserName");
  const roleEl = document.getElementById("sidebarUserRole");
  const avatarEl = document.getElementById("sidebarUserAvatar");
  const topRoleEl = document.getElementById("topbarRolePill");

  if (nameEl) nameEl.textContent = user.full_name;
  if (roleEl) roleEl.textContent = user.job_title || user.role.replace("_", " ");
  if (avatarEl) avatarEl.textContent = TaskFlow.initials(user.full_name);
  if (topRoleEl) topRoleEl.textContent = user.role.replace("_", " ");

  TaskFlow.applyRoleVisibility(user);
  TaskFlow.loadNotifications();
  TaskFlow.connectRealtime();

  const notifBtn = document.getElementById("notifBtn");
  const notifDropdown = document.getElementById("notifDropdown");
  if (notifBtn && notifDropdown) {
    notifBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      notifDropdown.classList.toggle("open");
    });
    document.addEventListener("click", () => notifDropdown.classList.remove("open"));
    notifDropdown.addEventListener("click", (e) => e.stopPropagation());
  }
});
