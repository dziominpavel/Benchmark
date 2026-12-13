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
 *   [data-live-status]               aria-live-статус;
 *   [data-board-pagination]          виджет пагинации доски (50 строк/страница).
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

  const BOARD_PAGE_SIZE = 50;

  function escAttr(text) {
    return String(text)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  // Элементы виджета: номера страниц; null — провал одним диапазоном.
  // Разрыв ровно в одну страницу закрывается её номером, не маркером.
  function boardPageItems(current, total) {
    if (total <= 10) {
      const all = [];
      for (let n = 1; n <= total; n += 1) all.push(n);
      return all;
    }
    const shown = new Set([1, total]);
    for (let n = current - 2; n <= current + 2; n += 1) {
      if (n >= 1 && n <= total) shown.add(n);
    }
    const sorted = [...shown].sort((a, b) => a - b);
    const items = [];
    let prev = null;
    for (const n of sorted) {
      if (prev !== null) {
        if (n - prev === 2) items.push(prev + 1);
        else if (n - prev > 2) items.push(null);
      }
      items.push(n);
      prev = n;
    }
    return items;
  }

  function boardPaginationHtml(current, total, hrefFor) {
    let html = "";
    if (current > 1) {
      html += `<a href="${hrefFor(current - 1)}" data-board-page-link data-board-page="${current - 1}" aria-label="Предыдущая страница">←</a>`;
    } else {
      html += '<span class="pagination-arrow disabled" aria-disabled="true">←</span>';
    }
    for (const item of boardPageItems(current, total)) {
      if (item === null) {
        html += '<span class="pagination-ellipsis" aria-hidden="true">...</span>';
      } else if (item === current) {
        html += `<span class="current" aria-current="page">${item}</span>`;
      } else {
        html += `<a href="${hrefFor(item)}" data-board-page-link data-board-page="${item}">${item}</a>`;
      }
    }
    if (current < total) {
      html += `<a href="${hrefFor(current + 1)}" data-board-page-link data-board-page="${current + 1}" aria-label="Следующая страница">→</a>`;
    } else {
      html += '<span class="pagination-arrow disabled" aria-disabled="true">→</span>';
    }
    return html;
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
    let boardPage = 1;
    {
      const parsed = parseInt(
        new URLSearchParams(window.location.search).get("page") || "1", 10
      );
      if (Number.isFinite(parsed) && parsed > 1) boardPage = parsed;
    }

    function renderBoardPagination(totalPages, typed) {
      let nav = root.querySelector("[data-board-pagination]");
      if (!nav && table && totalPages > 1) {
        nav = document.createElement("nav");
        nav.className = "pagination board-pagination";
        nav.setAttribute("data-board-pagination", "");
        nav.setAttribute("aria-label", "Страницы рейтинга");
        table.after(nav);
      }
      if (!nav) return;
      if (totalPages <= 1) {
        nav.hidden = true;
        nav.innerHTML = "";
        return;
      }
      nav.hidden = false;
      const hrefFor = (n) => {
        const url = new URL(window.location.href);
        if (typed) url.searchParams.set(param, typed);
        else url.searchParams.delete(param);
        if (n > 1) url.searchParams.set("page", String(n));
        else url.searchParams.delete("page");
        return escAttr(url.pathname + url.search + url.hash);
      };
      nav.innerHTML = boardPaginationHtml(boardPage, totalPages, hrefFor);
    }

    input.removeAttribute("onchange");

    function apply(resetPage) {
      if (resetPage) boardPage = 1;
      const raw = input.value;
      const typed = raw.trim();
      // «Фотофиниш»: при поиске герой сворачивается до фамилии лидера.
      if (hero) hero.classList.toggle("compact", typed.length > 0);
      if (stripFigure) stripFigure.classList.toggle("compact", typed.length > 0);
      const needle = normalize(raw).trim();
      // Срез страницы — после поиска, по порядку строк в DOM (серверная
      // сортировка); счётчики и статус — по полной выборке совпадений.
      const matched = rows.filter(
        (row) => !needle || haystacks.get(row).indexOf(needle) !== -1
      );
      const totalPages = Math.max(
        1, Math.ceil(matched.length / BOARD_PAGE_SIZE)
      );
      if (boardPage > totalPages) boardPage = totalPages;
      if (boardPage < 1) boardPage = 1;
      const pageStart = (boardPage - 1) * BOARD_PAGE_SIZE;
      const inPage = new Set(
        matched.slice(pageStart, pageStart + BOARD_PAGE_SIZE)
      );
      for (const row of rows) row.hidden = !inPage.has(row);
      const visible = matched.length;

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
      renderBoardPagination(totalPages, typed);
      const url = new URL(window.location.href);
      if (typed) url.searchParams.set(param, typed);
      else url.searchParams.delete(param);
      if (boardPage > 1) url.searchParams.set("page", String(boardPage));
      else url.searchParams.delete("page");
      window.history.replaceState(
        null, "", url.pathname + url.search + url.hash
      );
      setStatus(
        status,
        typed ? "Найдено: " + visible : "Показано: " + visible
      );
    }

    input.addEventListener("input", () => apply(true));
    input.addEventListener("search", () => apply(true));
    if (form) {
      form.addEventListener("submit", (event) => {
        event.preventDefault();
        apply(true);
      });
    }
    root.addEventListener("click", (event) => {
      if (!event.target.closest("[data-live-clear]")) return;
      input.value = "";
      apply(true);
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
