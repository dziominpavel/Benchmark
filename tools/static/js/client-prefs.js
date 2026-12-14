/* client-prefs.js — локальные клиентские настройки слепка Benchmark.
 *
 * Хранилище: localStorage под стабильным неймспейсным ключом (витрина
 * публикует приложения в подкаталогах одного origin, а localStorage
 * привязан к origin — голый ключ коллидировал бы с соседними
 * приложениями). Значение — версионируемый JSON {v: 1, hidden: [...]}:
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

  function defaults() {
    return { v: VERSION, hidden: [] };
  }

  function sanitize(value) {
    var prefs = defaults();
    if (value && typeof value === "object" && Array.isArray(value.hidden)) {
      var seen = {};
      value.hidden.forEach(function (id) {
        if (typeof id === "string" && id && !seen[id]) {
          seen[id] = true;
          prefs.hidden.push(id);
        }
      });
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
      window.dispatchEvent(
        new CustomEvent(EVENT_NAME, { detail: { hidden: memory.hidden.slice() } })
      );
    } catch (err) {
      /* среда без DOM-событий: потребители перечитают префы через API */
    }
    return memory;
  }

  function copy() {
    var current = load();
    return { v: current.v, hidden: current.hidden.slice() };
  }

  function setHidden(ids) {
    var prefs = copy();
    prefs.hidden = Array.isArray(ids) ? ids.slice() : [];
    save(prefs);
    return copy();
  }

  function toggleHidden(id) {
    var hidden = load().hidden.slice();
    var index = hidden.indexOf(id);
    if (index >= 0) hidden.splice(index, 1);
    else hidden.push(id);
    return setHidden(hidden);
  }

  window.BenchmarkPrefs = {
    KEY: KEY,
    get: copy,
    getHidden: function () {
      return load().hidden.slice();
    },
    setHidden: setHidden,
    toggleHidden: toggleHidden,
    reset: function () {
      return save(defaults());
    },
    onChange: function (listener) {
      window.addEventListener(EVENT_NAME, function (event) {
        listener(event.detail || { hidden: [] });
      });
    },
  };

  load();
})();
