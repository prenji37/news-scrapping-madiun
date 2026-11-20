/* Frontend SPA Controller — Web Scraper Berita Madiun (2024–2026+) */
(() => {
  "use strict";

  const state = {
    bootstrap: null,
    activeRefMode: "upload",
    filters: {
      q: "",
      status: "ALL",
      kategori: "",
      month: "",
      page: 1,
      page_size: 20,
    },
    editingRowIndex: null,
    pollTimer: null,
    searchDebounce: null,
  };

  // --- Helpers ---
  const $ = (id) => document.getElementById(id);

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function showToast(message, type = "info") {
    const container = $("toastContainer");
    const el = document.createElement("div");
    el.className = `toast ${type === "success" ? "toast-success" : type === "error" ? "toast-error" : ""}`;
    el.textContent = message;
    container.appendChild(el);
    setTimeout(() => el.remove(), 4200);
  }

  async function apiFetch(url, options = {}) {
    const resp = await fetch(url, options);
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error(data.error || `Permintaan gagal (HTTP ${resp.status})`);
    }
    return data;
  }

  // --- Navigasi antar Tab ---
  const VIEW_TITLES = {
    dashboard: [
      "Dashboard Monitoring Berita Madiun",
      "Operasional berkelanjutan 2024–2026+ · Pencocokan status upload & klasifikasi 17 Lapangan Usaha",
    ],
    scraper: [
      "Jalankan Scraping & Hubungkan Data Pembanding",
      "Hubungkan Excel, CSV, Folder Bulanan, Google Sheets, atau Database lalu jalankan scraping berkelanjutan",
    ],
    audit: [
      "Audit Perubahan Kategori & Simulator 17 Lapangan Usaha",
      "Pantau perbaikan kategori data lama, detail pencocokan TRUE, dan uji klasifikasi berita secara instan",
    ],
    history: [
      "Riwayat Output & Panduan Integrasi Sumber Data",
      "Kelola seluruh arsip CSV/Excel hasil scraping yang tersimpan dan panduan koneksi data referensi",
    ],
  };

  function switchView(viewName) {
    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.view === viewName);
    });
    document.querySelectorAll(".view").forEach((sec) => {
      sec.classList.toggle("active", sec.id === `view-${viewName}`);
    });
    const [title, subtitle] = VIEW_TITLES[viewName] || VIEW_TITLES.dashboard;
    $("pageTitle").textContent = title;
    $("pageSubtitle").textContent = subtitle;

    if (viewName === "audit") {
      loadAuditTables();
    } else if (viewName === "history") {
      renderHistoryTable();
    }
  }

  // --- Inisialisasi & Bootstrap ---
  async function loadBootstrap() {
    try {
      const data = await apiFetch("/api/bootstrap");
      state.bootstrap = data;
      renderBootstrap(data);
      await loadRows();
    } catch (err) {
      showToast(`Gagal memuat data awal: ${err.message}`, "error");
    }
  }

  function renderBootstrap(data) {
    const active = data.active_run || {};
    const stats = active.stats || null;

    // Sidebar & tombol unduh
    $("sidebarActivePrefix").textContent = active.prefix || "Belum ada run";
    const qsPrefix = active.prefix ? `?prefix=${encodeURIComponent(active.prefix)}` : "";
    $("btnDownloadCsv").href = `/api/export/csv${qsPrefix}`;
    $("btnDownloadExcel").href = `/api/export/excel${qsPrefix}`;
    $("btnDownloadReport").href = `/api/export/report${qsPrefix}`;

    // Dropdown 17 Kategori (filter & modal edit)
    const cats = data.official_categories || [];
    const filterKat = $("filterKategori");
    const prevKat = state.filters.kategori;
    filterKat.innerHTML = `<option value="">Semua 17 Kategori</option>` + cats
      .map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`)
      .join("");
    filterKat.value = prevKat;

    const editKat = $("editKategori");
    editKat.innerHTML = cats
      .map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`)
      .join("");

    // Dropdown file referensi lokal
    const localSel = $("selectLocalRef");
    const refs = data.available_references || [];
    localSel.innerHTML = refs.length
      ? refs
          .map(
            (r) =>
              `<option value="${escapeHtml(r.path)}">${escapeHtml(r.path)} (${escapeHtml(r.type.toUpperCase())}, ${r.size_kb} KB)</option>`
          )
          .join("")
      : `<option value="">Belum ada file di data/</option>`;

    // KPI & Grafik
    renderStatsAndCharts(stats, cats);
    renderHistoryTable();
  }

  function renderStatsAndCharts(stats, cats) {
    if (!stats) {
      $("kpiFound").textContent = "0";
      $("kpiTrue").textContent = "0";
      $("kpiFalse").textContent = "0";
      $("kpiUpdated").textContent = "0";
      $("totalOutputBadge").textContent = "0 baris";
      $("monthlyChart").innerHTML = `<div class="result-placeholder">Belum ada data untuk ditampilkan.</div>`;
      $("categoryChart").innerHTML = `<div class="result-placeholder">Belum ada distribusi kategori.</div>`;
      return;
    }

    $("kpiFound").textContent = stats.total_data_ditemukan.toLocaleString("id-ID");
    $("kpiFoundSub").textContent = `Mentah sebelum deduplikasi: ${stats.total_scraping_mentah.toLocaleString("id-ID")}`;

    $("kpiTrue").textContent = stats.jumlah_data_true.toLocaleString("id-ID");
    $("kpiTrueSub").textContent = `Cocok scraping: ${stats.jumlah_cocok_scraping_true} · Lama dipertahankan: ${stats.jumlah_lama_dipertahankan_true}`;

    $("kpiFalse").textContent = stats.jumlah_data_false.toLocaleString("id-ID");
    $("kpiFalseSub").textContent = `Siap ditinjau / diupload (${stats.total_baris_output} total baris)`;

    $("kpiUpdated").textContent = stats.jumlah_kategori_diperbarui.toLocaleString("id-ID");
    $("totalOutputBadge").textContent = `${stats.total_baris_output.toLocaleString("id-ID")} baris total`;

    // Dropdown bulan + Grafik Bulanan (2024-09 s.d. 2026+)
    const monthDist = stats.distribusi_per_bulan || {};
    const monthKeys = Object.keys(monthDist);
    const filterMonth = $("filterMonth");
    const prevMonth = state.filters.month;
    filterMonth.innerHTML =
      `<option value="">Semua Periode Bulan (${monthKeys.length})</option>` +
      monthKeys
        .map(
          (m) =>
            `<option value="${escapeHtml(m)}">${escapeHtml(m)} (${monthDist[m].total} berita)</option>`
        )
        .join("");
    filterMonth.value = prevMonth;

    const monthlyEl = $("monthlyChart");
    if (!monthKeys.length) {
      monthlyEl.innerHTML = `<div class="result-placeholder">Belum ada data bulanan.</div>`;
    } else {
      const maxTotal = Math.max(...monthKeys.map((k) => monthDist[k].total), 1);
      monthlyEl.innerHTML = monthKeys
        .map((ym) => {
          const item = monthDist[ym];
          const falsePct = Math.round((item.FALSE / maxTotal) * 100);
          const truePct = Math.round((item.TRUE / maxTotal) * 100);
          const activeClass = state.filters.month === ym ? "active" : "";
          const tip = `${ym}: Total ${item.total} (TRUE: ${item.TRUE}, FALSE: ${item.FALSE})`;
          return `
            <div class="month-col ${activeClass}" data-month="${escapeHtml(ym)}" title="${escapeHtml(tip)}">
              <div class="month-count">${item.total}</div>
              <div class="month-bar-wrap">
                ${item.FALSE > 0 ? `<div class="bar-seg-false" style="height:${Math.max(falsePct, 4)}%"></div>` : ""}
                ${item.TRUE > 0 ? `<div class="bar-seg-true" style="height:${Math.max(truePct, 4)}%"></div>` : ""}
              </div>
              <div class="month-label">${escapeHtml(ym)}</div>
            </div>
          `;
        })
        .join("");
    }

    // Grafik 17 Kategori
    const catDist = stats.distribusi_kategori || {};
    const catEntries = (cats || Object.keys(catDist))
      .map((c) => ({ name: c, count: catDist[c] || 0 }))
      .sort((a, b) => b.count - a.count);
    const maxCat = Math.max(...catEntries.map((x) => x.count), 1);

    $("categoryChart").innerHTML = catEntries
      .map((entry) => {
        const pct = Math.round((entry.count / maxCat) * 100);
        const activeClass = state.filters.kategori === entry.name ? "active" : "";
        return `
          <div class="cat-row ${activeClass}" data-kategori="${escapeHtml(entry.name)}" title="${escapeHtml(entry.name)}: ${entry.count} berita">
            <div class="cat-name">${escapeHtml(entry.name)}</div>
            <div class="cat-track"><div class="cat-fill" style="width:${pct}%"></div></div>
            <div class="cat-num">${entry.count}</div>
          </div>
        `;
      })
      .join("");
  }

  // --- Tabel Data Berita ---
  async function loadRows() {
    const f = state.filters;
    const params = new URLSearchParams({
      q: f.q,
      status: f.status,
      kategori: f.kategori,
      month: f.month,
      page: String(f.page),
      page_size: String(f.page_size),
    });

    try {
      const data = await apiFetch(`/api/rows?${params.toString()}`);
      renderTable(data);
    } catch (err) {
      $("newsTableBody").innerHTML = `<tr><td colspan="9" class="empty-cell">Gagal memuat tabel: ${escapeHtml(err.message)}</td></tr>`;
    }
  }

  function renderTable(data) {
    const tbody = $("newsTableBody");
    const items = data.items || [];
    if (!items.length) {
      tbody.innerHTML = `<tr><td colspan="9" class="empty-cell">Tidak ada berita yang cocok dengan filter saat ini.</td></tr>`;
    } else {
      const startNum = (data.page - 1) * data.page_size;
      tbody.innerHTML = items
        .map((row, idx) => {
          const isTrue = row.status_upload === "TRUE";
          const safeLink = row.link && /^https?:\/\//i.test(row.link) ? row.link : "";
          const shortLink = row.link ? (row.link.length > 52 ? row.link.slice(0, 52) + "…" : row.link) : "-";
          return `
            <tr>
              <td class="col-num">${startNum + idx + 1}</td>
              <td>
                <div class="article-title">${escapeHtml(row.judul || "(Tanpa judul)")}</div>
                ${
                  safeLink
                    ? `<a class="article-link" href="${escapeHtml(safeLink)}" target="_blank" rel="noopener noreferrer">${escapeHtml(shortLink)}</a>`
                    : `<span class="subcat-text">${escapeHtml(shortLink)}</span>`
                }
              </td>
              <td>${escapeHtml(row.sumber || "-")}</td>
              <td class="nowrap">${escapeHtml(row.tanggal_publikasi || "-")}</td>
              <td><div class="summary-cell" title="${escapeHtml(row.ringkasan || "")}">${escapeHtml(row.ringkasan || "-")}</div></td>
              <td class="col-status">
                <button
                  type="button"
                  class="status-toggle ${isTrue ? "is-true" : "is-false"}"
                  data-toggle-idx="${row._row_index}"
                  data-next-status="${isTrue ? "FALSE" : "TRUE"}"
                  title="Klik untuk mengubah status_upload menjadi ${isTrue ? "FALSE" : "TRUE"}"
                >
                  ${isTrue ? "TRUE" : "FALSE"}
                </button>
              </td>
              <td>
                <div class="cat-badge">${escapeHtml(row.kategori || "-")}</div>
                <div class="subcat-text">${escapeHtml(row.sub_kategori || "-")}</div>
              </td>
              <td class="nowrap">${escapeHtml((row.tanggal_ambil_data || "-").slice(0, 16))}</td>
              <td class="col-act">
                <button type="button" class="btn btn-outline btn-sm" data-edit-idx="${row._row_index}">Edit</button>
              </td>
            </tr>
          `;
        })
        .join("");
    }

    const from = data.total_filtered ? (data.page - 1) * data.page_size + 1 : 0;
    const to = Math.min(data.page * data.page_size, data.total_filtered);
    $("tableInfoText").textContent = `Menampilkan ${from}–${to} dari ${data.total_filtered.toLocaleString("id-ID")} berita`;
    $("pageIndicator").textContent = `Hal ${data.page} / ${data.total_pages}`;
    $("btnPrevPage").disabled = data.page <= 1;
    $("btnNextPage").disabled = data.page >= data.total_pages;

    // Simpan cache halaman aktif untuk modal edit
    state.currentPageItems = items;
  }

  // --- Toggle status_upload & Edit Modal ---
  async function handleQuickToggleStatus(rowIndex, nextStatus) {
    try {
      const updated = await apiFetch(`/api/rows/${rowIndex}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status_upload: nextStatus }),
      });
      showToast(`status_upload berhasil diubah ke ${nextStatus} & disimpan ke CSV/Excel.`, "success");
      if (state.bootstrap && state.bootstrap.active_run) {
        state.bootstrap.active_run.stats = updated.stats;
        renderStatsAndCharts(updated.stats, state.bootstrap.official_categories);
      }
      await loadRows();
    } catch (err) {
      showToast(`Gagal mengubah status: ${err.message}`, "error");
    }
  }

  function populateSubCategorySelect(kategori, selectedSub = "") {
    const map = (state.bootstrap && state.bootstrap.category_subcategories) || {};
    const subs = map[kategori] || [];
    const sel = $("editSubKategori");
    sel.innerHTML = subs
      .map((s) => `<option value="${escapeHtml(s)}">${escapeHtml(s)}</option>`)
      .join("");
    if (selectedSub && subs.includes(selectedSub)) {
      sel.value = selectedSub;
    }
  }

  function openEditModal(rowIndex) {
    const item = (state.currentPageItems || []).find((r) => r._row_index === rowIndex);
    if (!item) return;
    state.editingRowIndex = rowIndex;
    $("editModalJudul").textContent = item.judul || "(Tanpa judul)";
    $("editStatus").value = item.status_upload === "TRUE" ? "TRUE" : "FALSE";
    $("editKategori").value = item.kategori || state.bootstrap.official_categories[0];
    populateSubCategorySelect($("editKategori").value, item.sub_kategori);
    $("editModal").classList.remove("hidden");
  }

  function closeEditModal() {
    state.editingRowIndex = null;
    $("editModal").classList.add("hidden");
  }

  async function saveEditModal() {
    if (state.editingRowIndex === null) return;
    const payload = {
      status_upload: $("editStatus").value,
      kategori: $("editKategori").value,
      sub_kategori: $("editSubKategori").value,
    };
    try {
      const updated = await apiFetch(`/api/rows/${state.editingRowIndex}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      closeEditModal();
      showToast("Perubahan status & kategori berhasil disimpan ke CSV dan Excel.", "success");
      if (state.bootstrap && state.bootstrap.active_run) {
        state.bootstrap.active_run.stats = updated.stats;
        renderStatsAndCharts(updated.stats, state.bootstrap.official_categories);
      }
      await loadRows();
    } catch (err) {
      showToast(`Gagal menyimpan perubahan: ${err.message}`, "error");
    }
  }

  // --- Upload File Referensi ---
  async function uploadReferenceFile(file) {
    if (!file) return;
    const statusEl = $("uploadStatus");
    statusEl.textContent = `Mengunggah ${file.name}...`;
    const formData = new FormData();
    formData.append("file", file);
    try {
      const data = await apiFetch("/api/upload-ref", {
        method: "POST",
        body: formData,
      });
      $("inputUploadedPath").value = data.path;
      statusEl.textContent = `Berhasil diunggah: ${data.filename} (${data.size_kb} KB${data.row_count ? `, ${data.row_count} baris terbaca` : ""})`;
      showToast(`File referensi '${data.filename}' siap digunakan.`, "success");
      await loadBootstrap();
    } catch (err) {
      statusEl.textContent = `Gagal mengunggah: ${err.message}`;
      showToast(`Upload gagal: ${err.message}`, "error");
    }
  }

  // --- Jalankan Scraping Async ---
  async function handleStartScrape(e) {
    e.preventDefault();
    const mode = state.activeRefMode;
    let refSource = "";
    let refType = "";
    let sheetName = "";
    let allSheets = false;
    let gid = "";
    let gsheetCredentials = "";
    let dbTable = "berita_madiun";

    if (mode === "upload") {
      refSource = $("inputUploadedPath").value.trim();
      if (!refSource) {
        showToast("Silakan unggah file Excel/CSV terlebih dahulu atau pilih tab sumber lain.", "error");
        return;
      }
    } else if (mode === "local") {
      refSource = $("inputLocalRefPath").value.trim();
      sheetName = $("inputLocalSheet").value.trim();
      allSheets = $("chkAllSheets").checked;
      if (!refSource) {
        showToast("Path file atau folder lokal tidak boleh kosong.", "error");
        return;
      }
    } else if (mode === "gsheet") {
      refSource = $("inputGsheetUrl").value.trim();
      refType = "gsheet";
      gid = $("inputGsheetGid").value.trim();
      sheetName = $("inputGsheetName").value.trim();
      gsheetCredentials = $("inputGsheetCreds").value.trim();
      if (!refSource) {
        showToast("URL atau Spreadsheet ID Google Sheets wajib diisi.", "error");
        return;
      }
    } else if (mode === "database") {
      refSource = $("inputDbUrl").value.trim();
      refType = "database";
      dbTable = $("inputDbTable").value.trim() || "berita_madiun";
      if (!refSource) {
        showToast("URL koneksi database wajib diisi.", "error");
        return;
      }
    }

    const matchFields = Array.from(document.querySelectorAll('input[name="match_field"]:checked')).map(
      (el) => el.value
    );

    const payload = {
      ref_mode: mode,
      ref_source: refSource,
      ref_type: refType,
      sheet_name: sheetName,
      all_sheets: allSheets,
      gid,
      gsheet_credentials: gsheetCredentials,
      db_table: dbTable,
      ref_all_uploaded: $("chkRefAllUploaded").checked,
      sync_source: $("chkSyncSource").checked,
      scrape_mode: $("selectScrapeMode").value,
      start_month: $("inputStartMonth").value,
      end_month: $("inputEndMonth").value,
      date_from: $("inputDateFrom").value,
      date_to: $("inputDateTo").value,
      queries: $("inputQueries").value,
      max_per_query: Number($("inputMaxPerQuery").value) || 25,
      delay: Number($("inputDelay").value) || 0.3,
      output_prefix: $("inputOutputPrefix").value.trim(),
      match_fields: matchFields,
    };

    $("btnStartScrape").disabled = true;
    $("jobProgressCard").classList.remove("hidden");
    $("jobStatusBadge").className = "pill pill-indigo";
    $("jobStatusBadge").textContent = "BERJALAN";
    $("jobProgressBar").style.width = "5%";
    $("jobLogConsole").textContent = "Memulai proses scraping...\n";

    try {
      const job = await apiFetch("/api/scrape", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      pollJobStatus(job.job_id);
    } catch (err) {
      $("btnStartScrape").disabled = false;
      $("jobStatusBadge").className = "pill pill-error";
      $("jobStatusBadge").textContent = "GAGAL";
      showToast(`Gagal memulai scraping: ${err.message}`, "error");
    }
  }

  function pollJobStatus(jobId) {
    if (state.pollTimer) clearInterval(state.pollTimer);
    const tick = async () => {
      try {
        const job = await apiFetch(`/api/jobs/${jobId}`);
        const total = Math.max(job.total || 1, 1);
        const pct = job.status === "completed" ? 100 : Math.min(96, Math.max(5, Math.round((job.step / total) * 100)));
        $("jobProgressBar").style.width = `${pct}%`;
        $("jobLabel").textContent = job.label || "";
        $("jobStepText").textContent = `Langkah ${job.step} / ${total}`;
        $("jobFoundText").textContent = `Ditemukan: ${job.found || 0} berita`;
        $("jobLogConsole").textContent = (job.logs || []).join("\n");
        $("jobLogConsole").scrollTop = $("jobLogConsole").scrollHeight;

        if (job.status === "completed") {
          clearInterval(state.pollTimer);
          state.pollTimer = null;
          $("btnStartScrape").disabled = false;
          $("jobStatusBadge").className = "pill pill-true";
          $("jobStatusBadge").textContent = "SELESAI";
          showToast("Scraping & pencocokan selesai! Dashboard diperbarui.", "success");
          await loadBootstrap();
        } else if (job.status === "error") {
          clearInterval(state.pollTimer);
          state.pollTimer = null;
          $("btnStartScrape").disabled = false;
          $("jobStatusBadge").className = "pill pill-error";
          $("jobStatusBadge").textContent = "ERROR";
          showToast(`Proses gagal: ${job.error}`, "error");
        }
      } catch (err) {
        clearInterval(state.pollTimer);
        state.pollTimer = null;
        $("btnStartScrape").disabled = false;
        showToast(`Gagal memantau progres: ${err.message}`, "error");
      }
    };
    tick();
    state.pollTimer = setInterval(tick, 1200);
  }

  // --- Audit & Simulator Klasifikasi ---
  async function loadAuditTables() {
    try {
      const data = await apiFetch("/api/audit");
      const updates = data.category_updates || [];
      const matches = data.match_details || [];

      $("auditUpdateCount").textContent = `${updates.length} diperbarui`;
      $("auditMatchCount").textContent = `${matches.length} cocok`;

      $("auditUpdatesBody").innerHTML = updates.length
        ? updates
            .map(
              (u, i) => `
              <tr>
                <td class="col-num">${i + 1}</td>
                <td><div class="article-title">${escapeHtml(u.judul)}</div></td>
                <td>
                  <div class="cat-badge">${escapeHtml(u.kategori_lama || "(kosong)")}</div>
                  <div class="subcat-text">${escapeHtml(u.sub_kategori_lama || "(kosong)")}</div>
                </td>
                <td>
                  <div class="cat-badge" style="color: var(--true-text)">${escapeHtml(u.kategori_baru)}</div>
                  <div class="subcat-text">${escapeHtml(u.sub_kategori_baru)}</div>
                </td>
                <td>${escapeHtml(u.alasan)}</td>
              </tr>
            `
            )
            .join("")
        : `<tr><td colspan="5" class="empty-cell">Tidak ada perubahan kategori pada dataset aktif.</td></tr>`;

      $("auditMatchesBody").innerHTML = matches.length
        ? matches
            .map(
              (m, i) => `
              <tr>
                <td class="col-num">${i + 1}</td>
                <td>${escapeHtml(m.judul_scraping)}</td>
                <td>${escapeHtml(m.judul_lama)}</td>
                <td><span class="pill pill-true">${escapeHtml(m.metode_cocok)}</span></td>
                <td>${m.skor_judul}</td>
              </tr>
            `
            )
            .join("")
        : `<tr><td colspan="5" class="empty-cell">Belum ada data hasil scraping yang cocok dengan referensi pada run ini.</td></tr>`;
    } catch (err) {
      showToast(`Gagal memuat log audit: ${err.message}`, "error");
    }
  }

  async function runClassifyTest() {
    const judul = $("testJudul").value.trim();
    const ringkasan = $("testRingkasan").value.trim();
    const oldKat = $("testOldKat").value.trim();
    const oldSub = $("testOldSub").value.trim();
    if (!judul && !ringkasan) {
      showToast("Masukkan minimal judul atau ringkasan berita untuk diuji.", "error");
      return;
    }
    try {
      const res = await apiFetch("/api/classify-preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          judul,
          ringkasan,
          old_kategori: oldKat,
          old_sub_kategori: oldSub,
        }),
      });
      const scoresHtml = (res.top_scores || []).length
        ? `<ul class="score-list">${res.top_scores
            .map((s) => `<li><strong>${escapeHtml(s.kategori)}</strong>: skor ${s.score}</li>`)
            .join("")}</ul>`
        : `<div class="subcat-text">Tidak ada kata kunci spesifik (fallback netral).</div>`;

      let repairHtml = "";
      if (res.repair) {
        const rep = res.repair;
        repairHtml = `
          <div class="divider"></div>
          <div>
            <span class="pill ${rep.diperbarui ? "pill-indigo" : "pill-true"}">
              ${rep.diperbarui ? "KATEGORI LAMA DIPERBAIKI" : "KATEGORI LAMA SUDAH SESUAI"}
            </span>
            <p style="margin:8px 0 0; font-size:12.5px;">
              <strong>Hasil Akhir:</strong> ${escapeHtml(rep.kategori)} &rarr; ${escapeHtml(rep.sub_kategori)}<br/>
              <strong>Alasan:</strong> ${escapeHtml(rep.alasan)}
            </p>
          </div>
        `;
      }

      $("classifyResultBox").innerHTML = `
        <div class="kpi-label">Prediksi 17 Kategori Resmi</div>
        <div class="result-highlight">${escapeHtml(res.kategori)}</div>
        <div class="subcat-text" style="margin-bottom:10px;">Sub Kategori: <strong>${escapeHtml(res.sub_kategori)}</strong> (skor: ${res.score})</div>
        <div class="kpi-label">Kandidat Skor Teratas</div>
        ${scoresHtml}
        ${repairHtml}
      `;
    } catch (err) {
      showToast(`Gagal menguji klasifikasi: ${err.message}`, "error");
    }
  }

  // --- Riwayat Output ---
  function renderHistoryTable() {
    const tbody = $("historyTableBody");
    const runs = (state.bootstrap && state.bootstrap.saved_runs) || [];
    if (!runs.length) {
      tbody.innerHTML = `<tr><td colspan="5" class="empty-cell">Belum ada hasil scraping tersimpan di folder output/.</td></tr>`;
      return;
    }
    tbody.innerHTML = runs
      .map((run) => {
        const r = run.ringkasan || {};
        const pEnc = encodeURIComponent(run.prefix);
        return `
          <tr>
            <td>
              <strong>${escapeHtml(run.prefix)}</strong>
              ${run.is_active ? `<span class="pill pill-true" style="margin-left:6px;">Aktif</span>` : ""}
            </td>
            <td class="nowrap">${escapeHtml(run.generated_at || "-")}</td>
            <td>${escapeHtml(run.reference_source || "(tanpa referensi)")}</td>
            <td>
              Ditemukan: <strong>${r.total_data_ditemukan ?? "-"}</strong> ·
              TRUE: <strong style="color:var(--true-text)">${r.jumlah_data_TRUE ?? "-"}</strong> ·
              FALSE: <strong style="color:var(--false-text)">${r.jumlah_data_FALSE ?? "-"}</strong> ·
              Diperbarui: <strong style="color:var(--indigo-text)">${r.jumlah_data_yang_kategorinya_diperbarui ?? "-"}</strong>
            </td>
            <td class="nowrap">
              <button type="button" class="btn btn-outline btn-sm" data-load-run="${escapeHtml(run.prefix)}">Muat</button>
              ${run.has_csv ? `<a class="btn btn-ghost btn-sm" href="/api/export/csv?prefix=${pEnc}" download>CSV</a>` : ""}
              ${run.has_excel ? `<a class="btn btn-ghost btn-sm" href="/api/export/excel?prefix=${pEnc}" download>Excel</a>` : ""}
            </td>
          </tr>
        `;
      })
      .join("");
  }

  async function loadSavedRun(prefix) {
    try {
      const boot = await apiFetch(`/api/runs/${encodeURIComponent(prefix)}/load`, { method: "POST" });
      state.bootstrap = boot;
      state.filters.page = 1;
      renderBootstrap(boot);
      await loadRows();
      switchView("dashboard");
      showToast(`Dataset '${prefix}' berhasil dimuat ke dashboard.`, "success");
    } catch (err) {
      showToast(`Gagal memuat run: ${err.message}`, "error");
    }
  }

  // --- Event Listeners ---
  function bindEvents() {
    // Sidebar nav
    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.addEventListener("click", () => switchView(btn.dataset.view));
    });

    // Status pills filter
    document.querySelectorAll(".status-pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".status-pill").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.filters.status = btn.dataset.status;
        state.filters.page = 1;
        loadRows();
      });
    });

    // Search & dropdown filters
    $("filterSearch").addEventListener("input", (e) => {
      clearTimeout(state.searchDebounce);
      state.searchDebounce = setTimeout(() => {
        state.filters.q = e.target.value;
        state.filters.page = 1;
        loadRows();
      }, 220);
    });

    $("filterKategori").addEventListener("change", (e) => {
      state.filters.kategori = e.target.value;
      state.filters.page = 1;
      renderStatsAndCharts(state.bootstrap?.active_run?.stats, state.bootstrap?.official_categories);
      loadRows();
    });

    $("filterMonth").addEventListener("change", (e) => {
      state.filters.month = e.target.value;
      state.filters.page = 1;
      renderStatsAndCharts(state.bootstrap?.active_run?.stats, state.bootstrap?.official_categories);
      loadRows();
    });

    $("filterPageSize").addEventListener("change", (e) => {
      state.filters.page_size = Number(e.target.value) || 20;
      state.filters.page = 1;
      loadRows();
    });

    $("btnResetFilters").addEventListener("click", () => {
      state.filters = { q: "", status: "ALL", kategori: "", month: "", page: 1, page_size: 20 };
      $("filterSearch").value = "";
      $("filterKategori").value = "";
      $("filterMonth").value = "";
      $("filterPageSize").value = "20";
      document.querySelectorAll(".status-pill").forEach((b) => {
        b.classList.toggle("active", b.dataset.status === "ALL");
      });
      renderStatsAndCharts(state.bootstrap?.active_run?.stats, state.bootstrap?.official_categories);
      loadRows();
    });

    // Klik grafik bulanan & grafik kategori untuk filter cepat
    $("monthlyChart").addEventListener("click", (e) => {
      const col = e.target.closest(".month-col");
      if (!col) return;
      const ym = col.dataset.month;
      state.filters.month = state.filters.month === ym ? "" : ym;
      $("filterMonth").value = state.filters.month;
      state.filters.page = 1;
      renderStatsAndCharts(state.bootstrap?.active_run?.stats, state.bootstrap?.official_categories);
      loadRows();
    });

    $("categoryChart").addEventListener("click", (e) => {
      const row = e.target.closest(".cat-row");
      if (!row) return;
      const kat = row.dataset.kategori;
      state.filters.kategori = state.filters.kategori === kat ? "" : kat;
      $("filterKategori").value = state.filters.kategori;
      state.filters.page = 1;
      renderStatsAndCharts(state.bootstrap?.active_run?.stats, state.bootstrap?.official_categories);
      loadRows();
    });

    // Pagination
    $("btnPrevPage").addEventListener("click", () => {
      if (state.filters.page > 1) {
        state.filters.page -= 1;
        loadRows();
      }
    });
    $("btnNextPage").addEventListener("click", () => {
      state.filters.page += 1;
      loadRows();
    });

    // Delegasi klik tabel (toggle TRUE/FALSE & tombol Edit)
    $("newsTableBody").addEventListener("click", (e) => {
      const toggleBtn = e.target.closest("[data-toggle-idx]");
      if (toggleBtn) {
        handleQuickToggleStatus(Number(toggleBtn.dataset.toggleIdx), toggleBtn.dataset.nextStatus);
        return;
      }
      const editBtn = e.target.closest("[data-edit-idx]");
      if (editBtn) {
        openEditModal(Number(editBtn.dataset.editIdx));
      }
    });

    // Modal edit
    $("editKategori").addEventListener("change", (e) => populateSubCategorySelect(e.target.value));
    $("btnCloseModal").addEventListener("click", closeEditModal);
    $("btnCancelEdit").addEventListener("click", closeEditModal);
    $("btnSaveEdit").addEventListener("click", saveEditModal);
    $("editModal").addEventListener("click", (e) => {
      if (e.target === $("editModal")) closeEditModal();
    });

    // Tab sumber referensi
    document.querySelectorAll(".ref-tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        state.activeRefMode = tab.dataset.refMode;
        document.querySelectorAll(".ref-tab").forEach((t) => t.classList.toggle("active", t === tab));
        document.querySelectorAll(".ref-panel").forEach((p) => {
          p.classList.toggle("active", p.dataset.refPanel === state.activeRefMode);
        });
      });
    });

    $("selectLocalRef").addEventListener("change", (e) => {
      if (e.target.value) $("inputLocalRefPath").value = e.target.value;
    });

    // Drag & drop upload
    const dropZone = $("dropZone");
    const fileInput = $("fileUploadInput");
    $("btnChooseFile").addEventListener("click", () => fileInput.click());
    fileInput.addEventListener("change", (e) => {
      if (e.target.files && e.target.files[0]) uploadReferenceFile(e.target.files[0]);
    });
    dropZone.addEventListener("dragover", (e) => {
      e.preventDefault();
      dropZone.classList.add("dragover");
    });
    dropZone.addEventListener("dragleave", () => dropZone.classList.remove("dragover"));
    dropZone.addEventListener("drop", (e) => {
      e.preventDefault();
      dropZone.classList.remove("dragover");
      if (e.dataTransfer.files && e.dataTransfer.files[0]) {
        uploadReferenceFile(e.dataTransfer.files[0]);
      }
    });

    // Mode scraping switcher
    $("selectScrapeMode").addEventListener("change", (e) => {
      const m = e.target.value;
      $("monthlyInputs").classList.toggle("hidden", m !== "monthly");
      $("dateRangeInputs").classList.toggle("hidden", m !== "date_range");
    });

    // Form submit scraping
    $("scrapeForm").addEventListener("submit", handleStartScrape);

    // Uji klasifikasi
    $("btnRunClassifyTest").addEventListener("click", runClassifyTest);

    // Riwayat
    $("btnRefreshHistory").addEventListener("click", loadBootstrap);
    $("historyTableBody").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-load-run]");
      if (btn) loadSavedRun(btn.dataset.loadRun);
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    bindEvents();
    loadBootstrap();
  });
})();
