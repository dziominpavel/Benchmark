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
      console.error("mirror: остров " + id + " не читается, таблица остаётся серверной", err);
      return null;
    }
  }

  const MODELS = readIsland("mirror-models") || {};
  const META = readIsland("mirror-meta") || {};
  function modelName(mid) {
    const info = MODELS[mid];
    return info && info.n ? info.n : mid;
  }

  function casefold(value) {
    const text = String(value || "");
    try {
      return text.normalize("NFKC").toLowerCase();
    } catch (err) {
      return text.toLowerCase();
    }
  }

  function matchesSearch(haystack, needle) {
    return !needle || casefold(haystack).indexOf(needle) !== -1;
  }

  // Реестры сортировки/острова — из мета-острова (export_web), фолбэки
  // на случай старого слепка.
  const SORT_DEFAULTS = META.sort_defaults || {
    rank: "asc", name: "asc",
    personal: "desc", coding: "desc", knowledge: "desc", general: "desc", price: "asc", taskprice: "asc",
  };
  const EXT_KEYS = META.ext_keys || { personal: "p", coding: "c", knowledge: "k", general: "g", price: "pr", taskprice: "tp" };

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

  const BOARD_PAGE_SIZE = 50;

  function escAttr(text) {
    return String(text)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  // Элементы виджета: номера страниц; null — провал одним диапазоном.
  // Разрыв ровно в одну страницу закрывается её номером, не маркером.
  function boardPageItems(current, total) {
    if (total <= 10) {
      const all = [];
      for (let n = 1; n <= total; n += 1) all.push(n);
      return all;
    }
    const shown = new Set([1, total]);
    for (let n = current - 2; n <= current + 2; n += 1) {
      if (n >= 1 && n <= total) shown.add(n);
    }
    const sorted = [...shown].sort((a, b) => a - b);
    const items = [];
    let prev = null;
    for (const n of sorted) {
      if (prev !== null) {
        if (n - prev === 2) items.push(prev + 1);
        else if (n - prev > 2) items.push(null);
      }
      items.push(n);
      prev = n;
    }
    return items;
  }

  function boardPaginationHtml(current, total, hrefFor) {
    let html = "";
    if (current > 1) {
      html += `<a href="${hrefFor(current - 1)}" data-board-page-link data-board-page="${current - 1}" aria-label="Предыдущая страница">←</a>`;
    } else {
      html += '<span class="pagination-arrow disabled" aria-disabled="true">←</span>';
    }
    for (const item of boardPageItems(current, total)) {
      if (item === null) {
        html += '<span class="pagination-ellipsis" aria-hidden="true">...</span>';
      } else if (item === current) {
        html += `<span class="current" aria-current="page">${item}</span>`;
      } else {
        html += `<a href="${hrefFor(item)}" data-board-page-link data-board-page="${item}">${item}</a>`;
      }
    }
    if (current < total) {
      html += `<a href="${hrefFor(current + 1)}" data-board-page-link data-board-page="${current + 1}" aria-label="Следующая страница">→</a>`;
    } else {
      html += '<span class="pagination-arrow disabled" aria-disabled="true">→</span>';
    }
    return html;
  }

  function setShown(el, shown) {
    if (!el) return;
    el.style.display = shown ? "" : "none";
    // Серверный `hidden` (например, пустое состояние слепка) сильнее
    // инлайнового display: при показе атрибут снимаем.
    if (shown) el.removeAttribute("hidden");
  }

  function modelIdFromLink(node) {
    if (node.dataset && node.dataset.modelId) return node.dataset.modelId;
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

    const rowsById = new Map();
    if (body) {
      for (const row of [...body.rows]) {
        const mid = modelIdFromLink(row);
        if (mid && !rowsById.has(mid)) rowsById.set(mid, row);
      }
    }

    // Локальные настройки слепка (client-prefs.js): скрытые и избранные модели.
    // Множество обрезается до строк текущей доски: id удалённых моделей
    // не попадают ни в таблицу, ни в панель, а при следующей записи
    // префов вычищаются и из хранилища.
    const prefsApi = window.BenchmarkPrefs || null;
    function pruneToRows(set) {
      for (const mid of [...set]) {
        if (!rowsById.has(mid)) set.delete(mid);
      }
      return set;
    }
    function loadIdSet(getterName) {
      const getter = prefsApi ? prefsApi[getterName] : null;
      return pruneToRows(
        new Set(typeof getter === "function" ? getter.call(prefsApi) : []),
      );
    }
    const hiddenIds = loadIdSet("getHidden");
    const favoriteIds = loadIdSet("getFavorites");
    const PRICE_COLUMNS = {
      price1m: { pref: "show_price_1m", attr: "showPrice1m" },
      pricetask: { pref: "show_price_task", attr: "showPriceTask" },
    };
    const displayDefaults = {
      show_price_1m: true,
      show_price_task: true,
      scatter_axis: "per1m",
    };
    function loadDisplay() {
      const getter = prefsApi ? prefsApi.getDisplay : null;
      if (typeof getter === "function") {
        try { return { ...getter.call(prefsApi) }; }
        catch (err) { /* битое хранилище: остаются дефолты */ }
      }
      return { ...displayDefaults };
    }
    let displayPrefs = loadDisplay();
    function applyPriceVisibility() {
      for (const col of Object.keys(PRICE_COLUMNS)) {
        const cfg = PRICE_COLUMNS[col];
        card.dataset[cfg.attr] = displayPrefs[cfg.pref] ? "1" : "0";
      }
    }
    function syncPriceControls(root) {
      if (!root) return;
      root.querySelectorAll("[data-price-col-toggle]").forEach((input) => {
        const cfg = PRICE_COLUMNS[input.dataset.priceColToggle];
        if (cfg) input.checked = !!displayPrefs[cfg.pref];
      });
      const taskRadio = root.querySelector('input[name="scatter-axis"][value="task"]');
      const effectiveAxis = displayPrefs.scatter_axis === "task" && taskRadio && taskRadio.disabled
        ? "per1m"
        : displayPrefs.scatter_axis;
      root.querySelectorAll('input[name="scatter-axis"]').forEach((input) => {
        input.checked = input.value === effectiveAxis;
      });
    }
    function saveDisplay(partial) {
      displayPrefs = { ...displayPrefs, ...partial };
      const setter = prefsApi ? prefsApi.setDisplay : null;
      if (typeof setter === "function") {
        try { setter.call(prefsApi, partial); } catch (err) { /* только память страницы */ }
      }
      applyPriceVisibility();
    }
    const settingsRoot = document.querySelector("[data-client-settings]");
    const settingsToggle = settingsRoot
      ? settingsRoot.querySelector("[data-settings-toggle]")
      : null;
    const settingsPanel = settingsRoot
      ? settingsRoot.querySelector("[data-settings-panel]")
      : null;
    const hiddenListEl = settingsRoot
      ? settingsRoot.querySelector("[data-hidden-list]")
      : null;
    const hiddenEmptyEl = settingsRoot
      ? settingsRoot.querySelector("[data-hidden-empty]")
      : null;
    const hiddenCountEl = settingsRoot
      ? settingsRoot.querySelector("[data-hidden-count]")
      : null;
    const prefsStatusEl = settingsRoot
      ? settingsRoot.querySelector("[data-prefs-status]")
      : null;
    const toastEl = document.querySelector("[data-hide-toast]");
    const toastTextEl = toastEl
      ? toastEl.querySelector("[data-hide-toast-text]")
      : null;
    const toastUndoBtn = toastEl
      ? toastEl.querySelector("[data-hide-toast-undo]")
      : null;
    let toastTimer = null;
    let toastLastHiddenId = null;

    function saveIdSet(set, setterName) {
      // Записывается уже обрезанное множество: устаревшие id вычищаются.
      // Проверка существования сеттера защищает от закэшированного старого
      // client-prefs.js без нового API (shell грузит файлы без cache-busting).
      const setter = prefsApi ? prefsApi[setterName] : null;
      if (typeof setter === "function") setter.call(prefsApi, [...set]);
    }

    function saveHidden() {
      saveIdSet(hiddenIds, "setHidden");
    }

    function saveFavorites() {
      saveIdSet(favoriteIds, "setFavorites");
    }

    function applyFavoriteState(mid) {
      const row = rowsById.get(mid);
      if (!row) return;
      const on = favoriteIds.has(mid);
      row.classList.toggle("is-favorite", on);
      const btn = row.querySelector("[data-favorite]");
      if (!btn) return;
      btn.setAttribute("aria-pressed", on ? "true" : "false");
      // Тексты обоих состояний рендерит сервер (data-label-*/data-tip-*
      // на кнопке): зеркало только подставляет готовые значения.
      btn.setAttribute(
        "aria-label",
        on ? btn.dataset.labelOn : btn.dataset.labelOff,
      );
      btn.dataset.tip = on ? btn.dataset.tipOn : btn.dataset.tipOff;
    }

    function applyFavoriteStates(ids) {
      ids.forEach((mid) => applyFavoriteState(mid));
    }

    // Сервер рендерит дефолтное (неизбранное) состояние каждой звезды,
    // поэтому на старте трогаем только реально избранные строки.
    applyFavoriteStates(favoriteIds);

    function hideToast() {
      if (toastTimer) {
        clearTimeout(toastTimer);
        toastTimer = null;
      }
      toastLastHiddenId = null;
      if (toastEl) toastEl.hidden = true;
    }

    function showHideToast(mid) {
      if (!toastEl) return;
      toastLastHiddenId = mid;
      if (toastTextEl)
        toastTextEl.textContent = "Модель скрыта: " + modelName(mid);
      toastEl.hidden = false;
      if (toastTimer) clearTimeout(toastTimer);
      toastTimer = setTimeout(hideToast, 5000);
    }

    function restoreHidden(mid) {
      if (!hiddenIds.has(mid)) return false;
      hiddenIds.delete(mid);
      saveHidden();
      if (prefsStatusEl)
        prefsStatusEl.textContent = "Модель возвращена в рейтинг.";
      apply();
      return true;
    }

    function focusNextHideButton(fromRow) {
      // Видимость строки ведёт setShown инлайновым display (render уже
      // отработал в apply() выше): проверяем именно его, без getComputedStyle.
      let sib = fromRow;
      while (sib) {
        sib = sib.nextElementSibling;
        if (
          sib &&
          sib.matches("tr[data-model-id]") &&
          sib.style.display !== "none"
        )
          return sib.querySelector("[data-hide-model]");
      }
      return null;
    }

    if (toastUndoBtn) {
      toastUndoBtn.addEventListener("click", () => {
        const mid = toastLastHiddenId;
        hideToast();
        if (mid) restoreHidden(mid);
      });
    }

    function renderHiddenPanel() {
      if (!settingsRoot) return;
      if (hiddenCountEl) {
        hiddenCountEl.textContent = hiddenIds.size
          ? "(" + hiddenIds.size + ")"
          : "";
        hiddenCountEl.hidden = !hiddenIds.size;
      }
      if (hiddenEmptyEl) hiddenEmptyEl.hidden = hiddenIds.size > 0;
      if (!hiddenListEl) return;
      hiddenListEl.textContent = "";
      for (const mid of orderIds([...hiddenIds], state())) {
        const li = document.createElement("li");
        li.className = "client-settings-item";
        const name = document.createElement("span");
        name.className = "client-settings-name";
        name.textContent = modelName(mid);
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn btn-secondary btn-sm";
        btn.dataset.restoreModel = mid;
        btn.textContent = "Вернуть";
        btn.setAttribute("aria-label", "Вернуть модель " + modelName(mid));
        li.append(name, btn);
        hiddenListEl.appendChild(li);
      }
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
    let boardPage = 1;
    {
      const parsed = parseInt(urlParams.get("page") || "1", 10);
      if (Number.isFinite(parsed) && parsed > 1) boardPage = parsed;
    }

    const statsEl = document.querySelector(".controls .stats");
    const qInput = form.querySelector('input[name="q"]');
    const urlQ = urlParams.get("q");
    if (qInput && urlQ) qInput.value = urlQ;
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
    for (const row of body ? body.rows : []) {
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
      const sel = card.querySelector("[data-sort-select]");
      const dirBtn = card.querySelector("[data-sort-dir]");
      if (sel && st.sort) sel.value = st.sort + ":" + (st.dir || SORT_DEFAULTS[st.sort] || "desc");
      if (dirBtn) dirBtn.textContent = (st.dir || SORT_DEFAULTS[st.sort] || "desc") === "asc" ? "▲" : "▼";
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

    function renderBoardPagination(totalPages, st) {
      let nav = card.querySelector("[data-board-pagination]");
      const wrap = card.querySelector(".table-wrap");
      if (!nav && wrap && totalPages > 1) {
        nav = document.createElement("nav");
        nav.className = "pagination board-pagination";
        nav.setAttribute("data-board-pagination", "");
        nav.setAttribute("aria-label", "Страницы рейтинга");
        wrap.after(nav);
      }
      if (!nav) return;
      if (totalPages <= 1) {
        nav.hidden = true;
        nav.innerHTML = "";
        return;
      }
      nav.hidden = false;
      const hrefFor = (n) => {
        const params = new URLSearchParams();
        if (st.qRaw) params.set("q", st.qRaw);
        if (st.sort) params.set("sort", st.sort);
        if (st.sort && st.dir) params.set("dir", st.dir);
        if (n > 1) params.set("page", String(n));
        const query = params.toString();
        return escAttr(query ? "?" + query : "");
      };
      nav.innerHTML = boardPaginationHtml(boardPage, totalPages, hrefFor);
    }

    function render(st) {
      const ids = orderIds([...rowsById.keys()], st);
      if (body) {
        for (const mid of ids) body.appendChild(rowsById.get(mid));
      }
      syncSortUi(st);

      // Срез страницы — после поиска и сортировки; счётчик — по полной
      // выборке совпадений, не по странице.
      const matchedIds = ids.filter(
        (mid) =>
          !hiddenIds.has(mid) &&
          matchesSearch(rowsById.get(mid).dataset.search || "", st.q)
      );
      const totalPages = Math.max(
        1, Math.ceil(matchedIds.length / BOARD_PAGE_SIZE)
      );
      if (boardPage > totalPages) boardPage = totalPages;
      if (boardPage < 1) boardPage = 1;
      const pageStart = (boardPage - 1) * BOARD_PAGE_SIZE;
      const inPage = new Set(
        matchedIds.slice(pageStart, pageStart + BOARD_PAGE_SIZE)
      );
      for (const mid of ids) {
        setShown(rowsById.get(mid), inPage.has(mid));
      }
      const visible = matchedIds.length;
      renderBoardPagination(totalPages, st);

      if (statsEl) {
        statsEl.textContent =
          "Моделей: " + visible + (statsTail ? " " + statsTail : "");
      }

      const empty = emptyBox(card);
      let message = "";
      if (!ids.length) {
        message = "Нет оценённых моделей.";
      } else if (!visible) {
        if (st.q) {
          message =
            "Ничего не найдено по запросу «" +
            st.qRaw +
            "». Сбросьте поиск, чтобы увидеть список.";
        } else if (hiddenIds.size) {
          message = "Все модели скрыты. Вернуть их можно в настройках.";
        } else {
          message = "Нет оценённых моделей.";
        }
      }
      setShown(card.querySelector(".table-wrap"), !message);
      setShown(empty, Boolean(message));
      if (message) empty.textContent = message;
      renderHiddenPanel();
    }

    let qTimer = null;

    // Экспорт выборки: тот же состав, что видно в таблице, и тот же порядок.
    // Сначала сбрасываем отложенный debounce — иначе строки и состояние
    // разойдутся при быстром скачивании после ввода (U5).
    function exportRating(format) {
      if (qTimer) {
        window.clearTimeout(qTimer);
        qTimer = null;
        apply();
      }
      const st = state();
      const numOrNull = (value) => (typeof value === "number" ? value : null);
      const rows = orderIds([...rowsById.keys()], st)
        .filter(
          (mid) =>
            !hiddenIds.has(mid) &&
            matchesSearch(rowsById.get(mid).dataset.search || "", st.q)
        )
        .map((mid) => {
          const info = MODELS[mid] || {};
          const ext = info.x || {};
          const row = {
            place: ranks.get(mid) || null,
            id: mid,
            name: modelName(mid),
            personal: numOrNull(ext.p),
            coding: numOrNull(ext.c),
            knowledge: numOrNull(ext.k),
            general: numOrNull(ext.g),
            frozen: Boolean(ext.f),
            briefcase_out_of_range: Boolean(ext.b),
          };
          if (row.frozen) {
            row.last_seen_at = ext.l || null;
            row.aa_index_version = ext.v || null;
          }
          return row;
        });
      const today = isoToday();
      if (format === "csv") {
        const header = ["Место", "id", "Имя",
                        "Итоговый балл", "Программирование",
                        "Деловые задачи", "Знания и точность", "Заморожена",
                        "Briefcase вне шкалы"];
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
            row.briefcase_out_of_range ? "да" : "",
          ]))
        );
        return;
      }
      const payload = {
        generated_at: isoNow(),
        filters: {
          q: st.qRaw,
        },
        sort: st.sort || "rank",
        dir: st.dir || "asc",
        external: {
          fetched_at: META.fetched_at || null,
          aa_index_version: META.aa_index_version || null,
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
      // «Фотофиниш»: лента прячется при поиске, лидер остаётся.
      const hero = document.querySelector(".finish-hero");
      if (hero) hero.classList.toggle("compact", st.qRaw.length > 0);
      render(st);
      writeUrl([
        ["q", st.qRaw],
        ["sort", st.sort],
        ["dir", st.sort ? st.dir : ""],
        ["page", boardPage > 1 ? String(boardPage) : ""],
      ]);
    };

    card.addEventListener("click", (event) => {
      const favBtn = event.target.closest("[data-favorite]");
      if (favBtn) {
        event.preventDefault();
        const mid = favBtn.dataset.favorite;
        if (mid && rowsById.has(mid)) {
          if (favoriteIds.has(mid)) favoriteIds.delete(mid);
          else favoriteIds.add(mid);
          saveFavorites();
          applyFavoriteState(mid);
        }
        return;
      }
      const hideBtn = event.target.closest("[data-hide-model]");
      if (hideBtn) {
        event.preventDefault();
        const mid = hideBtn.dataset.hideModel;
        if (mid && rowsById.has(mid) && !hiddenIds.has(mid)) {
          // Клик с клавиатуры приходит с detail === 0, мышью — с detail >= 1.
          const keyboardHide = event.detail === 0;
          hiddenIds.add(mid);
          saveHidden();
          if (prefsStatusEl)
            prefsStatusEl.textContent = "Модель скрыта. Вернуть можно в настройках.";
          apply();
          showHideToast(mid);
          if (keyboardHide) {
            const nextBtn = focusNextHideButton(rowsById.get(mid));
            if (nextBtn) nextBtn.focus({ preventScroll: true });
            else if (settingsToggle)
              settingsToggle.focus({ preventScroll: true });
          }
        }
        return;
      }
      const pageLink = event.target.closest(
        "[data-board-pagination] a[data-board-page-link]"
      );
      if (pageLink) {
        event.preventDefault();
        const n = parseInt(pageLink.dataset.boardPage || "1", 10);
        if (Number.isFinite(n) && n >= 1) boardPage = n;
        apply();
        return;
      }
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
        boardPage = 1;
        apply();
        return;
      }
      const button = event.target.closest("[data-export]");
      if (button) {
        event.preventDefault();
        exportRating(button.dataset.format);
      }
    });

    // Панель локальных настроек: скрытые модели и их возврат.
    if (settingsRoot) {
      settingsRoot.addEventListener("click", (event) => {
        if (event.target.closest("[data-settings-toggle]")) {
          if (settingsPanel) {
            const willOpen = settingsPanel.hidden;
            settingsPanel.hidden = !willOpen;
            if (settingsToggle)
              settingsToggle.setAttribute("aria-expanded", String(willOpen));
          }
          return;
        }
        const restoreBtn = event.target.closest("[data-restore-model]");
        if (restoreBtn) {
          const mid = restoreBtn.dataset.restoreModel;
          if (mid && restoreHidden(mid)) {
            if (settingsToggle) settingsToggle.focus({ preventScroll: true });
          }
          return;
        }
        if (event.target.closest("[data-show-all-hidden]")) {
          hiddenIds.clear();
          saveHidden();
          if (prefsStatusEl)
            prefsStatusEl.textContent = "Все скрытые модели возвращены.";
          apply();
          return;
        }
        if (event.target.closest("[data-reset-prefs]")) {
          const prevFavorites = [...favoriteIds];
          hiddenIds.clear();
          favoriteIds.clear();
          if (prefsApi) prefsApi.reset();
          else saveHidden();
          displayPrefs = loadDisplay();
          syncPriceControls(settingsRoot);
          applyPriceVisibility();
          applyFavoriteStates(prevFavorites);
          if (prefsStatusEl) prefsStatusEl.textContent = "Настройки сброшены.";
          apply();
        }
      });
      settingsRoot.addEventListener("change", (event) => {
        const toggle = event.target.closest("[data-price-col-toggle]");
        if (toggle) {
          const cfg = PRICE_COLUMNS[toggle.dataset.priceColToggle];
          if (cfg) saveDisplay({ [cfg.pref]: toggle.checked });
          return;
        }
        const axisRadio = event.target.closest('input[name="scatter-axis"]');
        if (axisRadio) saveDisplay({ scatter_axis: axisRadio.value });
      });
      // Закрытие выпадающей панели из шапки по клику вне её и Escape
      // (change settings-toggle-in-header): слушатели на документе,
      // клики внутри [data-client-settings] панель не закрывают.
      const closeSettingsPanel = () => {
        if (!settingsPanel || settingsPanel.hidden) return;
        settingsPanel.hidden = true;
        if (settingsToggle) {
          settingsToggle.setAttribute("aria-expanded", "false");
          settingsToggle.focus({ preventScroll: true });
        }
      };
      document.addEventListener("click", (event) => {
        if (settingsPanel && !settingsPanel.hidden &&
            !event.target.closest("[data-client-settings]"))
          closeSettingsPanel();
      });
      document.addEventListener("keydown", (event) => {
        if (event.key === "Escape") closeSettingsPanel();
      });
    }

    // Живой поиск: локальная фильтрация без сервера, как `data-live-input`
    // консоли. Перерисовка отложена, чтобы не дёргать DOM на каждый символ.
    if (qInput) {
      qInput.addEventListener("input", () => {
        boardPage = 1;
        window.clearTimeout(qTimer);
        qTimer = window.setTimeout(apply, 120);
      });
      document.querySelectorAll("[data-live-clear]").forEach((btn) => {
        btn.addEventListener("click", () => {
          qInput.value = "";
          qInput.dispatchEvent(new Event("input", { bubbles: true }));
          qInput.focus();
        });
      });
    }
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      boardPage = 1;
      apply();
    });
    // Компактная сортировка узкого экрана: состояние то же, что у
    // заголовков; select синхронизируется в syncSortUi.
    const sortSelect = card.querySelector("[data-sort-select]");
    if (sortSelect) {
      sortSelect.addEventListener("change", () => {
        const parts = sortSelect.value.split(":");
        sortKey = parts[0];
        sortDir = parts[1] || SORT_DEFAULTS[sortKey] || "desc";
        boardPage = 1;
        apply();
      });
    }
    const sortDirBtn = card.querySelector("[data-sort-dir]");
    if (sortDirBtn) {
      sortDirBtn.addEventListener("click", () => {
        if (!sortKey) return;
        sortDir = sortDir === "desc" ? "asc" : "desc";
        boardPage = 1;
        apply();
      });
    }
    syncPriceControls(settingsRoot);
    applyPriceVisibility();
    apply();
  }

  /* ── Запуск: страница сама выбирает, что инициализировать ───────── */

  initRating();
})();
