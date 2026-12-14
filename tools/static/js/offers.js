// Клиентские фильтры страницы «Предложения» в статическом слепке.
// В живой консоли фильтры серверные (GET-параметры) — здесь скрипт выходит.
(function () {
  "use strict";
  if (!document.body.hasAttribute("data-mirror-root")) return;
  var root = document.getElementById("offers-root");
  var form = document.getElementById("offers-form");
  var tbody = root ? root.querySelector("#offers-table tbody") : null;
  if (!root || !form || !tbody) return;

  var rows = Array.prototype.slice.call(root.querySelectorAll(".offer-row"));
  var count = document.getElementById("offers-count");

  function num(value) {
    var n = parseFloat(value);
    return isNaN(n) ? 0 : n;
  }

  function apply() {
    var q = (form.querySelector('[name="q"]').value || "").trim().toLowerCase();
    var provider = form.querySelector('[name="provider"]').value;
    var freeOnly = form.querySelector('[name="free"]').checked;
    var offersOnly = form.querySelector('[name="offers"]').checked;
    var sort = form.querySelector('[name="sort"]').value;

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
      row.hidden = !ok;
      if (ok) shown += 1;
    });
    if (count) count.textContent = "Показано " + shown + " из " + rows.length;
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    apply();
  });
  form.addEventListener("input", apply);
  form.addEventListener("change", apply);
})();
