const TWEAKS_CATALOG = [
  {
    id: "high_perf_power",
    cat: "cpu",
    title: "Plano de Energia: Alto Desempenho",
    desc: "Mantém a frequência da CPU estável evitando economia agressiva de energia."
  },
  {
    id: "sys_resp_0",
    cat: "cpu",
    title: "Prioridade de Resposta Multimídia (0%)",
    desc: "Reduz reserva de CPU em segundo plano para priorizar jogos e aplicativos ativos."
  },
  {
    id: "menu_delay_fast",
    cat: "tweaks",
    title: "Menus Instantâneos (MenuShowDelay = 0)",
    desc: "Remove o atraso artificial ao abrir menus e submenus do Windows."
  },
  {
    id: "game_mode",
    cat: "games",
    title: "Modo de Jogo do Windows",
    desc: "Otimiza o escalonamento de processos em segundo plano durante jogos."
  },
  {
    id: "game_dvr_off",
    cat: "games",
    title: "Desativar Xbox Game DVR / Gravação em Fundo",
    desc: "Evita captura contínua de tela e reduz quedas de FPS."
  },
  {
    id: "hags_on",
    cat: "games",
    title: "Agendamento de GPU Acelerado por Hardware (HAGS)",
    desc: "Permite à placa de vídeo gerenciar sua própria fila de memória (requer reinício)."
  },
  {
    id: "net_throttling_off",
    cat: "network",
    title: "Desativar Network Throttling Index",
    desc: "Remove o limite padrão de pacotes multimídia para reduzir latência."
  },
  {
    id: "telemetry_off",
    cat: "privacy",
    title: "Desativar Telemetria do Windows",
    desc: "Reduz envio de dados de diagnóstico para servidores da Microsoft."
  },
  {
    id: "ads_off",
    cat: "privacy",
    title: "Desativar ID de Publicidade",
    desc: "Impede rastreamento de anúncios personalizados por aplicativos."
  },
  {
    id: "bing_off",
    cat: "privacy",
    title: "Desativar Pesquisa Web (Bing) no Menu Iniciar",
    desc: "Deixa a busca local do Windows mais rápida e privada."
  }
];

const history = {
  cpu: Array(24).fill(0),
  gpu: Array(24).fill(0),
  ram: Array(24).fill(0),
  disk: Array(24).fill(0),
  ping: Array(24).fill(0),
  disks: {}
};

let currentTweaksState = {};

function showToast(msg, isError = false) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.style.borderColor = isError ? "#f59e0b" : "#ef4444";
  el.classList.add("show");
  clearTimeout(window._toastTimer);
  window._toastTimer = setTimeout(() => el.classList.remove("show"), 3600);
}

function switchView(viewName) {
  document.querySelectorAll(".nav-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.view === viewName);
  });
  document.querySelectorAll(".view").forEach((v) => {
    v.classList.toggle("active", v.id === `view-${viewName}`);
  });
  if (viewName === "admin_pcs") loadAdminFleet();
  if (viewName === "fps_games") loadFpsGames(currentFpsPreset);
}

let currentFpsPreset = "1080p_comp";

async function loadFpsGames(preset = "1080p_comp") {
  currentFpsPreset = preset;
  const grid = document.getElementById("fps-games-grid");
  const summary = document.getElementById("fps-hw-summary");
  grid.innerHTML = "<div class='muted'>Analisando jogos instalados e hardware...</div>";
  const res = await window.pywebview.api.get_games_fps_estimate(preset);
  if (!res || !res.ok) {
    grid.innerHTML = "<div class='muted'>Não foi possível calcular a estimativa.</div>";
    return;
  }
  summary.textContent = `${res.hardware_summary} • ${res.installed_count} jogo(s) detectado(s) no PC`;
  grid.innerHTML = res.games.map((g) => {
    const pct = Math.min(100, Math.round((g.fps_avg / 280) * 100));
    return `
      <div class="fps-card ${g.installed ? "installed" : ""}">
        <div class="fps-card-top">
          <span class="fps-game-name">${g.name}</span>
          <span class="fps-badge ${g.installed ? "inst" : ""}">${g.installed ? "INSTALADO" : g.genre}</span>
        </div>
        <div class="fps-main-num">~${g.fps_avg}<small>FPS médio</small></div>
        <div class="fps-bar-bg"><div class="fps-bar-fill" style="width:${pct}%"></div></div>
        <div class="fps-meta-row">
          <span>Faixa: ${g.fps_range}</span>
          <span>${g.rating}</span>
        </div>
      </div>
    `;
  }).join("");
}

