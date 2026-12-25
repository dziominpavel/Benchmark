// Кнопка «Назад» в шапке: возврат на предыдущий экран внутри приложения.
// Номер шага цепочки лежит в history.state записи (brandNavIdx): первый
// вход в приложение — 0, каждая следующая страница внутри — +1. Клик при
// шаге > 0 уходит в history.back() (браузер восстанавливает состояние
// предыдущего экрана: фильтры доски, скролл), иначе работает обычный
// адрес «/» у ссылки — прямой вход и отключённый JS ведут на главную.
// Подключается defer на всех страницах, включая главную: иначе цепочка
// началась бы не с неё, и шаг главной не зафиксировался бы.
(function () {
  var STATE_KEY = 'brandNavIdx';
  var STORAGE_KEY = 'benchmarkBrandNavIdx';

  function readStored() {
    try {
      var value = Number(sessionStorage.getItem(STORAGE_KEY));
      return Number.isInteger(value) && value >= 0 ? value : -1;
    } catch (e) { return -1; }
  }

  function writeStored(idx) {
    try { sessionStorage.setItem(STORAGE_KEY, String(idx)); } catch (e) { /* приватный режим */ }
  }

  function currentIdx() {
    var state = history.state;
    if (state && Number.isInteger(state[STATE_KEY])) return state[STATE_KEY];
    return -1;
  }

  function navType() {
    try {
      var entries = performance.getEntriesByType && performance.getEntriesByType('navigation');
      return entries && entries[0] ? entries[0].type : '';
    } catch (e) { return ''; }
  }

  // Корень приложения по текущему адресу: локально "/" — страницы ниже,
  // в зеркале "/apps/<slug>/" — страницы ниже; главная сама есть корень.
  function appRootPath() {
    var path = location.pathname;
    var markers = ['/model/', '/offers', '/providers', '/routers', '/methodology', '/changelog'];
    for (var i = 0; i < markers.length; i++) {
      var pos = path.indexOf(markers[i]);
      if (pos >= 0) return path.slice(0, pos + 1);
    }
    return path;
  }

  // Предыдущая страница была внутри приложения (не портал, не внешний
  // сайт, не пустой referrer): только тогда свежий переход продолжает
  // цепочку. Прямой вход и вход с портала начинают цепочку с нуля —
  // иначе шаг из sessionStorage той же вкладки уводил бы «назад» наружу.
  function isInternalReferrer() {
    if (!document.referrer || document.referrer === location.href) return false;
    var ref;
    try { ref = new URL(document.referrer); } catch (e) { return false; }
    if (ref.origin !== location.origin) return false;
    var root = appRootPath();
    return ref.pathname === root || ref.pathname.indexOf(root) === 0;
  }

  function assignIdx() {
    var idx = currentIdx();
    if (idx < 0) {
      var type = navType();
      if (type === 'reload' || type === 'back_forward') {
        var stored = readStored();
        idx = stored >= 0 ? stored : 0;
      } else if (isInternalReferrer()) {
        idx = readStored() + 1;
      } else {
        idx = 0;
      }
      try {
        var state = history.state || {};
        state[STATE_KEY] = idx;
        history.replaceState(state, '');
      } catch (e) { return -1; }
    }
    writeStored(idx);
    return idx;
  }

  assignIdx();

  // Возврат/вперёд из bfcache: запись истории уже несёт свой номер шага —
  // синхронизируем с ним «последний известный», чтобы следующий свежий
  // переход внутри приложения продолжил цепочку от правильного места.
  window.addEventListener('pageshow', function () {
    if (currentIdx() < 0) assignIdx();
    else writeStored(currentIdx());
  });

  document.addEventListener('click', function (event) {
    var target = event.target;
    if (!target || typeof target.closest !== 'function') return;
    if (!target.closest('[data-brand-back]')) return;
    if (currentIdx() > 0) {
      event.preventDefault();
      history.back();
    }
  });
})();
