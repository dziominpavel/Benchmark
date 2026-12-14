/* finish.js — взаимодействия главной доски: диаграммы AA-стиля
 * с двусторонней подсветкой, контрольная модель, линейка весов
 * в профиле, компактная сортировка.
 * Единый файл для консоли и зеркала: делегирование событий.
 * Строки доски не пересобираются (live-search тогглит hidden, mirror
 * переставляет узлы), поэтому состояние живёт в замыканиях.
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

  function pad2(n) {
    return ("0" + n).slice(-2);
  }

  /* ── Диаграммы главной доски (AA-стиль) ─────────────────────────── */

  function initCharts(page, card) {
    var marks = new Map();
    page.querySelectorAll("[data-finish-id]").forEach(function (el) {
      var id = el.dataset.finishId;
      if (!marks.has(id)) marks.set(id, []);
      marks.get(id).push(el);
    });
    var rows = new Map();
    card.querySelectorAll("tr[data-model-id]").forEach(function (tr) {
      rows.set(tr.dataset.modelId, tr);
    });
    var activeId = null;

    /* Всплывающая карточка точки scatter: имя, балл, цена, лаборатория */
    var scatterFig = page.querySelector("[data-scatter-figure]");
    var tip = scatterFig ? scatterFig.querySelector("[data-scatter-tip]") : null;
    var scatterSvg = scatterFig ? scatterFig.querySelector(".aa-scatter-svg") : null;
    var tipLink = null;
    var tipTimer = null;

    function tipRow(label, value) {
      var row = document.createElement("div");
      row.className = "aa-tip-row";
      var s = document.createElement("span");
      s.textContent = label;
      var b = document.createElement("b");
      b.textContent = value;
      row.append(s, b);
      return row;
    }

    function showTip(link) {
      if (!tip || !scatterSvg || !link || !link.dataset.name) return;
      if (tipTimer) { clearTimeout(tipTimer); tipTimer = null; }
      tipLink = link;
      tip.textContent = "";
      var name = document.createElement("div");
      name.className = "aa-tip-name";
      name.textContent = link.dataset.name;
      tip.appendChild(name);
      var labRow = document.createElement("div");
      labRow.className = "aa-tip-row";
      var labSpan = document.createElement("span");
      labSpan.className = "aa-tip-lab";
      labSpan.appendChild(document.createElement("i"));
      labSpan.appendChild(document.createTextNode(link.dataset.labLabel || "Прочие"));
      labRow.appendChild(labSpan);
      tip.appendChild(labRow);
      tip.appendChild(tipRow("Итоговый балл", link.dataset.score || ""));
      tip.appendChild(tipRow("Цена за 1M токенов", link.dataset.price || ""));
      if (link.dataset.frozen === "1") {
        var frozen = document.createElement("div");
        frozen.className = "aa-tip-frozen";
        frozen.textContent = "Ушла из AA";
        tip.appendChild(frozen);
      }
      var circle = link.querySelector(".scatter-dot");
      if (!circle) return;
      var sr = scatterSvg.getBoundingClientRect();
      var fr = scatterFig.getBoundingClientRect();
      var cx = parseFloat(circle.getAttribute("cx")) || 0;
      var cy = parseFloat(circle.getAttribute("cy")) || 0;
      var x = sr.left - fr.left + (cx / 1000) * sr.width;
      var y = sr.top - fr.top + (cy / 600) * sr.height;
      var half = 105;
      x = Math.min(Math.max(x, half), Math.max(half, fr.width - half));
      tip.style.left = x + "px";
      tip.style.top = y + "px";
      tip.style.setProperty("--lab", "var(--lab-" + (link.dataset.lab || "other") + ")");
      tip.classList.toggle("is-below", (cy / 600) * sr.height < 110);
      tip.hidden = false;
      void tip.offsetHeight; /* reflow: переход стартует без зависимости от rAF */
      tip.classList.add("is-visible");
    }

    function hideTip() {
      tipLink = null;
      if (!tip || tip.hidden) return;
      tip.classList.remove("is-visible");
      if (tipTimer) clearTimeout(tipTimer);
      tipTimer = setTimeout(function () { tip.hidden = true; tipTimer = null; }, 180);
    }

    if (scatterFig && tip) {
      scatterFig.addEventListener("pointerover", function (ev) {
        var link = ev.target.closest ? ev.target.closest("[data-finish-id]") : null;
        if (link && link.dataset.name) showTip(link);
      });
      scatterFig.addEventListener("pointerout", function (ev) {
        var link = ev.target.closest ? ev.target.closest("[data-finish-id]") : null;
        if (!link || link !== tipLink) return;
        var to = ev.relatedTarget;
        if (to && link.contains(to)) return;
        hideTip();
      });
      scatterFig.addEventListener("focusin", function (ev) {
        var link = ev.target.closest ? ev.target.closest("[data-finish-id]") : null;
        if (link && link.dataset.name) showTip(link);
      });
      scatterFig.addEventListener("focusout", function () { hideTip(); });
      window.addEventListener("resize", hideTip);
    }

    function setActive(id) {
      if (activeId !== null) {
        (marks.get(activeId) || []).forEach(function (el) {
          el.classList.remove("is-active");
        });
        if (rows.has(activeId)) rows.get(activeId).classList.remove("is-strip-active");
      }
      activeId = id;
      if (tipLink && (!id || tipLink.dataset.finishId !== id)) hideTip();
      if (id !== null) {
        (marks.get(id) || []).forEach(function (el) {
          el.classList.add("is-active");
        });
        if (rows.has(id)) rows.get(id).classList.add("is-strip-active");
      }
    }

    function resolveId(target) {
      if (!target || !target.closest) return null;
      var mark = target.closest("[data-finish-id]");
      if (mark) return mark.dataset.finishId;
      var tr = target.closest("tr[data-model-id]");
      return tr ? tr.dataset.modelId : null;
    }

    page.addEventListener("pointerover", function (ev) {
      var id = resolveId(ev.target);
      if (id) setActive(id);
    });
    page.addEventListener("pointerout", function (ev) {
      if (!activeId) return;
      var id = resolveId(ev.target);
      if (id !== activeId) return;
      var to = ev.relatedTarget;
      if (to && resolveId(to) === activeId) return;
      setActive(null);
    });
    page.addEventListener("focusin", function (ev) {
      var id = resolveId(ev.target);
      if (id) setActive(id);
    });
    page.addEventListener("focusout", function (ev) {
      if (!activeId) return;
      if (resolveId(ev.target) !== activeId) return;
      setActive(null);
    });
    page.addEventListener("keydown", function (ev) {
      if (ev.key !== "Escape") return;
      var t = ev.target;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA")) return;
      if (activeId) setActive(null);
    });

    /* Переключатель метрики столбчатой диаграммы */
    var figure = page.querySelector("[data-charts-figure]");
    if (figure) {
      var buttons = figure.querySelectorAll("[data-chart-metric]");
      var sets = figure.querySelectorAll("[data-chart-set]");
      buttons.forEach(function (btn) {
        btn.addEventListener("click", function () {
          var key = btn.dataset.chartMetric;
          buttons.forEach(function (b) {
            var on = b === btn;
            b.classList.toggle("is-active", on);
            b.setAttribute("aria-pressed", on ? "true" : "false");
          });
          sets.forEach(function (set) {
            set.hidden = set.dataset.chartSet !== key;
          });
          if (activeId) {
            var inBars = figure.querySelector(
              '[data-chart-set="' + key + '"] [data-finish-id="' + activeId + '"]'
            );
            var inScatter = document.querySelector(
              '[data-scatter-figure] [data-finish-id="' + activeId + '"]'
            );
            if (!inBars && !inScatter) setActive(null);
          }
        });
      });
    }
  }

  /* ── Контрольная модель ───────────────────────────────────────────── */

  function initCompare(card) {
    var referenceId = null;
    var lastRefBtn = null;
    var bar = card.querySelector("[data-compare-bar]");
    var barName = bar ? bar.querySelector("[data-compare-name]") : null;
    var status = card.querySelector("[data-compare-status]");

    function applyGaps(refRow, refNums) {
      card.querySelectorAll("tr[data-model-id]").forEach(function (row) {
        KEYS.forEach(function (key) {
          var gap = row.querySelector('[data-gap="' + key + '"]');
          if (!gap) return;
          if (!refRow) {
            gap.textContent = "";
            gap.className = "compare-gap";
            return;
          }
          if (row === refRow) {
            gap.textContent = key === "personal" ? "Эталон" : "";
            gap.className = "compare-gap";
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
        var tr = btn.closest("tr[data-model-id]");
        if (on) {
          refRow = tr;
          lastRefBtn = btn;
        }
      });
      var refName = "";
      if (bar) {
        if (refRow) {
          bar.hidden = false;
          var link = refRow.querySelector(".edit-link");
          refName = link ? link.textContent.trim() : id;
          if (barName) {
            barName.textContent = refName + (refRow.dataset.frozen === "1" ? " · ушла из AA" : "");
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
      if (status) status.textContent = refRow ? "Эталон — " + refName : "Сравнение выключено";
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
        var target = lastRefBtn && lastRefBtn.offsetParent !== null ? lastRefBtn : null;
        if (!target) target = document.querySelector("[data-live-input], input[name='q']");
        if (target) target.focus();
      }
    });

    if (bar) setReference(null);
    return setReference;
  }

  /* ── Линейка весов в профиле ──────────────────────────────────────── */

  /* Общий hover/focus-синк по ключу; maps — массив Map ключ→элемент. */
  function bindHoverSync(listenRoot, maps, keyOf, onChange) {
    var activeKey = null;
    function setActive(key) {
      if (key === activeKey) return;
      if (activeKey !== null) {
        maps.forEach(function (m) {
          if (m.has(activeKey)) m.get(activeKey).classList.remove("is-active");
        });
      }
      activeKey = key;
      if (key !== null) {
        maps.forEach(function (m) {
          if (m.has(key)) m.get(key).classList.add("is-active");
        });
      }
      if (onChange) onChange(key);
    }
    listenRoot.addEventListener("pointerover", function (ev) {
      var k = keyOf(ev.target);
      if (k) setActive(k);
    });
    listenRoot.addEventListener("pointerout", function (ev) {
      var k = keyOf(ev.target);
      if (k && k === activeKey) setActive(null);
    });
    listenRoot.addEventListener("focusin", function (ev) {
      var k = keyOf(ev.target);
      if (k) setActive(k);
    });
    listenRoot.addEventListener("focusout", function (ev) {
      var k = keyOf(ev.target);
      if (k && k === activeKey) setActive(null);
    });
    return setActive;
  }

  function bindWeights(root) {
    var segs = new Map();
    var items = new Map();
    root.querySelectorAll("i[data-bench-key]").forEach(function (el) {
      segs.set(el.dataset.benchKey, el);
    });
    root.querySelectorAll("li[data-bench-key]").forEach(function (el) {
      items.set(el.dataset.benchKey, el);
    });
    if (!segs.size) return;
    var caption = root.querySelector("[data-weights-active]");
    var pinnedKey = null;

    function captionText(key) {
      var el = items.get(key) || segs.get(key);
      if (!el) return "";
      return pad2(el.dataset.num) + " · " + el.dataset.name + " · вес " + el.dataset.weight;
    }

    var setActive = bindHoverSync(root, [segs, items], function (target) {
      var el = target.closest ? target.closest("[data-bench-key]") : null;
      return el ? el.dataset.benchKey : null;
    }, function (key) {
      if (!caption) return;
      caption.textContent = key ? captionText(key) : (pinnedKey ? captionText(pinnedKey) : "");
    });

    root.addEventListener("click", function (ev) {
      var seg = ev.target.closest ? ev.target.closest("i[data-bench-key]") : null;
      if (!seg) return;
      var key = seg.dataset.benchKey;
      pinnedKey = pinnedKey === key ? null : key;
      setActive(pinnedKey);
    });
  }

  /* ── Компактная сортировка (узкий экран, только консоль) ──────────── */

  function initSortCompact(card) {
    // В зеркале сортировкой владеет mirror.js (состояние в замыкании,
    // replaceState без перезагрузки); reload-handler — только консоль.
    if (document.body.hasAttribute("data-mirror-root")) return;
    var select = card.querySelector("[data-sort-select]");
    var dirBtn = card.querySelector("[data-sort-dir]");
    if (!select) return;
    var dirState = select.value.split(":")[1] === "asc" ? "asc" : "desc";

    function syncDirBtn() {
      if (!dirBtn) return;
      dirBtn.textContent = dirState === "asc" ? "▲" : "▼";
      dirBtn.setAttribute(
        "aria-label",
        dirState === "asc"
          ? "Сейчас по возрастанию. Сортировать по убыванию"
          : "Сейчас по убыванию. Сортировать по возрастанию"
      );
    }
    function go() {
      var params = new URLSearchParams(location.search);
      params.set("sort", select.value);
      params.set("dir", dirState);
      params.delete("page"); // смена сортировки — на первую страницу
      location.search = params.toString();
    }
    select.addEventListener("change", function () {
      dirState = select.value.split(":")[1] === "asc" ? "asc" : "desc";
      syncDirBtn();
      go();
    });
    if (dirBtn) {
      dirBtn.addEventListener("click", function () {
        dirState = dirState === "asc" ? "desc" : "asc";
        syncDirBtn();
        go();
      });
    }
    syncDirBtn();

    // Скрытый thead (≤1023) не должен оставаться в порядке Tab.
    var theadLinks = card.querySelectorAll("thead a.sort-link");
    var mqNarrow = window.matchMedia("(max-width: 1023px)");
    function syncThead() {
      theadLinks.forEach(function (a) {
        if (mqNarrow.matches) a.setAttribute("tabindex", "-1");
        else a.removeAttribute("tabindex");
      });
    }
    if (mqNarrow.addEventListener) mqNarrow.addEventListener("change", syncThead);
    syncThead();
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
      initCharts(page, card);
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