async function loadAdminFleet() {
  const tbody = document.getElementById("fleet-tbody");
  const banner = document.getElementById("fleet-cloud-banner");
  const res = await window.pywebview.api.get_admin_devices();
  if (!res.ok) {
    tbody.innerHTML = `<tr><td colspan="9">${res.error || "Sem permissão."}</td></tr>`;
    return;
  }
  if (!res.cloud_connected) {
    banner.style.display = "block";
    banner.innerHTML = `<strong>Modo Local:</strong> exibindo apenas os PCs registrados localmente. Para ver <strong>todos os PCs de clientes pela internet</strong>, conecte um banco gratuito no <code>config.json</code> (<code>supabase_url</code> e <code>supabase_anon_key</code>).`;
  } else {
    banner.style.display = "none";
  }
  const devices = res.devices || [];
  if (!devices.length) {
    tbody.innerHTML = `<tr><td colspan="9">Nenhum dispositivo registrado ainda.</td></tr>`;
    return;
  }
  tbody.innerHTML = devices.map((d) => `
    <tr>
      <td><strong>${d.hostname || "-"}</strong></td>
      <td>${d.user_email || "-"}</td>
      <td>${d.os || "-"}</td>
      <td>${d.cpu || "-"}</td>
      <td>${d.gpu || "-"}</td>
      <td>${d.ram_gb || "-"} GB</td>
      <td><span class="fleet-score-pill">${d.score ?? "-"}/100</span></td>
      <td>v${d.app_version || "-"}</td>
      <td>${d.last_seen || "-"}</td>
    </tr>
  `).join("");
}

function renderScoreBars(score) {
  const container = document.getElementById("score-bars");
  const totalBars = 28;
  const activeCount = Math.round((score / 100) * totalBars);
  container.innerHTML = "";
  for (let i = 0; i < totalBars; i++) {
    const bar = document.createElement("div");
    bar.className = "score-bar" + (i < activeCount ? " active" : "");
    const heightPct = 18 + Math.round(((i + 1) / totalBars) * 82);
    bar.style.height = `${heightPct}%`;
    container.appendChild(bar);
  }
}

function renderRadar(radar) {
  const svg = document.getElementById("radar-svg");
  const labels = ["CPU", "RAM", "GPU", "Rede", "Privacidade", "Disco"];
  const cx = 120, cy = 105, maxR = 68;
  const n = labels.length;

  let html = "";
  // Grid polygons
  [0.33, 0.66, 1].forEach((scale) => {
    const pts = labels.map((_, i) => {
      const ang = (Math.PI * 2 * i) / n - Math.PI / 2;
      return `${cx + Math.cos(ang) * maxR * scale},${cy + Math.sin(ang) * maxR * scale}`;
    }).join(" ");
    html += `<polygon points="${pts}" fill="none" stroke="rgba(255,255,255,0.1)" stroke-width="1"/>`;
  });

  // Axes & Labels
  labels.forEach((lbl, i) => {
    const ang = (Math.PI * 2 * i) / n - Math.PI / 2;
    const x = cx + Math.cos(ang) * maxR;
    const y = cy + Math.sin(ang) * maxR;
    const lx = cx + Math.cos(ang) * (maxR + 18);
    const ly = cy + Math.sin(ang) * (maxR + 14);
    html += `<line x1="${cx}" y1="${cy}" x2="${x}" y2="${y}" stroke="rgba(255,255,255,0.08)"/>`;
    html += `<text x="${lx}" y="${ly}" fill="#a1a1aa" font-size="10" text-anchor="middle" dominant-baseline="middle">${lbl}</text>`;
  });

  // Data polygon
  const dataPts = labels.map((lbl, i) => {
    const val = Math.max(10, Math.min(100, radar[lbl] || 50)) / 100;
    const ang = (Math.PI * 2 * i) / n - Math.PI / 2;
    return `${cx + Math.cos(ang) * maxR * val},${cy + Math.sin(ang) * maxR * val}`;
  }).join(" ");

  html += `<polygon points="${dataPts}" fill="rgba(220, 38, 38, 0.32)" stroke="#ef4444" stroke-width="2"/>`;
  svg.innerHTML = html;
}

