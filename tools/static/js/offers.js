// Клиентский слой фильтров страницы «Предложения» (/offers) в живой консоли
// и статическом слепке; локальный список скрытых моделей этой страницы.
//
// Серверная GET-фильтрация остаётся каноничной (работает без JS, ссылки
// шарятся). Скрипт применяет q, provider[], offers, fee и сортировку
// мгновенно поверх уже отрендеренных строк текущего режима и синхронизирует
// URL через replaceState. Смена режима в живой консоли, где в DOM только
// строки одного пула, уходит на сервер GET; в слепке (полный каталог в DOM)
// режим переключается локально.
//
// Скрытые модели хранятся под отдельным ключом хранилища, а не в общем
// списке главной доски (BenchmarkPrefs): там список чистится от id, которых
// нет в рейтинге главной, а ключи групп предложений — нормализованные имена
// каталогов шлюзов, не slug реестра.
(function () {
  "use strict";
  var root = document.getElementById("offers-root");
  var form = document.getElementById("offers-form");
  var tbody = root ? root.querySelector("#offers-table tbody") : null;
  if (!root || !form || !tbody) return;

  var rows = Array.prototype.slice.call(root.querySelectorAll(".offer-row"));
  var count = document.getElementById("offers-count");
  var activeBox = document.getElementById("offers-active");
  var hiddenLine = document.getElementById("offers-hidden-line");
  var hiddenCountEl = document.getElementById("offers-hidden-count");
  var showHiddenInput = document.getElementById("offers-show-hidden");
  var tableWrap = document.getElementById("offers-table-wrap");
  var emptyState = root.querySelector("[data-offers-empty]");
  var qInput = form.querySelector('[name="q"]');
  var feeInput = form.querySelector('[name="fee"]');
  var offersInput = form.querySelector('[name="offers"]');
  var sortInput = form.querySelector('[name="sort"]');
  var dirInput = form.querySelector('[name="dir"]');
  var SORT_DEFAULTS = { my: "personal", free: "paid", all: "price" };
  var SORT_DIR_DEFAULTS = { personal: "desc", price: "asc", name: "asc", discount: "desc", paid: "desc" };
  var SORT_LEGACY = { personal: ["personal", "desc"], price: ["price", "asc"],
    "price-desc": ["price", "desc"], discount: ["discount", "desc"],
    paid: ["paid", "desc"], name: ["name", "asc"] };
  var facets = {};
  try { facets = JSON.parse(form.dataset.offersFacets || "{}"); } catch (err) { facets = {}; }
  var sortKey = null;
  var sortDir = "desc";
  var debounceTimer = null;

  // Начальная сортировка: из ?sort=&dir= адреса, иначе из скрытых полей
  // формы (отданных сервером), иначе дефолт начального режима.
  (function initSort() {
    var startMode = "my";
    try {
      var startFromUrl = new URLSearchParams(window.location.search).get("mode");
      if (startFromUrl === "free" || startFromUrl === "all") startMode = startFromUrl;
    } catch (err) { /* дефолтный режим */ }
    sortKey = SORT_DEFAULTS[startMode] || "personal";
    sortDir = SORT_DIR_DEFAULTS[sortKey] || "desc";
    try {
      // В слепке скрытые поля отражают сортировку полного каталога, а не
      // начального режима «Мои модели»: без явного ?sort= берём дефолт режима.
      var isMirror = document.body.hasAttribute("data-mirror-root");
      var params = new URLSearchParams(window.location.search);
      var raw = params.get("sort") || (isMirror ? "" : (sortInput ? sortInput.value : ""));
      if (SORT_LEGACY[raw]) {
        sortKey = SORT_LEGACY[raw][0];
        sortDir = SORT_LEGACY[raw][1];
      }
      var rawDir = params.get("dir") || (isMirror ? "" : (dirInput ? dirInput.value : ""));
      if (rawDir === "asc" || rawDir === "desc") sortDir = rawDir;
    } catch (err) { /* остаёмся на дефолте */ }
  })();

  // Режим по умолчанию — «Мои модели»; явный ?mode=free|all уважается
  // (в живой консоли радио уже выставлено сервером).
  (function initMode() {
    var wanted = "my";
    try {
      var fromUrl = new URLSearchParams(window.location.search).get("mode");
      if (fromUrl === "free" || fromUrl === "all") wanted = fromUrl;
    } catch (err) { /* остаёмся на «Мои модели» */ }
    var radio = form.querySelector('[name="mode"][value="' + wanted + '"]');
    if (radio) radio.checked = true;
  })();

  var STORAGE_KEY = "benchmark:offers:hidden:v1";
  var memoryHidden = null;

  function loadHidden() {
    if (memoryHidden !== null) return memoryHidden;
    var values = [];
    try {
      var raw = localStorage.getItem(STORAGE_KEY);
      var parsed = raw ? JSON.parse(raw) : null;
      if (Array.isArray(parsed)) {
        values = parsed.filter(function (item) {
          return typeof item === "string" && item;
        });
      }
    } catch (err) {
      values = [];
    }
    memoryHidden = new Set(values);
    return memoryHidden;
  }

  function saveHidden() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(Array.from(loadHidden())));
    } catch (err) {
      /* приватный режим: список остаётся только в памяти страницы */
    }
  }

  function num(value) {
    var n = parseFloat(value);
    return isNaN(n) ? 0 : n;
  }

  function strNum(value) {
    if (value === "" || value === undefined || value === null) return null;
    var n = parseFloat(value);
    return isNaN(n) ? null : n;
  }

  function modeOf() {
    var sel = form.querySelector('[name="mode"]:checked');
    return sel ? sel.value : "my";
  }

  function inPool(row, mode) {
    if (mode === "all") return true;
    if (mode === "free") return row.dataset.free === "1";
    return !!row.dataset.board && row.dataset.personal !== "";
  }

  function priceOf(row, feeOn) {
    return num(feeOn ? row.dataset.priceFee : row.dataset.price);
  }

  function fmtPct(value) {
    return value.toFixed(1).replace(/\.0+$/, "").replace(/(\.\d)0$/, "$1");
  }

  // Переключатель комиссии: витринные лучший шлюз/цена/разбивка и список
  // прочих шлюзов переключаются между каталожными и эффективными значениями,
  // которые сервер положил в data-атрибуты строки.
  function syncFeeCells(row, feeOn) {
    var bestCell = row.querySelector(".offer-best");
    if (bestCell) bestCell.textContent = feeOn ? row.dataset.bestLabelFee : row.dataset.bestLabel;
    var priceCell = row.querySelector(".offer-price-value");
    if (priceCell) priceCell.textContent = feeOn ? row.dataset.priceLabelFee : row.dataset.priceLabel;
    var breakdownCell = row.querySelector(".offer-breakdown");
    if (breakdownCell) breakdownCell.textContent = feeOn ? row.dataset.breakdownFee : row.dataset.breakdown;
    var displayBest = feeOn ? row.dataset.bestFee : row.dataset.best;
    row.querySelectorAll("li[data-provider]").forEach(function (li) {
      li.hidden = li.dataset.provider === displayBest;
    });
    var saving = row.querySelector(".offer-saving");
    var boardPrice = strNum(row.dataset.boardPrice);
    if (saving && boardPrice !== null && boardPrice > 0) {
      var pct = (boardPrice - priceOf(row, feeOn)) / boardPrice * 100;
      if (pct > 0.05) saving.textContent = "(на " + fmtPct(pct) + "% дешевле доски)";
      else if (pct < -0.05) saving.textContent = "(на " + fmtPct(-pct) + "% дороже доски)";
      else saving.textContent = "";
    }
  }

  function byTitle(a, b) {
    var ta = a.dataset.title || "";
    var tb = b.dataset.title || "";
    return ta < tb ? -1 : (ta > tb ? 1 : 0);
  }

  // Избранное главной доски подсвечивается и здесь (ревью): строки, чья
  // модель доски в локальном избранном, получают класс is-favorite —
  // тот же, что у строк доски в mirror.js.
  function syncFavoriteRows() {
    var favs = new Set();
    try {
      var api = window.BenchmarkPrefs;
      if (api && typeof api.getFavorites === "function") {
        favs = new Set(api.getFavorites());
      }
    } catch (err) { /* хранилище недоступно — без подсветки */ }
    rows.forEach(function (row) {
      row.classList.toggle(
        "is-favorite", !!row.dataset.board && favs.has(row.dataset.board));
    });
  }

  // Порядок строк обязан совпадать с серверной сортировкой offers_page()
  // при том же состоянии (ключ, направление) — парные тесты обеих поверхностей.
  function compareRows(a, b, key, dir, feeOn) {
    var pa = priceOf(a, feeOn);
    var pb = priceOf(b, feeOn);
    var rev = dir === "desc";
    if (key === "personal") {
      var xa = strNum(a.dataset.personal);
      var xb = strNum(b.dataset.personal);
      if (xa === null && xb !== null) return 1;
      if (xb === null && xa !== null) return -1;
      if (xa !== null && xb !== null && xa !== xb) return rev ? xb - xa : xa - xb;
      var byNameP = byTitle(a, b);
      if (byNameP !== 0) return byNameP;
      if (pa !== pb) return pa - pb;
    } else if (key === "paid") {
      var da = strNum(a.dataset.paid);
      var db = strNum(b.dataset.paid);
      if (da === null && db !== null) return 1;
      if (db === null && da !== null) return -1;
      if (da !== null && db !== null && da !== db) return db - da;
      var byNameD = byTitle(a, b);
      if (byNameD !== 0) return byNameD;
      if (pa !== pb) return pa - pb;
    } else if (key === "discount") {
      var ka = num(a.dataset.discount);
      var kb = num(b.dataset.discount);
      if (ka !== kb) return rev ? kb - ka : ka - kb;
      if (pa !== pb) return pa - pb;
    } else if (key === "name") {
      var byName = byTitle(a, b);
      if (byName !== 0) return rev ? -byName : byName;
      if (pa !== pb) return pa - pb;
    } else if (pa !== pb) {
      return rev ? pb - pa : pa - pb;
    }
    return byTitle(a, b);
  }

  // Стрелки и aria-sort в заголовках колонок — по текущему состоянию.
  function syncSortHeaders() {
    root.querySelectorAll("th[data-sort-col]").forEach(function (th) {
      var active = th.dataset.sortCol === sortKey;
      if (active) th.setAttribute("aria-sort", sortDir === "asc" ? "ascending" : "descending");
      else th.removeAttribute("aria-sort");
      var arrow = th.querySelector(".sort-arrow");
      if (active) {
        if (!arrow) {
          arrow = document.createElement("span");
          arrow.className = "sort-arrow";
          arrow.setAttribute("aria-hidden", "true");
          var link = th.querySelector("a.sort-link") || th;
          link.appendChild(arrow);
        }
        arrow.textContent = sortDir === "asc" ? "\u25b2" : "\u25bc";
      } else if (arrow) {
        arrow.remove();
      }
    });
  }

  function syncHideButtons() {
    var hiddenSet = loadHidden();
    rows.forEach(function (row) {
      var btn = row.querySelector("[data-hide-offer]");
      if (!btn) return;
      var isHidden = hiddenSet.has(row.dataset.groupKey);
      btn.classList.toggle("is-hidden-model", isHidden);
      btn.setAttribute("aria-label", isHidden ? "Вернуть модель" : "Скрыть модель");
      btn.dataset.tip = isHidden ? "Вернуть модель" : "Скрыть модель";
    });
  }

  function getProviders() {
    return Array.prototype.slice
      .call(form.querySelectorAll('[name="provider"]:checked'))
      .map(function (input) { return input.value; });
  }

  function setProviders(values) {
    var wanted = new Set(values);
    form.querySelectorAll('[name="provider"]').forEach(function (input) {
      input.checked = wanted.has(input.value);
    });
  }

  function providerLabel(key) {
    var input = form.querySelector('[name="provider"][value="' + key + '"]');
    var label = input ? input.closest(".offers-chip") : null;
    var text = label ? label.querySelector(".offers-chip-label") : null;
    return text ? text.textContent : key;
  }

  // Счётчики режимов и шлюзов приходят с сервера для всех трёх пулов:
  // в живой консоли строки двух других режимов не отрендерены.
  function syncCounts(mode) {
    var pool = facets[mode];
    if (!pool) {
      pool = { total: 0, providers: {} };
      rows.forEach(function (row) {
        if (!inPool(row, mode)) return;
        pool.total += 1;
        row.dataset.providers.split(" ").forEach(function (key) {
          if (key) pool.providers[key] = (pool.providers[key] || 0) + 1;
        });
      });
    }
    form.querySelectorAll("[data-mode-count]").forEach(function (el) {
      var v = facets[el.dataset.modeCount];
      if (v) el.textContent = String(v.total);
    });
    form.querySelectorAll("[data-provider-count]").forEach(function (el) {
      el.textContent = String(pool.providers[el.dataset.providerCount] || 0);
    });
  }

  // Параметры адреса из текущего состояния формы; omitKey снимает один
  // фильтр, "__reset__" оставляет только режим и сортировку.
  function stateParams(omitKey, omitValue) {
    if (omitKey === "__reset__") {
      return [["mode", modeOf()], ["sort", sortKey], ["dir", sortDir]];
    }
    var pairs = [["mode", modeOf()], ["sort", sortKey], ["dir", sortDir]];
    var qRaw = qInput ? qInput.value : "";
    if (qRaw.trim() && omitKey !== "q") pairs.push(["q", qRaw]);
    getProviders().forEach(function (key) {
      if (!(omitKey === "provider" && key === omitValue)) pairs.push(["provider", key]);
    });
    if (offersInput && offersInput.checked && omitKey !== "offers") pairs.push(["offers", "1"]);
    if (feeInput && feeInput.checked && omitKey !== "fee") pairs.push(["fee", "1"]);
    return pairs;
  }

  function urlFor(pairs) {
    return window.location.pathname + "?" + new URLSearchParams(pairs).toString() +
      window.location.hash;
  }

  function syncUrl() {
    try {
      window.history.replaceState(null, "", urlFor(stateParams()));
    } catch (err) { /* file:// без истории — фильтры продолжают работать */ }
  }

  function chipSpecs() {
    var specs = [];
    var qRaw = qInput ? qInput.value : "";
    if (qRaw.trim()) specs.push({ key: "q", value: "", label: "Поиск: «" + qRaw + "»" });
    getProviders().forEach(function (key) {
      specs.push({ key: "provider", value: key, label: providerLabel(key) });
    });
    if (offersInput && offersInput.checked) {
      specs.push({ key: "offers", value: "", label: "Только предложения" });
    }
    if (feeInput && feeInput.checked) {
      specs.push({ key: "fee", value: "", label: "Цена с комиссией" });
    }
    return specs;
  }

  function renderActiveChips() {
    if (!activeBox) return;
    activeBox.textContent = "";
    var label = document.createElement("span");
    label.className = "offers-refine-label";
    label.textContent = "Выбрано";
    activeBox.appendChild(label);
    var specs = chipSpecs();
    specs.forEach(function (spec) {
      var link = document.createElement("a");
      link.className = "offers-active-chip";
      link.href = urlFor(stateParams(spec.key, spec.value));
      link.setAttribute("data-offers-remove", spec.key);
      if (spec.value) link.setAttribute("data-offers-value", spec.value);
      var text = document.createElement("span");
      text.className = "offers-active-chip-text";
      text.textContent = spec.label;
      var cross = document.createElement("span");
      cross.className = "offers-chip-x";
      cross.setAttribute("aria-hidden", "true");
      cross.textContent = "\u00d7";
      link.appendChild(text);
      link.appendChild(cross);
      activeBox.appendChild(link);
    });
    var reset = document.createElement("a");
    reset.className = "offers-reset";
    reset.href = urlFor(stateParams("__reset__", ""));
    reset.setAttribute("data-offers-reset", "");
    reset.textContent = "Сбросить фильтры";
    activeBox.appendChild(reset);
    activeBox.hidden = specs.length === 0;
  }

  function scheduleApply() {
    if (debounceTimer !== null) window.clearTimeout(debounceTimer);
    debounceTimer = window.setTimeout(function () {
      debounceTimer = null;
      apply();
    }, 150);
  }

  function apply() {
    var mode = modeOf();
    // В живой консоли режимы, кроме отрендеренного, требуют новых строк:
    // отдаём управление серверной GET-форме.
    if (mode !== form.dataset.offersMode && form.dataset.offersFull !== "1") {
      form.submit();
      return;
    }
    var feeOn = feeInput ? feeInput.checked : false;
    var q = (qInput ? qInput.value : "").trim().toLowerCase();
    var providers = getProviders();
    var offersOnly = offersInput ? offersInput.checked : false;
    var hiddenSet = loadHidden();
    var showHidden = showHiddenInput ? showHiddenInput.checked : false;

    syncCounts(mode);
    rows.forEach(function (row) { syncFeeCells(row, feeOn); });
    syncFavoriteRows();

    var sorted = rows.slice().sort(function (a, b) {
      return compareRows(a, b, sortKey, sortDir, feeOn);
    });
    sorted.forEach(function (row) { tbody.appendChild(row); });
    syncSortHeaders();

    var poolTotal = 0;
    var shown = 0;
    rows.forEach(function (row) {
      var inPoolNow = inPool(row, mode);
      if (inPoolNow) poolTotal += 1;
      var ok = inPoolNow;
      if (q && row.dataset.name.indexOf(q) === -1) ok = false;
      if (providers.length) {
        var rowProviders = row.dataset.providers.split(" ");
        if (!providers.some(function (p) { return rowProviders.indexOf(p) !== -1; })) ok = false;
      }
      if (offersOnly && row.dataset.offer !== "1") ok = false;
      if (!showHidden && hiddenSet.has(row.dataset.groupKey)) ok = false;
      row.hidden = !ok;
      if (ok) shown += 1;
    });
    if (count) count.textContent = "Показано " + shown + " из " + poolTotal;
    if (tableWrap) tableWrap.hidden = shown === 0;
    if (emptyState) emptyState.hidden = shown !== 0;
    if (hiddenLine) hiddenLine.hidden = hiddenSet.size === 0;
    if (hiddenCountEl) hiddenCountEl.textContent = String(hiddenSet.size);
    syncHideButtons();
    renderActiveChips();
    syncUrl();
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    apply();
  });
  form.addEventListener("change", apply);
  form.addEventListener("input", function (event) {
    if (event.target && event.target.name === "q") scheduleApply();
    else apply();
  });
  if (qInput) qInput.addEventListener("search", apply);

  root.addEventListener("click", function (event) {
    var sortLink = event.target.closest("th[data-sort-col] a.sort-link");
    if (sortLink && form.dataset.offersFull === "1") {
      event.preventDefault();
      var col = sortLink.closest("th").dataset.sortCol;
      if (col === sortKey) sortDir = sortDir === "asc" ? "desc" : "asc";
      else {
        sortKey = col;
        sortDir = SORT_DIR_DEFAULTS[col] || "asc";
      }
      apply();
      return;
    }
    var activeChip = event.target.closest("[data-offers-remove]");
    if (activeChip) {
      event.preventDefault();
      var key = activeChip.dataset.offersRemove;
      var value = activeChip.dataset.offersValue || "";
      if (key === "q" && qInput) qInput.value = "";
      else if (key === "provider") {
        var input = form.querySelector('[name="provider"][value="' + value + '"]');
        if (input) input.checked = false;
      } else if (key === "offers" && offersInput) offersInput.checked = false;
      else if (key === "fee" && feeInput) feeInput.checked = false;
      apply();
      return;
    }
    if (event.target.closest("[data-offers-reset]")) {
      event.preventDefault();
      if (qInput) qInput.value = "";
      setProviders([]);
      if (offersInput) offersInput.checked = false;
      if (feeInput) feeInput.checked = false;
      apply();
      return;
    }
    var btn = event.target.closest("[data-hide-offer]");
    if (!btn) return;
    event.preventDefault();
    var hideKey = btn.dataset.hideOffer;
    var hiddenSet = loadHidden();
    if (hiddenSet.has(hideKey)) hiddenSet.delete(hideKey);
    else hiddenSet.add(hideKey);
    saveHidden();
    apply();
  });

  if (showHiddenInput) showHiddenInput.addEventListener("change", apply);

  if (window.BenchmarkPrefs && typeof BenchmarkPrefs.onChange === "function") {
    BenchmarkPrefs.onChange(function () { syncFavoriteRows(); });
  }

  apply();
})();
