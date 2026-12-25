// Клиентские фильтры страницы «Предложения» в статическом слепке
// и локальный список скрытых моделей этой страницы.
// В живой консоли фильтры серверные (GET-параметры) — здесь скрипт выходит.
//
// Скрытые модели хранятся под отдельным ключом хранилища, а не в общем
// списке главной доски (BenchmarkPrefs): там список чистится от id, которых
// нет в рейтинге главной, а ключи групп предложений — нормализованные имена
// каталогов шлюзов, не slug реестра. Сброс пересборкой слепка не грозит:
// значение живёт в браузере посетителя, как и настройки главной.
(function () {
  "use strict";
  if (!document.body.hasAttribute("data-mirror-root")) return;
  var root = document.getElementById("offers-root");
  var form = document.getElementById("offers-form");
  var tbody = root ? root.querySelector("#offers-table tbody") : null;
  if (!root || !form || !tbody) return;

  var rows = Array.prototype.slice.call(root.querySelectorAll(".offer-row"));
  var count = document.getElementById("offers-count");
  var hiddenLine = document.getElementById("offers-hidden-line");
  var hiddenCountEl = document.getElementById("offers-hidden-count");
  var showHiddenInput = document.getElementById("offers-show-hidden");
  var feeInput = form.querySelector('[name="fee"]');
  var SORT_DEFAULTS = { my: "personal", free: "paid", all: "price" };
  var SORT_DIR_DEFAULTS = { personal: "desc", price: "asc", name: "asc", discount: "desc", paid: "desc" };
  var SORT_LEGACY = { personal: ["personal", "desc"], price: ["price", "asc"],
    "price-desc": ["price", "desc"], discount: ["discount", "desc"],
    paid: ["paid", "desc"], name: ["name", "asc"] };
  var sortKey = null;
  var sortDir = "desc";
  // Начальная сортировка слепка: из ?sort=&dir= адреса, иначе дефолт
  // начального режима (как на живой консоли). Сортировка по клику на
  // заголовке колонки, как на доске.
  (function initSort() {
    var startMode = "my";
    try {
      var startFromUrl = new URLSearchParams(window.location.search).get("mode");
      if (startFromUrl === "free" || startFromUrl === "all") startMode = startFromUrl;
    } catch (err) { /* дефолтный режим */ }
    sortKey = SORT_DEFAULTS[startMode] || "personal";
    sortDir = SORT_DIR_DEFAULTS[sortKey] || "desc";
    try {
      var params = new URLSearchParams(window.location.search);
      var raw = params.get("sort") || "";
      if (SORT_LEGACY[raw]) {
        sortKey = SORT_LEGACY[raw][0];
        sortDir = SORT_LEGACY[raw][1];
      }
      var rawDir = params.get("dir") || "";
      if (rawDir === "asc" || rawDir === "desc") sortDir = rawDir;
    } catch (err) { /* остаёмся на дефолте */ }
  })();
  // Дефолт слепка — режим «Мои модели» (как в живой консоли); экспорт отдаёт
  // все строки режима «Все каталоги», поэтому начальный режим выставляет JS.
  // Явный ?mode=free|all в адресе слепка уважается.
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

  function apply() {
    var mode = modeOf();
    var feeOn = feeInput ? feeInput.checked : false;
    var q = (form.querySelector('[name="q"]').value || "").trim().toLowerCase();
    var provider = form.querySelector('[name="provider"]').value;
    var offersOnly = form.querySelector('[name="offers"]').checked;
    var hiddenSet = loadHidden();
    var showHidden = showHiddenInput ? showHiddenInput.checked : false;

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
      if (provider && row.dataset.providers.split(" ").indexOf(provider) === -1) ok = false;
      if (offersOnly && row.dataset.offer !== "1") ok = false;
      if (!showHidden && hiddenSet.has(row.dataset.groupKey)) ok = false;
      row.hidden = !ok;
      if (ok) shown += 1;
    });
    if (count) count.textContent = "Показано " + shown + " из " + poolTotal;
    if (hiddenLine) hiddenLine.hidden = hiddenSet.size === 0;
    if (hiddenCountEl) hiddenCountEl.textContent = String(hiddenSet.size);
    syncHideButtons();
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    apply();
  });
  form.addEventListener("input", apply);
  form.addEventListener("change", apply);

  root.addEventListener("click", function (event) {
    var sortLink = event.target.closest("th[data-sort-col] a.sort-link");
    if (sortLink) {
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
    var btn = event.target.closest("[data-hide-offer]");
    if (!btn) return;
    event.preventDefault();
    var key = btn.dataset.hideOffer;
    var hiddenSet = loadHidden();
    if (hiddenSet.has(key)) hiddenSet.delete(key);
    else hiddenSet.add(key);
    saveHidden();
    apply();
  });

  if (showHiddenInput) showHiddenInput.addEventListener("change", apply);

  if (window.BenchmarkPrefs && typeof BenchmarkPrefs.onChange === "function") {
    BenchmarkPrefs.onChange(function () { syncFavoriteRows(); });
  }

  apply();
})();
