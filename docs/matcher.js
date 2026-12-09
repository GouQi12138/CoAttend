/**
 * CoAttend — 100% Local In-Browser NeurIPS Contact Intersection Engine
 * https://github.com/GouQi12138/CoAttend
 *
 * Ports CoAttend's Python normalization, homonym disambiguation, CSV/JSON/TXT parser,
 * and optional CORS-direct Algolia multi-query lookup cleanly into browser JavaScript.
 */
(() => {
  "use strict";

  const LOC_CODE_MAP = { S: "Sydney", A: "Atlanta", P: "Paris", V: "Virtual" };

  const SPECIAL_CHAR_MAP = {
    "ø": "o", "Ø": "o", "ł": "l", "Ł": "l", "đ": "d", "Đ": "d",
    "ß": "ss", "æ": "ae", "Æ": "ae", "œ": "oe", "Œ": "oe", "ı": "i",
  };

  const TITLE_PREFIX_RE = /^(?:dr|prof|professor|mr|mrs|ms|mx)\.?\s+/i;
  const CREDENTIAL_SUFFIX_RE = /(?:,|\s)+\b(?:ph\.?\s*d\.?|m\.?\s*d\.?|m\.?\s*b\.?\s*a\.?|m\.?\s*s\.?|m\.?\s*sc\.?|b\.?\s*s\.?|c\.?\s*f\.?\s*a\.?|p\.?\s*e\.?|jr\.?|sr\.?|ii|iii|iv)\b\.?$/i;
  const PARENS_RE = /\([^)]*\)|\[[^\]]*\]/g;
  const LEGAL_SUFFIX_RE = /\b(?:inc|incorporated|llc|l\.l\.c|ltd|limited|corp|corporation|co|company|gmbh|plc|s\.a\.s|s\.a|bv|b\.v|ag|pte)\b\.?/gi;
  const PREV_MARKER_RE = /\b(?:ex[-\s]|formerly|prev(?:iously)?\.?|past|alum(?:nus|na|ni)?)\b.*/i;

  const GENERIC_ORG_TOKENS = new Set([
    "university", "univ", "institute", "inst", "technology", "tech", "science",
    "sciences", "research", "lab", "labs", "laboratory", "laboratories",
    "center", "centre", "school", "college", "department", "dept", "faculty",
    "group", "team", "ai", "ml", "of", "the", "for", "and", "in", "at",
    "de", "du", "des", "la", "le", "et", "zu", "fur", "state", "national",
    "international", "global", "systems", "solutions", "technologies",
    "software", "engineering",
  ]);

  const ROLE_ONLY_WORDS = new Set([
    "phd", "ph.d", "student", "candidate", "researcher", "research", "scientist",
    "engineer", "developer", "professor", "prof", "assistant", "associate",
    "postdoc", "postdoctoral", "fellow", "intern", "staff", "senior", "principal",
    "lead", "manager", "director", "vp", "head", "chief", "founder", "cofounder",
    "co-founder", "ceo", "cto", "swe", "mle", "pm", "product", "software",
    "machine", "learning", "deep", "ai", "ml", "nlp", "cv", "llm", "data",
    "applied", "member", "technical", "mts", "architect", "consultant", "analyst",
    "lecturer", "faculty", "grad", "graduate", "undergraduate", "incoming", "visiting",
  ]);

  const ORG_ALIASES = {
    "mit": "massachusetts institute of technology",
    "mit csail": "massachusetts institute of technology",
    "csail": "massachusetts institute of technology",
    "cmu": "carnegie mellon university",
    "carnegie mellon": "carnegie mellon university",
    "uc berkeley": "university of california berkeley",
    "ucb": "university of california berkeley",
    "berkeley": "university of california berkeley",
    "ucla": "university of california los angeles",
    "ucsd": "university of california san diego",
    "uc san diego": "university of california san diego",
    "ucsb": "university of california santa barbara",
    "uci": "university of california irvine",
    "ucsf": "university of california san francisco",
    "uc davis": "university of california davis",
    "nyu": "new york university",
    "uiuc": "university of illinois urbana champaign",
    "university of illinois at urbana champaign": "university of illinois urbana champaign",
    "ut austin": "university of texas austin",
    "university of texas at austin": "university of texas austin",
    "uw": "university of washington",
    "georgia tech": "georgia institute of technology",
    "gatech": "georgia institute of technology",
    "caltech": "california institute of technology",
    "eth": "eth zurich",
    "ethz": "eth zurich",
    "eth zurich": "eth zurich",
    "epfl": "ecole polytechnique federale de lausanne",
    "ens": "ecole normale superieure",
    "tum": "technical university of munich",
    "tu munich": "technical university of munich",
    "lmu": "lmu munich",
    "ucl": "university college london",
    "imperial": "imperial college london",
    "nus": "national university of singapore",
    "pku": "peking university",
    "thu": "tsinghua university",
    "sjtu": "shanghai jiao tong university",
    "ustc": "university of science and technology of china",
    "cuhk": "chinese university of hong kong",
    "hku": "university of hong kong",
    "hkust": "hong kong university of science and technology",
    "kaist": "korea advanced institute of science and technology",
    "unsw": "university of new south wales",
    "uts": "university of technology sydney",
    "usyd": "university of sydney",
    "anu": "australian national university",
    "msr": "microsoft research",
    "msft": "microsoft",
    "fair": "meta",
    "meta fair": "meta",
    "meta ai": "meta",
    "facebook": "meta",
    "facebook ai": "meta",
    "facebook ai research": "meta",
    "deepmind": "google deepmind",
    "gdm": "google deepmind",
    "google brain": "google",
    "google research": "google",
    "aws": "amazon",
    "amazon web services": "amazon",
    "amazon science": "amazon",
    "ibm research": "ibm",
    "nvidia research": "nvidia",
    "apple ml": "apple",
    "apple machine learning": "apple",
    "mila quebec ai institute": "mila",
    "mila - quebec ai institute": "mila",
    "allen institute for ai": "ai2",
    "allenai": "ai2",
  };

  const PARENT_BRANDS = {
    "google deepmind": "google",
    "google": "google",
    "microsoft research": "microsoft",
    "microsoft": "microsoft",
    "meta": "meta",
    "amazon": "amazon",
    "nvidia": "nvidia",
    "apple": "apple",
    "ibm": "ibm",
    "openai": "openai",
    "anthropic": "anthropic",
  };

  function stripAccents(str) {
    if (!str) return "";
    let out = String(str).replace(/[øØłŁđĐßæÆœŒı]/g, ch => SPECIAL_CHAR_MAP[ch] || ch);
    return out.normalize("NFKD").replace(/[\u0300-\u036f]/g, "");
  }

  function normalizeName(raw) {
    if (!raw) return "";
    let s = stripAccents(raw).trim().replace(PARENS_RE, " ");
    s = s.replace(/[^\p{L}\p{N}\s'\-.,]/gu, " ").replace(/\s+/g, " ").trim();
    let prev;
    do { prev = s; s = s.replace(TITLE_PREFIX_RE, "").trim(); } while (prev !== s);
    do { prev = s; s = s.replace(CREDENTIAL_SUFFIX_RE, "").trim(); } while (prev !== s);
    return s.replace(/[\-.,'’]+/g, " ").replace(/\s+/g, " ").trim().toLowerCase();
  }

  function nameTokens(norm) {
    return norm ? norm.split(" ").filter(Boolean) : [];
  }

  function levenshtein(a, b) {
    if (a === b) return 0;
    const m = a.length;
    const n = b.length;
    if (!m) return n;
    if (!n) return m;
    let prev = new Uint16Array(n + 1);
    let curr = new Uint16Array(n + 1);
    for (let j = 0; j <= n; j++) prev[j] = j;
    for (let i = 1; i <= m; i++) {
      curr[0] = i;
      const ca = a.charCodeAt(i - 1);
      for (let j = 1; j <= n; j++) {
        const cost = ca === b.charCodeAt(j - 1) ? 0 : 1;
        curr[j] = Math.min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost);
      }
      const tmp = prev; prev = curr; curr = tmp;
    }
    return prev[n];
  }

  function fuzzRatio(a, b) {
    if (!a && !b) return 100;
    const total = a.length + b.length;
    if (!total) return 0;
    return ((total - levenshtein(a, b)) / total) * 100;
  }

  function tokenSortRatio(a, b) {
    const sa = a.split(/\s+/).filter(Boolean).sort().join(" ");
    const sb = b.split(/\s+/).filter(Boolean).sort().join(" ");
    return fuzzRatio(sa, sb);
  }

  function compareNames(nameA, nameB) {
    const na = normalizeName(nameA);
    const nb = normalizeName(nameB);
    if (!na || !nb) return [0, "none"];
    if (na === nb) return [100, "exact"];

    const ta = nameTokens(na);
    const tb = nameTokens(nb);
    if (ta.length < 2 || tb.length < 2) return [0, "none"];

    if (ta.length === 2 && tb.length === 2 && ta[0] === tb[1] && ta[1] === tb[0]) {
      return [97, "reordered"];
    }

    const colA = ta.join("");
    const colB = tb.join("");
    if (colA.length >= 6 && colA === colB) return [98, "spacing_variant"];
    if (
      colA.length >= 6 &&
      (ta.slice(1).join("") + ta[0] === colB || ta[ta.length - 1] + ta.slice(0, -1).join("") === colB)
    ) {
      return [96, "reordered_spacing"];
    }

    if (ta[0] === tb[0] && ta[ta.length - 1] === tb[tb.length - 1]) {
      const midA = ta.slice(1, -1);
      const midB = tb.slice(1, -1);
      if (!midA.length || !midB.length) return [95, "middle_name"];
      const len = Math.min(midA.length, midB.length);
      let ok = true;
      for (let i = 0; i < len; i++) {
        if (!(midA[i] === midB[i] || midA[i].startsWith(midB[i]) || midB[i].startsWith(midA[i]))) {
          ok = false;
          break;
        }
      }
      return ok ? [96, "middle_initial"] : [86, "same_first_last"];
    }

    const setA = new Set(ta);
    const setB = new Set(tb);
    const [smaller, largerSet] = ta.length <= tb.length ? [ta, setB] : [tb, setA];
    if (smaller.length >= 2 && smaller.every(t => largerSet.has(t))) {
      return [93, "subset_tokens"];
    }

    const score = tokenSortRatio(na, nb);
    if (Math.min(na.length, nb.length) <= 8 && score < 95) return [0, "none"];
    const lastSim = fuzzRatio(ta[ta.length - 1], tb[tb.length - 1]);
    const firstSim = fuzzRatio(ta[0], tb[0]);
    const crossSim = Math.min(fuzzRatio(ta[0], tb[tb.length - 1]), fuzzRatio(ta[ta.length - 1], tb[0]));
    if (Math.max(Math.min(firstSim, lastSim), crossSim) < 75) return [0, "none"];
    return score >= 85 ? [score, "fuzzy"] : [0, "none"];
  }

  function unescapeEntities(str) {
    return String(str || "")
      .replace(/&amp;/gi, "&")
      .replace(/&#39;|&apos;/gi, "'")
      .replace(/&quot;/gi, '"')
      .replace(/&lt;/gi, "<")
      .replace(/&gt;/gi, ">");
  }

  function cleanOrgPiece(raw) {
    let s = stripAccents(unescapeEntities(raw)).toLowerCase().trim().replace(PARENS_RE, " ");
    s = s.replace(/[^\p{L}\p{N}\s\-&]/gu, " ").replace(LEGAL_SUFFIX_RE, " ").replace(/\s+/g, " ").trim();
    return ORG_ALIASES[s] || s;
  }

  function splitAffiliations(raw) {
    if (!raw || !String(raw).trim()) return [];
    const text = unescapeEntities(raw).trim();
    const out = [];
    const pushUnique = v => { if (v && !out.includes(v)) out.push(v); };
    pushUnique(cleanOrgPiece(text));
    for (const m of text.matchAll(/\(([^)]+)\)/g)) pushUnique(cleanOrgPiece(m[1]));
    const protectedText = text.replace(
      /(university of california)\s*,\s*(berkeley|los angeles|san diego|santa barbara|irvine|davis|san francisco|santa cruz)/gi,
      "$1 $2"
    );
    for (const part of protectedText.split(/[;,/|&]+/)) pushUnique(cleanOrgPiece(part));
    return out;
  }

  function distinctiveTokens(org) {
    return new Set(
      org.split(/[\s\-&]+/).filter(t => t && t.length >= 2 && !GENERIC_ORG_TOKENS.has(t))
    );
  }

  function extractCompanyFromHeadline(headline) {
    if (!headline || !String(headline).trim()) return "";
    let text = String(headline).trim();
    const cleaned = text.replace(PREV_MARKER_RE, "").replace(/^[\s|·•\-,;/()]+|[\s|·•\-,;/()]+$/g, "");
    if (cleaned) text = cleaned;
    const atMatch = text.match(/(?:\s+at\s+|\s*@\s*)([^|·•;\n\r()]+)/i);
    if (atMatch) {
      const cand = atMatch[1]
        .split(/\s+[-—–]\s+|,\s+(?:ex|prev|formerly)/i)[0]
        .replace(PREV_MARKER_RE, "")
        .replace(/^[\s,.\-—–|·•;]+|[\s,.\-—–|·•;]+$/g, "");
      if (cand && cand.length <= 80) return cand;
    }
    const segs = text.split(/[|·•—–]+/).map(s => s.replace(/^[\s()]+|[\s()]+$/g, "")).filter(Boolean);
    if (segs.length >= 2) {
      for (const seg of segs) {
        if (seg.length > 80) continue;
        const c = cleanOrgPiece(seg);
        if (ORG_ALIASES[c] || PARENT_BRANDS[c]) return seg;
        const words = seg.split(/[\s/]+/).map(w => w.toLowerCase().replace(/[.,]/g, "")).filter(Boolean);
        const nonRole = words.filter(w => !ROLE_ONLY_WORDS.has(w) && w.length >= 2);
        if (nonRole.length && nonRole.length >= words.length / 2) return seg;
      }
    }
    return "";
  }

  function compareAffiliations(affA, affB) {
    const candsA = splitAffiliations(affA);
    const candsB = splitAffiliations(affB);
    if (!candsA.length || !candsB.length) return [0, false];
    let best = 0;
    for (const a of candsA) {
      for (const b of candsB) {
        if (a === b) return [100, true];
        const pa = PARENT_BRANDS[a];
        const pb = PARENT_BRANDS[b];
        if (pa && pb && pa === pb) { best = Math.max(best, 95); continue; }
        const da = distinctiveTokens(a);
        const db = distinctiveTokens(b);
        if (!da.size || !db.size) continue;
        if (da.size === db.size && [...da].every(t => db.has(t))) { best = Math.max(best, 95); continue; }
        const [smaller, larger] = da.size <= db.size ? [da, db] : [db, da];
        if ([...smaller].every(t => larger.has(t)) && [...smaller].some(t => t.length >= 3)) {
          best = Math.max(best, (smaller.size === 1 && larger.size >= 3) ? 80 : 90);
          continue;
        }
        const sa = [...da].sort().join(" ");
        const sb = [...db].sort().join(" ");
        const ratio = tokenSortRatio(sa, sb);
        if (ratio >= 82 && Math.min(sa.length, sb.length) >= 4) best = Math.max(best, ratio);
      }
    }
    return [best, best >= 80];
  }

  // ---- CSV / JSON / TXT Contact Parser ----
  const FULL_NAME_COLS = new Set(["name", "full name", "full_name", "fullname", "display name"]);
  const FIRST_NAME_COLS = new Set(["first name", "firstname", "first_name", "given name"]);
  const MIDDLE_NAME_COLS = new Set(["middle name", "middlename", "middle_name"]);
  const LAST_NAME_COLS = new Set(["last name", "lastname", "last_name", "surname", "family name"]);
  const COMPANY_COLS = new Set(["company", "current company", "organization", "organization name", "organization 1 - name", "org", "affiliation", "institution", "employer"]);
  const POSITION_COLS = new Set(["position", "title", "job title", "role", "organization title", "organization 1 - title"]);
  const EMAIL_COLS = new Set(["email", "email address", "e-mail", "e-mail 1 - value", "email_address"]);
  const URL_COLS = new Set(["url", "linkedin url", "linkedin", "profile url", "profile_url", "website"]);

  function parseCsvRows(text) {
    const rows = [];
    let row = [];
    let field = "";
    let inQuotes = false;
    for (let i = 0; i < text.length; i++) {
      const ch = text[i];
      if (inQuotes) {
        if (ch === '"') {
          if (text[i + 1] === '"') { field += '"'; i++; }
          else inQuotes = false;
        } else {
          field += ch;
        }
      } else if (ch === '"') {
        inQuotes = true;
      } else if (ch === ",") {
        row.push(field.trim());
        field = "";
      } else if (ch === "\n") {
        row.push(field.trim());
        rows.push(row);
        row = [];
        field = "";
      } else if (ch !== "\r") {
        field += ch;
      }
    }
    if (field.length || row.length) {
      row.push(field.trim());
      rows.push(row);
    }
    return rows;
  }

  function parseContactsText(rawText, filename = "contacts.csv") {
    const clean = String(rawText || "").replace(/^\ufeff/, "").trim();
    if (!clean) return [];

    // Try JSON
    if (filename.toLowerCase().endsWith(".json") || clean.startsWith("[") || clean.startsWith("{")) {
      try {
        let parsed = JSON.parse(clean);
        if (parsed && !Array.isArray(parsed)) {
          parsed = parsed.contacts || parsed.items || parsed.people || parsed.results || [];
        }
        if (Array.isArray(parsed)) {
          return parsed.map(it => {
            if (typeof it === "string") return { full_name: it.trim(), company: "", position: "", email: "", profile_url: "" };
            const obj = {};
            for (const [k, v] of Object.entries(it || {})) obj[k.toLowerCase().trim()] = v == null ? "" : String(v).trim();
            const pick = set => { for (const k of set) if (obj[k]) return obj[k]; return ""; };
            const fn = pick(FULL_NAME_COLS) || [pick(FIRST_NAME_COLS), pick(MIDDLE_NAME_COLS), pick(LAST_NAME_COLS)].filter(Boolean).join(" ");
            return { full_name: fn, company: pick(COMPANY_COLS), position: pick(POSITION_COLS), email: pick(EMAIL_COLS), profile_url: pick(URL_COLS) };
          }).filter(c => c.full_name);
        }
      } catch { /* fall through */ }
    }

    const rows = parseCsvRows(clean);
    let headerIdx = -1;
    for (let i = 0; i < Math.min(rows.length, 15); i++) {
      const lower = new Set(rows[i].map(c => c.toLowerCase().trim()).filter(Boolean));
      const hasFull = [...lower].some(c => FULL_NAME_COLS.has(c));
      const hasSplit = [...lower].some(c => FIRST_NAME_COLS.has(c)) && [...lower].some(c => LAST_NAME_COLS.has(c));
      if (hasFull || hasSplit) { headerIdx = i; break; }
    }

    const contacts = [];
    const seen = new Set();
    if (headerIdx >= 0) {
      const headers = rows[headerIdx].map(h => h.toLowerCase().trim());
      for (let i = headerIdx + 1; i < rows.length; i++) {
        const vals = rows[i];
        if (!vals.length || vals.every(v => !v)) continue;
        const pick = set => {
          for (let j = 0; j < headers.length; j++) {
            if (set.has(headers[j]) && vals[j]) return vals[j].trim();
          }
          return "";
        };
        const fullName = pick(FULL_NAME_COLS) || [pick(FIRST_NAME_COLS), pick(MIDDLE_NAME_COLS), pick(LAST_NAME_COLS)].filter(Boolean).join(" ");
        if (!fullName) continue;
        const company = pick(COMPANY_COLS);
        const key = `${fullName.toLowerCase()}|${company.toLowerCase()}`;
        if (seen.has(key)) continue;
        seen.add(key);
        contacts.push({
          full_name: fullName,
          company,
          position: pick(POSITION_COLS),
          email: pick(EMAIL_COLS),
          profile_url: pick(URL_COLS),
        });
      }
      return contacts;
    }

    // Fallback: plain lines ("Name" or "Name, Company")
    for (const line of clean.split(/\r?\n/)) {
      const t = line.trim();
      if (!t || t.startsWith("#")) continue;
      const comma = t.indexOf(",");
      const fullName = (comma >= 0 ? t.slice(0, comma) : t).trim();
      const company = (comma >= 0 ? t.slice(comma + 1) : "").trim();
      if (!fullName) continue;
      const key = `${fullName.toLowerCase()}|${company.toLowerCase()}`;
      if (seen.has(key)) continue;
      seen.add(key);
      contacts.push({ full_name: fullName, company, position: "", email: "", profile_url: "" });
    }
    return contacts;
  }

  // ---- Papers Index ----
  class PapersIndex {
    constructor(compactJson) {
      this.year = compactJson.year || 2026;
      this.generatedAt = compactJson.generated_at || "";
      this.paperCount = compactJson.paper_count || 0;
      this.locationsSummary = compactJson.locations || {};

      const authorsMap = new Map();
      for (const p of compactJson.papers || []) {
        const [paperId, title, eventType, session, locCode, posterPos, rawAuthors] = p;
        const loc = LOC_CODE_MAP[locCode] || "Unknown";
        const paperObj = {
          paper_id: String(paperId),
          title,
          event_type: eventType,
          session,
          location: loc,
          poster_position: posterPos,
          virtual_url: `https://neurips.cc/virtual/${this.year}/${eventType.toLowerCase() === "oral" ? "oral" : "poster"}/${paperId}`,
        };

        for (const a of rawAuthors || []) {
          const [aid, fullname, inst] = a;
          const norm = normalizeName(fullname);
          if (!norm) continue;
          const key = aid !== "" && aid != null ? `id:${aid}` : `name:${norm}|${(inst || "").toLowerCase()}`;
          let rec = authorsMap.get(key);
          if (!rec) {
            rec = { key, full_name: fullname, institutions: [], locations: [], papers: [] };
            authorsMap.set(key, rec);
          }
          if (inst && !rec.institutions.includes(inst)) rec.institutions.push(inst);
          if (loc !== "Unknown" && !rec.locations.includes(loc)) rec.locations.push(loc);
          rec.papers.push(paperObj);
        }
      }

      this.authors = Array.from(authorsMap.values());
      this.byNorm = new Map();
      this.byCollapsed = new Map();
      this.bySorted = new Map();
      this.byFirstLast = new Map();
      this.byToken = new Map();

      const add = (map, k, rec) => {
        let arr = map.get(k);
        if (!arr) { arr = []; map.set(k, arr); }
        arr.push(rec);
      };

      for (const rec of this.authors) {
        const norm = normalizeName(rec.full_name);
        if (!norm) continue;
        add(this.byNorm, norm, rec);
        const toks = nameTokens(norm);
        if (toks.length) {
          const col = toks.join("");
          if (col.length >= 6) {
            add(this.byCollapsed, col, rec);
            if (toks.length >= 2) {
              add(this.byCollapsed, toks[toks.length - 1] + toks.slice(0, -1).join(""), rec);
              add(this.byCollapsed, toks.slice(1).join("") + toks[0], rec);
            }
          }
          add(this.bySorted, [...toks].sort().join("|"), rec);
          if (toks.length >= 2) {
            add(this.byFirstLast, `${toks[0]}|${toks[toks.length - 1]}`, rec);
            add(this.byFirstLast, `${toks[toks.length - 1]}|${toks[0]}`, rec);
          }
          for (const t of new Set(toks)) {
            if (t.length >= 3) add(this.byToken, t, rec);
          }
        }
      }
    }

    findCandidates(contactName, minScore = 88) {
      const norm = normalizeName(contactName);
      if (!norm) return [];
      const toks = nameTokens(norm);
      const seen = new Set();
      const pool = [];
      const pull = arr => {
        if (!arr) return;
        for (const r of arr) {
          if (!seen.has(r.key)) { seen.add(r.key); pool.push(r); }
        }
      };

      pull(this.byNorm.get(norm));
      if (toks.length) {
        const col = toks.join("");
        if (col.length >= 6) pull(this.byCollapsed.get(col));
        pull(this.bySorted.get([...toks].sort().join("|")));
        if (toks.length >= 2) {
          pull(this.byFirstLast.get(`${toks[0]}|${toks[toks.length - 1]}`));
          pull(this.byFirstLast.get(`${toks[toks.length - 1]}|${toks[0]}`));
          if (toks[0].length >= 3) pull(this.byToken.get(toks[0]));
          if (toks[toks.length - 1].length >= 3) pull(this.byToken.get(toks[toks.length - 1]));
        }
      }

      const out = [];
      for (const rec of pool) {
        const [score, kind] = compareNames(contactName, rec.full_name);
        if (score >= minScore) out.push([rec, score, kind]);
      }
      out.sort((a, b) => (b[1] - a[1]) || (b[0].papers.length - a[0].papers.length));
      return out;
    }
  }

  // ---- Direct Browser-to-Algolia CORS Multi-Query (uses user's own bundle.json in RAM) ----
  async function fetchAlgoliaDirectoryMap(contacts, algoliaCfg, onProgress) {
    const appId = algoliaCfg.app_id || "DF83EJF5BO";
    const apiKey = algoliaCfg.attendees_search_key || algoliaCfg.attendees_key || "";
    const indexName = algoliaCfg.attendees_index || "attendees-prod";
    if (!appId || !apiKey) throw new Error("Missing Algolia app_id or attendees_search_key in bundle.json");

    const hosts = [
      `${appId}-dsn.algolia.net`,
      `${appId}-1.algolianet.com`,
      `${appId}-2.algolianet.com`,
      `${appId}-3.algolianet.com`,
    ];

    const uniqueKeys = [];
    const seen = new Set();
    for (const c of contacts) {
      const k = normalizeName(c.full_name);
      if (k && !seen.has(k)) { seen.add(k); uniqueKeys.push(k); }
    }

    const hitMap = new Map();
    const batchSize = 30;
    let done = 0;
    for (let start = 0; start < uniqueKeys.length; start += batchSize) {
      const chunk = uniqueKeys.slice(start, start + batchSize);
      const body = JSON.stringify({
        requests: chunk.map(q => ({ indexName, query: q, hitsPerPage: 20, page: 0 })),
      });

      let json = null;
      let lastErr = null;
      for (const host of hosts) {
        try {
          const resp = await fetch(`https://${host}/1/indexes/*/queries`, {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              "X-Algolia-API-Key": apiKey,
              "X-Algolia-Application-Id": appId,
            },
            body,
          });
          if (resp.status === 403) {
            throw new Error("Algolia rejected your attendees_search_key (HTTP 403: expired or invalid).");
          }
          if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
          json = await resp.json();
          break;
        } catch (err) {
          lastErr = err;
          if (/403/.test(String(err))) throw err;
        }
      }
      if (!json) throw lastErr || new Error("Algolia request failed across all hosts.");

      const results = json.results || [];
      for (let i = 0; i < chunk.length; i++) {
        const hits = (results[i] && results[i].hits) || [];
        hitMap.set(chunk[i], hits.map(h => ({
          id: String(h.objectID || h.user_id || ""),
          full_name: String(h.full_name || h.badge_name || "").trim(),
          affiliation: String(h.institution || "").trim(),
          country: String(h.country || "").trim(),
          location: h.location_id ? String(h.location_id).charAt(0).toUpperCase() + String(h.location_id).slice(1).toLowerCase() : "",
          authorships: Array.isArray(h.authorships) ? h.authorships.map(String) : [],
        })));
      }

      done += chunk.length;
      if (onProgress) onProgress(done, uniqueKeys.length);
    }
    return hitMap;
  }

  function contactOrgCandidates(contact) {
    const out = [];
    if (contact.company && contact.company.trim()) out.push(contact.company.trim());
    if (contact.position && contact.position.trim()) {
      const inf = extractCompanyFromHeadline(contact.position);
      if (inf && !out.includes(inf)) out.push(inf);
    }
    return out;
  }

  function bestAffMatch(contact, targets) {
    const orgs = contactOrgCandidates(contact);
    if (!orgs.length || !targets.length) return [0, false];
    let best = 0;
    let ok = false;
    for (const o of orgs) {
      for (const t of targets) {
        if (!t) continue;
        const [s, m] = compareAffiliations(o, t);
        if (s > best) best = s;
        if (m) ok = true;
      }
    }
    return [best, ok];
  }

  function matchAll(contacts, papersIndex, dirHitMap = null) {
    const results = [];
    const confRank = { high: 0, medium: 1, low: 2 };

    for (const contact of contacts) {
      const normKey = normalizeName(contact.full_name);
      if (!normKey) continue;

      // 1. Directory match
      let dirMatch = null, dirNameScore = 0, dirAffScore = 0, dirAffOk = false, dirAmbig = 0;
      if (dirHitMap) {
        const scored = [];
        for (const att of (dirHitMap.get(normKey) || [])) {
          const [ns] = compareNames(contact.full_name, att.full_name);
          if (ns < 88) continue;
          const [as, aok] = bestAffMatch(contact, att.affiliation ? [att.affiliation] : []);
          scored.push({ aok, ns, as, att });
        }
        if (scored.length) {
          scored.sort((a, b) => (Number(b.aok) - Number(a.aok)) || (b.ns - a.ns) || (b.as - a.as));
          const top = scored[0];
          dirMatch = top.att; dirNameScore = top.ns; dirAffScore = top.as; dirAffOk = top.aok;
          const peers = scored.filter(x => x.ns >= Math.max(93, top.ns - 2));
          dirAmbig = (!dirAffOk && peers.length > 1) ? peers.length : 0;
        }
      }

      // 2. Paper author match
      let authorMatch = null, papNameScore = 0, papAffScore = 0, papAffOk = false, papAmbig = 0;
      if (papersIndex) {
        const cands = papersIndex.findCandidates(contact.full_name, 88);
        if (cands.length) {
          const scored = cands.map(([rec, ns]) => {
            const [as, aok] = bestAffMatch(contact, rec.institutions);
            return { aok, ns, as, cnt: rec.papers.length, rec };
          });
          scored.sort((a, b) => (Number(b.aok) - Number(a.aok)) || (b.ns - a.ns) || (b.as - a.as) || (b.cnt - a.cnt));
          const top = scored[0];
          authorMatch = top.rec; papNameScore = top.ns; papAffScore = top.as; papAffOk = top.aok;
          const peers = scored.filter(x => x.ns >= Math.max(93, top.ns - 2));
          papAmbig = (!papAffOk && peers.length > 1) ? peers.length : 0;
        }
      }

      if (!dirMatch && !authorMatch) continue;

      // Cross-source homonym guard
      if (dirMatch && authorMatch) {
        let crossOk = false;
        if (dirMatch.authorships.length) {
          const authSet = new Set(dirMatch.authorships);
          if (authorMatch.papers.some(p => authSet.has(p.paper_id))) crossOk = true;
        }
        if (!crossOk && dirMatch.affiliation) {
          for (const inst of authorMatch.institutions) {
            if (compareAffiliations(dirMatch.affiliation, inst)[1]) { crossOk = true; break; }
          }
        }
        if (dirAffOk && !papAffOk && papAmbig > 1 && !crossOk) {
          authorMatch = null; papNameScore = 0; papAffScore = 0; papAmbig = 0;
        } else if (papAffOk && !dirAffOk && dirAmbig > 1 && !crossOk) {
          dirMatch = null; dirNameScore = 0; dirAffScore = 0; dirAmbig = 0;
        }
      }

      const sources = [];
      if (dirMatch) sources.push("app_directory");
      if (authorMatch) sources.push("paper_author");

      const nameScore = Math.max(dirNameScore, papNameScore);
      const affScore = Math.max(dirAffScore, papAffScore);
      const affMatched = dirAffOk || papAffOk;
      const ambigCount = affMatched ? 0 : Math.max(dirAmbig, papAmbig);
      const hasCompany = contactOrgCandidates(contact).length > 0;

      let confidence = "low";
      let reason = "";
      const srcDesc = (dirMatch && authorMatch)
        ? "App Directory + Paper Authors"
        : (dirMatch ? "App Directory" : "Paper Authors");

      if (affMatched) {
        confidence = nameScore >= 93 ? "high" : "medium";
        reason = `${srcDesc}; affiliation confirmed`;
      } else if (ambigCount > 1) {
        confidence = "low";
        reason = `${srcDesc}; ${ambigCount} NeurIPS profiles share this name`;
      } else if (dirMatch && authorMatch && nameScore >= 95) {
        confidence = "high";
        reason = `${srcDesc}; unique cross-source match`;
      } else if (nameScore >= 93) {
        confidence = "medium";
        reason = `${srcDesc}; ${hasCompany ? "affiliation differs or missing" : "no company in contact"}`;
      } else {
        confidence = "low";
        reason = `${srcDesc}; fuzzy name only`;
      }

      const locations = [];
      if (dirMatch && dirMatch.location) locations.push(dirMatch.location);
      if (authorMatch) {
        for (const loc of authorMatch.locations) if (!locations.includes(loc)) locations.push(loc);
      }

      const affs = [];
      if (dirMatch && dirMatch.affiliation) affs.push(dirMatch.affiliation);
      if (authorMatch) {
        for (const inst of authorMatch.institutions) if (inst && !affs.includes(inst)) affs.push(inst);
      }

      results.push({
        contact,
        confidence,
        match_sources: sources,
        source_label: sources.length === 2 ? "App + Paper" : (dirMatch ? "App Directory" : "Paper Author"),
        neurips_name: (dirMatch && dirMatch.full_name) || (authorMatch && authorMatch.full_name) || "",
        neurips_affiliations: affs,
        locations,
        country: dirMatch ? dirMatch.country : "",
        papers: authorMatch ? authorMatch.papers : [],
        name_score: Math.round(nameScore * 10) / 10,
        affiliation_score: Math.round(affScore * 10) / 10,
        ambiguous_name: ambigCount > 1,
        reason,
      });
    }

    results.sort((a, b) =>
      (confRank[a.confidence] - confRank[b.confidence]) ||
      (b.match_sources.length - a.match_sources.length) ||
      (b.affiliation_score - a.affiliation_score) ||
      (b.name_score - a.name_score) ||
      a.contact.full_name.localeCompare(b.contact.full_name)
    );
    return results;
  }

  function toCsv(matches) {
    const esc = v => {
      const s = String(v ?? "");
      return /[",\r\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
    };
    const header = [
      "confidence", "source", "contact_name", "contact_company", "contact_position",
      "contact_profile_url", "neurips_name", "neurips_affiliations", "locations",
      "paper_count", "papers_summary", "reason",
    ];
    const lines = [header.join(",")];
    for (const m of matches) {
      const summaries = m.papers.map(p => `${p.title} [${p.session}${p.poster_position ? " " + p.poster_position : ""}]`).join(" ; ");
      lines.push([
        m.confidence, m.source_label, m.contact.full_name, m.contact.company, m.contact.position,
        m.contact.profile_url, m.neurips_name, m.neurips_affiliations.join(" | "),
        m.locations.join(", "), m.papers.length, summaries, m.reason,
      ].map(esc).join(","));
    }
    return "\ufeff" + lines.join("\r\n");
  }

  window.CoAttendEngine = {
    PapersIndex,
    parseContactsText,
    fetchAlgoliaDirectoryMap,
    matchAll,
    toCsv,
    normalizeName,
    compareNames,
    compareAffiliations,
    extractCompanyFromHeadline,
  };
})();
