/* mirror.js — клиентский слой статического слепка консоли Benchmark.
 *
 * Подключается в shell.html только в режиме «только просмотр»: у слепка
 * нет сервера, поэтому живой поиск, сортировку и счётчики воспроизводит
 * этот скрипт.
 *
 * Данные — из острова JSON (mirror-models), который кладёт в страницы
 * tools/export_web.py. Состояние поиска и сортировки отражается в адресе
 * через replaceState — ссылкой внутри слепка можно поделиться; адреса
 * разделов остаются обычными файлами.
 */

(function () {
  "use strict";


  /* ── Реестр моделей и утилиты ───────────────────────────────────── */

  function readIsland(id) {
    const node = document.getElementById(id);
    if (!node) return null;
    try {
      return JSON.parse(node.textContent);
    } catch (err) {
      return null;
    }
  }

  const MODELS = readIsland("mirror-models") || {};
  const MODEL_IDS = Object.keys(MODELS);

  // Корень слепка относительно текущей страницы: экспорт подставляет «../»
  // нужной глубины. Клиентские ссылки обязаны быть относительными — корневые
  // «/model/…» на витрине уводят за пределы слепка и дают 404.
  const MIRROR_ROOT = document.body
    ? document.body.getAttribute("data-mirror-root") || ""
    : "";

  function modelHref(mid) {
    return MIRROR_ROOT + "model/" + encodeURIComponent(mid) + "/";
  }

  function modelName(mid) {
    const info = MODELS[mid];
    return info && info.n ? info.n : mid;
  }

  function modelPersonal(mid) {
    const info = MODELS[mid];
    const value = info && info.x ? info.x.p : null;
    return typeof value === "number" ? value : null;
  }

  function casefold(value) {
    return String(value || "").toLowerCase();
  }

  function matchesSearch(haystack, needle) {
    return !needle || casefold(haystack).indexOf(needle) !== -1;
  }

  const SORT_DEFAULTS = {
    rank: "asc", name: "asc",
    personal: "desc", coding: "desc", knowledge: "desc", general: "desc",
  };

  // Соответствие sort-ключей компактным ключам x в острове моделей
  // (export_web.build_models_island): p/c/k/g = personal/coding/knowledge/general.
  const EXT_KEYS = { personal: "p", coding: "c", knowledge: "k", general: "g" };

  function pad2(value) {
    return String(value).padStart(2, "0");
  }

  function isoDate(d) {
    return d.getFullYear() + "-" + pad2(d.getMonth() + 1) + "-" + pad2(d.getDate());
  }

  function isoToday() {
    return isoDate(new Date());
  }

  function isoNow() {
    const d = new Date();
    return isoToday() + "T" + pad2(d.getHours()) + ":" + pad2(d.getMinutes()) +
      ":" + pad2(d.getSeconds());
  }

  function csvEscape(value) {
    const text = String(value == null ? "" : value);
    return /[;"\r\n]/.test(text) ? '"' + text.replace(/"/g, '""') + '"' : text;
  }

  function csvText(header, rows) {
    const lines = [header.map(csvEscape).join(";")];
    for (const row of rows) lines.push(row.map(csvEscape).join(";"));
    return "\ufeff" + lines.join("\r\n") + "\r\n";
  }

  function downloadFile(name, mime, body) {
    const blob = new Blob([body], { type: mime });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = name;
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function writeUrl(pairs) {
    const params = new URLSearchParams();
    for (const [name, value] of pairs) {
      if (value) params.set(name, value);
    }
    const query = params.toString();
    window.history.replaceState(
      null,
      "",
      location.pathname + (query ? "?" + query : "") + location.hash
    );
  }

  function setShown(el, shown) {
    if (!el) return;
    el.style.display = shown ? "" : "none";
    // Серверный `hidden` (например, пустое состояние слепка) сильнее
    // инлайнового display: при показе атрибут снимаем.
    if (shown) el.removeAttribute("hidden");
  }

  function modelIdFromLink(node) {
    const link = node.querySelector ? node.querySelector('a.edit-link[href*="model/"]') : null;
    if (!link) return "";
    let href = link.getAttribute("href") || "";
    href = href.split("#")[0].split("?")[0];
    const match = href.match(/model\/([^/]+)\/?$/);
    if (!match) return "";
    try {
      return decodeURIComponent(match[1]);
    } catch (err) {
      return match[1];
    }
  }

  function emptyBox(card) {
    let el = card.querySelector(".empty-state");
    if (!el) {
      el = document.createElement("div");
      el.className = "empty-state";
      const wrap = card.querySelector(".table-wrap");
      if (wrap) wrap.after(el);
      else card.appendChild(el);
    }
    return el;
  }

  /* ── Поисковая форма главной ────────────────────────────────────── */

  function panelForm() {
    return document.querySelector(".search-form");
  }

  function initRating() {
    const card = document.querySelector(".rating-card");
    const form = panelForm();
    if (!card || !form) return;

    const body = card.querySelector("table tbody");
    if (!body) return;

    const rowsById = new Map();
    for (const row of [...body.rows]) {
      const mid = modelIdFromLink(row);
      if (mid && !rowsById.has(mid)) rowsById.set(mid, row.outerHTML);
    }

    // Сортировка — read-only: состояние живёт в адресе, как в консоли.
    const urlParams = new URLSearchParams(location.search);
    let sortKey = (urlParams.get("sort") || "").toLowerCase();
    if (!Object.prototype.hasOwnProperty.call(SORT_DEFAULTS, sortKey)) {
      sortKey = "";
    }
    let sortDir = (urlParams.get("dir") || "").toLowerCase();
    if (sortDir !== "asc" && sortDir !== "desc") sortDir = "";
    if (sortKey && !sortDir) sortDir = SORT_DEFAULTS[sortKey];

    const statsEl = document.querySelector(".controls .stats");
    const qInput = form.querySelector('input[name="q"]');
    const statsTailEl = document.querySelector("[data-stats-tail]");
    const statsTail = statsTailEl ? statsTailEl.textContent.trim() : "";

    const state = () => ({
      qRaw: qInput ? qInput.value.trim() : "",
      q: casefold(qInput ? qInput.value.trim() : ""),
      sort: sortKey,
      dir: sortKey ? (sortDir || SORT_DEFAULTS[sortKey]) : "",
    });

    // Места — из серверного рендера строк (data-rank), как в консоли.
    const ranks = new Map();
    for (const row of body.rows) {
      const mid = modelIdFromLink(row);
      const rank = Number(row.dataset.rank);
      if (mid && Number.isFinite(rank) && rank > 0) ranks.set(mid, rank);
    }

    function sortValue(mid, sort) {
      if (sort === "rank") return ranks.get(mid) || null;
      if (sort === "name") return modelName(mid).toLowerCase();
      const extKey = EXT_KEYS[sort];
      if (extKey !== undefined) {
        const island = MODELS[mid] || {};
        const value = island.x ? island.x[extKey] : null;
        return typeof value === "number" ? value : null;
      }
      return null;
    }

    function orderIds(ids, st) {
      if (!st.sort) {
        return ids.slice().sort((a, b) => {
          const ra = ranks.get(a);
          const rb = ranks.get(b);
          if (ra === undefined || rb === undefined) {
            if (ra !== rb) return ra === undefined ? 1 : -1;
            const na = modelName(a).toLowerCase();
            const nb = modelName(b).toLowerCase();
            return na < nb ? -1 : na > nb ? 1 : 0;
          }
          return ra - rb;
        });
      }
      const withValue = [];
      const without = [];
      for (const mid of ids) {
        const value = sortValue(mid, st.sort);
        if (value === null || value === undefined) without.push(mid);
        else withValue.push([mid, value]);
      }
      withValue.sort((a, b) => {
        if (a[1] < b[1]) return st.dir === "desc" ? 1 : -1;
        if (a[1] > b[1]) return st.dir === "desc" ? -1 : 1;
        return (ranks.get(a[0]) || 0) - (ranks.get(b[0]) || 0);
      });
      return withValue.map((pair) => pair[0]).concat(without);
    }

    function syncSortUi(st) {
      for (const th of card.querySelectorAll("th[data-sort-col]")) {
        th.removeAttribute("aria-sort");
        const old = th.querySelector(".sort-arrow");
        if (old) old.remove();
      }
      if (!st.sort) return;
      const th = card.querySelector('th[data-sort-col="' + st.sort + '"]');
      if (!th) return;
      th.setAttribute("aria-sort", st.dir === "asc" ? "ascending" : "descending");
      const link = th.querySelector("a.sort-link");
      if (!link) return;
      const span = document.createElement("span");
      span.className = "sort-arrow";
      span.setAttribute("aria-hidden", "true");
      span.textContent = st.dir === "asc" ? "▲" : "▼";
      link.appendChild(span);
    }

    function render(st) {
      const ids = orderIds([...rowsById.keys()], st);
      body.innerHTML = ids.map((mid) => rowsById.get(mid)).join("\n");
      for (const row of body.rows) {
        const mid = modelIdFromLink(row);
        const num = row.querySelector(".rank-num");
        if (num && ranks.has(mid)) num.textContent = String(ranks.get(mid));
      }
      syncSortUi(st);

      let visible = 0;
      for (const row of body.rows) {
        const found = matchesSearch(row.dataset.search || "", st.q);
        setShown(row, found);
        if (found) visible += 1;
      }

      if (statsEl) {
        statsEl.textContent =
          "Моделей: " + visible + (statsTail ? " " + statsTail : "");
      }

      const empty = emptyBox(card);
      let message = "";
      if (!body.rows.length) {
        message = "Нет оценённых моделей.";
      } else if (!visible) {
        message = st.q
          ? "Ничего не найдено по запросу «" + st.qRaw + "». Сбросьте поиск, чтобы увидеть список."
          : "Нет оценённых моделей.";
      }
      setShown(card.querySelector(".table-wrap"), !message);
      setShown(empty, Boolean(message));
      if (message) empty.textContent = message;
    }

    // Экспорт выборки: тот же состав, что видно в таблице, и тот же порядок.
    function exportRating(format) {
      const st = state();
      const rows = [...body.rows]
        .filter((row) => row.style.display !== "none")
        .map((row) => {
          const mid = modelIdFromLink(row);
          const info = MODELS[mid] || {};
          const ext = info.x || {};
          const numOrNull = (value) => (typeof value === "number" ? value : null);
          return {
            place: ranks.get(mid) || null,
            id: mid,
            name: modelName(mid),
            personal: numOrNull(ext.p),
            coding: numOrNull(ext.c),
            knowledge: numOrNull(ext.k),
            general: numOrNull(ext.g),
            frozen: Boolean(ext.f),
          };
        });
      const today = isoToday();
      if (format === "csv") {
        const header = ["Место", "id", "Имя",
                        "Итоговый балл", "Программирование",
                        "Деловые задачи", "Знания и точность", "Заморожена"];
        downloadFile(
          "rating-" + today + ".csv",
          "text/csv;charset=utf-8",
          csvText(header, rows.map((row) => [
            row.place === null ? "" : row.place,
            row.id, row.name,
            row.personal === null ? "" : row.personal,
            row.coding === null ? "" : row.coding,
            row.knowledge === null ? "" : row.knowledge,
            row.general === null ? "" : row.general,
            row.frozen ? "да" : "",
          ]))
        );
        return;
      }
      const hintText = (card.querySelector(".hint") || {}).textContent || "";
      const versionMatch = hintText.match(
        /Итоговый балл (\S+) \(AA Index v([^\s)]+)\)/
      );
      const dateMatch = hintText.match(/снимок (\d{4}-\d{2}-\d{2})/);
      const payload = {
        generated_at: isoNow(),
        filters: {
          q: st.qRaw,
        },
        sort: st.sort || "rank",
        dir: st.dir || "asc",
        external: {
          fetched_at: dateMatch ? dateMatch[1] : null,
          personal_index_version: versionMatch ? versionMatch[1] : null,
          aa_index_version: versionMatch ? versionMatch[2] : null,
        },
        count: rows.length,
        rows: rows,
      };
      downloadFile(
        "rating-" + today + ".json",
        "application/json;charset=utf-8",
        JSON.stringify(payload, null, 2)
      );
    }

    const apply = () => {
      const st = state();
      render(st);
      writeUrl([
        ["q", st.qRaw],
        ["sort", st.sort],
        ["dir", st.sort ? st.dir : ""],
      ]);
    };

    card.addEventListener("click", (event) => {
      const link = event.target.closest("th[data-sort-col] a.sort-link");
      if (link) {
        event.preventDefault();
        const col = link.closest("th").dataset.sortCol;
        if (sortKey === col) {
          sortDir = sortDir === "desc" ? "asc" : "desc";
        } else {
          sortKey = col;
          sortDir = SORT_DEFAULTS[col] || "asc";
        }
        apply();
        return;
      }
      const button = event.target.closest("[data-export]");
      if (button) {
        event.preventDefault();
        exportRating(button.dataset.format);
      }
    });

    // Живой поиск: локальная фильтрация без сервера, как `data-live-input`
    // консоли. Перерисовка отложена, чтобы не дёргать DOM на каждый символ.
    let qTimer = null;
    if (qInput) {
      qInput.addEventListener("input", () => {
        window.clearTimeout(qTimer);
        qTimer = window.setTimeout(apply, 120);
      });
    }
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      apply();
    });
    apply();
  }

  /* ── Страница модели: поиск в «Личных встречах» ──────────────────── */

  function initModelH2H() {
    const card = document.getElementById("h2h");
    if (!card) return;
    const form = card.querySelector("form.h2h-controls");
    const input = form ? form.querySelector('input[name="h2h_q"]') : null;
    const tableWrap = card.querySelector(".table-wrap");
    const body = tableWrap ? tableWrap.querySelector("tbody") : null;
    if (!form || !input || !body) return;

    const rows = [...body.rows];
    const empty = card.querySelector("[data-h2h-empty]");
    const reset = form.querySelector("[data-h2h-reset]");
    const params = new URLSearchParams(location.search);
    input.value = params.get("h2h_q") || "";
    const H2H_KEYS = ["games", "w", "l", "d", "winrate"];
    let sortKey = (params.get("h2h_sort") || "games").toLowerCase();
    if (H2H_KEYS.indexOf(sortKey) === -1) sortKey = "games";
    let sortDir = (params.get("h2h_dir") || "desc").toLowerCase();
    if (sortDir !== "asc" && sortDir !== "desc") sortDir = "desc";

    function sortValue(row) {
      if (sortKey === "winrate") {
        const games = Number(row.dataset.games) || 0;
        if (!games) return null;
        const raw = (row.dataset.winrate || "").replace("%", "").replace(",", ".");
        const value = Number(raw);
        return Number.isNaN(value) ? null : value / 100;
      }
      return Number(row.dataset[sortKey]) || 0;
    }

    function orderRows() {
      const sign = sortDir === "desc" ? -1 : 1;
      const valued = [];
      const nones = [];
      for (const row of rows) {
        const value = sortValue(row);
        if (value === null || Number.isNaN(value)) nones.push(row);
        else valued.push([row, value]);
      }
      const key = (row) => {
        const link = row.querySelector("a.edit-link");
        return ((link && link.textContent) || "").toLowerCase();
      };
      valued.sort((a, b) => {
        if (a[1] !== b[1]) return sign * (a[1] < b[1] ? -1 : 1);
        const ka = key(a[0]);
        const kb = key(b[0]);
        return ka < kb ? -1 : ka > kb ? 1 : 0;
      });
      nones.sort((a, b) => {
        const ka = key(a);
        const kb = key(b);
        return ka < kb ? -1 : ka > kb ? 1 : 0;
      });
      for (const pair of valued) body.appendChild(pair[0]);
      for (const row of nones) body.appendChild(row);
    }

    function syncSortUi() {
      for (const th of card.querySelectorAll("th[data-sort-col]")) {
        const col = th.dataset.sortCol;
        th.removeAttribute("aria-sort");
        const old = th.querySelector(".sort-arrow");
        if (old) old.remove();
        if (col !== sortKey) continue;
        th.setAttribute("aria-sort", sortDir === "asc" ? "ascending" : "descending");
        const link = th.querySelector("a.sort-link");
        if (!link) continue;
        const span = document.createElement("span");
        span.className = "sort-arrow";
        span.setAttribute("aria-hidden", "true");
        span.textContent = sortDir === "asc" ? "▲" : "▼";
        link.appendChild(span);
      }
    }

    function render() {
      const needle = casefold(input.value.trim());
      orderRows();
      let shown = 0;
      for (const row of rows) {
        const ok = matchesSearch(row.dataset.search || "", needle);
        setShown(row, ok);
        if (ok) shown += 1;
      }
      syncSortUi();
      setShown(tableWrap, shown > 0);
      setShown(empty, shown === 0);
      setShown(reset, Boolean(needle));
      writeUrl([
        ["h2h_q", needle ? input.value.trim() : ""],
        ["h2h_sort", sortKey],
        ["h2h_dir", sortDir],
      ]);
    }

    let timer = null;
    input.addEventListener("input", () => {
      window.clearTimeout(timer);
      timer = window.setTimeout(render, 120);
    });
    // В слепке нет сервера: «Найти» и Enter не должны перезагружать страницу.
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      render();
    });
    card.addEventListener("click", (event) => {
      const sortLink = event.target.closest("th[data-sort-col] a.sort-link");
      if (sortLink) {
        event.preventDefault();
        const col = sortLink.closest("th").dataset.sortCol;
        if (sortKey === col) sortDir = sortDir === "desc" ? "asc" : "desc";
        else {
          sortKey = col;
          sortDir = "desc";
        }
        render();
        return;
      }
      const link = event.target.closest("[data-h2h-reset]");
      if (!link) return;
      event.preventDefault();
      input.value = "";
      render();
      input.focus();
    });
    render();
  }

  /* ── Страница «Настройки» ───────────────────────────────────────── */

  /* ── Запуск: страница сама выбирает, что инициализировать ───────── */

  initRating();
  initModelH2H();
})();
