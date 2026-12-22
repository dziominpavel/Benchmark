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

  var SITE = window.BenchmarkSite || null;

  function pad2(n) {
    return SITE ? SITE.pad2(n) : ("0" + n).slice(-2);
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

    function tipNote(cls, text) {
      var note = document.createElement("div");
      note.className = cls;
      note.textContent = text;
      return note;
    }

    function showTip(link) {
      if (!tip || !scatterSvg || !link || !link.dataset.name) return;
      if (tipTimer) { clearTimeout(tipTimer); tipTimer = null; }
      tipLink = link;
      /* Прямоугольники читаем до построения карточки: одна синхронная
       * отрисовка на входе, а не после записей в DOM. */
      var circle = link.querySelector(".scatter-dot");
      if (!circle) return;
      var cr = circle.getBoundingClientRect();
      var fr = scatterFig.getBoundingClientRect();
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
      if (link.dataset.price && link.dataset.price !== "N/A")
        tip.appendChild(tipRow("Цена за 1M токенов", link.dataset.price));
      if (link.dataset.taskCost) {
        tip.appendChild(tipRow("Цена за задачу", link.dataset.taskCost));
        if (link.dataset.taskTokens) {
          tip.appendChild(tipNote("aa-tip-task",
            "Токены на задачу: " + link.dataset.taskTokens));
        }
        if (link.dataset.taskEffortMismatch === "1") {
          tip.appendChild(tipNote("aa-tip-task",
            "effort оценки задачи AA: " + (link.dataset.taskEffort || "") +
            " (у балла: " + (link.dataset.taskEffortUsed || "") + ")"));
        }
      }
      if (link.dataset.frontier === "1") {
        tip.appendChild(tipNote("aa-tip-frontier", "Pareto-фронт"));
      }
      if (link.dataset.frozen === "1") {
        tip.appendChild(tipNote("aa-tip-frozen", "Больше не оценивается"));
      }
      if (link.classList.contains("is-favorite-point")) {
        tip.appendChild(tipNote("aa-tip-favorite", "В избранном"));
      }
      /* Экранные координаты круга: формула не зависит от масштаба диаграммы. */
      var x = cr.left + cr.width / 2 - fr.left;
      var y = cr.top + cr.height / 2 - fr.top;
      var half = 105;
      x = Math.min(Math.max(x, half), Math.max(half, fr.width - half));
      tip.style.left = x + "px";
      tip.style.top = y + "px";
      tip.style.setProperty("--lab", "var(--lab-" + (link.dataset.lab || "other") + ")");
      tip.classList.toggle("is-below", y < 110);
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

    /* ── Навигация scatter: зум и панорама перепроецированием ───────────
     * Серверный SVG — начальная картинка и fallback без JS. Здесь живёт
     * только видимый диапазон; render() пересчитывает координаты точек,
     * квадранта, медиан, фронта и тиков, поэтому размеры шрифтов и точек
     * не масштабируются вместе с данными. Домены, медианы и геометрия
     * плато читаются из data-атрибутов SVG — единого источника в сервере. */
    if (scatterFig && scatterSvg && scatterSvg.dataset.xLo !== undefined &&
      scatterSvg.dataset.w !== undefined) {
      var SVG_NS = "http://www.w3.org/2000/svg";
      var SC_W = parseFloat(scatterSvg.dataset.w);
      var SC_H = parseFloat(scatterSvg.dataset.h);
      var SC_LEFT = parseFloat(scatterSvg.dataset.left);
      var SC_RIGHT = parseFloat(scatterSvg.dataset.right);
      var SC_TOP = parseFloat(scatterSvg.dataset.top);
      var SC_BOTTOM = parseFloat(scatterSvg.dataset.bottom);
      var SC_PLOT_W = SC_W - SC_LEFT - SC_RIGHT;
      var SC_PLOT_H = SC_H - SC_TOP - SC_BOTTOM;
      var MAX_ZOOM = 16;

      function copyView(v) { return { x0: v.x0, x1: v.x1, y0: v.y0, y1: v.y1 }; }
      /* Вид и медианы одной оси из data-атрибутов SVG: префикс "" — blended,
       * "task" — цена за задачу. Исходный вид — серверные домены под данные;
       * full — лишь пределы отдаления (lim шире исходного). */
      function axisView(prefix) {
        var d = scatterSvg.dataset;
        var homeXLo = parseFloat(prefix ? d[prefix + "XLo"] : d.xLo);
        var homeXHi = parseFloat(prefix ? d[prefix + "XHi"] : d.xHi);
        return {
          home: { x0: homeXLo, x1: homeXHi, y0: 0, y1: parseFloat(d.yMax) },
          full: {
            x0: parseFloat(d[prefix + "LimXLo"] !== undefined ? d[prefix + "LimXLo"] : homeXLo),
            x1: parseFloat(d[prefix + "LimXHi"] !== undefined ? d[prefix + "LimXHi"] : homeXHi),
            y0: 0,
            y1: parseFloat(d.limYMax !== undefined ? d.limYMax : d.yMax),
          },
          medX: Math.log10(parseFloat(prefix ? d[prefix + "MedPrice"] : d.medPrice)),
          medY: parseFloat(prefix ? d[prefix + "MedScore"] : d.medScore),
        };
      }
      var initialAxis = axisView("");
      var homeView = initialAxis.home;
      var fullView = initialAxis.full;
      var medX = initialAxis.medX;
      var medY = initialAxis.medY;
      var view = copyView(homeView);

      var bgLayer = scatterSvg.querySelector(".scatter-bg");
      var quadEl = bgLayer ? bgLayer.querySelector(".scatter-quadrant") : null;
      var medV = bgLayer ? bgLayer.querySelector(".scatter-median-v") : null;
      var medH = bgLayer ? bgLayer.querySelector(".scatter-median-h") : null;
      var gridLayer = scatterSvg.querySelector(".scatter-grid-layer");
      var tickLayer = scatterSvg.querySelector(".scatter-ticks-layer") || gridLayer;
      var paretoEl = scatterSvg.querySelector(".scatter-pareto");

      var scatterPts = [];
      scatterSvg.querySelectorAll("[data-finish-id]").forEach(function (link) {
        var circle = link.querySelector(".scatter-dot");
        var price = numOf(link, "priceValue");
        var score = numOf(link, "scoreValue");
        var taskValue = numOf(link, "taskCostValue");
        /* Точки — объединение двух независимых выборок: модель без
         * blended-цены, но с ценой задачи, видна только на task-оси. */
        if (!circle || score === null ||
            !((price !== null && price > 0) ||
              (taskValue !== null && taskValue > 0))) return;
        var hasPer1m = price !== null && price > 0;
        scatterPts.push({
          link: link, circle: circle, price: price,
          id: link.dataset.finishId, prefsHidden: false,
          baseR: parseFloat(circle.getAttribute("r")) || 7,
          logPrice: hasPer1m ? Math.log10(price) : null, score: score, off: undefined,
          taskValue: taskValue,
          logTask: taskValue !== null && taskValue > 0 ? Math.log10(taskValue) : null,
          logActive: hasPer1m ? Math.log10(price) : null,
          axisHidden: !hasPer1m,
          frontier: link.dataset.frontier === "1",
        });
      });
      var frontierPts = scatterPts.filter(function (p) { return p.frontier; })
        .sort(function (a, b) { return a.price - b.price; });

      function clampNum(v, lo, hi) { return Math.min(hi, Math.max(lo, v)); }
      /* Коэффициенты проекции пересчитываются один раз в render(). */
      var kx = 0, ky = 0;
      function xOf(logPrice) {
        return SC_LEFT + kx * (logPrice - view.x0);
      }
      function yOf(score) {
        return SC_TOP + ky * (view.y1 - score);
      }
      function isZoomed() { /* вид отличается от исходного в любую сторону */
        return view.x0 > homeView.x0 + 1e-9 || view.x1 < homeView.x1 - 1e-9 ||
          view.x0 < homeView.x0 - 1e-9 || view.x1 > homeView.x1 + 1e-9 ||
          view.y0 > homeView.y0 + 1e-9 || view.y1 < homeView.y1 - 1e-9 ||
          view.y0 < homeView.y0 - 1e-9 || view.y1 > homeView.y1 + 1e-9;
      }
      function fmtPrice(v) { /* общее правило — BenchmarkSite.fmtPrice (site.js) */
        return SITE
          ? SITE.fmtPrice(v)
          : "$" + (v === 0 ? "0.00" : v < 0.01 ? v.toFixed(3) : v.toFixed(2));
      }
      function niceStep(span, target) {
        var raw = span / target;
        var mag = Math.pow(10, Math.floor(Math.log10(raw)));
        var norm = raw / mag;
        var mults = [1, 2, 5, 10];
        var m = 10;
        for (var i = 0; i < mults.length; i++) {
          if (mults[i] >= norm) { m = mults[i]; break; }
        }
        return m * mag;
      }
      function xTickValues() {
        var lo = Math.pow(10, view.x0), hi = Math.pow(10, view.x1);
        var mults = (view.x1 - view.x0) > 2.2 ? [1] : [1, 2, 5];
        var out = [];
        for (var k = Math.floor(view.x0) - 1; k <= Math.ceil(view.x1) + 1; k++) {
          for (var i = 0; i < mults.length; i++) {
            var v = mults[i] * Math.pow(10, k);
            if (v >= lo && v <= hi) out.push(v);
          }
        }
        while (out.length > 7) {
          var kept = [];
          for (var j = 0; j < out.length; j++) {
            if (j % 2 === 0 || j === out.length - 1) kept.push(out[j]);
          }
          if (kept.length === out.length) break;
          out = kept;
        }
        return out;
      }
      function svgEl(tag, attrs, text) {
        var el = document.createElementNS(SVG_NS, tag);
        for (var key in attrs) el.setAttribute(key, attrs[key]);
        if (text !== null && text !== undefined) el.textContent = text;
        return el;
      }
      /* Узлы сетки и подписей переиспользуются между кадрами: серверные
       * узлы усыновляются в пулы, лишние прячутся, новые создаются только
       * при росте числа тиков. */
      var gridPool = [], tickPool = [];
      if (gridLayer && tickLayer && tickLayer !== gridLayer) {
        gridPool = Array.prototype.slice.call(gridLayer.children);
        tickPool = Array.prototype.slice.call(tickLayer.children);
      } else if (gridLayer) {
        while (gridLayer.firstChild) gridLayer.removeChild(gridLayer.firstChild);
      }
      function poolNode(pool, layer, tag, cls, idx) {
        var el = pool[idx];
        if (!el) {
          el = svgEl(tag, { "class": cls });
          pool[idx] = el;
          layer.appendChild(el);
        }
        if (el.style.display === "none") el.style.display = "";
        return el;
      }
      function poolHide(pool, from) {
        for (var i = from; i < pool.length; i++) pool[i].style.display = "none";
      }
      function renderGrid() {
        if (!gridLayer) return;
        var li = 0, ti = 0;
        var step = niceStep(view.y1 - view.y0, 6);
        var start = Math.ceil(view.y0 / step) * step;
        for (var v = start; v <= view.y1 + 1e-9; v += step) {
          var y = yOf(v);
          var label = step >= 1 ? String(Math.round(v)) : String(Math.round(v * 10) / 10);
          var line = poolNode(gridPool, gridLayer, "line", "scatter-grid", li++);
          line.setAttribute("x1", SC_LEFT);
          line.setAttribute("y1", y.toFixed(1));
          line.setAttribute("x2", SC_LEFT + SC_PLOT_W);
          line.setAttribute("y2", y.toFixed(1));
          var t = poolNode(tickPool, tickLayer, "text", "scatter-tick", ti++);
          t.setAttribute("x", (SC_LEFT - 10).toFixed(1));
          t.setAttribute("y", (y + 4).toFixed(1));
          t.setAttribute("text-anchor", "end");
          if (t.textContent !== label) t.textContent = label;
        }
        poolHide(gridPool, li);
        xTickValues().forEach(function (val) {
          var lx = clampNum(xOf(Math.log10(val)), SC_LEFT + 24, SC_W - 24);
          var xt = poolNode(tickPool, tickLayer, "text", "scatter-tick", ti++);
          xt.setAttribute("x", lx.toFixed(1));
          xt.setAttribute("y", (SC_H - SC_BOTTOM + 24).toFixed(1));
          xt.setAttribute("text-anchor", "middle");
          var xLabel = fmtPrice(val);
          if (xt.textContent !== xLabel) xt.textContent = xLabel;
        });
        poolHide(tickPool, ti);
      }

      var resetBtn = scatterFig.querySelector("[data-scatter-reset]");
      /* Прямоугольник SVG кэшируется на кадр: обработчики жестов читают
       * его между кадрами без собственных синхронных отрисовок. */
      var svgRect = null;
      function getSvgRect() {
        if (!svgRect) svgRect = scatterSvg.getBoundingClientRect();
        return svgRect;
      }
      window.addEventListener("resize", function () { svgRect = null; });
      window.addEventListener("scroll", function () { svgRect = null; }, { capture: true, passive: true });

      function placeMedian(el, at, vertical) {
        if (!el) return;
        if (vertical) {
          el.setAttribute("x1", at.toFixed(1));
          el.setAttribute("x2", at.toFixed(1));
          el.setAttribute("y1", SC_TOP.toFixed(1));
          el.setAttribute("y2", (SC_TOP + SC_PLOT_H).toFixed(1));
          el.style.display = (at < SC_LEFT || at > SC_LEFT + SC_PLOT_W) ? "none" : "";
        } else {
          el.setAttribute("y1", at.toFixed(1));
          el.setAttribute("y2", at.toFixed(1));
          el.setAttribute("x1", SC_LEFT.toFixed(1));
          el.setAttribute("x2", (SC_LEFT + SC_PLOT_W).toFixed(1));
          el.style.display = (at < SC_TOP || at > SC_TOP + SC_PLOT_H) ? "none" : "";
        }
      }
      function render() {
        kx = SC_PLOT_W / (view.x1 - view.x0);
        ky = SC_PLOT_H / (view.y1 - view.y0);
        svgRect = scatterSvg.getBoundingClientRect();
        if (isFinite(medX)) {
          var mx = xOf(medX), my = yOf(medY);
          if (quadEl) {
            quadEl.setAttribute("width", clampNum(mx - SC_LEFT, 0, SC_PLOT_W).toFixed(1));
            quadEl.setAttribute("height", clampNum(my - SC_TOP, 0, SC_PLOT_H).toFixed(1));
          }
          placeMedian(medV, mx, true);
          placeMedian(medH, my, false);
        }
        if (paretoEl && frontierPts.length >= 2) {
          paretoEl.setAttribute("points", frontierPts.map(function (p) {
            return xOf(p.logActive).toFixed(1) + "," + yOf(p.score).toFixed(1);
          }).join(" "));
        }
        scatterPts.forEach(function (p) {
          /* logActive null — точка другой оси: координат в активном
           * режиме у неё нет, она просто скрыта. */
          var cx = p.logActive === null ? -9999 : xOf(p.logActive);
          var cy = yOf(p.score);
          p.circle.setAttribute("cx", cx.toFixed(1));
          p.circle.setAttribute("cy", cy.toFixed(1));
          var off = cx < SC_LEFT || cx > SC_LEFT + SC_PLOT_W ||
            cy < SC_TOP || cy > SC_TOP + SC_PLOT_H;
          var hiddenByPrefsOrAxis = p.prefsHidden || p.axisHidden;
          var effectiveOff = off || hiddenByPrefsOrAxis;
          if (hiddenByPrefsOrAxis) {
            if (p.link.style.display !== "none") p.link.style.display = "none";
          } else if (p.link.style.display === "none") {
            p.link.style.display = "";
          }
          if (effectiveOff !== p.off) {
            p.off = effectiveOff;
            if (effectiveOff) {
              p.link.setAttribute("tabindex", "-1");
              p.circle.style.pointerEvents = "none";
            } else {
              p.link.removeAttribute("tabindex");
              p.circle.style.pointerEvents = "";
            }
          }
        });
        renderGrid();
        if (resetBtn) resetBtn.hidden = !isZoomed();
        scatterSvg.style.touchAction = (isZoomed() || activePointers.size > 0) ? "none" : "";
      }
      /* Ось X по настройке посетителя: blended (серверный вид для всех) или
       * цена задачи AA. Выборки осей независимы: blended-ось — модели
       * с ценой $/1M > 0, task-ось — модели с ценой задачи > 0, каждая
       * по своему значению, без требования другой цены. Домены и медианы
       * обеих метрик сервер кладёт в data-атрибуты; фронт пересчитывается
       * тем же running-max алгоритмом с группировкой по равной цене.
       * Скрытые настройками модели (prefsHidden) состав выборки не меняют. */
      var captionEl = scatterFig.querySelector("[data-scatter-caption]");
      var captionPer1m = captionEl ? captionEl.textContent : null;
      var axisTitleEl = scatterSvg.querySelectorAll(".scatter-axis-title")[0] || null;
      var currentAxis = "per1m";
      function computeFrontierIds(pts, valueOf) {
        var sorted = pts.slice().sort(function (a, b) {
          var va = valueOf(a), vb = valueOf(b);
          if (va !== vb) return va - vb;
          if (a.score !== b.score) return b.score - a.score;
          return String(a.id) < String(b.id) ? -1 : 1;
        });
        var ids = new Set();
        var runMax = null;
        var i = 0;
        while (i < sorted.length) {
          var j = i;
          while (j < sorted.length && valueOf(sorted[j]) === valueOf(sorted[i])) j++;
          var best = null;
          for (var k = i; k < j; k++) {
            if (best === null || sorted[k].score > best) best = sorted[k].score;
          }
          if (runMax === null || best > runMax) {
            for (var g = i; g < j; g++) {
              if (sorted[g].score === best) ids.add(sorted[g].id);
            }
            runMax = best;
          }
          i = j;
        }
        return ids;
      }
      function switchAxis(axis) {
        if (axis !== "task" && axis !== "per1m") return false;
        var isTask = axis === "task";
        if (isTask && scatterSvg.dataset.taskXLo === undefined) return false;
        var visible = scatterPts.filter(function (p) {
          return isTask
            ? (p.taskValue !== null && p.taskValue > 0)
            : (p.price !== null && p.price > 0);
        });
        if (isTask && visible.length < 2) return false;
        var valueOf = isTask
          ? function (p) { return p.taskValue; }
          : function (p) { return p.price; };
        var frontierIds = computeFrontierIds(visible, valueOf);
        frontierPts = visible.filter(function (p) { return frontierIds.has(p.id); })
          .sort(function (a, b) { return valueOf(a) - valueOf(b); });
        scatterPts.forEach(function (p) {
          p.frontier = frontierIds.has(p.id);
          if (p.frontier) p.link.dataset.frontier = "1";
          else delete p.link.dataset.frontier;
          p.axisHidden = isTask
            ? !(p.taskValue !== null && p.taskValue > 0)
            : !(p.price !== null && p.price > 0);
          p.logActive = isTask ? p.logTask : p.logPrice;
        });
        var axisCfg = axisView(isTask ? "task" : "");
        homeView = axisCfg.home;
        fullView = axisCfg.full;
        medX = axisCfg.medX;
        medY = axisCfg.medY;
        view = copyView(homeView);
        currentAxis = axis;
        if (axisTitleEl) {
          var title = isTask
            ? scatterSvg.dataset.axisTitleTask
            : scatterSvg.dataset.axisTitlePer1m;
          if (title) axisTitleEl.textContent = title;
        }
        if (captionEl) {
          captionEl.textContent = isTask
            ? "Итоговый балл vs цена за задачу · " + visible.length +
              " моделей с ценой за задачу"
            : captionPer1m;
        }
        if (paretoEl && frontierPts.length < 2)
          paretoEl.setAttribute("points", "");
        hideTip();
        render();
        return true;
      }
      var scatterPrefsApi = window.BenchmarkPrefs || null;
      if (scatterPrefsApi && typeof scatterPrefsApi.getDisplay === "function") {
        try {
          var initialDisplay = scatterPrefsApi.getDisplay();
          if (initialDisplay && initialDisplay.scatter_axis === "task")
            switchAxis("task");
        } catch (err) { /* битое хранилище: остаётся серверная ось */ }
      }
      if (scatterPrefsApi && typeof scatterPrefsApi.onChange === "function") {
        scatterPrefsApi.onChange(function (detail) {
          var axis = detail && detail.display ? detail.display.scatter_axis : null;
          if (axis && axis !== currentAxis) switchAxis(axis);
        });
      }

      var rafId = null;
      function scheduleRender() {
        if (rafId !== null) return;
        rafId = requestAnimationFrame(function () { rafId = null; render(); });
      }

      function clampIntoFull(v) {
        if (v.x0 < fullView.x0) { v.x1 += fullView.x0 - v.x0; v.x0 = fullView.x0; }
        if (v.x1 > fullView.x1) { v.x0 -= v.x1 - fullView.x1; v.x1 = fullView.x1; }
        if (v.y0 < fullView.y0) { v.y1 += fullView.y0 - v.y0; v.y0 = fullView.y0; }
        if (v.y1 > fullView.y1) { v.y0 -= v.y1 - fullView.y1; v.y1 = fullView.y1; }
        return v;
      }
      function applyView(next) {
        clampIntoFull(next);
        var changed = Math.abs(next.x0 - view.x0) > 1e-12 ||
          Math.abs(next.x1 - view.x1) > 1e-12 ||
          Math.abs(next.y0 - view.y0) > 1e-12 ||
          Math.abs(next.y1 - view.y1) > 1e-12;
        if (changed) {
          view = next;
          hideTip(); /* смена вида прячет карточку — единственный владелец инварианта */
        }
        return changed;
      }
      /* factor > 1 — приближение. Якорь (ax — log10 цены, ay — балл) остаётся на месте. */
      function zoomAt(ax, ay, factor) {
        var sx = view.x1 - view.x0, sy = view.y1 - view.y0;
        var fx = (ax - view.x0) / sx, fy = (ay - view.y0) / sy;
        var nsx = clampNum(sx / factor, (fullView.x1 - fullView.x0) / MAX_ZOOM, fullView.x1 - fullView.x0);
        var nsy = clampNum(sy / factor, (fullView.y1 - fullView.y0) / MAX_ZOOM, fullView.y1 - fullView.y0);
        var changed = applyView({
          x0: ax - fx * nsx, x1: ax + (1 - fx) * nsx,
          y0: ay - fy * nsy, y1: ay + (1 - fy) * nsy,
        });
        if (changed) scheduleRender();
        return changed;
      }
      function screenToData(clientX, clientY) {
        var r = getSvgRect();
        var vx = clampNum((clientX - r.left) / r.width * SC_W, SC_LEFT, SC_LEFT + SC_PLOT_W);
        var vy = clampNum((clientY - r.top) / r.height * SC_H, SC_TOP, SC_TOP + SC_PLOT_H);
        return {
          x: view.x0 + (vx - SC_LEFT) / SC_PLOT_W * (view.x1 - view.x0),
          y: view.y0 + (1 - (vy - SC_TOP) / SC_PLOT_H) * (view.y1 - view.y0),
        };
      }
      function centerData() {
        return { x: (view.x0 + view.x1) / 2, y: (view.y0 + view.y1) / 2 };
      }

      /* Родной drag ссылки и выделение текста на SVG перехватывают жест
       * раньше порога панорамы: запрещающий курсор и «не тянется».
       * Глушим оба на уровне события; мышь/перо — ещё и на pointerdown. */
      scatterSvg.addEventListener("dragstart", function (ev) { ev.preventDefault(); });
      scatterSvg.addEventListener("selectstart", function (ev) { ev.preventDefault(); });

      /* Зум колесом — только с модификатором: без Ctrl (Cmd на macOS)
       * колесо листает страницу, как над любым другим местом. С
       * модификатором жест принадлежит диаграмме целиком, включая
       * пределы масштаба. */
      scatterSvg.addEventListener("wheel", function (ev) {
        if (!ev.ctrlKey && !ev.metaKey) return;
        var d = ev.deltaY;
        if (!d) return;
        ev.preventDefault();
        if (ev.deltaMode === 1) d *= 16;
        else if (ev.deltaMode === 2) d *= scatterFig.clientHeight || SC_H;
        var a = screenToData(ev.clientX, ev.clientY);
        zoomAt(a.x, a.y, Math.exp(-d * 0.002));
      }, { passive: false });

      scatterSvg.addEventListener("dblclick", function (ev) {
        var a = screenToData(ev.clientX, ev.clientY);
        if (zoomAt(a.x, a.y, 1.6)) ev.preventDefault();
      });

      var controlsEl = scatterFig.querySelector("[data-scatter-controls]");
      if (controlsEl) controlsEl.hidden = false;
      var hintEl = scatterFig.querySelector("[data-scatter-hint]");
      if (hintEl) hintEl.hidden = false;
      var btnIn = scatterFig.querySelector("[data-scatter-zoom-in]");
      var btnOut = scatterFig.querySelector("[data-scatter-zoom-out]");
      if (btnIn) btnIn.addEventListener("click", function () {
        var c = centerData();
        zoomAt(c.x, c.y, 1.5);
      });
      if (btnOut) btnOut.addEventListener("click", function () {
        var c = centerData();
        zoomAt(c.x, c.y, 1 / 1.5);
      });
      if (resetBtn) resetBtn.addEventListener("click", function () {
        if (applyView(copyView(homeView))) scheduleRender();
      });

      /* Панорама и щипок указателями. До порога 4px жест — обычный клик по
       * точке; после панорамы клик подавляется, чтобы перетаскивание не
       * открывало страницу модели. touch-action динамический: в полном
       * виде палец скроллит страницу, жест захватывается в зуме и щипке. */
      var activePointers = new Map();
      var dragState = null;
      var pinchState = null;
      var suppressClick = false;

      function pinchGeom() {
        var arr = Array.from(activePointers.values());
        return {
          dist: Math.hypot(arr[0].x - arr[1].x, arr[0].y - arr[1].y),
          midX: (arr[0].x + arr[1].x) / 2, midY: (arr[0].y + arr[1].y) / 2,
        };
      }
      function panByScreen(dx, dy) {
        var r = getSvgRect();
        if (!r.width || !r.height) return false;
        var dLog = (dx / r.width * SC_W) / SC_PLOT_W * (view.x1 - view.x0);
        var dScore = (dy / r.height * SC_H) / SC_PLOT_H * (view.y1 - view.y0);
        return applyView({
          x0: view.x0 - dLog, x1: view.x1 - dLog,
          y0: view.y0 + dScore, y1: view.y1 + dScore,
        });
      }
      function endGesture() {
        if (dragState && dragState.pan) suppressClick = true;
        dragState = null;
        pinchState = null;
        scatterFig.classList.remove("is-panning");
        scatterSvg.style.touchAction = isZoomed() ? "none" : "";
      }

      scatterSvg.addEventListener("pointerdown", function (ev) {
        if (ev.pointerType === "mouse" || ev.pointerType === "pen") ev.preventDefault();
        suppressClick = false;
        activePointers.set(ev.pointerId, { x: ev.clientX, y: ev.clientY });
        if (activePointers.size === 2) {
          pinchState = { dist: pinchGeom().dist };
          dragState = null;
          scatterFig.classList.remove("is-panning");
          scatterSvg.style.touchAction = "none";
          hideTip();
        } else if (activePointers.size === 1) {
          dragState = {
            startX: ev.clientX, startY: ev.clientY,
            lastX: ev.clientX, lastY: ev.clientY, pan: false,
          };
        }
      });
      scatterSvg.addEventListener("pointermove", function (ev) {
        if (!activePointers.has(ev.pointerId)) return;
        activePointers.set(ev.pointerId, { x: ev.clientX, y: ev.clientY });
        if (activePointers.size === 2 && pinchState) {
          var g = pinchGeom();
          if (pinchState.dist > 0 && g.dist > 0) {
            var a = screenToData(g.midX, g.midY);
            zoomAt(a.x, a.y, g.dist / pinchState.dist);
          }
          pinchState = { dist: g.dist };
          return;
        }
        if (dragState && activePointers.size === 1) {
          var dx = ev.clientX - dragState.lastX;
          var dy = ev.clientY - dragState.lastY;
          if (!dragState.pan) {
            if (Math.hypot(ev.clientX - dragState.startX, ev.clientY - dragState.startY) < 4) {
              dragState.lastX = ev.clientX;
              dragState.lastY = ev.clientY;
              return;
            }
            dragState.pan = true;
            scatterFig.classList.add("is-panning");
            hideTip();
            try { scatterSvg.setPointerCapture(ev.pointerId); } catch (err) { /* захват не обязателен: pointerup подстрахован на window */ }
          }
          if (panByScreen(dx, dy)) scheduleRender();
          dragState.lastX = ev.clientX;
          dragState.lastY = ev.clientY;
        }
      });
      function pointerDone(ev) {
        activePointers.delete(ev.pointerId);
        if (activePointers.size < 2) pinchState = null;
        if (activePointers.size === 0) endGesture();
      }
      scatterSvg.addEventListener("pointerup", pointerDone);
      scatterSvg.addEventListener("pointercancel", pointerDone);
      /* Страховка на случай отпускания указателя вне SVG при неудавшемся
       * захвате: pointerDone идемпотентен по отсутствующему id. */
      window.addEventListener("pointerup", pointerDone);
      window.addEventListener("pointercancel", pointerDone);
      /* Capture-фаза на фигуре: клик после панорамы не доходит до точки-ссылки. */
      scatterFig.addEventListener("click", function (ev) {
        if (!suppressClick) return;
        suppressClick = false;
        ev.preventDefault();
        ev.stopPropagation();
      }, true);

      /* Локальные настройки слепка (BenchmarkPrefs): скрытые модели не
       * показываются точками, избранные выделяются постоянно. Производное
       * диаграммы (медианы, фронт, счётчик) не пересчитывается — оно
       * объективно по всем моделям. В консоли API нет — no-op. */
      var favoriteLegend = scatterFig.querySelector("[data-scatter-favorite-legend]");
      var FAVORITE_R = 9.5;
      function prefsIdSet(list) {
        var out = new Set();
        if (Array.isArray(list)) list.forEach(function (id) { out.add(id); });
        return out;
      }
      function applyPrefsScatter(prefsNow) {
        var hiddenIds = prefsIdSet(prefsNow && prefsNow.hidden);
        var favoriteIds = prefsIdSet(prefsNow && prefsNow.favorites);
        var anyVisibleFavorite = false;
        scatterPts.forEach(function (p) {
          p.prefsHidden = hiddenIds.has(p.id);
          var favorite = !p.prefsHidden && favoriteIds.has(p.id);
          if (favorite) anyVisibleFavorite = true;
          p.link.classList.toggle("is-favorite-point", favorite);
          p.circle.setAttribute("r", favorite ? FAVORITE_R : p.baseR);
          if (p.prefsHidden && activeId !== null && p.id === activeId) setActive(null);
          if (p.prefsHidden && tipLink === p.link) hideTip();
        });
        if (favoriteLegend) favoriteLegend.hidden = !anyVisibleFavorite;
        render();
      }
      var prefsApi = window.BenchmarkPrefs || null;
      if (prefsApi && typeof prefsApi.getHidden === "function" &&
        typeof prefsApi.getFavorites === "function") {
        try {
          applyPrefsScatter({
            hidden: prefsApi.getHidden(),
            favorites: prefsApi.getFavorites(),
          });
        } catch (err) { /* битое хранилище: диаграмма остаётся серверной */ }
        if (typeof prefsApi.onChange === "function") {
          prefsApi.onChange(function (detail) { applyPrefsScatter(detail); });
        }
      }

      render();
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
    /* Вход в детальное сравнение (change add-model-compare-page): ссылка
     * «Подробное сравнение» в плашке эталона и «Подробнее» в строках.
     * Адреса — BenchmarkSite.compareHref (site.js). Кэш строк строится один
     * раз при инициализации: имя, ссылка строки, опция селекта. Строки без
     * места (Progress-only, data-rank пуст) сюда не попадают: у них нет
     * данных пары для /compare, и вести туда было бы мертвым концом. */
    var detailSpan = bar ? bar.querySelector("[data-compare-detail]") : null;
    var secondSel = bar ? bar.querySelector("[data-compare-second]") : null;
    var openLink = bar ? bar.querySelector("[data-compare-open]") : null;
    var compareHref = SITE
      ? SITE.compareHref
      : function (a, b) {
          return (
            "/compare?a=" +
            encodeURIComponent(a) +
            "&b=" +
            encodeURIComponent(b)
          );
        };
    var rowCache = new Map();
    card.querySelectorAll("tr[data-model-id]").forEach(function (row) {
      var id = row.dataset.modelId;
      var nameEl = row.querySelector(".edit-link");
      var entry = {
        id: id,
        ranked: row.dataset.rank !== "" && row.dataset.rank !== undefined,
        name: nameEl ? nameEl.textContent.trim() : id,
        link: null,
        option: null,
      };
      if (entry.ranked) {
        var cell = row.querySelector(".row-actions");
        if (cell) {
          var a = document.createElement("a");
          a.className = "compare-detail-link";
          a.setAttribute("data-compare-detail-link", "");
          a.hidden = true;
          a.textContent = "Подробнее";
          cell.appendChild(a);
          entry.link = a;
        }
        if (secondSel) {
          var opt = document.createElement("option");
          opt.value = id;
          opt.textContent = entry.name;
          secondSel.appendChild(opt);
          entry.option = opt;
        }
      }
      rowCache.set(id, entry);
    });

    function updateOpenLink() {
      if (!openLink || !secondSel || !referenceId || !secondSel.value) return;
      openLink.setAttribute(
        "href",
        compareHref(referenceId, secondSel.value)
      );
    }

    function refreshDetail(refId) {
      if (!detailSpan || !secondSel) return;
      var refEntry = refId ? rowCache.get(refId) : null;
      var show = !!(refEntry && refEntry.ranked);
      detailSpan.hidden = !show;
      if (!show) return;
      rowCache.forEach(function (entry) {
        if (entry.option) {
          var isRef = entry.id === refId;
          entry.option.hidden = isRef;
          entry.option.disabled = isRef;
        }
      });
      var current = rowCache.get(secondSel.value);
      if (!current || !current.ranked || secondSel.value === refId) {
        for (var i = 0; i < secondSel.options.length; i++) {
          if (!secondSel.options[i].disabled) {
            secondSel.value = secondSel.options[i].value;
            break;
          }
        }
      }
      updateOpenLink();
    }

    if (secondSel) {
      secondSel.addEventListener("change", updateOpenLink);
    }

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
        var detailEntry = rowCache.get(row.dataset.modelId);
        if (detailEntry && detailEntry.link) {
          var refRanked =
            refRow !== null &&
            refRow.dataset.rank !== "" &&
            refRow.dataset.rank !== undefined;
          var showDetail = refRanked && row !== refRow;
          detailEntry.link.hidden = !showDetail;
          if (showDetail) {
            detailEntry.link.setAttribute(
              "href",
              compareHref(refRow.dataset.modelId, row.dataset.modelId)
            );
          }
        }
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
            barName.textContent = refName + (refRow.dataset.frozen === "1" ? " · больше не оценивается" : "");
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
      refreshDetail(id);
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
