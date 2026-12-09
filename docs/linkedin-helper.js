/**
 * CoAttend — Local LinkedIn Connections Exporter (Browser Console / Bookmarklet)
 * https://github.com/GouQi12138/CoAttend
 *
 * Runs 100% locally in your own already-logged-in LinkedIn Connections tab:
 *   https://www.linkedin.com/mynetwork/invite-connect/connections/
 *
 * - Never sends your data anywhere; downloads Connections.csv directly to your computer.
 * - Supports LinkedIn's 2026 SDUI (main#workspace + lazy-column + "Load more") and classic UI.
 */
(() => {
  if (window.__COATTEND_EXPORTER_RUNNING__) {
    alert("CoAttend LinkedIn exporter is already running on this tab.");
    return;
  }
  if (!/linkedin\.com/i.test(location.hostname)) {
    alert("Open https://www.linkedin.com/mynetwork/invite-connect/connections/ first, then run this script.");
    return;
  }
  if (!/\/mynetwork\/invite-connect\/connections/i.test(location.pathname)) {
    if (confirm("Navigate to LinkedIn Connections page first? Click OK, then run the bookmarklet again once loaded.")) {
      location.href = "https://www.linkedin.com/mynetwork/invite-connect/connections/";
    }
    return;
  }

  window.__COATTEND_EXPORTER_RUNNING__ = true;
  let stopRequested = false;

  /* Floating status HUD (100% local, lets user stop & save anytime) */
  const hud = document.createElement("div");
  hud.id = "coattend-export-hud";
  Object.assign(hud.style, {
    position: "fixed",
    right: "18px",
    bottom: "18px",
    zIndex: "2147483647",
    background: "#0f172a",
    color: "#f1f5f9",
    border: "1px solid #38bdf8",
    borderRadius: "12px",
    padding: "12px 16px",
    fontFamily: "system-ui,-apple-system,Segoe UI,sans-serif",
    fontSize: "13px",
    boxShadow: "0 12px 32px rgba(0,0,0,0.45)",
    display: "flex",
    alignItems: "center",
    gap: "12px",
  });
  const hudText = document.createElement("span");
  hudText.textContent = "CoAttend: Scanning connections...";
  const stopBtn = document.createElement("button");
  stopBtn.textContent = "Stop & Save CSV";
  Object.assign(stopBtn.style, {
    background: "#38bdf8",
    color: "#090d16",
    border: "none",
    borderRadius: "6px",
    padding: "5px 10px",
    fontWeight: "700",
    cursor: "pointer",
    fontSize: "12px",
  });
  stopBtn.addEventListener("click", () => {
    stopRequested = true;
    stopBtn.disabled = true;
    stopBtn.textContent = "Saving...";
  });
  hud.append(hudText, stopBtn);
  document.body.appendChild(hud);

  const prevRe = /\b(?:ex[-\s]|formerly|prev(?:iously)?\.?|past|alum(?:nus|na|ni)?)\b.*/i;
  const roleWords = new Set([
    "phd", "ph.d", "student", "candidate", "researcher", "research", "scientist",
    "engineer", "developer", "professor", "prof", "assistant", "associate",
    "postdoc", "postdoctoral", "fellow", "intern", "staff", "senior", "principal",
    "lead", "manager", "director", "vp", "head", "chief", "founder", "cofounder",
    "co-founder", "ceo", "cto", "swe", "mle", "pm", "product", "software",
    "machine", "learning", "deep", "ai", "ml", "nlp", "cv", "llm", "data",
    "applied", "member", "technical", "mts", "architect", "consultant", "analyst",
  ]);

  function extractCompany(headline) {
    if (!headline) return "";
    let text = headline.trim();
    const cleaned = text.replace(prevRe, "").replace(/^[\s|·•\-,;/()]+|[\s|·•\-,;/()]+$/g, "");
    if (cleaned) text = cleaned;
    const atMatch = text.match(/(?:\s+at\s+|\s*@\s*)([^|·•;\n\r()]+)/i);
    if (atMatch) {
      const c = atMatch[1]
        .split(/\s+[-—–]\s+|,\s+(?:ex|prev|formerly)/i)[0]
        .replace(prevRe, "")
        .replace(/^[\s,.\-—–|·•;]+|[\s,.\-—–|·•;]+$/g, "");
      if (c && c.length <= 80) return c;
    }
    const segs = text.split(/[|·•—–]+/).map(s => s.replace(/^[\s()]+|[\s()]+$/g, "")).filter(Boolean);
    if (segs.length >= 2) {
      for (const seg of segs) {
        if (seg.length > 80) continue;
        const words = seg.split(/[\s/]+/).map(w => w.toLowerCase().replace(/[.,]/g, "")).filter(Boolean);
        const nonRole = words.filter(w => !roleWords.has(w) && w.length >= 2);
        if (nonRole.length && nonRole.length >= words.length / 2) return seg;
      }
    }
    return "";
  }

  function findCard(link, main) {
    const classic = link.closest('li, [data-view-name="connections-list-item"], .mn-connection-card');
    if (classic) return classic;
    const lazyCol = link.closest('[data-testid="lazy-column"]');
    if (lazyCol) {
      let cur = link;
      while (cur && cur.parentElement && cur.parentElement !== lazyCol) cur = cur.parentElement;
      if (cur && cur.parentElement === lazyCol) return cur;
    }
    let cur = link.parentElement;
    for (let d = 0; d < 6 && cur && cur !== main && cur !== document.body; d++) {
      if (cur.querySelectorAll('a[href*="/in/"]').length <= 3 && cur.querySelector("button")) return cur;
      cur = cur.parentElement;
    }
    return link.parentElement?.parentElement || link.parentElement;
  }

  function extractBatch(store) {
    const main = document.querySelector("main#workspace") || document.querySelector("main") || document.body;
    const headText = (main.innerText || "").slice(0, 800);
    const mCount = headText.match(/(\d[\d,]*)\s+connections?\b/i) || headText.match(/(\d[\d,]*)\s*位好友/);
    const expected = mCount ? parseInt(mCount[1].replace(/,/g, ""), 10) : null;

    const noiseRe = /^(Message|发消息|Remove connection|移除好友|Member.?s name|Open actions|More actions.*)$/i;
    for (const a of Array.from(main.querySelectorAll('a[href*="/in/"]'))) {
      if (a.closest('aside, nav, header, footer, [role="dialog"]')) continue;
      const m = (a.getAttribute("href") || "").match(/\/in\/([^/?#]+)/);
      if (!m) continue;
      const slug = decodeURIComponent(m[1]).toLowerCase();
      if (!slug) continue;
      const card = findCard(a, main);
      if (!card) continue;

      const lines = (card.innerText || "")
        .split("\n")
        .map(s => s.trim())
        .filter(Boolean)
        .filter(s => !noiseRe.test(s));

      let name = "";
      const nameEl = card.querySelector('.mn-connection-card__name, [class*="connection-card__name"]');
      if (nameEl && nameEl.innerText.trim()) name = nameEl.innerText.trim();
      if (!name) {
        const moreBtn = card.querySelector('button[aria-label^="More actions for "]');
        if (moreBtn) name = (moreBtn.getAttribute("aria-label") || "").replace(/^More actions for\s+/i, "").trim();
      }
      if (!name) {
        const lt = (a.innerText || "").split("\n")[0].trim();
        name = (lt && !/^Member.?s/i.test(lt)) ? lt : (lines[0] || "");
      }
      if (!name) continue;

      let headline = "";
      const occEl = card.querySelector('.mn-connection-card__occupation, [class*="connection-card__occupation"]');
      if (occEl && occEl.innerText.trim()) {
        headline = occEl.innerText.trim();
      } else {
        for (const ln of lines) {
          if (ln === name || /^(Connected|成为好友|建立联系)/i.test(ln)) continue;
          headline = ln;
          break;
        }
      }

      let connectedOn = "";
      const timeEl = card.querySelector('time, [class*="time-badge"]');
      if (timeEl && timeEl.innerText.trim()) {
        connectedOn = timeEl.innerText.trim();
      } else {
        connectedOn = lines.find(ln => /^(Connected|成为好友|建立联系)/i.test(ln)) || "";
      }

      const prev = store.get(slug);
      if (!prev) {
        store.set(slug, { slug, name, headline, company: extractCompany(headline), connectedOn });
      } else {
        if (!prev.headline && headline) {
          prev.headline = headline;
          prev.company = extractCompany(headline);
        }
        if (!prev.connectedOn && connectedOn) prev.connectedOn = connectedOn;
      }
    }

    const scrollH = Math.max(main.scrollHeight || 0, document.documentElement.scrollHeight || 0);
    const moreRe = /^(load more|show more|show more results|see more|显示更多|加载更多)$/i;
    const moreBtn = Array.from(main.querySelectorAll("button")).find(
      b => moreRe.test((b.innerText || "").replace(/\s+/g, " ").trim()) && !b.disabled && b.offsetParent !== null
    ) || null;

    return { main, expected, scrollH, moreBtn };
  }

  function csvCell(v) {
    const s = String(v ?? "");
    return /[",\r\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  }

  function downloadCsv(items) {
    const header = ["First Name", "Last Name", "URL", "Email Address", "Company", "Position", "Connected On"];
    const rows = [header.join(",")];
    const sorted = [...items].sort((a, b) => a.name.localeCompare(b.name));
    for (const c of sorted) {
      const parts = c.name.trim().split(/\s+/);
      const first = parts.length > 1 ? parts.slice(0, -1).join(" ") : (parts[0] || "");
      const last = parts.length > 1 ? parts[parts.length - 1] : "";
      rows.push([
        first,
        last,
        `https://www.linkedin.com/in/${c.slug}`,
        "",
        c.company || "",
        c.headline || "",
        c.connectedOn || "",
      ].map(csvCell).join(","));
    }
    const blob = new Blob(["\ufeff" + rows.join("\r\n")], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "Connections.csv";
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
  }

  const sleep = ms => new Promise(r => setTimeout(r, ms));

  (async () => {
    const store = new Map();
    let stale = 0;
    let lastCount = 0;
    let lastH = 0;

    try {
      while (!stopRequested) {
        const { main, expected, scrollH, moreBtn } = extractBatch(store);
        const curCount = store.size;
        hudText.textContent = expected
          ? `CoAttend: Collected ${curCount} / ${expected} connections...`
          : `CoAttend: Collected ${curCount} connections...`;

        if (expected && curCount >= expected) break;
        if (curCount === lastCount && scrollH === lastH) {
          stale += 1;
          if (stale >= (moreBtn ? 8 : 5)) break;
        } else {
          stale = 0;
          lastCount = curCount;
          lastH = scrollH;
        }

        main.scrollTop = main.scrollHeight;
        main.dispatchEvent(new Event("scroll", { bubbles: true }));
        window.scrollTo(0, document.documentElement.scrollHeight || document.body.scrollHeight);

        if (moreBtn) {
          moreBtn.scrollIntoView({ behavior: "instant", block: "center" });
          moreBtn.click();
          await sleep(1400 + Math.random() * 500);
          const deadline = Date.now() + 9000;
          while (!stopRequested && Date.now() < deadline) {
            if ((main.scrollHeight || 0) > scrollH + 50) break;
            await sleep(450);
          }
        } else {
          await sleep(1300 + Math.random() * 500);
        }
      }

      extractBatch(store);
      const list = Array.from(store.values());
      downloadCsv(list);
      hudText.textContent = `CoAttend: Saved ${list.length} connections to Connections.csv!`;
      stopBtn.textContent = "Close";
      stopBtn.disabled = false;
      stopBtn.onclick = () => hud.remove();
    } catch (err) {
      hudText.textContent = `CoAttend error: ${err?.message || err}`;
      stopBtn.textContent = "Close";
      stopBtn.disabled = false;
      stopBtn.onclick = () => hud.remove();
    } finally {
      window.__COATTEND_EXPORTER_RUNNING__ = false;
    }
  })();
})();