function renderSparkline(svgId, arr, maxVal = 100) {
  const svg = document.getElementById(svgId);
  if (!svg) return;
  const w = 200, h = 50;
  const pts = arr.map((v, i) => {
    const x = (i / (arr.length - 1)) * w;
    const norm = Math.max(0, Math.min(1, v / maxVal));
    const y = h - norm * (h - 6) - 3;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  const line = pts.join(" ");
  const area = `0,${h} ${line} ${w},${h}`;
  svg.innerHTML = `
    <polygon points="${area}" fill="rgba(220, 38, 38, 0.18)" />
    <polyline points="${line}" fill="none" stroke="#ef4444" stroke-width="2" stroke-linejoin="round" />
  `;
}

function renderTweaksContainers() {
  const containers = {
    all: document.getElementById("tweaks-all"),
    cpu: document.getElementById("tweaks-cpu"),
    games: document.getElementById("tweaks-games"),
    network: document.getElementById("tweaks-network"),
    privacy: document.getElementById("tweaks-privacy")
  };
  Object.values(containers).forEach((c) => { if (c) c.innerHTML = ""; });

  TWEAKS_CATALOG.forEach((tw) => {
    const checked = Boolean(currentTweaksState[tw.id]);
    const makeRow = () => {
      const row = document.createElement("div");
      row.className = "tweak-row";
      row.innerHTML = `
        <div>
          <div class="tweak-title">${tw.title}</div>
          <div class="tweak-desc">${tw.desc}</div>
        </div>
        <label class="switch">
          <input type="checkbox" data-tweak="${tw.id}" ${checked ? "checked" : ""}>
          <span class="slider"></span>
        </label>
      `;
      row.querySelector("input").addEventListener("change", async (e) => {
        const enable = e.target.checked;
        const res = await window.pywebview.api.apply_tweak(tw.id, enable);
        if (!res.ok) {
          e.target.checked = !enable;
          showToast(res.error || "Falha ao aplicar ajuste.", true);
        } else {
          currentTweaksState[tw.id] = enable;
          showToast(res.message);
          loadOverview();
        }
      });
      return row;
    };

    if (containers.all) containers.all.appendChild(makeRow());
    if (containers[tw.cat]) containers[tw.cat].appendChild(makeRow());
  });
}

async function loadAppStatus() {
  const st = await window.pywebview.api.get_app_status();
  document.getElementById("app-version").textContent = `v${st.version}`;
  const adminBadge = document.getElementById("admin-badge");
  const adminText = document.getElementById("admin-text");
  if (st.is_admin) {
    adminBadge.classList.add("is-admin");
    adminText.textContent = "ADMIN ATIVO";
  } else {
    adminBadge.classList.remove("is-admin");
    adminText.textContent = "ATIVAR ADMIN";
  }
}

async function loadOverview() {
  const data = await window.pywebview.api.get_system_overview();
  document.getElementById("score-val").textContent = data.score;
  document.getElementById("score-status").textContent =
    data.score >= 85 ? "Desempenho Excelente!" :
    data.score >= 65 ? "Bom, mas ainda há margem para melhorar." :
    "Sistema padrão — pronto para otimização.";
  document.getElementById("score-hw-meta").textContent =
    `${data.cpu_name} (${data.cpu_cores}N/${data.cpu_threads}T) • ${data.gpu_name} • ${data.ram_total_gb} GB RAM • ${data.disk_free_gb} GB livres`;
  document.getElementById("power-scheme-label").textContent = `Energia: ${data.active_power}`;
  document.getElementById("qa-temp-size").textContent = `${data.temp_mb} MB de temporários`;
  document.getElementById("cleanup-temp-val").textContent = `${data.temp_mb} MB`;
  document.getElementById("live-cpu-sub").textContent = `${data.cpu_name} • ${data.cpu_cores}N/${data.cpu_threads}T`;
  const vramLbl = data.gpu_vram_gb ? ` (${data.gpu_vram_gb} GB)` : "";
  document.getElementById("live-gpu-sub").textContent = `${data.gpu_name}${vramLbl}`;
  document.getElementById("live-ping-sub").textContent = `${data.net_adapter} • 1.1.1.1`;

  // Populate full hardware specs
  const ghzStr = data.cpu_ghz ? ` @ ${data.cpu_ghz} GHz` : "";
  document.getElementById("spec-cpu").textContent = `${data.cpu_name} (${data.cpu_cores}N/${data.cpu_threads}T${ghzStr})`;

  const vramStr = data.gpu_vram_gb ? ` (${data.gpu_vram_gb} GB VRAM)` : "";
  document.getElementById("spec-gpu").textContent = `${data.gpu_name}${vramStr}`;

  const ramSpd = data.ram_speed ? ` • ${data.ram_speed} MHz` : "";
  const ramSlots = data.ram_slots ? ` (${data.ram_slots}x)` : "";
  document.getElementById("spec-ram").textContent = `${data.ram_total_gb} GB${ramSlots}${ramSpd}`;

  document.getElementById("spec-board").textContent = data.board || "Desconhecida";
  document.getElementById("spec-disk").textContent = `${data.disk_model} • ${data.disk_free_gb}/${data.disk_total_gb} GB livres`;
  document.getElementById("spec-os").textContent = `${data.os} • ${data.net_adapter}`;

  renderScoreBars(data.score);
  renderRadar(data.radar);
  currentTweaksState = data.tweaks || {};
  renderTweaksContainers();
}

async function pollTelemetry() {
  try {
    const t = await window.pywebview.api.get_live_telemetry();
    document.getElementById("live-cpu").textContent = Math.round(t.cpu);
    document.getElementById("live-gpu").textContent = Math.round(t.gpu_pct || 0);
    document.getElementById("live-ram").textContent = Math.round(t.mem_pct);
    document.getElementById("live-ram-sub").textContent = `${t.mem_used_gb} GB / ${t.mem_total_gb} GB`;
    document.getElementById("live-disk").textContent = Math.round(t.disk_pct);
    document.getElementById("live-disk-sub").textContent = `${t.disk_mbps} MB/s`;
    document.getElementById("live-ping").textContent = t.ping_ms !== null ? t.ping_ms : "--";

    history.cpu.push(t.cpu); history.cpu.shift();
    history.gpu.push(t.gpu_pct || 0); history.gpu.shift();
    history.ram.push(t.mem_pct); history.ram.shift();
    history.disk.push(t.disk_pct); history.disk.shift();
    history.ping.push(t.ping_ms || 0); history.ping.shift();

    renderSparkline("spark-cpu", history.cpu, 100);
    renderSparkline("spark-gpu", history.gpu, 100);
    renderSparkline("spark-ram", history.ram, 100);
    renderSparkline("spark-disk", history.disk, 100);
    renderSparkline("spark-ping", history.ping, 120);

    // Per-drive extra disks (D:, E:, F:, G:, ...)
    const extraGrid = document.getElementById("extra-disks-grid");
    const disks = t.extra_disks || [];
    if (disks.length) {
      disks.forEach((d) => {
        const key = d.name.replace(":", "");
        if (!history.disks[key]) history.disks[key] = Array(24).fill(0);
        history.disks[key].push(d.pct || 0);
        history.disks[key].shift();

        let card = document.getElementById(`disk-card-${key}`);
        if (!card) {
          card = document.createElement("div");
          card.className = "card live-card";
          card.id = `disk-card-${key}`;
          card.innerHTML = `
            <div class="live-head">
              <span class="live-name">DISCO ${d.name}</span>
              <span class="live-val"><span id="live-disk-${key}">0</span><small>%</small></span>
            </div>
            <svg class="sparkline" id="spark-disk-${key}" viewBox="0 0 200 50" preserveAspectRatio="none"></svg>
            <div class="live-sub" id="live-disk-sub-${key}">0 MB/s</div>
          `;
          extraGrid.appendChild(card);
        }
        document.getElementById(`live-disk-${key}`).textContent = Math.round(d.pct || 0);
        const spaceInfo = d.free_gb !== null && d.total_gb !== null ? ` • ${d.free_gb}/${d.total_gb} GB livres` : "";
        document.getElementById(`live-disk-sub-${key}`).textContent = `${d.mbps || 0} MB/s${spaceInfo}`;
        renderSparkline(`spark-disk-${key}`, history.disks[key], 100);
      });
    }
  } catch (e) {
    // ignore transient polling errors
  }
}

async function loadStartup() {
  const list = document.getElementById("startup-list");
  const items = await window.pywebview.api.get_startup_items();
  if (!items.length) {
    list.innerHTML = "<div class='muted'>Nenhum item de inicialização encontrado no Registro.</div>";
    return;
  }
  list.innerHTML = items.map((it) => `
    <div class="startup-item">
      <div>
        <div><strong>${it.name}</strong></div>
        <div class="startup-cmd">${it.command}</div>
      </div>
      <span class="startup-scope">${it.scope}</span>
    </div>
  `).join("");
}

window.applyDns = async (mode) => {
  const res = await window.pywebview.api.optimize_network(mode);
  showToast(res.ok ? res.message : res.error, !res.ok);
};

window.applyProfile = async (profileId) => {
  const report = document.getElementById("profile-report");
  report.textContent = "Aplicando perfil...";
  const res = await window.pywebview.api.apply_profile(profileId);
  if (!res.ok) {
    report.textContent = res.error || "Falha ao aplicar perfil.";
    showToast(res.error || "Falha ao aplicar perfil.", true);
    return;
  }
  report.textContent = res.message;
  showToast(res.message);
  await loadOverview();
};

async function loadHealthSensors() {
  try {
    const h = await window.pywebview.api.get_health_sensors();
    document.getElementById("health-cpu-temp").textContent =
      h.cpu_temp_c !== null && h.cpu_temp_c !== undefined ? `${h.cpu_temp_c} °C` : "Sensor não exposto pelo BIOS";
    document.getElementById("health-gpu-temp").textContent =
      h.gpu_temp_c !== null && h.gpu_temp_c !== undefined ? `${h.gpu_temp_c} °C` : "Via driver Radeon/Adrenalin";
    const statusLabel = h.disk_health === "Healthy" ? "Saudável" : (h.disk_health || "OK");
    const warn = h.disk_free_pct !== undefined && h.disk_free_pct < 10 ? " (Quase cheio!)" : "";
    document.getElementById("health-disk").textContent =
      `${h.disk_name || "Disco"} • ${statusLabel} (${h.disk_free_pct ?? "--"}% livre)${warn}`;
  } catch (e) {}
}

let authMode = "login";

function setAuthError(msg, isSuccess = false) {
  const errEl = document.getElementById("auth-error");
  errEl.classList.toggle("success", isSuccess);
  if (!msg) {
    errEl.style.display = "none";
    errEl.textContent = "";
  } else {
    errEl.style.display = "block";
    errEl.textContent = msg;
  }
}

function enterAppWithUser(user) {
  document.getElementById("auth-screen").classList.add("hidden");
  const pill = document.getElementById("user-pill");
  const badge = user.is_app_admin ? " (ADMIN)" : "";
  document.getElementById("user-name-label").textContent = (user.name || user.email) + badge;
  pill.style.display = "flex";
  document.getElementById("nav-admin-pcs").style.display = user.is_app_admin ? "flex" : "none";
  window.pywebview.api.report_device_checkin(null).catch(() => {});
}

function setupAuthUI() {
  const tabLogin = document.getElementById("tab-login");
  const tabReg = document.getElementById("tab-register");
  const fieldName = document.getElementById("field-name");
  const submitBtn = document.getElementById("auth-submit-btn");

  const setMode = (mode) => {
    authMode = mode;
    setAuthError("");
    tabLogin.classList.toggle("active", mode === "login");
    tabReg.classList.toggle("active", mode === "register");
    fieldName.style.display = mode === "register" ? "flex" : "none";
    submitBtn.textContent = mode === "register" ? "Criar Conta" : "Entrar no AZOTIMIZER";
  };

  tabLogin.addEventListener("click", () => setMode("login"));
  tabReg.addEventListener("click", () => setMode("register"));

  document.getElementById("auth-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    setAuthError("");
    const name = document.getElementById("auth-name").value;
    const email = document.getElementById("auth-email").value;
    const password = document.getElementById("auth-password").value;

    const res = authMode === "register"
      ? await window.pywebview.api.register_account(name, email, password)
      : await window.pywebview.api.login_account(email, password);

    if (!res.ok) {
      setAuthError(res.error || "Falha na autenticação.");
      return;
    }
    if (res.created) {
      setMode("login");
      document.getElementById("auth-email").value = res.email || email;
      document.getElementById("auth-password").value = "";
      setAuthError(res.message || "Conta criada com sucesso! Faça login abaixo.", true);
      return;
    }
    enterAppWithUser(res.user);
  });

  document.getElementById("btn-google-login").addEventListener("click", async () => {
    setAuthError("");
    const btn = document.getElementById("btn-google-login");
    btn.disabled = true;
    const res = await window.pywebview.api.login_with_google();
    btn.disabled = false;
    if (!res.ok) {
      setAuthError(res.error || "Falha no login com Google.");
      return;
    }
    enterAppWithUser(res.user);
  });

  document.getElementById("btn-logout").addEventListener("click", async () => {
    await window.pywebview.api.logout_account();
    document.getElementById("user-pill").style.display = "none";
    document.getElementById("nav-admin-pcs").style.display = "none";
    switchView("dashboard");
    document.getElementById("auth-screen").classList.remove("hidden");
  });

  document.getElementById("btn-refresh-fleet").addEventListener("click", loadAdminFleet);

  document.getElementById("btn-bench-dns").addEventListener("click", async () => {
    const box = document.getElementById("dns-bench-results");
    box.innerHTML = "<div class='muted'>Testando latência dos servidores DNS...</div>";
    const res = await window.pywebview.api.benchmark_dns();
    box.innerHTML = (res.results || []).map((r) => `
      <div class="dns-bench-item ${r.id === res.best_id ? "best" : ""}">
        <strong>${r.name} ${r.id === res.best_id ? "★" : ""}</strong>
        <span>${r.ip}</span>
        <strong style="color:${r.id === res.best_id ? "#86efac" : "#fca5a5"}">${r.ping_ms !== null ? r.ping_ms + " ms" : "Sem resposta"}</strong>
      </div>
    `).join("");
  });

  document.getElementById("btn-repair-net").addEventListener("click", async () => {
    const res = await window.pywebview.api.repair_network();
    showToast(res.ok ? res.message : res.error, !res.ok);
  });

  document.querySelectorAll(".fps-preset-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".fps-preset-btn").forEach((b) => {
        b.classList.remove("btn-primary", "active");
        b.classList.add("btn-secondary");
      });
      btn.classList.remove("btn-secondary");
      btn.classList.add("btn-primary", "active");
      loadFpsGames(btn.dataset.preset);
    });
  });
}

