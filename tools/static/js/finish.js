/* finish.js — взаимодействия «Фотофиниша»: лента на главной, контрольная
 * модель, линейка весов в профиле. Единый файл для консоли и зеркала:
 * делегирование событий, без дублирования сортировщиков.
 * Строки доски не пересобираются (live-search тогглит hidden, mirror
 * переставляет узлы), поэтому состояние сравнения живёт в замыкании.
 */
(function () {
  "use strict";

  var KEYS = ["personal", "coding", "knowledge", "general"];

  function fmtGap(diff) {
    if (diff === 0) return "0.0";
    var a = Math.abs(diff);
    if (a < 0.1) return (diff > 0 ? "+" : "−") + "<0.1";
    return (diff > 0 ? "+" : "−") + a.toFixed(1);
  }

  function numOf(row, key) {
    var raw = row.dataset[key];
    if (raw === "" || raw === undefined) return null;
    var v = Number(raw);
    return Number.isFinite(v) ? v : null;
  }

  /* ── Лента фотофиниша ─────────────────────────────────────────────── */

  /* Общий hover/focus-синк элемента строки с подсвеченным элементом по ключу. */
  function bindHoverSync(listenRoot, items, keyOf) {
    var activeId = null;
    function setActive(id) {
      if (id === activeId) return;
      if (activeId !== null && items.has(activeId)) {
        items.get(activeId).classList.remove("is-active");
      }
      activeId = id;
      if (id !== null && items.has(id)) {
        items.get(id).classList.add("is-active");
      }
    }
    listenRoot.addEventListener("pointerover", function (ev) {
      var k = keyOf(ev.target);
      if (k) setActive(k);
    });
    listenRoot.addEventListener("pointerout", function (ev) {
      var k = keyOf(ev.target);
      if (k && k === activeId) setActive(null);
    });
    listenRoot.addEventListener("focusin", function (ev) {
      var k = keyOf(ev.target);
      if (k) setActive(k);
    });
    listenRoot.addEventListener("focusout", function (ev) {
      var k = keyOf(ev.target);
      if (k && k === activeId) setActive(null);
    });
  }

  function bindFinishStrip(stripRoot, listenRoot) {
    var strip = stripRoot.querySelector(".finish-strip");
    if (!strip) return;
    var marks = new Map();
    strip.querySelectorAll("i[data-finish-id]").forEach(function (el) {
      marks.set(el.dataset.finishId, el);
    });
    bindHoverSync(listenRoot, marks, function (target) {
      var tr = target.closest("tr[data-model-id]");
      return tr ? tr.dataset.modelId : null;
    });
  }

  /* ── Контрольная модель ───────────────────────────────────────────── */

  function initCompare(card) {
    var referenceId = null;
    var bar = card.querySelector("[data-compare-bar]");
    var barName = bar ? bar.querySelector("[data-compare-name]") : null;

    function applyGaps(refRow, refNums) {
      card.querySelectorAll("tr[data-model-id]").forEach(function (row) {
        KEYS.forEach(function (key) {
          var gap = row.querySelector('[data-gap="' + key + '"]');
          if (!gap) return;
          if (!refRow) {
            gap.textContent = "";
            return;
          }
          if (row === refRow) {
            gap.textContent = key === "personal" ? "Эталон" : "";
            return;
          }
          var mine = numOf(row, key);
          var ref = refNums[key];
          var txt = mine === null || ref === null ? "—" : fmtGap(mine - ref);
          gap.textContent = txt;
          gap.className = "compare-gap" + (txt.startsWith("+") ? " pos" : txt.startsWith("−") ? " neg" : "");
        });
        row.classList.toggle("is-reference", refRow !== null && row === refRow);
      });
    }

    function setReference(id) {
      referenceId = id;
      var refRow = null;
      card.querySelectorAll("[data-compare]").forEach(function (btn) {
        var on = btn.dataset.compare === id;
        btn.setAttribute("aria-pressed", on ? "true" : "false");
        if (on) {
          refRow = btn.closest("tr[data-model-id]");
        }
      });
      if (bar) {
        if (refRow) {
          bar.hidden = false;
          if (barName) {
            var link = refRow.querySelector(".edit-link");
            barName.textContent = link ? link.textContent.trim() : id;
          }
        } else {
          bar.hidden = true;
        }
      }
      var refNums = {};
      if (refRow) {
        KEYS.forEach(function (key) {
          refNums[key] = numOf(refRow, key);
        });
      }
      applyGaps(refRow, refNums);
      card.classList.toggle("has-reference", !!refRow);
    }

    card.addEventListener("click", function (ev) {
      var btn = ev.target.closest("[data-compare]");
      if (btn) {
        var id = btn.dataset.compare;
        setReference(referenceId === id ? null : id);
        return;
      }
      if (ev.target.closest("[data-compare-clear]")) {
        setReference(null);
      }
    });

    if (bar) setReference(null);
    return setReference;
  }

  /* ── Линейка весов в профиле ──────────────────────────────────────── */

  function bindWeights(root) {
    var segs = new Map();
    root.querySelectorAll("i[data-bench-key]").forEach(function (el) {
      segs.set(el.dataset.benchKey, el);
    });
    if (!segs.size) return;
    bindHoverSync(root, segs, function (target) {
      var el = target.closest("[data-bench-key]");
      return el ? el.dataset.benchKey : null;
    });
  }

  /* ── Компактная сортировка (узкий экран) ─────────────────────────── */

  function initSortCompact(card) {
    // В зеркале сортировкой владеет mirror.js (состояние в замыкании,
    // replaceState без перезагрузки); reload-handler — только консоль.
    if (document.body.hasAttribute("data-mirror-root")) return;
    var select = card.querySelector("[data-sort-select]");
    var dirBtn = card.querySelector("[data-sort-dir]");
    if (!select) return;
    function go() {
      var parts = select.value.split(":");
      var params = new URLSearchParams(location.search);
      params.set("sort", parts[0]);
      params.set("dir", parts[1] || "desc");
      location.search = params.toString();
    }
    select.addEventListener("change", go);
    if (dirBtn) {
      dirBtn.addEventListener("click", function () {
        var parts = select.value.split(":");
        select.value = parts[0] + ":" + (parts[1] === "asc" ? "desc" : "asc");
        go();
      });
    }
  }

  function init() {
    document.documentElement.classList.add("finish-ready");
    // Начальное состояние поиска (?q= из адреса) — герой свёрнут сразу,
    // не дожидаясь первого ввода (консоль не зовёт apply() на старте).
    var hero = document.querySelector(".finish-hero");
    var qInput = document.querySelector('input[name="q"]');
    if (hero && qInput && qInput.value.trim()) {
      hero.classList.add("compact");
    }
    var card = document.querySelector(".rating-card");
    if (card) {
      var page = document.querySelector(".page") || card;
      bindFinishStrip(page, card);
      initCompare(card);
      initSortCompact(card);
    }
    var profile = document.getElementById("external-rating");
    if (profile) bindWeights(profile);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
