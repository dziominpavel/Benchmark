/* mirror.js — клиентский слой статического слепка консоли Benchmark.
 *
 * Подключается в shell.html только в режиме «только просмотр»: у слепка
 * нет сервера, поэтому фильтры «Показывать», чипы «Агент»/«Компания»,
 * режим «Подсвечивать», счётчики, порядок чипов, воспроизводит этот скрипт.
 *
 * Данные — из острова JSON (mirror-models), строки
 * архива — из тегов template (mirror-archived-rows / mirror-table-wrap);
 * и то и другое кладёт в страницы tools/export_web.py. Состояние фильтров
 * отражается в адресе через replaceState — ссылкой внутри слепка можно
 * поделиться; адреса разделов остаются обычными файлами.
 */

(function () {
  "use strict";

  const DEFAULT_ELO = 1200;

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

  function modelCaption(mid) {
    const info = MODELS[mid];
    return info && info.c ? info.c : "";
  }

  function modelElo(mid) {
    const info = MODELS[mid];
    return info && typeof info.e === "number" ? info.e : DEFAULT_ELO;
  }

  // Итоговый балл из острова моделей (x.p); null — нет данных AA.
  function modelPersonal(mid) {
    const info = MODELS[mid];
    const value = info && info.x ? info.x.p : null;
    return typeof value === "number" ? value : null;
  }

  function isArchived(mid) {
    return Boolean(MODELS[mid]) && MODELS[mid].s === "archived";
  }

  // Статусный критерий «Показывать» — как в консоли.
  function statusMatches(mode, mid) {
    if (mode === "all") return true;
    if (mode === "active") return !isArchived(mid);
    return isArchived(mid);
  }

  // Полный ранг реестра: оценённые по «Итоговый балл» (убывание, id),
  // затем неоценённые по id.
  const ALL_RANKS = (() => {
    const ids = MODEL_IDS.slice().sort((a, b) => {
      const pa = modelPersonal(a);
      const pb = modelPersonal(b);
      if (pa === null || pb === null) {
        return pa === pb ? (a < b ? -1 : a > b ? 1 : 0) : pa === null ? 1 : -1;
      }
      return pb - pa || (a < b ? -1 : a > b ? 1 : 0);
    });
    const ranks = new Map();
    ids.forEach((mid, index) => ranks.set(mid, index + 1));
    return ranks;
  })();

  function passesTags(mid, developerSel, providerSel, harnessSel) {
    const info = MODELS[mid] || {};
    if (developerSel.size && !developerSel.has(info.d || "")) return false;
    if (providerSel.size && !providerSel.has(info.p || "")) return false;
    if (harnessSel.size && !harnessSel.has(info.h || "")) return false;
    return true;
  }

  const TAG_GROUPS = [
    ["developers", "d"], ["providers", "p"], ["harnesses", "h"],
  ];
  const TAG_NAMES = TAG_GROUPS.map(([name]) => name);

  // Доступность чипов-фасетов: значение видно, если есть модель, прошедшая
  // статус/страничные фильтры и выбранные значения двух других групп.
  // Выбранное значение остаётся видимым, чтобы его можно было снять.
  function refreshChipAvailability(form, options = {}) {
    if (!form || !MODEL_IDS.length) return;
    const selected = {
      developers: formTags(form, "developers"),
      providers: formTags(form, "providers"),
      harnesses: formTags(form, "harnesses"),
    };
    const mode = checkedValue(
      form, "filter", checkedValue(form, "answer_filter", "active")
    );
    const modelSelect = form.querySelector('select[name="model"]');
    const onlyModel = modelSelect ? modelSelect.value : "";
    const includeInactive = isChecked(form, "include_inactive");
    const onlyDebts = isChecked(form, "only_debts");
    const debtById = options.debtById || new Map();

    // Пул строк без учёта чипов: статус + страничные фильтры.
    const inPool = (mid) => {
      if (onlyModel) return mid === onlyModel;
      if (modelSelect) return includeInactive || !isArchived(mid);
      if (!statusMatches(mode, mid)) return false;
      return !onlyDebts || (debtById.get(mid) || 0) > 0;
    };
    // Пул для счётчиков сегментов «Показывать» — без статусного фильтра.
    const statusPool = (mid) => {
      if (onlyModel) return mid === onlyModel;
      if (modelSelect) return includeInactive || !isArchived(mid);
      return !onlyDebts || (debtById.get(mid) || 0) > 0;
    };

    const available = {
      developers: new Set(), providers: new Set(), harnesses: new Set(),
    };
    const statusCounts = { active: 0, inactive: 0 };
    let total = 0;
    for (const mid of MODEL_IDS) {
      const base = statusPool(mid);
      const row = inPool(mid);
      if (!base && !row) continue;
      const info = MODELS[mid] || {};
      const values = { developers: info.d || "", providers: info.p || "", harnesses: info.h || "" };
      const ok = {
        developers: !selected.developers.size || selected.developers.has(values.developers),
        providers: !selected.providers.size || selected.providers.has(values.providers),
        harnesses: !selected.harnesses.size || selected.harnesses.has(values.harnesses),
      };
      if (base && ok.developers && ok.providers && ok.harnesses) {
        total += 1;
        if (isArchived(mid)) statusCounts.inactive += 1;
        else statusCounts.active += 1;
      }
      if (!row || (!ok.developers && !ok.providers && !ok.harnesses)) continue;
      if (ok.providers && ok.harnesses) available.developers.add(values.developers);
      if (ok.developers && ok.harnesses) available.providers.add(values.providers);
      if (ok.developers && ok.providers) available.harnesses.add(values.harnesses);
    }

    for (const [name] of TAG_GROUPS) {
      form.querySelectorAll('input[name="' + name + '"]').forEach((input) => {
        const label = input.closest("label.chip");
        if (!label) return;
        const value = input.value === "none" ? "" : input.value;
        setShown(label, available[name].has(value) || input.checked);
      });
    }

    form.querySelectorAll(
      'input[name="filter"], input[name="answer_filter"]'
    ).forEach((input) => {
      const label = input.closest("label");
      if (!label) return;
      const count = input.value === "all"
        ? total
        : statusCounts[input.value] || 0;
      const isEmpty = count === 0;
      label.classList.toggle("segment-empty", isEmpty);
      if (isEmpty) label.title = "0 моделей";
      else label.removeAttribute("title");
      let zero = label.querySelector(".segment-zero");
      if (isEmpty && !zero) {
        zero = document.createElement("span");
        zero.className = "segment-zero";
        zero.textContent = "0 моделей";
        label.appendChild(zero);
      } else if (!isEmpty && zero) {
        zero.remove();
      }
    });
  }

  // Поиск по имени/id: в слепке та же семантика, что у `q` консоли —
  // регистронезависимая подстрока (сервер отдаёт готовый data-search).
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

  function splitCsv(raw) {
    return raw ? raw.split(",").map((s) => s.trim()).filter(Boolean) : [];
  }

  function tagsCsv(sel) {
    const items = [];
    for (const value of sel) items.push(value === "" ? "none" : value);
    items.sort((a, b) => {
      const la = a.toLowerCase();
      const lb = b.toLowerCase();
      return la < lb ? -1 : la > lb ? 1 : 0;
    });
    return items.join(",");
  }

  function esc(value) {
    return String(value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#x27;");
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

  function htmlToNode(html) {
    const template = document.createElement("template");
    template.innerHTML = html;
    return template.content.firstElementChild;
  }

  function templateRows(id) {
    const node = document.getElementById(id);
    if (!node) return [];
    const table = node.content.querySelector("table");
    return table ? [...table.rows] : [];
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

  function modelIdFromFlags(row) {
    const box = row.querySelector('input[name="flag"]');
    if (!box) return "";
    return (box.value || "").split("||")[0];
  }

  function ensureTableWrap(card, templateId) {
    if (card.querySelector(".table-wrap")) return;
    const node = document.getElementById(templateId);
    if (!node) return;
    const wrap = node.content.firstElementChild;
    if (!wrap) return;
    const heading = card.querySelector("h2");
    if (heading) heading.after(wrap);
    else card.prepend(wrap);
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

  function hintBox(card) {
    let el = card.querySelector('.hint[data-mirror="hint"]');
    if (!el) {
      el = document.createElement("div");
      el.className = "hint";
      el.dataset.mirror = "hint";
      const wrap = card.querySelector(".table-wrap");
      if (wrap) wrap.after(el);
      else card.appendChild(el);
    }
    return el;
  }

  /* ── Общий блок «Фильтр» страниц ────────────────────────────────── */

  function panelForm() {
    return document.querySelector("form.filter-card");
  }

  function checkedValue(form, name, fallback) {
    const el = form.querySelector('input[name="' + name + '"]:checked');
    return el ? el.value : fallback;
  }

  function isChecked(form, name) {
    const box = form.querySelector('input[name="' + name + '"]');
    return Boolean(box && box.checked);
  }

  function formTags(form, name) {
    const sel = new Set();
    form.querySelectorAll('input[name="' + name + '"]:checked').forEach((el) => {
      sel.add(el.value === "none" ? "" : el.value);
    });
    return sel;
  }

  // Переносит фильтры из адреса в контролы формы (до первого рендера).
  function syncFromUrl(form, tagNames, selectNames = []) {
    const params = new URLSearchParams(location.search);
    for (const name of ["filter", "answer_filter", "view", "chips", "outcome"]) {
      const inputs = [...form.querySelectorAll('input[name="' + name + '"]')];
      if (!inputs.length) continue;
      const wanted = (params.get(name) || "").toLowerCase();
      if (inputs.some((el) => el.value === wanted)) {
        inputs.forEach((el) => {
          el.checked = el.value === wanted;
        });
      }
    }
    for (const name of ["only_debts", "include_inactive", "include_voided", "only_voided"]) {
      const inputs = [...form.querySelectorAll('input[name="' + name + '"]')];
      if (!inputs.length || params.get(name) === null) continue;
      inputs.forEach((el) => {
        el.checked = params.get(name) === "1";
      });
    }
    // Подписи: флажок «Отражать атрибуты модели» — параметр `captions`
    // (дефолт «видны», скрытие = `captions=hide`).
    const captionBox = form.querySelector('input[name="captions"]');
    if (captionBox) {
      captionBox.checked = (params.get("captions") || "show").toLowerCase() !== "hide";
    }
    for (const name of tagNames) {
      const tokens = new Set(splitCsv(params.getAll(name).join(",")));
      form.querySelectorAll('input[name="' + name + '"]').forEach((el) => {
        el.checked = tokens.has(el.value);
      });
    }
    for (const name of selectNames) {
      const select = form.querySelector('select[name="' + name + '"]');
      if (select && params.get(name)) select.value = params.get(name);
    }
    // Текстовый поиск — такой же read-only фильтр, как чипы: в слепке он
    // применяется клиентом (главная `q`, история `pair`).
    for (const name of ["q", "pair"]) {
      const box = form.querySelector('input[name="' + name + '"]');
      if (box) box.value = params.get(name) || "";
    }
    const taskSelect = form.querySelector('select[name="task"]');
    if (taskSelect && params.get("task")) {
      const wanted = params.get("task");
      const option = [...taskSelect.options].find((item) => item.value === wanted);
      if (option) taskSelect.value = wanted;
    }
    for (const name of ["from", "to"]) {
      const box = form.querySelector('input[name="' + name + '"]');
      if (box) box.value = params.get(name) || "";
    }
    return params;
  }

  // Порядок чипов: «по алфавиту» консоли или «по ELO» (макс. Elo значения,
  // ничьи — по алфавиту); чип «без …» всегда последний.
  function chipsOrder(form, order) {
    for (const [name, key] of TAG_GROUPS) {
      const first = form.querySelector('input[name="' + name + '"]');
      if (!first) continue;
      const box = first.closest(".filter-chips");
      if (!box) continue;
      const maxElo = new Map();
      for (const mid of MODEL_IDS) {
        const value = MODELS[mid][key] || "";
        const elo = modelElo(mid);
        if (!maxElo.has(value) || elo > maxElo.get(value)) maxElo.set(value, elo);
      }
      const labels = [...box.querySelectorAll("label.chip")];
      const valueOf = (label) => {
        const input = label.querySelector("input");
        if (!input) return "";
        return input.value === "none" ? "" : input.value;
      };
      labels.sort((a, b) => {
        const va = valueOf(a);
        const vb = valueOf(b);
        if (va === "" || vb === "") {
          return va === vb ? 0 : va === "" ? 1 : -1;
        }
        if (order === "elo") {
          const ea = maxElo.has(va) ? maxElo.get(va) : DEFAULT_ELO;
          const eb = maxElo.has(vb) ? maxElo.get(vb) : DEFAULT_ELO;
          if (ea !== eb) return eb - ea;
        }
        const la = va.toLowerCase();
        const lb = vb.toLowerCase();
        return la < lb ? -1 : la > lb ? 1 : 0;
      });
      for (const label of labels) box.appendChild(label);
    }
  }

  function updateBadge(form, view, chips, captions) {
    const summary = form.querySelector("details.filter-settings > summary");
    if (!summary) return;
    const parts = [];
    if (view === "highlight") parts.push("подсветка");
    if (chips === "elo") parts.push("чипы по ELO");
    if (!captions) parts.push("подписи скрыты");
    summary.textContent = parts.length
      ? "Настройки фильтра — " + parts.join(" · ")
      : "Настройки фильтра";
  }

  function initRating() {
    const card = document.querySelector(".rating-card");
    const form = panelForm();
    if (!card || !form) return;

    ensureTableWrap(card, "mirror-table-wrap");
    const body = card.querySelector("table tbody");
    if (!body) return;

    // Кандидаты строк: базовый пул страницы и архив из шаблона.
    const actives = new Map();
    const archived = new Map();
    const meta = new Map();
    const addRow = (row) => {
      const mid = modelIdFromLink(row);
      if (!mid) return;
      const store = isArchived(mid) ? archived : actives;
      if (!store.has(mid)) store.set(mid, row.outerHTML);
      if (!meta.has(mid)) meta.set(mid, {});
    };
    [...body.rows].forEach(addRow);
    templateRows("mirror-archived-rows").forEach(addRow);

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
    let statsTail = "";
    if (statsEl) {
      const text = (statsEl.textContent || "").replace(/\s+/g, " ").trim();
      const match = text.match(/Вердиктов:.*$/);
      statsTail = match ? match[0].trim() : "";
    }

    const state = () => ({
      mode: checkedValue(form, "filter", "active"),
      view: checkedValue(form, "view", "hide") === "highlight" ? "highlight" : "hide",
      chips: checkedValue(form, "chips", "alpha") === "elo" ? "elo" : "alpha",
      developerSel: formTags(form, "developers"),
      providerSel: formTags(form, "providers"),
      harnessSel: formTags(form, "harnesses"),
      captions: isChecked(form, "captions"),
      qRaw: qInput ? qInput.value.trim() : "",
      q: casefold(qInput ? qInput.value.trim() : ""),
      sort: sortKey,
      dir: sortKey ? (sortDir || SORT_DEFAULTS[sortKey]) : "",
    });

    const byRank = (a, b) => ALL_RANKS.get(a) - ALL_RANKS.get(b);

    // Место — по статусному пулу, как на сервере: фильтры и сортировка его
    // не меняют, а смена «Показывать» пересчитывает пул.
    const rankCache = new Map();
    function ranksFor(mode) {
      if (!rankCache.has(mode)) {
        const pool = MODEL_IDS.filter(
          (mid) => statusMatches(mode, mid) && modelPersonal(mid) !== null
        );
        pool.sort(
          (a, b) => modelPersonal(b) - modelPersonal(a) || (a < b ? -1 : a > b ? 1 : 0)
        );
        const map = new Map();
        pool.forEach((mid, index) => map.set(mid, index + 1));
        rankCache.set(mode, map);
      }
      return rankCache.get(mode);
    }

    function sortValue(mid, sort, ranks) {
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

    function orderIds(ids, st, ranks) {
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
        const value = sortValue(mid, st.sort, ranks);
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

    function emptyMessage(mode) {
      if (mode === "inactive") return "Нет неактивных (архивных) моделей.";
      if (mode === "all") return "Нет моделей. Добавьте модель через «Настройки», чтобы начать.";
      return "Нет активных моделей. Переключите фильтр или добавьте новую модель.";
    }

    function updateArchivedSection(st) {
      const section = card.querySelector(".archived-section");
      if (!section) return;
      let shown = 0;
      section.querySelectorAll("li").forEach((li) => {
        const mid = modelIdFromLink(li);
        const ok = (!mid || passesTags(mid, st.developerSel, st.providerSel, st.harnessSel))
          && matchesSearch(li.dataset.search || "", st.q);
        setShown(li, ok);
        if (ok) shown += 1;
      });
      setShown(section, st.mode === "active" && st.view === "hide" && shown > 0);
      const summary = section.querySelector("summary");
      if (summary) summary.textContent = "Архивные модели (" + shown + ")";
    }

    function render(st) {
      const highlight = st.view === "highlight";
      const ranks = ranksFor(highlight ? "all" : st.mode);
      let ids;
      if (highlight) ids = [...actives.keys(), ...archived.keys()];
      else if (st.mode === "active") ids = [...actives.keys()];
      else if (st.mode === "inactive") ids = [...archived.keys()];
      else ids = [...actives.keys(), ...archived.keys()];
      ids = orderIds(ids, st, ranks);
      body.innerHTML = ids
        .map((mid) => actives.get(mid) || archived.get(mid))
        .join("\n");
      for (const row of body.rows) {
        const mid = modelIdFromLink(row);
        const num = row.querySelector(".rank-num");
        if (num && ranks.has(mid)) num.textContent = String(ranks.get(mid));
      }
      syncSortUi(st);

      const all = [...body.rows];
      const q = st.q;
      let visible = 0;
      let hits = 0;
      const marks = all.map((row) => {
        const mid = modelIdFromLink(row);
        const tags = passesTags(mid, st.developerSel, st.providerSel, st.harnessSel);
        const found = matchesSearch(row.dataset.search || "", q);
        if (tags && found) visible += 1;
        if (tags && found && statusMatches(st.mode, mid)) {
          if (highlight) hits += 1;
          return { row, tags, found, hit: true };
        }
        return { row, tags, found, hit: false };
      });
      const anyHits = highlight && hits > 0;
      for (const mark of marks) {
        if (highlight) {
          setShown(mark.row, true);
          mark.row.classList.toggle("filter-hit", anyHits && mark.hit);
          mark.row.classList.toggle("filter-miss", anyHits && !mark.hit);
        } else {
          setShown(mark.row, mark.tags && mark.found);
          mark.row.classList.remove("filter-hit", "filter-miss");
        }
      }

      if (statsEl) {
        const total = MODEL_IDS.length;
        const left = highlight
          ? total + " · подсвечено " + hits
          : visible + " из " + total;
        statsEl.textContent =
          "Моделей: " + left + (statsTail ? " · " + statsTail : "");
      }

      const empty = emptyBox(card);
      let message = "";
      if (!highlight) {
        if (!all.length) message = emptyMessage(st.mode);
        else if (!visible) {
          message = st.q
            ? "Ничего не найдено по запросу «" + st.qRaw + "». Сбросьте поиск, чтобы увидеть список."
            : "Под выбранный фильтр не попала ни одна модель. Сбросьте фильтр, чтобы увидеть список.";
        }
      }
      setShown(card.querySelector(".table-wrap"), !message);
      setShown(empty, Boolean(message));
      if (message) empty.textContent = message;

      const hint = hintBox(card);
      const showHint = highlight && all.length > 0 && hits === 0;
      setShown(hint, showHint);
      if (showHint) {
        hint.textContent =
          "Ничего не подсвечено — ни одна модель не проходит выбранные условия.";
      }

      updateArchivedSection(st);
    }

    // Экспорт выборки: тот же состав, что видно в таблице (в подсветке —
    // весь пул), и тот же порядок. Форматы повторяют серверные.
    function exportRating(format) {
      const st = state();
      const ranks = ranksFor(st.view === "highlight" ? "all" : st.mode);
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
            developer: info.d || "",
            provider: info.p || "",
            harness: info.h || "",
            personal: numOrNull(ext.p),
            coding: numOrNull(ext.c),
            knowledge: numOrNull(ext.k),
            general: numOrNull(ext.g),
            frozen: Boolean(ext.f),
          };
        });
      const today = isoToday();
      if (format === "csv") {
        const header = ["Место", "id", "Имя", "Разработчик", "Провайдер",
                        "Харнесс", "Итоговый балл", "Программирование",
                        "Деловые задачи", "Знания и точность", "Заморожена"];
        downloadFile(
          "rating-" + today + ".csv",
          "text/csv;charset=utf-8",
          csvText(header, rows.map((row) => [
            row.place === null ? "" : row.place,
            row.id, row.name, row.developer, row.provider, row.harness,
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
          filter: st.mode,
          developers: [...st.developerSel].sort(),
          providers: [...st.providerSel].sort(),
          harnesses: [...st.harnessSel].sort(),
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
      chipsOrder(form, st.chips);
      updateBadge(form, st.view, st.chips, st.captions);
      applyCaptions(st.captions);
      render(st);
      writeUrl([
        ["q", st.qRaw],
        ["filter", st.mode !== "active" ? st.mode : ""],
        ["developers", st.developerSel.size ? tagsCsv(st.developerSel) : ""],
        ["providers", st.providerSel.size ? tagsCsv(st.providerSel) : ""],
        ["harnesses", st.harnessSel.size ? tagsCsv(st.harnessSel) : ""],
        ["view", st.view === "highlight" ? "highlight" : ""],
        ["chips", st.chips === "elo" ? "elo" : ""],
        ["captions", st.captions ? "" : "hide"],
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

    syncFromUrl(form, TAG_NAMES);
    refreshChipAvailability(form);
    // Живой поиск: локальная фильтрация без сервера, как `data-live-input`
    // консоли. Перерисовка отложена, чтобы не дёргать DOM на каждый символ.
    let qTimer = null;
    if (qInput) {
      qInput.addEventListener("input", () => {
        window.clearTimeout(qTimer);
        qTimer = window.setTimeout(apply, 120);
      });
    }
    form.addEventListener("change", () => {
      refreshChipAvailability(form);
      apply();
    });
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

  function initSettings() {
    const form = panelForm();
    if (!form) return;

    const state = () => ({
      view: checkedValue(form, "view", "hide") === "highlight" ? "highlight" : "hide",
      chips: checkedValue(form, "chips", "alpha") === "elo" ? "elo" : "alpha",
      developerSel: formTags(form, "developers"),
      providerSel: formTags(form, "providers"),
      harnessSel: formTags(form, "harnesses"),
      captions: isChecked(form, "captions"),
    });

    function updateModelLists(st) {
      document.querySelectorAll("#models details.model-row").forEach((details) => {
        const list = details.querySelector(".model-list");
        if (!list) return;
        const items = [...list.querySelectorAll("li")].filter(
          (li) => !li.classList.contains("model-empty")
        );
        // Подсветка списки не сужает (и счётчики показывает полные);
        // скрывающий режим сужает списки чипами, счётчик — по видимым.
        const highlight = st.view === "highlight";
        let shown = 0;
        for (const li of items) {
          const mid = modelIdFromLink(li);
          const ok =
            highlight || !mid || passesTags(mid, st.developerSel, st.providerSel, st.harnessSel);
          setShown(li, ok);
          if (ok) shown += 1;
        }
        const value = highlight ? items.length : shown;
        const count = details.querySelector("summary span:last-child");
        if (count) count.textContent = String(value);
        let empty = list.querySelector("li.model-empty");
        if (value === 0 && !empty) {
          empty = document.createElement("li");
          empty.className = "model-empty";
          list.appendChild(empty);
        }
        if (empty) {
          const labelEl = details.querySelector(".mg-label");
          const label = labelEl ? labelEl.textContent : "";
          empty.textContent =
            label.indexOf("Активных") !== -1
              ? "Нет активных моделей"
              : "Нет неактивных моделей";
          setShown(empty, value === 0);
        }
      });
    }

    const apply = () => {
      const st = state();
      chipsOrder(form, st.chips);
      updateBadge(form, st.view, st.chips, st.captions);
      applyCaptions(st.captions);
      updateModelLists(st);
      writeUrl([
        ["developers", st.developerSel.size ? tagsCsv(st.developerSel) : ""],
        ["providers", st.providerSel.size ? tagsCsv(st.providerSel) : ""],
        ["harnesses", st.harnessSel.size ? tagsCsv(st.harnessSel) : ""],
        ["view", st.view === "highlight" ? "highlight" : ""],
        ["chips", st.chips === "elo" ? "elo" : ""],
        ["captions", st.captions ? "" : "hide"],
      ]);
    };

    syncFromUrl(form, TAG_NAMES);
    refreshChipAvailability(form);
    form.addEventListener("change", () => {
      refreshChipAvailability(form);
      apply();
    });
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      apply();
    });
    apply();
  }

  /* Подписи «Разработчик · Провайдер · Харнесс» и разделитель «·» перед ними: слепок
   * статичен, поэтому состояние берётся из адреса — подписи видны по умолчанию,
   * скрываются только при ?captions=hide. Флажок панели работает как в живой
   * консоли: состояние живёт в форме и в адресе.
   * Скрытие применяется только к страницам с блоком «Фильтр»: у страницы
   * модели и страницы задачи панели нет, там подпись видна всегда. */
  function applyCaptions(shown) {
    if (!panelForm()) return;
    document.body.classList.toggle("captions-off", !shown);
  }

  function captionsFromUrl() {
    const params = new URLSearchParams(location.search);
    return (params.get("captions") || "show").toLowerCase() !== "hide";
  }

  /* ── Запуск: страница сама выбирает, что инициализировать ───────── */

  applyCaptions(captionsFromUrl());
  initRating();
  initModelH2H();
  initSettings();
})();
