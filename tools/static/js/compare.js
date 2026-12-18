/* compare.js — страница «Сравнение моделей»: детальный разбор пары моделей
 * по бенчмаркам итогового балла AA Coding Index.
 *
 * Один клиентский рендерер для живой консоли и статического слепка зеркала:
 * пара приходит из адреса (?a=&b=), данные — из JSON-острова страницы
 * (#compare-models, собирает server.build_compare_island). Серверного
 * рендера пары нет нигде: в статике он невозможен для произвольной пары,
 * а две реализации одной вёрстки в консоли и слепке разойдутся.
 * Все значения из адреса и данных вставляются только через textContent;
 * ссылки строятся от корня поверхности (body[data-mirror-root]),
 * литеральных корневых адресов в файле нет (проверяет экспорт зеркала).
 */
(function () {
  "use strict";

  var page = document.querySelector("[data-compare-page]");
  if (!page) return;

  var islandEl = document.getElementById("compare-models");
  var resultEl = page.querySelector("[data-compare-result]");
  var stateEl = page.querySelector("[data-compare-state]");
  var formEl = page.querySelector("[data-compare-form]");
  var selA = page.querySelector("[data-compare-select-a]");
  var selB = page.querySelector("[data-compare-select-b]");
  var swapBtn = page.querySelector("[data-compare-swap]");
  if (!islandEl || !resultEl || !stateEl || !selA || !selB || !formEl || !swapBtn) return;

  var data = null;
  try {
    data = JSON.parse(islandEl.textContent);
  } catch (err) {
    data = null;
  }
  if (!data || !data.models || !data.bench || !data.cats) {
    stateEl.hidden = false;
    stateEl.firstElementChild.textContent =
      "Данные сравнения недоступны на этой странице.";
    return;
  }

  var MODELS = data.models;
  var ORDER = data.order || [];
  var BENCH = data.bench;
  var CATS = data.cats;
  var DEFAULT_TITLE = "Сравнение моделей — Benchmark";

  /* Корень поверхности, адреса и общие форматтеры — site.js
   * (shell.html грузит его раньше compare.js в обеих поверхностях). */
  var site = window.BenchmarkSite;
  var pad2 = site.pad2;
  var fmtPrice = site.fmtPrice;

  function modelHref(id) {
    return site.modelHref(id);
  }

  function methodHref(anchor) {
    return site.methodHref(anchor);
  }

  /* ── Форматирование ───────────────────────────────────────────────── */

  function fmt1(value) {
    if (value === null || value === undefined || !Number.isFinite(value)) {
      return "—";
    }
    return Number(value).toFixed(1);
  }

  function fmtScore(value, fixed) {
    var text = fmt1(value);
    return fixed && text !== "—" ? "≈" + text : text;
  }

  function tenths(value) {
    return Math.round(Number(value) * 10);
  }

  /* Десятые доли → строка со знаком: +1.4 / −0.2 / 0.0 */
  function fmtTenths(t) {
    if (t === 0) return "0.0";
    var sign = t > 0 ? "+" : "−";
    return sign + (Math.abs(t) / 10).toFixed(1);
  }

  function diffClass(t) {
    return t > 0 ? " pos" : t < 0 ? " neg" : "";
  }

  /* ── Округление вкладов: largest remainder до десятых ──────────────
   * Точные вклады (разность × вес / 100) округляются к десятым так, чтобы
   * сумма показанных значений точно равнялась целевому значению в десятых:
   * сначала вклады категорий — к разнице показанных итогов, затем вклады
   * бенчмарков внутри категории — к показанному вкладу категории.
   * База — усечение к нулю; остаток дельты раздаётся по наибольшим
   * (при положительной дельте) или наименьшим (при отрицательной)
   * дробным остаткам, при равенстве — по исходному порядку. */

  function largestRemainder(exacts, targetTenths) {
    var n = exacts.length;
    var out = new Array(n);
    var rems = new Array(n);
    var sum = 0;
    var i;
    for (i = 0; i < n; i++) {
      var scaled = exacts[i] * 10;
      out[i] = Math.trunc(scaled);
      rems[i] = scaled - out[i];
      sum += out[i];
    }
    var delta = targetTenths - sum;
    if (delta === 0 || n === 0) return out;
    var step = delta > 0 ? 1 : -1;
    var order = [];
    for (i = 0; i < n; i++) order.push(i);
    order.sort(function (x, y) {
      return (rems[y] - rems[x]) * step || x - y;
    });
    var remaining = Math.abs(delta);
    var k = 0;
    while (remaining > 0) {
      out[order[k % n]] += step;
      remaining -= 1;
      k += 1;
    }
    return out;
  }

  /* ── Расчёт пары ──────────────────────────────────────────────────── */

  function benchValue(model, benchIdx) {
    var v = model.e ? model.e[benchIdx] : null;
    return v === null || v === undefined || !Number.isFinite(v) ? null : v;
  }

  function computePair(aId, bId) {
    var A = MODELS[aId];
    var B = MODELS[bId];
    var totalTenths = tenths(A.p) - tenths(B.p);

    var catExact = CATS.map(function (cat, ci) {
      var diff = (A.cats[ci] || 0) - (B.cats[ci] || 0);
      return (diff * cat.w) / 100;
    });

    var missing = BENCH.some(function (_bench, bi) {
      return benchValue(A, bi) === null || benchValue(B, bi) === null;
    });
    var showContrib = !A.fx && !B.fx && !missing;

    var catTenths;
    var benchTenths = new Array(BENCH.length).fill(null);
    if (showContrib) {
      catTenths = largestRemainder(catExact, totalTenths);
      CATS.forEach(function (cat, ci) {
        var idxs = [];
        var exacts = [];
        BENCH.forEach(function (bench, bi) {
          if (bench.cat === cat.k) {
            idxs.push(bi);
            exacts.push(
              ((benchValue(A, bi) - benchValue(B, bi)) * bench.w) / 100
            );
          }
        });
        var rounded = largestRemainder(exacts, catTenths[ci]);
        idxs.forEach(function (bi, j) {
          benchTenths[bi] = rounded[j];
        });
      });
    } else {
      catTenths = catExact.map(function (x) {
        return tenths(x);
      });
    }

    return {
      A: A,
      B: B,
      totalTenths: totalTenths,
      catTenths: catTenths,
      benchTenths: benchTenths,
      showContrib: showContrib,
    };
  }

  /* ── DOM-helpers (только textContent для данных) ─────────────────── */

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  function link(href, text, className) {
    var a = el("a", className || null, text);
    a.setAttribute("href", href);
    return a;
  }

  function bar(value, colorVar, opts) {
    opts = opts || {};
    var wrap = el("span", "score-bar cmp-bar" + (opts.hatch ? " cmp-bar-hatch" : ""));
    wrap.setAttribute("aria-hidden", "true");
    wrap.style.setProperty("--bar-color", colorVar);
    var fill = el("span", "score-fill");
    var pct = Math.max(0, Math.min(100, value));
    fill.style.setProperty("--score", pct.toFixed(1) + "%");
    wrap.appendChild(fill);
    if (opts.tickValue !== null && opts.tickValue !== undefined) {
      var tick = el("i", "prev-tick");
      var tpct = Math.max(0, Math.min(100, opts.tickValue));
      tick.style.left = tpct.toFixed(1) + "%";
      wrap.appendChild(tick);
    }
    return wrap;
  }

  /* ── Шапка пары ───────────────────────────────────────────────────── */

  function priceLine(model) {
    if (model.pr === null || model.pr === undefined) return "нет цены";
    if (Number(model.pr) === 0) return "бесплатно";
    return fmtPrice(model.pr) + " / 1M";
  }

  function modelCard(model, id) {
    var card = el("div", "card compare-card");
    var head = el("div", "compare-card-head");
    head.appendChild(
      link(modelHref(id), model.n, "compare-card-name")
    );
    if (model.f) {
      head.appendChild(el("span", "compare-chip", "ушла из AA"));
    }
    card.appendChild(head);
    card.appendChild(
      el(
        "div",
        "hint compare-place",
        "Место " + pad2(model.r) + " из " + ORDER.length + " оценённых"
      )
    );
    var score = el("div", "compare-score");
    score.appendChild(
      el("span", "finish-score", fmtScore(model.p, model.fx))
    );
    score.appendChild(el("span", "finish-score-den", "/ 100"));
    card.appendChild(score);
    card.appendChild(el("div", "finish-score-label", "Итоговый балл"));
    var secondary = [];
    if (model.ef) secondary.push("effort: " + model.ef);
    if (model.ai !== null && model.ai !== undefined) {
      secondary.push("официальный AA Index: " + model.ai);
    }
    if (model.v && data.v && model.v !== data.v) {
      secondary.push("запись AA v" + model.v);
    }
    secondary.push("цена $/1M: " + priceLine(model));
    secondary.forEach(function (text) {
      card.appendChild(el("div", "hint compare-secondary", text));
    });
    return card;
  }

  function priceSummaryNodes(pair) {
    var nodes = [];
    var A = pair.A;
    var B = pair.B;
    var pa = A.pr;
    var pb = B.pr;
    if (
      pa !== null && pa !== undefined && pb !== null && pb !== undefined &&
      Number(pa) > 0 && Number(pb) > 0
    ) {
      var text;
      if (Number(pa) === Number(pb)) {
        text = "Blended-цены обеих моделей одинаковы: " + fmtPrice(pa) + " / 1M";
      } else {
        var cheap = Number(pa) < Number(pb) ? A : B;
        var expensive = Number(pa) < Number(pb) ? B : A;
        var pct = Math.round(
          ((Number(expensive.pr) - Number(cheap.pr)) / Number(expensive.pr)) * 100
        );
        text =
          cheap.n +
          " дешевле на " +
          pct +
          "% по blended-цене ($/1M): " +
          fmtPrice(cheap.pr) +
          " против " +
          fmtPrice(expensive.pr);
      }
      nodes.push(el("p", "hint compare-price-line", text));
    }
    if (
      A.tp !== null && A.tp !== undefined &&
      B.tp !== null && B.tp !== undefined
    ) {
      nodes.push(
        el(
          "p",
          "hint compare-price-line",
          "Цена задачи AA: " +
            A.n +
            " " +
            fmtPrice(A.tp) +
            " · " +
            B.n +
            " " +
            fmtPrice(B.tp)
        )
      );
    }
    return nodes;
  }

  /* ── Авто-фраза и бейджи-оговорки ─────────────────────────────────── */

  function phraseText(pair) {
    var total = pair.totalTenths;
    var absTotal = (Math.abs(total) / 10).toFixed(1);
    if (Math.abs(total) < 5) {
      return (
        pair.A.n +
        " и " +
        pair.B.n +
        " практически на равных (разница " +
        absTotal +
        " балла)"
      );
    }
    var leader = total > 0 ? pair.A : pair.B;
    var text = leader.n + " впереди на " + absTotal + " балла";
    var posIdx = -1;
    var negIdx = -1;
    pair.catTenths.forEach(function (t, i) {
      if (posIdx === -1 || t > pair.catTenths[posIdx]) posIdx = i;
      if (negIdx === -1 || t < pair.catTenths[negIdx]) negIdx = i;
    });
    var clauses = [];
    if (posIdx >= 0 && pair.catTenths[posIdx] >= 3) {
      clauses.push(pair.A.n + " сильнее: «" + CATS[posIdx].label + "»");
    }
    if (negIdx >= 0 && pair.catTenths[negIdx] <= -3) {
      clauses.push(pair.A.n + " уступает: «" + CATS[negIdx].label + "»");
    }
    if (clauses.length) text += " — " + clauses.join(", ");
    return text;
  }

  function badgeNodes(pair) {
    var badges = [];
    [pair.A, pair.B].forEach(function (model) {
      if (model.fx) {
        badges.push(
          "≈ балл зафиксирован по версии AA " +
            (model.v || "") +
            ": " +
            model.n
        );
      }
      if (model.f) badges.push("ушла из AA: " + model.n);
      if (model.b) badges.push("† Briefcase вне шкалы: " + model.n);
    });
    if (pair.A.ef && pair.B.ef && pair.A.ef !== pair.B.ef) {
      badges.push(
        "effort различается: " + pair.A.n + " " + pair.A.ef + " · " + pair.B.n + " " + pair.B.ef
      );
    }
    return badges.map(function (text) {
      return el("span", "compare-badge", text);
    });
  }

  /* ── Таблица бенчмарков ───────────────────────────────────────────── */

  function benchCell(pair, bench, num) {
    var td = document.createElement("td");
    td.className = "compare-bench-cell";
    var name = el("span", "compare-bench-name");
    name.appendChild(el("span", "bench-num", pad2(num)));
    name.appendChild(document.createTextNode(" "));
    name.appendChild(
      link(
        methodHref("bench-" + bench.k),
        bench.label,
        "compare-bench-link"
      )
    );
    if (bench.br) {
      var daggerNeeded = pair.A.b || pair.B.b;
      if (daggerNeeded) {
        name.appendChild(el("sup", "compare-dagger", " †"));
      }
    }
    td.appendChild(name);
    td.appendChild(
      el("span", "hint compare-bench-weight", "вес " + bench.w)
    );
    if (bench.br) {
      td.appendChild(
        el("span", "hint compare-bench-note", "нормировка реконструирована")
      );
    }
    return td;
  }

  function valueCell(pair, bench, benchIdx, model, other, letter) {
    var td = document.createElement("td");
    var value = benchValue(model, benchIdx);
    var otherValue = benchValue(other, benchIdx);

    var label = el("span", "cmp-cell-label", letter + " · " + model.n);
    td.appendChild(label);

    if (value === null) {
      td.appendChild(el("span", "compare-val-none", "—"));
      return td;
    }
    var win =
      otherValue !== null &&
      (letter === "A" ? value > otherValue : otherValue < value);
    var valText = fmt1(value);
    if (bench.br && model.b) valText += " †";
    td.appendChild(
      el("span", "compare-val" + (win ? " is-win" : ""), valText)
    );
    td.appendChild(
      bar(value, "var(--" + bench.cat + ")", {
        hatch: bench.br && !!model.b,
        tickValue: letter === "A" ? otherValue : null,
      })
    );
    return td;
  }

  function diffCell(pair, benchIdx) {
    var td = document.createElement("td");
    td.setAttribute("data-label", "Разница (A − B)");
    var a = benchValue(pair.A, benchIdx);
    var b = benchValue(pair.B, benchIdx);
    if (a === null || b === null) {
      td.appendChild(el("span", "compare-val-none", "—"));
      return td;
    }
    var t = tenths(a) - tenths(b);
    td.appendChild(
      el("span", "compare-diff" + diffClass(t), fmtTenths(t))
    );
    return td;
  }

  function contribCell(pair, bench, benchIdx) {
    var td = document.createElement("td");
    td.setAttribute("data-label", "Вклад в итог");
    var t = pair.benchTenths[benchIdx];
    var text = fmtTenths(t);
    if (bench.br && (pair.A.b || pair.B.b)) text += " †";
    td.appendChild(el("span", "compare-diff" + diffClass(t), text));
    return td;
  }

  function catRow(pair, cat, catIdx) {
    var tr = document.createElement("tr");
    tr.className = "compare-cat-row cat-" + cat.k;
    var th = el("th", "compare-cat-cell");
    th.setAttribute("scope", "rowgroup");
    th.setAttribute("colspan", "2");
    var title = el("span", "compare-cat-label", cat.label);
    th.appendChild(title);
    th.appendChild(
      el("span", "hint compare-cat-weight", " · " + cat.w + " из 100")
    );
    tr.appendChild(th);

    [pair.A, pair.B].forEach(function (model) {
      var td = document.createElement("td");
      td.setAttribute("data-label", model.n);
      td.appendChild(el("span", "compare-val", fmtScore(model.cats[catIdx], model.fx)));
      tr.appendChild(td);
    });

    var diffTd = document.createElement("td");
    diffTd.setAttribute("data-label", "Разница (A − B)");
    var aCat = pair.A.cats[catIdx];
    var bCat = pair.B.cats[catIdx];
    var catDiffTenths =
      aCat === null || aCat === undefined || bCat === null || bCat === undefined
        ? null
        : tenths(aCat) - tenths(bCat);
    diffTd.appendChild(
      el(
        "span",
        "compare-diff" +
          (catDiffTenths === null ? "" : diffClass(catDiffTenths)),
        catDiffTenths === null ? "—" : fmtTenths(catDiffTenths)
      )
    );
    tr.appendChild(diffTd);

    if (pair.showContrib) {
      var contribTd = document.createElement("td");
      contribTd.setAttribute("data-label", "Вклад в итог");
      contribTd.appendChild(
        el(
          "span",
          "compare-diff" + diffClass(pair.catTenths[catIdx]),
          fmtTenths(pair.catTenths[catIdx])
        )
      );
      tr.appendChild(contribTd);
    }
    return tr;
  }

  function buildTable(pair) {
    var wrap = el("div", "table-wrap compare-table-wrap");
    var table = el("table", "compare-table");
    var caption = el(
      "caption",
      "visually-hidden",
      "Сравнение " + pair.A.n + " и " + pair.B.n + " по бенчмаркам итогового балла"
    );
    table.appendChild(caption);

    var thead = document.createElement("thead");
    var headRow = document.createElement("tr");
    var colNames = ["Бенчмарк", pair.A.n, pair.B.n, "Разница (A − B)"];
    if (pair.showContrib) colNames.push("Вклад в итог");
    colNames.forEach(function (text) {
      var th = el("th", null, text);
      th.setAttribute("scope", "col");
      headRow.appendChild(th);
    });
    thead.appendChild(headRow);
    table.appendChild(thead);

    var tbody = document.createElement("tbody");
    var num = 0;
    CATS.forEach(function (cat, catIdx) {
      tbody.appendChild(catRow(pair, cat, catIdx));
      BENCH.forEach(function (bench, benchIdx) {
        if (bench.cat !== cat.k) return;
        num += 1;
        var tr = document.createElement("tr");
        tr.className = "compare-bench-row cat-" + bench.cat;
        tr.appendChild(benchCell(pair, bench, num));
        tr.appendChild(valueCell(pair, bench, benchIdx, pair.A, pair.B, "A"));
        tr.appendChild(valueCell(pair, bench, benchIdx, pair.B, pair.A, "B"));
        tr.appendChild(diffCell(pair, benchIdx));
        if (pair.showContrib) tr.appendChild(contribCell(pair, bench, benchIdx));
        tbody.appendChild(tr);
      });
    });
    table.appendChild(tbody);

    var tfoot = document.createElement("tfoot");
    var footRow = document.createElement("tr");
    footRow.className = "compare-total-row";
    var footTh = el("th", null, "Итого");
    footTh.setAttribute("scope", "row");
    footTh.setAttribute("colspan", "2");
    footRow.appendChild(footTh);
    [pair.A, pair.B].forEach(function (model) {
      var td = document.createElement("td");
      td.setAttribute("data-label", model.n);
      td.appendChild(el("span", "compare-val", fmtScore(model.p, model.fx)));
      footRow.appendChild(td);
    });
    var footDiff = document.createElement("td");
    footDiff.setAttribute("data-label", "Разница (A − B)");
    footDiff.appendChild(
      el("span", "compare-diff" + diffClass(pair.totalTenths), fmtTenths(pair.totalTenths))
    );
    footRow.appendChild(footDiff);
    if (pair.showContrib) {
      var footContrib = document.createElement("td");
      footContrib.setAttribute("data-label", "Вклад в итог");
      footContrib.appendChild(
        el("span", "compare-diff" + diffClass(pair.totalTenths), fmtTenths(pair.totalTenths))
      );
      footRow.appendChild(footContrib);
    }
    tfoot.appendChild(footRow);
    table.appendChild(tfoot);
    wrap.appendChild(table);
    return wrap;
  }

  function footnoteNodes(pair) {
    var items = [];
    var oorNames = [];
    if (pair.A.b) oorNames.push(pair.A.n);
    if (pair.B.b) oorNames.push(pair.B.n);
    if (oorNames.length) {
      items.push(
        el(
          "p",
          "hint compare-footnote",
          "† AA-Briefcase вне шкалы (" +
            oorNames.join(", ") +
            "): восстановленная нормировка обрезана границами шкалы 0–100, балл и вклад этой строки ненадёжны."
        )
      );
    }
    if (!pair.showContrib) {
      var reason;
      if (pair.A.fx || pair.B.fx) {
        reason =
          "Вклад по бенчмаркам не показан: балл одной из моделей зафиксирован по старой корзине AA, и разложение итога на бенчмарки не сходится.";
      } else {
        reason =
          "Вклад по бенчмаркам не показан: у одной из моделей нет одной или нескольких подоценок.";
      }
      items.push(el("p", "hint compare-footnote", reason));
    }
    var excluded = el("p", "hint compare-footnote");
    excluded.appendChild(
      document.createTextNode(
        "Вне итогового балла: Terminal-Bench-Science, CritPt и HLE-Diamond в него не входят — "
      )
    );
    excluded.appendChild(
      link(methodHref("method-excluded"), "почему они исключены")
    );
    excluded.appendChild(document.createTextNode("."));
    items.push(excluded);
    items.push(
      el(
        "p",
        "hint compare-footnote",
        "AA-Briefcase показан по восстановленной из Elo AA нормировке 0–100 (residual-метод); подробности — в методике."
      )
    );
    return items;
  }

  /* ── Рендер пары и состояния ──────────────────────────────────────── */

  function clearResult() {
    while (resultEl.firstChild) resultEl.removeChild(resultEl.firstChild);
  }

  function showState(message) {
    clearResult();
    resultEl.hidden = true;
    stateEl.hidden = false;
    if (message) {
      stateEl.firstElementChild.textContent = message;
    }
  }

  function renderPair(aId, bId) {
    var pair = computePair(aId, bId);
    clearResult();
    stateEl.hidden = true;
    resultEl.hidden = false;

    var head = el("div", "compare-head");
    head.appendChild(modelCard(pair.A, aId));
    var vs = el("div", "compare-vs");
    vs.appendChild(el("div", "compare-vs-label", "VS"));
    vs.appendChild(
      el("div", "compare-total" + diffClass(pair.totalTenths), fmtTenths(pair.totalTenths))
    );
    vs.appendChild(el("div", "hint compare-total-label", "разница итогов"));
    head.appendChild(vs);
    head.appendChild(modelCard(pair.B, bId));
    resultEl.appendChild(head);

    priceSummaryNodes(pair).forEach(function (node) {
      resultEl.appendChild(node);
    });

    var phrase = el("p", "compare-phrase");
    phrase.setAttribute("role", "status");
    phrase.setAttribute("aria-live", "polite");
    phrase.textContent = phraseText(pair);
    resultEl.appendChild(phrase);

    var badges = badgeNodes(pair);
    if (badges.length) {
      var badgeRow = el("div", "compare-badges");
      badges.forEach(function (badge) {
        badgeRow.appendChild(badge);
      });
      resultEl.appendChild(badgeRow);
    }

    var legend = el(
      "p",
      "hint compare-legend",
      "Полосы — баллы из 100 на общей шкале. Полая засечка на верхней полосе — балл второй модели; жирным выделен больший балл в строке."
    );
    resultEl.appendChild(legend);

    resultEl.appendChild(buildTable(pair));
    footnoteNodes(pair).forEach(function (node) {
      resultEl.appendChild(node);
    });

    document.title = pair.A.n + " vs " + pair.B.n + " — сравнение — Benchmark";
  }

  function pairFromUrl() {
    var params = new URLSearchParams(location.search);
    var a = params.get("a");
    var b = params.get("b");
    if (a === null && b === null) {
      if (ORDER.length >= 2) return { a: ORDER[0], b: ORDER[1], ok: true };
      return { a: null, b: null, ok: false };
    }
    var ok = Boolean(MODELS[a] && MODELS[b] && a !== b);
    return { a: a, b: b, ok: ok };
  }

  function syncSelects(a, b) {
    if (a && MODELS[a]) selA.value = a;
    if (b && MODELS[b]) selB.value = b;
  }

  function writeUrl(a, b) {
    window.history.replaceState(
      null,
      "",
      location.pathname + "?a=" + encodeURIComponent(a) + "&b=" + encodeURIComponent(b)
    );
  }

  function applyFromUrl() {
    var pair = pairFromUrl();
    syncSelects(pair.a, pair.b);
    if (pair.ok) {
      writeUrl(pair.a, pair.b);
      renderPair(pair.a, pair.b);
    } else {
      document.title = DEFAULT_TITLE;
      showState(null);
    }
  }

  function applyFromSelects() {
    var a = selA.value;
    var b = selB.value;
    if (MODELS[a] && MODELS[b] && a !== b) {
      writeUrl(a, b);
      renderPair(a, b);
    } else {
      document.title = DEFAULT_TITLE;
      showState(
        "Выберите две разные модели в списках выше — здесь появится разбор по бенчмаркам."
      );
    }
  }

  formEl.addEventListener("submit", function (ev) {
    ev.preventDefault();
    applyFromSelects();
  });
  selA.addEventListener("change", applyFromSelects);
  selB.addEventListener("change", applyFromSelects);
  swapBtn.addEventListener("click", function () {
    var a = selA.value;
    selA.value = selB.value;
    selB.value = a;
    applyFromSelects();
    selA.focus();
  });
  window.addEventListener("popstate", applyFromUrl);

  applyFromUrl();
})();
