/* client-prefs.js — локальные клиентские настройки слепка Benchmark.
 *
 * Хранилище: localStorage под стабильным неймспейсным ключом (витрина
 * публикует приложения в подкаталогах одного origin, а localStorage
 * привязан к origin — голый ключ коллидировал бы с соседними
 * приложениями). Значение — версионируемый JSON {v: 1, hidden: [...], favorites: [...]}:
 * версия живёт внутри значения, ключ не переименовывается никогда
 * (переименование равносильно сбросу настроек у посетителей).
 * Пересборка слепка заменяет файлы на сервере и хранилище в браузере
 * не затрагивает.
 *
 * При недоступном хранилище (приватный режим) работает in-memory
 * fallback с тем же API: настройки живут только пока открыта страница.
 * Битое или неожиданной формы значение приводится к настройкам по
 * умолчанию. Подключается только в read-only слепке перед mirror.js.
 */
(function () {
  "use strict";

  var KEY = "benchmark:prefs:v1";
  var VERSION = 1;
  var EVENT_NAME = "benchmark:prefs-changed";

  /* Списки id моделей в настройках: форма хранилища собирается из этого
     реестра в одном месте, публичные get/set/toggle по каждому списку —
     тонкие алиасы в конце файла. */
  var LIST_KEYS = ["hidden", "favorites"];

  /* Блок отображения доски и scatter: видимость ценовых колонок и ось X.
     Дефолты — обе колонки видны, ось по blended для всех моделей. */
  function defaultDisplay() {
    return {
      show_price_1m: true,
      show_price_task: true,
      scatter_axis: "per1m",
    };
  }

  function sanitizeDisplay(value) {
    var out = defaultDisplay();
    if (value && typeof value === "object") {
      if (typeof value.show_price_1m === "boolean")
        out.show_price_1m = value.show_price_1m;
      if (typeof value.show_price_task === "boolean")
        out.show_price_task = value.show_price_task;
      if (value.scatter_axis === "per1m" || value.scatter_axis === "task")
        out.scatter_axis = value.scatter_axis;
    }
    return out;
  }

  function copyDisplay(source) {
    return sanitizeDisplay(source);
  }

  function emptyLists() {
    var out = {};
    LIST_KEYS.forEach(function (key) {
      out[key] = [];
    });
    return out;
  }

  function copyLists(source) {
    var out = {};
    LIST_KEYS.forEach(function (key) {
      out[key] = source[key].slice();
    });
    return out;
  }

  function defaults() {
    var prefs = { v: VERSION, display: defaultDisplay() };
    var lists = emptyLists();
    LIST_KEYS.forEach(function (key) {
      prefs[key] = lists[key];
    });
    return prefs;
  }

  function sanitizeIds(list) {
    var out = [];
    var seen = {};
    if (Array.isArray(list)) {
      list.forEach(function (id) {
        if (typeof id === "string" && id && !seen[id]) {
          seen[id] = true;
          out.push(id);
        }
      });
    }
    return out;
  }

  function sanitize(value) {
    var prefs = defaults();
    if (value && typeof value === "object") {
      LIST_KEYS.forEach(function (key) {
        prefs[key] = sanitizeIds(value[key]);
      });
      prefs.display = sanitizeDisplay(value.display);
    }
    return prefs;
  }

  var memory = null;

  function load() {
    if (memory !== null) return memory;
    try {
      var raw = localStorage.getItem(KEY);
      memory = sanitize(raw ? JSON.parse(raw) : null);
    } catch (err) {
      memory = defaults();
    }
    return memory;
  }

  function save(prefs) {
    memory = sanitize(prefs);
    try {
      localStorage.setItem(KEY, JSON.stringify(memory));
    } catch (err) {
      /* приватный режим: значение остаётся только в памяти страницы */
    }
    try {
      var detail = copyLists(memory);
      detail.display = copyDisplay(memory.display);
      window.dispatchEvent(
        new CustomEvent(EVENT_NAME, { detail: detail }),
      );
    } catch (err) {
      /* среда без DOM-событий: потребители перечитают префы через API */
    }
    return memory;
  }

  function copy() {
    var current = load();
    var out = { v: current.v, display: copyDisplay(current.display) };
    var lists = copyLists(current);
    LIST_KEYS.forEach(function (key) {
      out[key] = lists[key];
    });
    return out;
  }

  function getList(key) {
    return load()[key].slice();
  }

  function setList(key, ids) {
    var prefs = copy();
    prefs[key] = Array.isArray(ids) ? ids.slice() : [];
    save(prefs);
    return copy();
  }

  function toggleList(key, id) {
    var list = load()[key].slice();
    var index = list.indexOf(id);
    if (index >= 0) list.splice(index, 1);
    else list.push(id);
    return setList(key, list);
  }

  function getDisplay() {
    return copyDisplay(load().display);
  }

  function setDisplay(partial) {
    var prefs = copy();
    prefs.display = sanitizeDisplay(
      Object.assign({}, prefs.display, partial || {}));
    save(prefs);
    return copy();
  }

  function setHidden(ids) {
    return setList("hidden", ids);
  }

  function toggleHidden(id) {
    return toggleList("hidden", id);
  }

  function setFavorites(ids) {
    return setList("favorites", ids);
  }

  function toggleFavorites(id) {
    return toggleList("favorites", id);
  }

  window.BenchmarkPrefs = {
    KEY: KEY,
    get: copy,
    getDisplay: getDisplay,
    setDisplay: setDisplay,
    getHidden: function () {
      return getList("hidden");
    },
    getFavorites: function () {
      return getList("favorites");
    },
    setHidden: setHidden,
    setFavorites: setFavorites,
    toggleHidden: toggleHidden,
    toggleFavorites: toggleFavorites,
    reset: function () {
      /* Сброс возвращает вид доски и список скрытых к умолчанию, но
       * избранное — персональная подборка посетителя: его не трогаем. */
      var prefs = defaults();
      prefs.favorites = load().favorites.slice();
      return save(prefs);
    },
    onChange: function (listener) {
      window.addEventListener(EVENT_NAME, function (event) {
        var detail = event.detail || emptyLists();
        if (!detail.display) detail.display = defaultDisplay();
        listener(detail);
      });
    },
  };

  load();
})();
