/* finish.js — взаимодействия «Фотофиниша» (раунд 2): липкая лента
 * фотофиниша с подсказками и двусторонней подсветкой, контрольная
 * модель, линейка весов в профиле, компактная сортировка.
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

  /* ── Лента фотофиниша ─────────────────────────────────────────────── */

  function initStrip(page, card) {
    var figure = page.querySelector("[data-strip-figure]");
    if (!figure) return;
    var strip = figure.querySelector(".finish-strip");
    var tip = figure.querySelector("[data-strip-tip]");
    var info = figure.querySelector("[data-strip-info]");
    var status = figure.querySelector("[data-strip-status]");
    var select = figure.querySelector("[data-strip-select]");
    var cursor = figure.querySelector("[data-strip-cursor]");
    var sentinel = figure.previousElementSibling;
    var INFO_REST = "Наведите на метку или выберите модель";

    var marks = new Map();
    strip.querySelectorAll("i[data-finish-id]").forEach(function (el) {
      marks.set(el.dataset.finishId, el);
    });
    var rows = new Map();
    card.querySelectorAll("tr[data-model-id]").forEach(function (tr) {
      rows.set(tr.dataset.modelId, tr);
    });
    var leaderId = null;
    marks.forEach(function (el, id) {
      if (el.dataset.leader && leaderId === null) leaderId = id;
    });

    var activeId = null;
    var pinnedId = null;

    function tipLines(el) {
      var sub = "Итоговый балл: " + el.dataset.score + " из 100";
      if (el.dataset.leader) sub += " · Лидер";
      if (el.dataset.frozen === "1") sub += " · Ушла из AA, последнее значение";
      return { title: pad2(el.dataset.place) + " · " + el.dataset.name, sub: sub };
    }

    function showTip(el) {
      if (!tip) return;
      var lines = tipLines(el);
      tip.textContent = "";
      var strong = document.createElement("strong");
      strong.textContent = lines.title;
      tip.appendChild(strong);
      tip.appendChild(document.createElement("br"));
      tip.appendChild(document.createTextNode(lines.sub));
      tip.hidden = false;
      var fr = figure.getBoundingClientRect();
      var mr = el.getBoundingClientRect();
      var tw = tip.offsetWidth;
      var th = tip.offsetHeight;
      var x = mr.left + mr.width / 2 - fr.left;
      var y = mr.top - fr.top;
      var left = Math.max(8, Math.min(x - tw / 2, fr.width - tw - 8));
      var top = y - th - 10;
      if (top < 8) top = y + mr.height + 10;
      tip.style.left = left + "px";
      tip.style.top = top + "px";
      if (info) info.textContent = lines.title + " — " + lines.sub;
    }

    function hideTip() {
      if (tip) tip.hidden = true;
    }

    function setActive(id, announce) {
      if (figure.classList.contains("compact")) id = null;
      if (activeId !== null) {
        if (marks.has(activeId)) marks.get(activeId).classList.remove("is-active");
        if (rows.has(activeId)) rows.get(activeId).classList.remove("is-strip-active");
      }
      activeId = id;
      if (id !== null && marks.has(id)) {
        var el = marks.get(id);
        el.classList.add("is-active");
        if (rows.has(id)) rows.get(id).classList.add("is-strip-active");
        if (cursor) {
          cursor.hidden = false;
          cursor.style.left = el.style.getPropertyValue("--x");
        }
        showTip(el);
        if (announce && status) {
          var lines = tipLines(el);
          status.textContent = lines.title + ". " + lines.sub;
        }
      } else {
        if (cursor) cursor.hidden = true;
        hideTip();
        if (info && !pinnedId) info.textContent = INFO_REST;
      }
    }

    function clearToPinned() {
      setActive(pinnedId, false);
    }

    function resolveId(target) {
      var mark = target.closest ? target.closest("i[data-finish-id]") : null;
      if (mark) return mark.dataset.finishId;
      var tr = target.closest ? target.closest("tr[data-model-id]") : null;
      return tr ? tr.dataset.modelId : null;
    }

    page.addEventListener("pointerover", function (ev) {
      var id = resolveId(ev.target);
      if (id) setActive(id, false);
    });
    page.addEventListener("pointerout", function (ev) {
      if (!activeId) return;
      var id = resolveId(ev.target);
      if (id !== activeId) return;
      var to = ev.relatedTarget;
      if (to && resolveId(to) === activeId) return;
      clearToPinned();
    });
    page.addEventListener("focusin", function (ev) {
      var id = resolveId(ev.target);
      if (id) setActive(id, false);
    });
    page.addEventListener("focusout", function (ev) {
      if (!activeId) return;
      var id = resolveId(ev.target);
      if (id !== activeId) return;
      var to = ev.relatedTarget;
      if (to && resolveId(to) === activeId) return;
      clearToPinned();
    });

    /* Касание/клик по метке: закрепление (повторное — снятие). */
    var downPos = null;
    strip.addEventListener("pointerdown", function (ev) {
      downPos = { x: ev.clientX, y: ev.clientY };
    });
    strip.addEventListener("pointerup", function (ev) {
      if (!downPos) return;
      var moved = Math.abs(ev.clientX - downPos.x) + Math.abs(ev.clientY - downPos.y);
      downPos = null;
      if (moved > 8) return;
      var mark = ev.target.closest ? ev.target.closest("i[data-finish-id]") : null;
      if (!mark) return;
      var id = mark.dataset.finishId;
      pinnedId = pinnedId === id ? null : id;
      if (select) select.value = pinnedId || "";
      setActive(pinnedId, true);
    });

    if (select) {
      select.addEventListener("change", function () {
        pinnedId = select.value || null;
        setActive(pinnedId, true);
        if (!pinnedId && info) info.textContent = INFO_REST;
      });
      select.addEventListener("focus", function () {
        if (!activeId && leaderId) setActive(leaderId, false);
      });
      select.addEventListener("focusout", function () {
        if (!pinnedId) clearToPinned();
      });
    }

    page.addEventListener("keydown", function (ev) {
      if (ev.key !== "Escape") return;
      var t = ev.target;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA")) return;
      if (pinnedId || activeId) {
        pinnedId = null;
        if (select) select.value = "";
        setActive(null, false);
        if (info) info.textContent = INFO_REST;
      }
    });

    /* Липкое состояние: полоса закреплена под шапкой сайта. */
    var header = document.querySelector(".site-header");
    var mqWide = window.matchMedia("(min-width: 1024px)");
    function updateStuck() {
      if (!mqWide.matches || !sentinel) {
        figure.classList.remove("is-stuck");
        return;
      }
      var top = header ? header.offsetHeight : 0;
      figure.style.setProperty("--finish-sticky-top", top + "px");
      var stuck = sentinel.getBoundingClientRect().bottom < top;
      figure.classList.toggle("is-stuck", stuck);
    }
    window.addEventListener("scroll", updateStuck, { passive: true });
    window.addEventListener("resize", updateStuck);
    if (mqWide.addEventListener) mqWide.addEventListener("change", updateStuck);
    updateStuck();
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
        if (tr) {
          var lbl = tr.querySelector(".compare-ref-label");
          if (lbl) lbl.hidden = !on;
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
      var fig = document.querySelector("[data-strip-figure]");
      if (fig) fig.classList.add("compact");
    }
    var card = document.querySelector(".rating-card");
    if (card) {
      var page = document.querySelector(".page") || card;
      initStrip(page, card);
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
