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
    var q = (form.querySelector('[name="q"]').value || "").trim().toLowerCase();
    var provider = form.querySelector('[name="provider"]').value;
    var freeOnly = form.querySelector('[name="free"]').checked;
    var offersOnly = form.querySelector('[name="offers"]').checked;
    var sort = form.querySelector('[name="sort"]').value;
    var hiddenSet = loadHidden();
    var showHidden = showHiddenInput ? showHiddenInput.checked : false;

    var sorted = rows.slice().sort(function (a, b) {
      if (sort === "discount") {
        var byDiscount = num(b.dataset.discount) - num(a.dataset.discount);
        if (byDiscount !== 0) return byDiscount;
      }
      return num(a.dataset.price) - num(b.dataset.price);
    });
    sorted.forEach(function (row) { tbody.appendChild(row); });

    var shown = 0;
    rows.forEach(function (row) {
      var ok = true;
      if (q && row.dataset.name.indexOf(q) === -1) ok = false;
      if (provider && row.dataset.providers.split(" ").indexOf(provider) === -1) ok = false;
      if (freeOnly && row.dataset.free !== "1") ok = false;
      if (offersOnly && row.dataset.offer !== "1") ok = false;
      if (!showHidden && hiddenSet.has(row.dataset.groupKey)) ok = false;
      row.hidden = !ok;
      if (ok) shown += 1;
    });
    if (count) count.textContent = "Показано " + shown + " из " + rows.length;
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

  apply();
})();
