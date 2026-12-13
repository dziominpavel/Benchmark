/* live-search.js — живой поиск по имени/id главной доски.
 *
 * Подключается только в live-режиме консоли (shell.html). Строки уже
 * в DOM (сервер отдаёт весь оценённый пул) — меняется только hidden.
 *
 * Разметка контракта (продюсер — шаблоны server.py):
 *   [data-live-search="local"]       корень (body главной);
 *   [data-live-param]                имя GET-параметра поиска;
 *   [data-live-input]                поле ввода;
 *   [data-search]                    строка таблицы;
 *   [data-live-count-value]          значение счётчика;
 *   [data-live-empty]                пустое состояние поиска;
 *   [data-live-empty-text]           текст пустого состояния;
 *   [data-live-table]                обёртка таблицы;
 *   [data-live-link]                 ссылка, сохраняющая поисковый параметр;
 *   [data-live-status]               aria-live-статус.
 *
 * Прогрессивное улучшение: без скрипта остаются серверные GET-формы и
 * onchange; скрипт снимает onchange только с самого поля поиска.
 */

(function () {
  "use strict";

  function normalize(value) {
    const text = String(value == null ? "" : value);
    try {
      return text.normalize("NFKC").toLowerCase();
    } catch (error) {
      return text.toLowerCase();
    }
  }

  function setStatus(status, text) {
    if (!status || status.textContent === text) return;
    status.textContent = text;
  }

  function withParam(href, param, value) {
    const url = new URL(href, window.location.href);
    if (value) url.searchParams.set(param, value);
    else url.searchParams.delete(param);
    return url.pathname + url.search + url.hash;
  }

  /* ─── local-режим: строки уже в DOM ─────────────────────────────────── */

  function initLocal(root, input, status) {
    const param = root.dataset.liveParam || "q";
    const table = root.querySelector("[data-live-table]");
    const rows = table ? Array.from(table.querySelectorAll("[data-search]")) : [];
    // Нормализация строк один раз при старте: поиск по нажатиям клавиш
    // не должен пересчитывать haystack на каждую строку.
    const haystacks = new Map(
      rows.map((row) => [row, normalize(row.dataset.search || "")])
    );
    const emptyStates = Array.from(root.querySelectorAll("[data-live-empty]"));
    const countValues = Array.from(root.querySelectorAll("[data-live-count-value]"));
    const emptyText = root.querySelector("[data-live-empty-text]");
    const hero = document.querySelector(".finish-hero");
    const stripFigure = root.querySelector("[data-strip-figure]");
    const form = input.closest("form");

    input.removeAttribute("onchange");

    function apply() {
      const raw = input.value;
      const typed = raw.trim();
      // «Фотофиниш»: при поиске герой сворачивается до фамилии лидера.
      if (hero) hero.classList.toggle("compact", typed.length > 0);
      if (stripFigure) stripFigure.classList.toggle("compact", typed.length > 0);
      const needle = normalize(raw).trim();
      let visible = 0;

      for (const row of rows) {
        const show = !needle || haystacks.get(row).indexOf(needle) !== -1;
        row.hidden = !show;
        if (show) visible += 1;
      }

      for (const el of countValues) el.textContent = String(visible);
      if (emptyText) {
        emptyText.textContent = typed
          ? "Ничего не найдено по запросу «" + typed + "»."
          : "Ничего не найдено.";
      }

      const hasPool = rows.length > 0;
      if (table) table.hidden = hasPool && visible === 0;
      for (const el of emptyStates) el.hidden = !(hasPool && visible === 0);

      root.querySelectorAll("[data-live-link]").forEach((link) => {
        const href = link.getAttribute("href");
        if (!href) return;
        link.setAttribute("href", withParam(href, param, typed));
      });
      const url = new URL(window.location.href);
      if (typed) url.searchParams.set(param, typed);
      else url.searchParams.delete(param);
      window.history.replaceState(
        null, "", url.pathname + url.search + url.hash
      );
      setStatus(
        status,
        typed ? "Найдено: " + visible : "Показано: " + visible
      );
    }

    input.addEventListener("input", apply);
    input.addEventListener("search", apply);
    if (form) {
      form.addEventListener("submit", (event) => {
        event.preventDefault();
        apply();
      });
    }
    root.addEventListener("click", (event) => {
      if (!event.target.closest("[data-live-clear]")) return;
      input.value = "";
      apply();
      input.focus();
    });
  }

  function init(root) {
    const param = root.dataset.liveParam || "q";
    const input = root.querySelector("[data-live-input]") ||
      root.querySelector('input[name="' + param + '"]');
    if (!input) return;
    initLocal(root, input, root.querySelector("[data-live-status]"));
  }

  document.querySelectorAll("[data-live-search]").forEach(init);
})();