window.addEventListener("pywebviewready", async () => {
  setupAuthUI();
  const sess = await window.pywebview.api.get_auth_session();
  if (sess && sess.authenticated && sess.user) {
    enterAppWithUser(sess.user);
  }

  // Navigation
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });

  // Window controls
  document.getElementById("btn-min").addEventListener("click", () => window.pywebview.api.minimize_window());
  document.getElementById("btn-max").addEventListener("click", () => window.pywebview.api.toggle_maximize());
  document.getElementById("btn-close").addEventListener("click", () => window.pywebview.api.close_window());

  // Admin button
  document.getElementById("admin-badge").addEventListener("click", async () => {
    const res = await window.pywebview.api.request_admin();
    if (res.already_admin) {
      showToast("AZOTIMIZER já está rodando com privilégios de Administrador.");
    } else if (!res.ok) {
      showToast(res.error || "Elevação cancelada.", true);
    }
  });

  // Quick actions
  document.getElementById("qa-free-ram").addEventListener("click", async () => {
    const res = await window.pywebview.api.free_ram();
    showToast(res.message);
    pollTelemetry();
  });

  document.getElementById("qa-cleanup").addEventListener("click", () => switchView("cleanup"));
  document.getElementById("qa-network").addEventListener("click", () => applyDns("cloudflare"));
  document.getElementById("qa-diag").addEventListener("click", () => switchView("tweaks"));
  document.getElementById("btn-go-diagnostico").addEventListener("click", () => switchView("tweaks"));
  document.getElementById("btn-reanalyze").addEventListener("click", () => {
    loadOverview();
    showToast("Diagnóstico atualizado!");
  });

  document.getElementById("btn-run-cleanup").addEventListener("click", async () => {
    const res = await window.pywebview.api.clean_temp_files();
    showToast(res.message);
    loadOverview();
  });

  document.getElementById("btn-create-restore").addEventListener("click", async () => {
    showToast("Criando ponto de restauração...");
    const res = await window.pywebview.api.create_restore_point();
    showToast(res.ok ? res.message : res.error, !res.ok);
  });

  await loadAppStatus();
  await loadOverview();
  loadHealthSensors();
  await pollTelemetry();
  setInterval(pollTelemetry, 1500);

  // Silent background update check
  try {
    const upd = await window.pywebview.api.check_for_updates();
    if (upd && upd.has_update && upd.download_url) {
      const btn = document.getElementById("update-badge");
      btn.textContent = `⬇ Atualizar p/ v${upd.latest_version}`;
      btn.style.display = "inline-flex";
      btn.addEventListener("click", async () => {
        btn.textContent = "Baixando...";
        btn.disabled = true;
        const res = await window.pywebview.api.install_update(upd.download_url);
        if (!res.ok) {
          btn.textContent = `⬇ Atualizar p/ v${upd.latest_version}`;
          btn.disabled = false;
          showToast(res.error || "Erro ao atualizar.", true);
        }
      });
    }
  } catch (e) {}
});
