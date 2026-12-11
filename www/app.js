(() => {
  const $ = (id) => document.getElementById(id);

  const params = new URLSearchParams(location.search);
  const sessionId = params.get("s") || "";

  const boot = $("boot");
  const bootLog = $("boot-log");
  const bootHint = $("boot-hint");
  const led = $("led");
  const linkState = $("link-state");
  const metaSize = $("meta-size");
  const metaCwd = $("meta-cwd");
  const metaClock = $("meta-clock");
  const metaMode = $("meta-mode");
  const metaHost = $("meta-host");
  const subtitle = $("subtitle");
  const btnSudo = $("btn-sudo");
  const sudoState = $("sudo-state");
  const sudoDock = btnSudo && btnSudo.closest(".sudo-dock");
  const sudoPrompt = $("sudo-prompt");
  const sudoUninstall = $("sudo-app-uninstall");
  const sudoUnSep = document.querySelector(".sudo-un-sep");
  const btnLlama = $("btn-llamafile");
  const llamaWrap = $("llama-wrap");
  const llamaFrame = $("llama-frame");
  const llamaOffTitle = $("llama-off-title");
  const llamaOffBody = $("llama-off-body");
  const llamaOffHint = $("llama-off-hint");

  const SUBTITLE_AGENT = "COMMAND CONSOLE // GROK BUILD";
  const SUBTITLE_FB = "COMMAND CONSOLE // FREEBUFF";
  const SUBTITLE_LLAMA = "LOCAL LLM // 127.0.0.1:8080";
  const LLAMAFILE_FALLBACK = "http://127.0.0.1:8080/";

  metaHost.textContent = location.hostname || "127.0.0.1";
  let llamaOn = false;
  let llamaBusy = false;
  let llamaLoaded = false;
  let grokLink = "";
  let modeBeforeLlama = metaMode.textContent || "PTY";
  let agentProvider = "grok";
  let agentBusy = false;
  let freebuffInstalled = false;
  const agentSubtitle = () =>
    agentProvider === "freebuff" ? SUBTITLE_FB : SUBTITLE_AGENT;

  const setLink = (mode, origin) => {
    if (origin !== "llama") grokLink = mode;
    if (llamaOn && origin !== "llama") return;
    led.className = "led" + (mode === "ok" ? " ok" : mode === "bad" ? " bad" : "");
    if (origin === "llama") {
      linkState.textContent = mode === "ok" ? "LLAMAFILE" : "NO LLAMAFILE";
      return;
    }
    linkState.textContent =
      mode === "ok" ? "ONLINE" : mode === "bad" ? "OFFLINE" : "STANDBY";
  };

  const tick = () => {
    const d = new Date();
    metaClock.textContent = d.toTimeString().slice(0, 8);
  };
  tick();
  setInterval(tick, 1000);

  const allowMeter = $("allow-meter");
  const allowLeft = $("allow-left");
  const allowFill = $("allow-fill");
  const allowTok = $("allow-tok");

  const compactTokens = (n) => {
    const abs = Math.abs(n);
    const units = [
      [1e9, "B"],
      [1e6, "M"],
      [1e3, "K"],
    ];
    for (const [div, suffix] of units) {
      if (abs >= div) {
        const value = n / div;
        const digits = value >= 100 ? 0 : value >= 10 ? 1 : 2;
        return value.toFixed(digits).replace(/\.0+$/, "").replace(/(\.\d)0$/, "$1") + suffix;
      }
    }
    return String(Math.round(n));
  };

  const paintAllowance = (meta) => {
    if (!allowMeter || !allowLeft || !allowFill || !allowTok) return;
    if (!meta || !meta.ok || typeof meta.remainingPercent !== "number") {
      allowLeft.textContent = "--";
      allowFill.style.width = "0%";
      allowTok.textContent = "-- TOK";
      allowMeter.className = "allow-meter";
      allowMeter.title = (meta && meta.error) || "Weekly allowance unavailable";
      return;
    }
    const left = Math.max(0, meta.remainingPercent);
    const used = typeof meta.usedPercent === "number" ? meta.usedPercent : 100 - left;
    const shown = Number.isInteger(left) ? String(left) : left.toFixed(1).replace(/\.0$/, "");
    allowLeft.textContent = shown + "%";
    allowFill.style.width = Math.min(100, left) + "%";
    const band = left <= 1 ? "critical" : left <= 20 ? "alert" : left <= 75 ? "warn" : "ok";
    allowMeter.className = "allow-meter " + band;
    const tokens = meta.tokens;
    if (tokens && typeof tokens.total === "number") {
      allowTok.textContent = "USED " + compactTokens(tokens.total) + " TOK";
    } else {
      allowTok.textContent = "USED -- TOK";
    }
    const reset = meta.periodEnd ? new Date(meta.periodEnd) : null;
    const resetText =
      reset && !Number.isNaN(reset.getTime())
        ? reset.toLocaleString(undefined, {
            month: "short",
            day: "numeric",
            hour: "numeric",
            minute: "2-digit",
          })
        : "the period end";
    const build =
      typeof meta.grokBuildPercent === "number" ? meta.grokBuildPercent.toFixed(1) + "%" : "n/a";
    const prepaid =
      typeof meta.prepaidCents === "number" ? "$" + (meta.prepaidCents / 100).toFixed(2) : "n/a";
    const recorded =
      tokens && typeof tokens.total === "number" ? tokens.total.toLocaleString() : "unknown";
    allowMeter.title = [
      "Weekly pool remaining. This number falls as the account is used.",
      used.toFixed(1) + "% used. Grok Build accounts for " + build + " of the pool.",
      "Resets " + resetText + ".",
      "This PC has recorded " + recorded + " tokens since the window opened.",
      "Prepaid balance " + prepaid + ".",
      meta.note || "",
      meta.stale ? "Last good reading; the latest check failed." : "",
    ]
      .filter(Boolean)
      .join(" ");
  };

  const loadAllowance = async () => {
    try {
      const resp = await fetch("/api/usage", { cache: "no-store" });
      paintAllowance(await resp.json());
    } catch (err) {
      paintAllowance({ ok: false, error: err && err.message ? err.message : "usage check failed" });
    }
  };
  loadAllowance();
  setInterval(loadAllowance, 15000);

  const lines = [
    { at: 60, text: "UED COMMAND INTERFACE  //  REV 0.2.8-WIN" },
    { at: 220, text: "COMMS ARRAY ............... READY" },
    { at: 380, text: "AUTH TOKEN ................ LOCAL-ONLY" },
    { at: 540, text: "CONPTY ALLOCATOR .......... OK" },
    { at: 720, text: "COMM-LINK ESTABLISHED" },
    { at: 980, text: "ADJUTANT ONLINE. GOOD MORNING, CAPTAIN." },
  ];

  const typeLines = () =>
    new Promise((resolve) => {
      let i = 0;
      const shown = [];
      const start = performance.now();
      const step = (now) => {
        while (i < lines.length && now - start >= lines[i].at) {
          shown.push(lines[i].text);
          i += 1;
        }
        bootLog.textContent = shown.map((l) => "> " + l).join("\n");
        if (i < lines.length) requestAnimationFrame(step);
        else resolve();
      };
      requestAnimationFrame(step);
    });

  const FitAddonCtor =
    (window.FitAddon && window.FitAddon.FitAddon) || window.FitAddon;

  const TERM_THEME = {
    background: "#0a0202",
    foreground: "#ffd6d6",
    cursor: "#e22b2b",
    cursorAccent: "#0a0202",
    selectionBackground: "#5a1515",
    selectionForeground: "#ffd6d6",
    black: "#050000",
    red: "#e22b2b",
    green: "#5dffb0",
    yellow: "#ffb347",
    blue: "#a07070",
    magenta: "#e22b2b",
    cyan: "#ff6a4a",
    white: "#ffd6d6",
    brightBlack: "#a07070",
    brightRed: "#ff6a4a",
    brightGreen: "#8affc8",
    brightYellow: "#ffb347",
    brightBlue: "#e22b2b",
    brightMagenta: "#ff6a6a",
    brightCyan: "#ff8f82",
    brightWhite: "#fff4f4",
  };

  const TERM_THEME_FB = {
    background: "#020814",
    foreground: "#d6e6ff",
    cursor: "#3d8bff",
    cursorAccent: "#020814",
    selectionBackground: "#14386a",
    selectionForeground: "#d6e6ff",
    black: "#00040c",
    red: "#3d8bff",
    green: "#7dffc3",
    yellow: "#ffd27a",
    blue: "#6aa6ff",
    magenta: "#8eb6ff",
    cyan: "#9fd4ff",
    white: "#d6e6ff",
    brightBlack: "#7f9cc4",
    brightRed: "#8eb6ff",
    brightGreen: "#b6ffe0",
    brightYellow: "#ffe2a8",
    brightBlue: "#3d8bff",
    brightMagenta: "#c5dcff",
    brightCyan: "#d6f0ff",
    brightWhite: "#f4f8ff",
  };

  const TAB_NAMES = ["alpha", "beta", "omega"];
  const panes = {};
  let activeName = "alpha";
  let openCount = 0;
  let failCount = 0;
  let consoleReady = false;

  const tabIds = {
    alpha: params.get("alpha") || sessionId,
    beta: params.get("beta") || "",
    omega: params.get("omega") || "",
  };

  const activePane = () => panes[activeName];

  const paintTabLink = (name, mode) => {
    const btn = $("tab-" + name);
    if (!btn) return;
    btn.classList.toggle("ok", mode === "ok");
    btn.classList.toggle("bad", mode === "bad");
  };

  const applyPaneMeta = (pane) => {
    if (!pane) return;
    metaSize.textContent = pane.term.cols + "×" + pane.term.rows;
    if (pane.cwd) {
      metaCwd.textContent = pane.cwd;
      metaCwd.title = pane.cwd;
    }
    if (pane.mode) metaMode.textContent = pane.mode;
  };

  const fitPane = (pane) => {
    if (!pane) return;
    try {
      pane.fit.fit();
    } catch {
      return;
    }
    if (pane === activePane()) {
      metaSize.textContent = pane.term.cols + "×" + pane.term.rows;
    }
    if (pane.ws && pane.ws.readyState === WebSocket.OPEN) {
      pane.ws.send(JSON.stringify({ type: "resize", cols: pane.term.cols, rows: pane.term.rows }));
    }
  };

  const showTab = (name) => {
    if (!TAB_NAMES.includes(name)) return;
    activeName = name;
    TAB_NAMES.forEach((n) => {
      const paneEl = $("pane-" + n);
      const tabBtn = $("tab-" + n);
      const on = n === name;
      if (paneEl) {
        paneEl.classList.toggle("active", on);
        paneEl.hidden = !on;
      }
      if (tabBtn) tabBtn.setAttribute("aria-selected", on ? "true" : "false");
    });
    const pane = panes[name];
    if (pane) {
      fitPane(pane);
      if (!llamaOn) pane.term.focus();
      applyPaneMeta(pane);
    }
  };

  const makePane = (name) => {
    const el = $("term-" + name);
    const term = new Terminal({
      cursorBlink: true,
      cursorStyle: "block",
      fontFamily: '"Share Tech Mono", ui-monospace, monospace',
      fontSize: 15,
      lineHeight: 1.15,
      letterSpacing: 0,
      scrollback: 8000,
      allowProposedApi: true,
      theme: agentProvider === "freebuff" ? TERM_THEME_FB : TERM_THEME,
    });
    const fit = new FitAddonCtor();
    term.loadAddon(fit);
    term.open(el);
    const pane = { name, term, fit, ws: null, cwd: "", mode: "" };
    panes[name] = pane;
    term.onData((data) => {
      if (pane.ws && pane.ws.readyState === WebSocket.OPEN) pane.ws.send(data);
    });
    return pane;
  };

  const connectPane = (name, sid) => {
    const pane = panes[name] || makePane(name);
    if (!sid) {
      paintTabLink(name, "bad");
      return;
    }
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/${sid}`);
    ws.binaryType = "arraybuffer";
    pane.ws = ws;

    ws.onopen = () => {
      openCount += 1;
      paintTabLink(name, "ok");
      if (openCount === 1) {
        setLink("ok");
        bootHint.textContent = "CHANNEL OPEN";
        boot.classList.add("done");
      }
      fitPane(pane);
      if (name === activeName && !llamaOn) pane.term.focus();
    };

    ws.onmessage = (ev) => {
      if (typeof ev.data === "string") {
        try {
          const msg = JSON.parse(ev.data);
          if (msg.type === "meta") {
            if (msg.cwd) pane.cwd = msg.cwd;
            if (msg.mode) pane.mode = msg.mode;
            if (name === activeName && !llamaOn) applyPaneMeta(pane);
          } else if (msg.type === "exit") {
            paintTabLink(name, "bad");
            if (name === activeName) {
              setLink("bad");
              linkState.textContent = "ENDED " + (msg.code ?? "");
            }
          }
        } catch {
          pane.term.write(ev.data);
        }
        return;
      }
      pane.term.write(new Uint8Array(ev.data));
    };

    ws.onclose = () => {
      paintTabLink(name, "bad");
      if (name === activeName) setLink("bad");
    };

    ws.onerror = () => {
      failCount += 1;
      paintTabLink(name, "bad");
      if (name === activeName) setLink("bad");
      if (openCount === 0 && failCount >= TAB_NAMES.length) {
        boot.classList.add("error");
        bootHint.textContent = "COMM-LINK FAILED";
      }
    };
  };

  const cloneSession = async (fromId) => {
    const resp = await fetch("/api/session/clone", {
      method: "POST",
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ from: fromId }),
    });
    if (!resp.ok) throw new Error("clone failed");
    const meta = await resp.json();
    if (!meta || !meta.id) throw new Error("clone returned no id");
    return meta.id;
  };

  const ensureTabIds = async () => {
    const seed = tabIds.alpha;
    if (!seed) return;
    for (const name of ["beta", "omega"]) {
      if (tabIds[name]) continue;
      try {
        tabIds[name] = await cloneSession(seed);
      } catch {
        tabIds[name] = "";
      }
    }
    try {
      const u = new URL(location.href);
      u.searchParams.set("s", tabIds.alpha);
      u.searchParams.set("alpha", tabIds.alpha);
      if (tabIds.beta) u.searchParams.set("beta", tabIds.beta);
      if (tabIds.omega) u.searchParams.set("omega", tabIds.omega);
      history.replaceState({}, "", u);
    } catch {
      /* ignore */
    }
  };

  const connect = async () => {
    TAB_NAMES.forEach(makePane);
    if (!tabIds.alpha) {
      setLink("bad");
      boot.classList.add("error");
      bootHint.textContent = "NO SESSION  //  RUN  adjutant";
      consoleReady = true;
      return;
    }
    await ensureTabIds();
    TAB_NAMES.forEach((name) => connectPane(name, tabIds[name]));
    showTab("alpha");
    consoleReady = true;
  };

  document.querySelectorAll(".chan-tab").forEach((btn) => {
    btn.addEventListener("click", (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      if (llamaOn) return;
      showTab(btn.getAttribute("data-tab"));
    });
  });

  window.addEventListener("resize", () => {
    fitPane(activePane());
  });

  document.addEventListener("click", (ev) => {
    if (llamaOn) return;
    if (ev.target.closest("a, button, nav, input, textarea, iframe, #sudo-prompt")) return;
    const pane = activePane();
    if (pane) pane.term.focus();
  });

  const openPortal = (url, name) => {
    const width = Math.min(1440, Math.max(900, Math.round(screen.availWidth * 0.68)));
    const height = Math.min(960, Math.max(700, Math.round(screen.availHeight * 0.86)));
    const left = Math.max(24, Math.round(screen.availWidth - width - 28));
    const top = Math.max(24, Math.round((screen.availHeight - height) / 2));
    const features = [
      "popup=yes",
      `width=${width}`,
      `height=${height}`,
      `left=${left}`,
      `top=${top}`,
      "resizable=yes",
      "scrollbars=yes",
      "menubar=no",
      "toolbar=no",
      "location=yes",
      "status=no",
    ].join(",");
    const win = window.open(url, name, features);
    if (win) {
      try {
        win.opener = null;
      } catch {
        /* ignore */
      }
      try {
        win.focus();
      } catch {
        /* ignore */
      }
    }
  };

  $("btn-imagine").addEventListener("click", (ev) => {
    ev.preventDefault();
    openPortal("https://grok.com/imagine", "adjutantImagine");
  });
  $("btn-grok").addEventListener("click", (ev) => {
    ev.preventDefault();
    openPortal("https://grok.com", "adjutantGrok");
  });

  const llamaUrl = (base) => {
    const raw = (base || LLAMAFILE_FALLBACK).trim();
    return raw.endsWith("/") ? raw : raw + "/";
  };

  const probeLlama = async () => {
    try {
      const resp = await fetch("/api/llamafile", { cache: "no-store" });
      const meta = await resp.json();
      return {
        ok: Boolean(meta && meta.ok),
        url: llamaUrl(meta && meta.url),
        error: meta && meta.error,
      };
    } catch {
      return { ok: false, url: llamaUrl(LLAMAFILE_FALLBACK) };
    }
  };

  const ensureLlama = async () => {
    const already = await probeLlama();
    if (already.ok) return already;
    const resp = await fetch("/api/llamafile", {
      method: "POST",
      cache: "no-store",
    });
    const meta = await resp.json();
    return {
      ok: Boolean(meta && meta.ok),
      url: llamaUrl(meta && meta.url),
      error: (meta && (meta.error || meta.status)) || "start failed",
    };
  };

  const showLlamaOverlay = (kind, title, body, hint) => {
    llamaWrap.classList.remove("offline", "starting");
    llamaWrap.classList.add(kind);
    llamaOffTitle.textContent = title;
    llamaOffBody.textContent = body;
    llamaOffHint.textContent = hint;
  };

  const setLlama = async (on) => {
    llamaOn = on;
    document.documentElement.classList.toggle("llama", on);
    btnLlama.setAttribute("aria-pressed", on ? "true" : "false");
    subtitle.textContent = on ? SUBTITLE_LLAMA : agentSubtitle();
    if (!on) {
      llamaWrap.hidden = true;
      llamaWrap.classList.remove("offline", "starting");
      metaMode.textContent = modeBeforeLlama;
      setLink(grokLink || "");
      const pane = activePane();
      if (pane) pane.term.focus();
      return;
    }

    modeBeforeLlama = metaMode.textContent || modeBeforeLlama;
    metaMode.textContent = "LLAMA";
    llamaWrap.hidden = false;

    const frameSrc = llamaFrame.getAttribute("src") || "";
    if (llamaLoaded && frameSrc && frameSrc !== "about:blank") {
      const probe = await probeLlama();
      if (probe.ok) {
        llamaWrap.classList.remove("offline", "starting");
        setLink("ok", "llama");
        try {
          llamaFrame.contentWindow && llamaFrame.contentWindow.focus();
        } catch {
          /* ignore */
        }
        return;
      }
      llamaLoaded = false;
    }

    showLlamaOverlay(
      "starting",
      "BRINGING UP LLAMAFILE",
      "STARTING LOCAL MODEL",
      "127.0.0.1:8080"
    );
    setLink("ok", "llama");
    linkState.textContent = "STARTING";
    llamaBusy = true;
    btnLlama.disabled = true;
    try {
      const probe = await ensureLlama();
      if (!llamaOn) {
        llamaLoaded = Boolean(probe.ok);
        if (probe.ok && (llamaFrame.getAttribute("src") || "") === "about:blank") {
          llamaFrame.src = probe.url;
        }
        return;
      }
      if (probe.ok) {
        llamaWrap.classList.remove("offline", "starting");
        if (llamaFrame.getAttribute("src") !== probe.url) llamaFrame.src = probe.url;
        llamaLoaded = true;
        setLink("ok", "llama");
        try {
          llamaFrame.contentWindow && llamaFrame.contentWindow.focus();
        } catch {
          /* ignore */
        }
      } else {
        llamaLoaded = false;
        showLlamaOverlay(
          "offline",
          "LLAMAFILE FAILED",
          "LOCAL MODEL DID NOT COME UP",
          String(probe.error || "see llamafile log").slice(0, 140)
        );
        setLink("bad", "llama");
      }
    } catch (err) {
      if (!llamaOn) return;
      llamaLoaded = false;
      showLlamaOverlay(
        "offline",
        "LLAMAFILE FAILED",
        "LOCAL MODEL DID NOT COME UP",
        String(err && err.message ? err.message : err).slice(0, 140)
      );
      setLink("bad", "llama");
    } finally {
      llamaBusy = false;
      btnLlama.disabled = false;
    }
  };

  btnLlama.addEventListener("click", (ev) => {
    ev.preventDefault();
    ev.stopPropagation();
    if (llamaBusy) return;
    setLlama(!llamaOn);
  });

  const btnAgent = $("btn-agent");
  const agentMenu = $("agent-menu");
  const agentNote = $("agent-note");
  const agentInstall = $("agent-install");
  const agentInstallTitle = $("agent-install-title");
  const agentInstallBody = $("agent-install-body");
  const agentInstallHint = $("agent-install-hint");

  const closeAgentMenu = () => {
    if (!agentMenu || !btnAgent) return;
    agentMenu.hidden = true;
    btnAgent.setAttribute("aria-expanded", "false");
  };

  const openAgentMenu = () => {
    if (!agentMenu || !btnAgent) return;
    agentMenu.hidden = false;
    btnAgent.setAttribute("aria-expanded", "true");
  };

  const setAgentNote = (text) => {
    if (!agentNote) return;
    agentNote.hidden = !text;
    agentNote.textContent = text || "";
  };

  const showAgentInstall = (title, body, hint) => {
    if (!agentInstall) return;
    agentInstall.hidden = false;
    if (agentInstallTitle) agentInstallTitle.textContent = title;
    if (agentInstallBody) agentInstallBody.textContent = body;
    if (agentInstallHint) agentInstallHint.textContent = hint;
  };

  const hideAgentInstall = () => {
    if (agentInstall) agentInstall.hidden = true;
  };

  const paintAgent = (provider) => {
    agentProvider = provider === "freebuff" ? "freebuff" : "grok";
    const fb = agentProvider === "freebuff";
    document.documentElement.classList.toggle("fb", fb);
    document.querySelectorAll(".agent-choice").forEach((btn) => {
      const on = btn.getAttribute("data-provider") === agentProvider;
      btn.setAttribute("aria-checked", on ? "true" : "false");
    });
    const theme = fb ? TERM_THEME_FB : TERM_THEME;
    TAB_NAMES.forEach((name) => {
      const pane = panes[name];
      if (!pane || !pane.term || !pane.term.options) return;
      try {
        pane.term.options.theme = theme;
      } catch {
        /* ignore */
      }
    });
    if (!llamaOn) subtitle.textContent = agentSubtitle();
  };

  const rememberTabs = () => {
    try {
      const u = new URL(location.href);
      if (tabIds.alpha) {
        u.searchParams.set("s", tabIds.alpha);
        u.searchParams.set("alpha", tabIds.alpha);
      }
      if (tabIds.beta) u.searchParams.set("beta", tabIds.beta);
      if (tabIds.omega) u.searchParams.set("omega", tabIds.omega);
      history.replaceState({}, "", u);
    } catch {
      /* ignore */
    }
  };

  const detachPane = (pane) => {
    if (!pane || !pane.ws) return;
    const ws = pane.ws;
    pane.ws = null;
    ws.onopen = null;
    ws.onmessage = null;
    ws.onclose = null;
    ws.onerror = null;
    try {
      ws.close();
    } catch {
      /* ignore */
    }
  };

  const replacePaneSession = (name, sid) => {
    const pane = panes[name];
    if (!pane) return;
    detachPane(pane);
    try {
      pane.term.reset();
    } catch {
      /* ignore */
    }
    pane.cwd = "";
    pane.mode = "";
    connectPane(name, sid);
  };

  const loadAgent = async () => {
    try {
      const resp = await fetch("/api/agent", { cache: "no-store" });
      const meta = await resp.json();
      freebuffInstalled = Boolean(meta && meta.freebuffInstalled);
      if (meta && meta.provider) paintAgent(meta.provider);
    } catch {
      /* keep the default Grok wrap */
    }
  };

  const selectAgent = async (provider) => {
    if (!consoleReady || agentBusy) return;
    if (provider !== "grok" && provider !== "freebuff") return;
    closeAgentMenu();
    if (provider === agentProvider) return;
    agentBusy = true;
    if (btnAgent) btnAgent.disabled = true;
    const previous = agentProvider;
    if (llamaOn) await setLlama(false);
    paintAgent(provider);
    if (provider === "freebuff" && !freebuffInstalled) {
      showAgentInstall("INSTALLING ADJUTANT FB", "npm install -g freebuff", "FIRST RUN");
    } else if (provider === "freebuff") {
      showAgentInstall("STARTING ADJUTANT FB", "FREEBUFF SESSION", "WRAP");
    } else {
      showAgentInstall("STARTING GROK", "ADJUTANT SESSION", "WRAP");
    }
    try {
      const resp = await fetch("/api/agent", {
        method: "POST",
        cache: "no-store",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ provider, persist: false }),
      });
      const meta = await resp.json();
      if (!meta || !meta.ok) {
        paintAgent(previous);
        const err = (meta && meta.error) || "agent switch failed";
        setAgentNote(String(err).slice(0, 180));
        showAgentInstall(
          provider === "freebuff" ? "ADJUTANT FB FAILED" : "GROK SWITCH FAILED",
          String(err).slice(0, 180),
          "INSTALL"
        );
        openAgentMenu();
        return;
      }
      if (provider === "freebuff") freebuffInstalled = true;
      const createdIds = {};
      for (const name of TAB_NAMES) {
        const from = tabIds[name] || tabIds.alpha || "";
        const sw = await fetch("/api/session/switch", {
          method: "POST",
          cache: "no-store",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ from, provider }),
        });
        const created = await sw.json();
        if (!created || !created.ok || !created.id) {
          throw new Error((created && created.error) || "session switch failed");
        }
        createdIds[name] = created.id;
      }
      const saved = await fetch("/api/agent", {
        method: "POST",
        cache: "no-store",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ provider, persist: true }),
      });
      const savedMeta = await saved.json();
      if (!savedMeta || !savedMeta.ok) {
        throw new Error((savedMeta && savedMeta.error) || "could not keep the coding agent");
      }
      for (const name of TAB_NAMES) {
        tabIds[name] = createdIds[name];
        if (panes[name]) replacePaneSession(name, createdIds[name]);
      }
      rememberTabs();
      setAgentNote("");
      hideAgentInstall();
      paintAgent(meta.provider || provider);
      const pane = activePane();
      if (pane) pane.term.focus();
    } catch (err) {
      paintAgent(previous);
      const message = err && err.message ? err.message : String(err);
      setAgentNote(message.slice(0, 180));
      showAgentInstall(
        provider === "freebuff" ? "ADJUTANT FB FAILED" : "GROK SWITCH FAILED",
        message.slice(0, 180),
        provider === "freebuff" ? "FREEBUFF" : "GROK"
      );
      openAgentMenu();
    } finally {
      agentBusy = false;
      if (btnAgent) btnAgent.disabled = false;
    }
  };

  if (btnAgent && agentMenu) {
    btnAgent.addEventListener("click", (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      if (agentMenu.hidden) openAgentMenu();
      else closeAgentMenu();
    });
    agentMenu.querySelectorAll(".agent-choice").forEach((btn) => {
      btn.addEventListener("click", (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        selectAgent(btn.getAttribute("data-provider") || "");
      });
    });
    document.addEventListener("click", (ev) => {
      if (!agentMenu.hidden && !ev.target.closest("#agent-dock")) closeAgentMenu();
    });
    document.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape") closeAgentMenu();
    });
  }

  let sudoBusy = false;
  let sudoAppInstalled = false;
  let sudoAppDeclined = false;

  const showSudoUninstall = (on) => {
    if (sudoUninstall) sudoUninstall.hidden = !on;
    if (sudoUnSep) sudoUnSep.hidden = !on;
  };

  const paintSudo = (on, err) => {
    if (!btnSudo) return;
    btnSudo.setAttribute("aria-checked", on ? "true" : "false");
    sudoState.textContent = on ? "ON" : "OFF";
    if (sudoDock) sudoDock.classList.toggle("err", Boolean(err));
    btnSudo.title = err
      ? String(err).slice(0, 160)
      : sudoAppInstalled
        ? "Open SUDO utility"
        : on
          ? "Windows sudo is on (inline)"
          : "Windows sudo is off";
  };

  const loadSudo = async () => {
    if (!btnSudo) return;
    try {
      const resp = await fetch("/api/sudo", { cache: "no-store" });
      const meta = await resp.json();
      paintSudo(Boolean(meta && meta.enabled), meta && meta.error);
    } catch (err) {
      paintSudo(false, err && err.message ? err.message : "status failed");
    }
  };

  const loadSudoApp = async () => {
    try {
      const resp = await fetch("/api/sudo-app", { cache: "no-store" });
      const meta = await resp.json();
      sudoAppInstalled = Boolean(meta && meta.installed);
      sudoAppDeclined = Boolean(meta && meta.declined);
      showSudoUninstall(sudoAppInstalled);
    } catch {
      sudoAppInstalled = false;
      showSudoUninstall(false);
    }
  };

  const sudoAppAction = async (action) => {
    const resp = await fetch("/api/sudo-app", {
      method: "POST",
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action }),
    });
    return resp.json();
  };

  const setSudo = async (on) => {
    if (!btnSudo || sudoBusy) return;
    sudoBusy = true;
    btnSudo.disabled = true;
    try {
      const resp = await fetch("/api/sudo", {
        method: "POST",
        cache: "no-store",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled: on }),
      });
      const meta = await resp.json();
      paintSudo(Boolean(meta && meta.enabled), meta && meta.ok ? "" : meta && meta.error);
    } catch (err) {
      paintSudo(!on, err && err.message ? err.message : "toggle failed");
    } finally {
      sudoBusy = false;
      btnSudo.disabled = false;
    }
  };

  const openSudoPrompt = (on) => {
    if (!sudoPrompt) return;
    sudoPrompt.hidden = false;
  };

  const closeSudoPrompt = () => {
    if (sudoPrompt) sudoPrompt.hidden = true;
  };

  if (btnSudo) {
    btnSudo.addEventListener("click", async (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      if (sudoBusy) return;
      if (sudoAppInstalled) {
        try {
          await sudoAppAction("launch");
        } catch (err) {
          paintSudo(btnSudo.getAttribute("aria-checked") === "true", err && err.message);
        }
        return;
      }
      const on = btnSudo.getAttribute("aria-checked") === "true";
      setSudo(!on);
    });
  }

  const yesBtn = $("sudo-prompt-yes");
  const noBtn = $("sudo-prompt-no");
  if (yesBtn) {
    yesBtn.addEventListener("click", async (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      yesBtn.disabled = true;
      try {
        const meta = await sudoAppAction("install");
        sudoAppInstalled = Boolean(meta && meta.ok && meta.installed);
        sudoAppDeclined = false;
        showSudoUninstall(sudoAppInstalled);
        closeSudoPrompt();
        if (!sudoAppInstalled) {
          paintSudo(btnSudo && btnSudo.getAttribute("aria-checked") === "true", meta && meta.error);
        }
      } catch (err) {
        paintSudo(false, err && err.message ? err.message : "install failed");
      } finally {
        yesBtn.disabled = false;
      }
    });
  }
  if (noBtn) {
    noBtn.addEventListener("click", async (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      closeSudoPrompt();
      try {
        await sudoAppAction("decline");
        sudoAppDeclined = true;
      } catch {
        sudoAppDeclined = true;
      }
    });
  }
  if (sudoUninstall) {
    sudoUninstall.addEventListener("click", async (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      if (!confirm("Remove the NOPASSWD desktop utility? Adjutant stays installed.")) return;
      try {
        await sudoAppAction("uninstall");
        sudoAppInstalled = false;
        sudoAppDeclined = false;
        showSudoUninstall(false);
        await loadSudo();
      } catch (err) {
        paintSudo(btnSudo.getAttribute("aria-checked") === "true", err && err.message);
      }
    });
  }

  const start = async () => {
    await typeLines();
    await new Promise((r) => setTimeout(r, 420));
    await loadAgent();
    await connect();
  };

  fetch("/api/meta")
    .then((r) => r.json())
    .then((meta) => {
      if (meta.cwd) {
        metaCwd.textContent = meta.cwd;
        metaCwd.title = meta.cwd;
      }
      if (meta.platform === "windows") {
        sudoAppDeclined = true;
        showSudoUninstall(false);
      }
    })
    .catch(() => {});
  loadSudoApp();
  loadSudo();
  setInterval(loadSudo, 2000);
  setInterval(loadSudoApp, 4000);

  start();
})();
