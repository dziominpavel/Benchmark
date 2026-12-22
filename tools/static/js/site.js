/* site.js — общие мелочи поверхностей (консоль и слепок зеркала):
 * корень поверхности, адреса страниц, форматирование чисел и цен.
 * Порядок загрузки в shell.html — раньше finish.js и compare.js
 * (defer-скрипты исполняются в порядке документа). */
(function () {
  "use strict";

  var isMirror = document.body.hasAttribute("data-mirror-root");
  var rootPrefix = isMirror
    ? document.body.getAttribute("data-mirror-root") || ""
    : "/";

  function pad2(value) {
    return String(value).padStart(2, "0");
  }

  /* Те же правила, что format_price в render_helpers.py. */
  function fmtPrice(value) {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) {
      return "N/A";
    }
    var n = Number(value);
    if (n === 0) return "$0.00";
    if (n < 0.01) return "$" + n.toFixed(3);
    return "$" + n.toFixed(2);
  }

  /* В консоли маршрут без завершающего слэша (/model/<id>), в зеркале
   * страница — каталог (model/<id>/). */
  function modelHref(id) {
    return (
      rootPrefix +
      "model/" +
      encodeURIComponent(id) +
      (isMirror ? "/" : "")
    );
  }

  function methodHref(anchor) {
    var base = rootPrefix + "methodology" + (isMirror ? "/" : "");
    return anchor ? base + "#" + anchor : base;
  }

  function compareHref(a, b) {
    var base = isMirror ? rootPrefix + "compare/" : "/compare";
    return (
      base +
      "?a=" +
      encodeURIComponent(a) +
      "&b=" +
      encodeURIComponent(b)
    );
  }

  window.BenchmarkSite = {
    isMirror: isMirror,
    rootPrefix: rootPrefix,
    pad2: pad2,
    fmtPrice: fmtPrice,
    modelHref: modelHref,
    methodHref: methodHref,
    compareHref: compareHref,
  };
})();
