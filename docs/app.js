/* PySentinel Week 2 — Interactive Browser Dashboard
 *
 * Mirrors the Python check architecture (DiskSpaceCheck, FolderSizeCheck,
 * LargeFileCheck, FileAgeCheck), JSON configuration, ANSI-styled reporting,
 * rolling 50-run history.json, and --summary aggregation entirely client-side.
 */

(() => {
  "use strict";

  const STORAGE_KEY = "pysentinel_week2_history_v1";
  const BYTES_PER_MB = 1024 * 1024;
  const SECONDS_PER_DAY = 86400;

  // Real baseline history captured from the Python CLI (PySentinel/history.json).
  const SEED_HISTORY = [
    {
      timestamp: "2026-12-20 19:01:26",
      results: [
        { name: "DiskSpace (/)", status: "OK", detail: "65.3% free (300.6 GB free / 460.4 GB total; min 10.0%)" },
        { name: "FolderSize (.)", status: "OK", detail: "19.4 KB across 5 file(s) (limit 500.0 MB)" },
        { name: "LargeFile (.)", status: "OK", detail: "Largest: checks.py (11.1 KB, limit 100.0 MB)" },
        { name: "FileAge (.)", status: "OK", detail: "Newest file: checks.py (0.0h ago, max age 7.0 day(s))" },
      ],
    },
    {
      timestamp: "2026-12-20 19:01:26",
      results: [
        { name: "DiskSpace (/)", status: "FAIL", detail: "65.3% free (300.6 GB free / 460.4 GB total; min 95.0%)" },
        { name: "FolderSize (.)", status: "FAIL", detail: "20.0 KB across 6 file(s) (limit 5.1 KB)" },
        { name: "LargeFile (.)", status: "WARN", detail: "Largest: checks.py (11.1 KB, limit 20.5 KB)" },
        { name: "FileAge (.)", status: "OK", detail: "Newest file: history.json (0.0h ago, max age 7.0 day(s))" },
      ],
    },
    {
      timestamp: "2026-12-20 19:01:26",
      results: [
        { name: "DiskSpace (/)", status: "OK", detail: "65.3% free (300.6 GB free / 460.4 GB total; min 10.0%)" },
        { name: "FolderSize (.)", status: "OK", detail: "20.6 KB across 6 file(s) (limit 500.0 MB)" },
        { name: "LargeFile (.)", status: "OK", detail: "Largest: checks.py (11.1 KB, limit 100.0 MB)" },
        { name: "FileAge (.)", status: "OK", detail: "Newest file: history.json (0.0h ago, max age 7.0 day(s))" },
      ],
    },
  ];

  const DEFAULT_CONFIG = {
    disk_path: "/",
    min_free_percent: 10,
    warn_free_percent: 20,
    folders: ["."],
    max_folder_mb: 500,
    warn_folder_mb: 250,
    max_file_mb: 100,
    warn_file_mb: 50,
    backup_folder: ".",
    max_age_days: 7,
    history_file: "history.json",
    max_history_runs: 50,
  };

  const PRESETS = {
    healthy: {
      label: "Healthy",
      config: { ...DEFAULT_CONFIG },
      metrics: { diskFreePct: 65.3, diskTotalGb: 460.4, folderBytes: 21094, fileCount: 6, largestName: "checks.py", largestBytes: 17599, newestName: "main.py", newestAgeDays: 0.02 },
    },
    warning: {
      label: "Warning",
      config: { ...DEFAULT_CONFIG, min_free_percent: 15, warn_free_percent: 30, max_folder_mb: 500, warn_folder_mb: 250, max_file_mb: 100, warn_file_mb: 50 },
      metrics: { diskFreePct: 22.4, diskTotalGb: 460.4, folderBytes: 310 * BYTES_PER_MB, fileCount: 142, largestName: "dataset.zip", largestBytes: 72 * BYTES_PER_MB, newestName: "backup.sql", newestAgeDays: 8.4 },
    },
    critical: {
      label: "Critical Fail",
      config: { ...DEFAULT_CONFIG, min_free_percent: 15, warn_free_percent: 25, max_folder_mb: 500, warn_folder_mb: 250, max_file_mb: 100, warn_file_mb: 50, fail_age_days: 14 },
      metrics: { diskFreePct: 6.2, diskTotalGb: 460.4, folderBytes: 642 * BYTES_PER_MB, fileCount: 389, largestName: "recording.mov", largestBytes: 184 * BYTES_PER_MB, newestName: "archive.tar", newestAgeDays: 19.2 },
    },
    stale: {
      label: "Stale Backup",
      config: { ...DEFAULT_CONFIG, max_age_days: 7 },
      metrics: { diskFreePct: 58.1, diskTotalGb: 460.4, folderBytes: 42 * BYTES_PER_MB, fileCount: 18, largestName: "notes.pdf", largestBytes: 8.3 * BYTES_PER_MB, newestName: "weekly_backup.zip", newestAgeDays: 11.5 },
    },
    impossible: {
      label: "Impossible Limit",
      config: { ...DEFAULT_CONFIG, min_free_percent: 101, warn_free_percent: 105, max_folder_mb: 0, warn_folder_mb: 0, max_file_mb: 0, warn_file_mb: 0, max_age_days: 7, fail_age_days: 0 },
      metrics: { diskFreePct: 65.3, diskTotalGb: 460.4, folderBytes: 21094, fileCount: 6, largestName: "checks.py", largestBytes: 17599, newestName: "main.py", newestAgeDays: 0.02 },
    },
  };

  // Application state
  let config = { ...DEFAULT_CONFIG };
  let metrics = { ...PRESETS.healthy.metrics, sourceLabel: "Simulated baseline" };
  let history = loadHistory();
  let lastResults = [];
  let lastTimestamp = formatNow();

  // Helpers mirroring checks.py
  function humanSize(bytes) {
    let size = Number(bytes) || 0;
    const units = ["B", "KB", "MB", "GB", "TB"];
    for (const unit of units) {
      if (Math.abs(size) < 1024 || unit === "TB") {
        return unit === "B" ? `${Math.round(size)} B` : `${size.toFixed(1)} ${unit}`;
      }
      size /= 1024;
    }
    return `${size.toFixed(1)} TB`;
  }

  function formatMbLimit(limitMb) {
    if (limitMb <= 0) return `${Number(limitMb).toFixed(1)} MB`;
    return humanSize(limitMb * BYTES_PER_MB);
  }

  function formatNow() {
    const d = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
  }

  function escapeHtml(str) {
    return String(str)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  function loadHistory() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed)) return parsed;
      }
    } catch (_) {
      // Ignore storage errors and fall back to seed history.
    }
    return SEED_HISTORY.map((e) => ({
      timestamp: e.timestamp,
      results: e.results.map((r) => ({ ...r })),
    }));
  }

  function saveHistory() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(history));
    } catch (_) {
      // LocalStorage may be disabled in strict privacy modes.
    }
  }

  function getFirstFolder(cfg) {
    if (typeof cfg.folders === "string") return cfg.folders.trim() || ".";
    if (Array.isArray(cfg.folders) && cfg.folders.length > 0) return String(cfg.folders[0]);
    return ".";
  }

  // Evaluate the four PySentinel checks (mirrors checks.py logic)
  function evaluateChecks(cfg, m) {
    const folderLabel = getFirstFolder(cfg);
    const minFree = Number(cfg.min_free_percent ?? 10);
    const warnFree = cfg.warn_free_percent == null ? minFree * 1.5 : Number(cfg.warn_free_percent);

    const diskTotalBytes = m.diskTotalGb * 1024 * 1024 * 1024;
    const diskFreeBytes = (m.diskFreePct / 100) * diskTotalBytes;
    const diskDetail = `${m.diskFreePct.toFixed(1)}% free (${humanSize(diskFreeBytes)} free / ${humanSize(diskTotalBytes)} total; min ${minFree.toFixed(1)}%)`;
    const diskStatus = m.diskFreePct < minFree || minFree > 100 ? "FAIL" : m.diskFreePct < warnFree ? "WARN" : "OK";

    // FolderSizeCheck
    const maxFolderMb = Number(cfg.max_folder_mb ?? 500);
    const warnFolderMb = cfg.warn_folder_mb == null ? maxFolderMb * 0.8 : Number(cfg.warn_folder_mb);
    const folderMb = m.folderBytes / BYTES_PER_MB;
    const folderDetail = `${humanSize(m.folderBytes)} across ${m.fileCount} file(s) (limit ${formatMbLimit(maxFolderMb)})`;
    const folderStatus = maxFolderMb <= 0 || folderMb > maxFolderMb ? "FAIL" : folderMb > warnFolderMb ? "WARN" : "OK";

    // LargeFileCheck
    const maxFileMb = Number(cfg.max_file_mb ?? 100);
    const warnFileMb = cfg.warn_file_mb == null ? maxFileMb * 0.75 : Number(cfg.warn_file_mb);
    let largeDetail;
    let largeStatus;
    if (m.fileCount === 0) {
      largeStatus = maxFileMb <= 0 ? "FAIL" : "OK";
      largeDetail = maxFileMb <= 0 ? `Invalid limit ${maxFileMb.toFixed(1)} MB (no files found)` : "No files found in folder";
    } else {
      const largestMb = m.largestBytes / BYTES_PER_MB;
      largeDetail = `Largest: ${m.largestName} (${humanSize(m.largestBytes)}, limit ${formatMbLimit(maxFileMb)})`;
      largeStatus = maxFileMb <= 0 || largestMb > maxFileMb ? "FAIL" : largestMb > warnFileMb ? "WARN" : "OK";
    }

    // FileAgeCheck
    const backupLabel = cfg.backup_folder || ".";
    const maxAgeDays = Number(cfg.max_age_days ?? 7);
    const failAgeDays = cfg.fail_age_days === "" || cfg.fail_age_days == null ? null : Number(cfg.fail_age_days);
    let ageDetail;
    let ageStatus;
    if (m.fileCount === 0) {
      ageStatus = "WARN";
      ageDetail = "No backup files found in folder";
    } else {
      const ageLabel = m.newestAgeDays < 1 ? `${(m.newestAgeDays * 24).toFixed(1)}h ago` : `${m.newestAgeDays.toFixed(1)} day(s) ago`;
      ageDetail = `Newest file: ${m.newestName} (${ageLabel}, max age ${maxAgeDays.toFixed(1)} day(s))`;
      if (failAgeDays != null && (failAgeDays <= 0 || m.newestAgeDays > failAgeDays)) {
        ageStatus = "FAIL";
      } else if (m.newestAgeDays > maxAgeDays) {
        ageStatus = "WARN";
      } else {
        ageStatus = "OK";
      }
    }

    return [
      {
        name: `DiskSpace (${cfg.disk_path || "/"})`,
        status: diskStatus,
        detail: diskDetail,
        ratio: Math.min(100, Math.max(4, m.diskFreePct)),
      },
      {
        name: `FolderSize (${folderLabel})`,
        status: folderStatus,
        detail: folderDetail,
        ratio: maxFolderMb <= 0 ? 100 : Math.min(100, Math.max(3, (folderMb / maxFolderMb) * 100)),
      },
      {
        name: `LargeFile (${folderLabel})`,
        status: largeStatus,
        detail: largeDetail,
        ratio: maxFileMb <= 0 ? 100 : Math.min(100, Math.max(3, (m.largestBytes / BYTES_PER_MB / maxFileMb) * 100)),
      },
      {
        name: `FileAge (${backupLabel})`,
        status: ageStatus,
        detail: ageDetail,
        ratio: maxAgeDays <= 0 ? 100 : Math.min(100, Math.max(3, (m.newestAgeDays / maxAgeDays) * 100)),
      },
    ];
  }

  // Rendering functions
  function renderTopAndKpis(results) {
    const counts = { OK: 0, WARN: 0, FAIL: 0 };
    results.forEach((r) => (counts[r.status] = (counts[r.status] || 0) + 1));

    const pill = document.getElementById("overall-pill");
    const overall = counts.FAIL > 0 ? "fail" : counts.WARN > 0 ? "warn" : "ok";
    const overallText = counts.FAIL > 0 ? `${counts.FAIL} FAIL` : counts.WARN > 0 ? `${counts.WARN} WARN` : `${counts.OK} OK`;
    pill.className = `status-pill is-${overall}`;
    pill.innerHTML = `<span class="dot"></span>${overallText}`;

    const maxRuns = Math.max(1, Number(config.max_history_runs || 50));
    document.getElementById("kpi-runs").textContent = `${history.length}/${maxRuns}`;
    document.getElementById("kpi-ok").textContent = String(counts.OK);
    document.getElementById("kpi-warn").textContent = String(counts.WARN);
    document.getElementById("kpi-fail").textContent = String(counts.FAIL);
  }

  function renderCheckCards(results) {
    const list = document.getElementById("check-list");
    list.innerHTML = results
      .map(
        (r) => `
      <div class="check-card status-${r.status}">
        <div class="check-card-top">
          <span class="check-name">${escapeHtml(r.name)}</span>
          <span class="badge badge-${r.status}">${r.status}</span>
        </div>
        <div class="check-detail">${escapeHtml(r.detail)}</div>
        <div class="meter">
          <div class="meter-fill ${r.status}" style="width: ${r.ratio.toFixed(1)}%"></div>
        </div>
      </div>`
      )
      .join("");
  }

  function renderTerminalReport(results, timestamp) {
    const counts = { OK: 0, WARN: 0, FAIL: 0 };
    const rule = "-".repeat(72);
    const lines = [
      `<span class="ansi-cyan">PySentinel Health Report</span>  <span class="ansi-dim">(Run time: ${escapeHtml(timestamp)})</span>`,
      rule,
    ];
    for (const r of results) {
      counts[r.status] = (counts[r.status] || 0) + 1;
      const cls = r.status === "OK" ? "ansi-ok" : r.status === "WARN" ? "ansi-warn" : "ansi-fail";
      const badge = `[${r.status.padEnd(4, " ")}]`;
      const name = r.name.padEnd(26, " ");
      lines.push(`<span class="${cls}">${badge}</span> ${escapeHtml(name)} ${escapeHtml(r.detail)}`);
    }
    const maxRuns = Math.max(1, Number(config.max_history_runs || 50));
    lines.push(rule);
    lines.push(
      `Totals: <span class="ansi-ok">${counts.OK} OK</span>, <span class="ansi-warn">${counts.WARN} WARN</span>, <span class="ansi-fail">${counts.FAIL} FAIL</span>`
    );
    lines.push(`<span class="ansi-dim">Saved run to history.json (${history.length}/${maxRuns} entries).</span>`);
    document.getElementById("terminal-report").innerHTML = lines.join("\n");
  }

  function renderSummary() {
    const stats = new Map();
    for (const entry of history) {
      for (const r of entry.results || []) {
        const name = r.name || "Unknown";
        if (!stats.has(name)) stats.set(name, { OK: 0, WARN: 0, FAIL: 0 });
        const bucket = stats.get(name);
        bucket[r.status] = (bucket[r.status] || 0) + 1;
      }
    }

    const sorted = [...stats.entries()].sort((a, b) => {
      if (b[1].FAIL !== a[1].FAIL) return b[1].FAIL - a[1].FAIL;
      if (b[1].WARN !== a[1].WARN) return b[1].WARN - a[1].WARN;
      return a[0].localeCompare(b[0]);
    });

    const tbody = document.getElementById("summary-tbody");
    const term = document.getElementById("terminal-summary");

    if (sorted.length === 0) {
      tbody.innerHTML = `<tr><td colspan="5" style="color: var(--text-muted); text-align:center;">No run history yet. Click <strong>Run Checks</strong> to record a run.</td></tr>`;
      term.textContent = "No run history found. Run main.py first.";
      return;
    }

    tbody.innerHTML = sorted
      .map(([name, c]) => {
        const total = c.FAIL + c.WARN + c.OK || 1;
        return `
        <tr>
          <td style="font-family:var(--font-mono);font-size:12px;">${escapeHtml(name)}</td>
          <td class="num" style="color:${c.FAIL ? "var(--fail)" : "var(--text-dim)"};font-weight:${c.FAIL ? 700 : 400};">${c.FAIL}</td>
          <td class="num" style="color:${c.WARN ? "var(--warn)" : "var(--text-dim)"};font-weight:${c.WARN ? 700 : 400};">${c.WARN}</td>
          <td class="num" style="color:var(--ok);">${c.OK}</td>
          <td>
            <div class="stacked-bar" title="${c.FAIL} FAIL / ${c.WARN} WARN / ${c.OK} OK">
              <div class="seg-fail" style="width:${(c.FAIL / total) * 100}%"></div>
              <div class="seg-warn" style="width:${(c.WARN / total) * 100}%"></div>
              <div class="seg-ok" style="width:${(c.OK / total) * 100}%"></div>
            </div>
          </td>
        </tr>`;
      })
      .join("");

    const rule = "-".repeat(72);
    const lines = [
      `<span class="ansi-cyan">PySentinel Failure Summary</span>  <span class="ansi-dim">(${history.length} run(s) in history.json)</span>`,
      rule,
      `${"Check Name".padEnd(30)} ${"FAIL".padStart(6)} ${"WARN".padStart(6)} ${"OK".padStart(6)}`,
      rule,
    ];
    for (const [name, c] of sorted) {
      const fStr = c.FAIL > 0 ? `<span class="ansi-fail">${String(c.FAIL).padStart(6)}</span>` : String(c.FAIL).padStart(6);
      const wStr = c.WARN > 0 ? `<span class="ansi-warn">${String(c.WARN).padStart(6)}</span>` : String(c.WARN).padStart(6);
      const oStr = `<span class="ansi-ok">${String(c.OK).padStart(6)}</span>`;
      lines.push(`${escapeHtml(name.padEnd(30))} ${fStr} ${wStr} ${oStr}`);
    }
    lines.push(rule);
    term.innerHTML = lines.join("\n");
  }

  function renderHistory() {
    const list = document.getElementById("history-list");
    document.getElementById("history-count-label").textContent = `${history.length} / ${Math.max(1, Number(config.max_history_runs || 50))} entries`;

    if (history.length === 0) {
      list.innerHTML = `<div style="color:var(--text-muted);font-size:13px;padding:12px 0;">History is empty. Click <strong>Run Checks</strong> or import a <code>history.json</code> file.</div>`;
      return;
    }

    list.innerHTML = [...history]
      .reverse()
      .map((entry, idx) => {
        const counts = { OK: 0, WARN: 0, FAIL: 0 };
        (entry.results || []).forEach((r) => (counts[r.status] = (counts[r.status] || 0) + 1));
        const runNumber = history.length - idx;
        return `
        <details class="history-item">
          <summary>
            <span>#${runNumber} &nbsp; ${escapeHtml(entry.timestamp)}</span>
            <span class="history-badges">
              ${counts.FAIL ? `<span class="badge badge-FAIL">${counts.FAIL} FAIL</span>` : ""}
              ${counts.WARN ? `<span class="badge badge-WARN">${counts.WARN} WARN</span>` : ""}
              <span class="badge badge-OK">${counts.OK} OK</span>
            </span>
          </summary>
          <pre class="history-body">${escapeHtml(JSON.stringify(entry, null, 2))}</pre>
        </details>`;
      })
      .join("");
  }

  function syncInputsFromConfig() {
    document.getElementById("inp-disk-path").value = config.disk_path ?? "/";
    document.getElementById("inp-min-free").value = config.min_free_percent ?? 10;
    document.getElementById("inp-warn-free").value = config.warn_free_percent ?? "";
    document.getElementById("inp-disk-free-sim").value = metrics.diskFreePct;
    document.getElementById("lbl-disk-free-sim").textContent = `${Number(metrics.diskFreePct).toFixed(1)}%`;

    document.getElementById("inp-folders").value = getFirstFolder(config);
    document.getElementById("inp-max-folder").value = config.max_folder_mb ?? 500;
    document.getElementById("inp-warn-folder").value = config.warn_folder_mb ?? "";

    document.getElementById("inp-max-file").value = config.max_file_mb ?? 100;
    document.getElementById("inp-warn-file").value = config.warn_file_mb ?? "";

    document.getElementById("inp-backup-folder").value = config.backup_folder ?? ".";
    document.getElementById("inp-max-age").value = config.max_age_days ?? 7;
    document.getElementById("inp-fail-age").value = config.fail_age_days ?? "";

    document.getElementById("json-editor").value = JSON.stringify(config, null, 2);
    document.getElementById("scanner-meta").textContent =
      `Active metrics: ${metrics.sourceLabel} · ${metrics.fileCount} file(s), ${humanSize(metrics.folderBytes)}, largest ${metrics.largestName} (${humanSize(metrics.largestBytes)})`;
  }

  function readConfigFromInputs() {
    const parseOptNum = (id) => {
      const v = document.getElementById(id).value.trim();
      return v === "" ? null : Number(v);
    };

    config = {
      ...config,
      disk_path: document.getElementById("inp-disk-path").value.trim() || "/",
      min_free_percent: Number(document.getElementById("inp-min-free").value || 0),
      warn_free_percent: parseOptNum("inp-warn-free"),
      folders: [document.getElementById("inp-folders").value.trim() || "."],
      max_folder_mb: Number(document.getElementById("inp-max-folder").value || 0),
      warn_folder_mb: parseOptNum("inp-warn-folder"),
      max_file_mb: Number(document.getElementById("inp-max-file").value || 0),
      warn_file_mb: parseOptNum("inp-warn-file"),
      backup_folder: document.getElementById("inp-backup-folder").value.trim() || ".",
      max_age_days: Number(document.getElementById("inp-max-age").value || 0),
      fail_age_days: parseOptNum("inp-fail-age"),
    };
    metrics.diskFreePct = Number(document.getElementById("inp-disk-free-sim").value);
    document.getElementById("lbl-disk-free-sim").textContent = `${metrics.diskFreePct.toFixed(1)}%`;
    document.getElementById("json-editor").value = JSON.stringify(config, null, 2);
  }

  function previewLive() {
    lastResults = evaluateChecks(config, metrics);
    renderTopAndKpis(lastResults);
    renderCheckCards(lastResults);
    renderTerminalReport(lastResults, lastTimestamp);
  }

  function runAndRecord() {
    lastTimestamp = formatNow();
    lastResults = evaluateChecks(config, metrics);

    const record = {
      timestamp: lastTimestamp,
      results: lastResults.map(({ name, status, detail }) => ({ name, status, detail })),
    };
    history.push(record);
    const limit = Math.max(1, Number(config.max_history_runs || 50));
    if (history.length > limit) {
      history = history.slice(-limit);
    }
    saveHistory();

    renderTopAndKpis(lastResults);
    renderCheckCards(lastResults);
    renderTerminalReport(lastResults, lastTimestamp);
    renderSummary();
    renderHistory();
  }

  function downloadJson(filename, data) {
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  function setToast(id, msg, kind = "") {
    const el = document.getElementById(id);
    if (!el) return;
    el.textContent = msg;
    el.className = `toast ${kind}`;
  }

  // Event wiring
  function init() {
    // Preset buttons
    document.querySelectorAll("[data-preset]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const key = btn.dataset.preset;
        const preset = PRESETS[key];
        if (!preset) return;
        document.querySelectorAll("[data-preset]").forEach((b) => b.classList.remove("is-active"));
        btn.classList.add("is-active");
        config = { ...preset.config };
        metrics = { ...preset.metrics, sourceLabel: `Preset: ${preset.label}` };
        syncInputsFromConfig();
        runAndRecord();
      });
    });

    // Live inputs
    const liveIds = [
      "inp-disk-path",
      "inp-min-free",
      "inp-warn-free",
      "inp-disk-free-sim",
      "inp-folders",
      "inp-max-folder",
      "inp-warn-folder",
      "inp-max-file",
      "inp-warn-file",
      "inp-backup-folder",
      "inp-max-age",
      "inp-fail-age",
    ];
    liveIds.forEach((id) => {
      document.getElementById(id).addEventListener("input", () => {
        readConfigFromInputs();
        previewLive();
      });
    });

    // Run checks
    document.getElementById("btn-run").addEventListener("click", () => {
      readConfigFromInputs();
      runAndRecord();
      setToast("run-toast", `Run recorded at ${lastTimestamp}.`, "ok");
    });

    // Tabs
    document.querySelectorAll(".tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        const target = tab.dataset.tab;
        document.querySelectorAll(".tab").forEach((t) => t.classList.remove("is-active"));
        document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("is-active"));
        tab.classList.add("is-active");
        document.getElementById(`panel-${target}`).classList.add("is-active");
      });
    });

    // Real local folder scan (client-side only)
    const folderInput = document.getElementById("inp-real-folder");
    document.getElementById("btn-scan-folder").addEventListener("click", () => folderInput.click());
    folderInput.addEventListener("change", () => {
      const files = Array.from(folderInput.files || []);
      if (files.length === 0) return;

      let totalBytes = 0;
      let largest = files[0];
      let newest = files[0];
      for (const f of files) {
        totalBytes += f.size;
        if (f.size > largest.size) largest = f;
        if (f.lastModified > newest.lastModified) newest = f;
      }

      const relRoot = (files[0].webkitRelativePath || "").split("/")[0] || "SelectedFolder";
      const ageDays = Math.max(0, (Date.now() - newest.lastModified) / (SECONDS_PER_DAY * 1000));
      config.folders = [relRoot];
      config.backup_folder = relRoot;
      metrics = {
        ...metrics,
        sourceLabel: `Local folder (${relRoot})`,
        folderBytes: totalBytes,
        fileCount: files.length,
        largestName: largest.name,
        largestBytes: largest.size,
        newestName: newest.name,
        newestAgeDays: ageDays,
      };
      syncInputsFromConfig();
      runAndRecord();
      setToast("run-toast", `Scanned ${files.length} local file(s) from "${relRoot}" in your browser.`, "ok");
    });

    // Browser storage quota estimate for DiskSpaceCheck (optional helper)
    document.getElementById("btn-browser-disk").addEventListener("click", async () => {
      if (!navigator.storage || !navigator.storage.estimate) {
        setToast("run-toast", "Storage Estimate API is not available in this browser.", "err");
        return;
      }
      try {
        const est = await navigator.storage.estimate();
        if (est.quota && est.quota > 0) {
          const freeBytes = Math.max(0, est.quota - (est.usage || 0));
          metrics.diskTotalGb = est.quota / (1024 ** 3);
          metrics.diskFreePct = (freeBytes / est.quota) * 100;
          syncInputsFromConfig();
          previewLive();
          setToast("run-toast", `Read browser storage quota (${humanSize(freeBytes)} free / ${humanSize(est.quota)}).`, "ok");
        }
      } catch (err) {
        setToast("run-toast", `Could not read browser quota: ${err.message}`, "err");
      }
    });

    // Config JSON editor actions
    document.getElementById("btn-apply-json").addEventListener("click", () => {
      try {
        const parsed = JSON.parse(document.getElementById("json-editor").value);
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
          throw new Error("Top-level value must be a JSON object.");
        }
        config = { ...DEFAULT_CONFIG, ...parsed };
        syncInputsFromConfig();
        runAndRecord();
        setToast("json-toast", "config.json applied and checks executed.", "ok");
      } catch (err) {
        setToast("json-toast", `Invalid JSON: ${err.message}`, "err");
      }
    });
    document.getElementById("btn-download-config").addEventListener("click", () => downloadJson("config.json", config));
    document.getElementById("btn-reset-config").addEventListener("click", () => {
      config = { ...DEFAULT_CONFIG };
      metrics = { ...PRESETS.healthy.metrics, sourceLabel: "Simulated baseline" };
      syncInputsFromConfig();
      previewLive();
      setToast("json-toast", "Reset config.json to defaults.", "ok");
    });

    // Import config.json
    const cfgImport = document.getElementById("inp-import-config");
    document.getElementById("btn-import-config").addEventListener("click", () => cfgImport.click());
    cfgImport.addEventListener("change", () => {
      const file = cfgImport.files?.[0];
      if (!file) return;
      file.text().then((txt) => {
        try {
          const parsed = JSON.parse(txt);
          if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("Expected JSON object.");
          config = { ...DEFAULT_CONFIG, ...parsed };
          syncInputsFromConfig();
          runAndRecord();
          setToast("json-toast", `Imported ${file.name}.`, "ok");
        } catch (err) {
          setToast("json-toast", `Import failed: ${err.message}`, "err");
        }
      });
    });

    // History actions
    document.getElementById("btn-export-history").addEventListener("click", () => downloadJson("history.json", history));
    document.getElementById("btn-clear-history").addEventListener("click", () => {
      history = [];
      saveHistory();
      renderTopAndKpis(lastResults);
      renderSummary();
      renderHistory();
      renderTerminalReport(lastResults, lastTimestamp);
    });
    document.getElementById("btn-seed-history").addEventListener("click", () => {
      history = SEED_HISTORY.map((e) => ({ timestamp: e.timestamp, results: e.results.map((r) => ({ ...r })) }));
      saveHistory();
      renderTopAndKpis(lastResults);
      renderSummary();
      renderHistory();
      renderTerminalReport(lastResults, lastTimestamp);
    });

    const histImport = document.getElementById("inp-import-history");
    document.getElementById("btn-import-history").addEventListener("click", () => histImport.click());
    histImport.addEventListener("change", () => {
      const file = histImport.files?.[0];
      if (!file) return;
      file.text().then((txt) => {
        try {
          const parsed = JSON.parse(txt);
          if (!Array.isArray(parsed)) throw new Error("history.json must be a JSON array.");
          const limit = Math.max(1, Number(config.max_history_runs || 50));
          history = parsed.slice(-limit);
          saveHistory();
          renderTopAndKpis(lastResults);
          renderSummary();
          renderHistory();
          renderTerminalReport(lastResults, lastTimestamp);
        } catch (err) {
          setToast("run-toast", `Could not import history: ${err.message}`, "err");
        }
      });
    });

    // Initial render
    syncInputsFromConfig();
    previewLive();
    renderSummary();
    renderHistory();
  }

  document.addEventListener("DOMContentLoaded", init);
})();
