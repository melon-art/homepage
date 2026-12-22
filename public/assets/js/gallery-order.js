/* Reorder an album by moving a photo to the highlighted position. */
window.bindGalleryOrder = function (grid, saveOrder) {
  const hint = document.getElementById('gallery-order-help');
  const cards = () => [...grid.querySelectorAll('.gallery-photo')];
  let drag, scrollFrame, suppressClick = false, saving = false;

  async function move(source, target, keyboard = false) {
    if (!target || target === source || saving || !grid.contains(source)) return;
    const items = cards();
    const from = items.indexOf(source), to = items.indexOf(target);
    if (from < 0 || to < 0) return;
    items.splice(from, 1);
    items.splice(to, 0, source);
    saving = true;
    try {
      await saveOrder(items.map(card => card.dataset.photoId));
      if (keyboard) cards().find(card => card.dataset.photoId === source.dataset.photoId)?.focus();
    } finally {
      saving = false;
    }
  }

  function locate() {
    const { x, y, ghost } = drag;
    ghost.style.transform = `translate3d(${x}px, ${y}px, 0) translate(-50%, -50%)`;
    const card = document.elementFromPoint(x, y)?.closest('.gallery-photo');
    const target = card && grid.contains(card) && card !== drag.source ? card : null;
    if (target !== drag.target) {
      drag.target?.classList.remove('order-target');
      drag.target = target;
      target?.classList.add('order-target');
    }
    if (!scrollFrame && (y < 72 || y > innerHeight - 72)) scrollFrame = requestAnimationFrame(scroll);
  }
  function scroll() {
    scrollFrame = 0;
    if (!drag?.ghost) return;
    const before = scrollY;
    const y = drag.y;
    window.scrollBy({ top: y < 72 ? -14 : y > innerHeight - 72 ? 14 : 0, behavior: 'instant' });
    if (scrollY !== before) locate();
  }
  function lift() {
    const { source } = drag;
    const ghost = source.cloneNode(true);
    ghost.inert = true;
    ghost.classList.add('order-ghost');
    ghost.style.width = Math.min(156, source.offsetWidth * .7) + 'px';
    document.body.append(ghost);
    drag.ghost = ghost;
    source.classList.add('order-source');
    grid.classList.add('ordering');
    suppressClick = true;
    locate();
  }
  function start(event, point, touch) {
    suppressClick = false;
    const source = event.target.closest('.gallery-photo');
    if (!source || drag || saving || hint.hidden || grid.getAttribute('aria-busy') === 'true') return;
    drag = { source, x: point.clientX, y: point.clientY, touch };
    if (touch) drag.timer = setTimeout(lift, 350);
  }
  function track(point) {
    const x = point.clientX, y = point.clientY;
    if (!drag.ghost) {
      if (Math.hypot(x - drag.x, y - drag.y) < 7) return;
      if (drag.touch) return finish(false);
      lift();
    }
    drag.x = x;
    drag.y = y;
    locate();
  }
  function finish(drop) {
    if (!drag) return;
    const { source, target, ghost, timer } = drag;
    drag = null;
    clearTimeout(timer);
    cancelAnimationFrame(scrollFrame);
    scrollFrame = 0;
    ghost?.remove();
    source.classList.remove('order-source');
    target?.classList.remove('order-target');
    grid.classList.remove('ordering');
    if (drop && ghost) move(source, target);
  }

  grid.addEventListener('dragstart', event => {
    if (!hint.hidden && event.target.closest('.gallery-photo')) event.preventDefault();
  });
  grid.addEventListener('pointerdown', event => {
    if (event.pointerType !== 'touch' && event.button === 0 && event.isPrimary) start(event, event, false);
  });
  window.addEventListener('pointermove', event => {
    if (drag && !drag.touch && event.isPrimary) {
      if (event.buttons & 1) track(event);
      else finish(false);
    }
  });
  window.addEventListener('pointerup', event => {
    if (drag && !drag.touch && event.button === 0) {
      if (drag.ghost) track(event);
      finish(true);
    }
  });
  window.addEventListener('pointercancel', () => { if (drag && !drag.touch) finish(false); });
  grid.addEventListener('touchstart', event => {
    if (event.touches.length === 1) start(event, event.touches[0], true);
    else finish(false);
  }, { passive: true });
  grid.addEventListener('touchmove', event => {
    if (!drag?.touch) return;
    if (drag.ghost && event.cancelable) event.preventDefault();
    track(event.touches[0]);
  }, { passive: false });
  grid.addEventListener('touchend', event => {
    if (drag?.touch && drag.ghost) {
      if (event.cancelable) event.preventDefault();
      track(event.changedTouches[0]);
    }
    if (drag?.touch) finish(true);
  });
  grid.addEventListener('touchcancel', () => finish(false));
  grid.addEventListener('contextmenu', event => { if (drag?.touch) event.preventDefault(); });
  window.addEventListener('blur', () => finish(false));
  grid.addEventListener('click', event => {
    if (saving || (suppressClick && event.detail)) {
      event.preventDefault();
      event.stopImmediatePropagation();
    }
  }, true);
  window.addEventListener('keydown', event => {
    if (event.key === 'Escape') finish(false);
    if (drag || hint.hidden || !event.altKey || grid.getAttribute('aria-busy') === 'true') return;
    const source = event.target.closest('.gallery-photo');
    const step = { ArrowUp: -1, ArrowDown: 1 }[event.key];
    if (!source || !grid.contains(source) || !step) return;
    event.preventDefault();
    const items = cards();
    move(source, items[items.indexOf(source) + step], true);
  });
  return enabled => {
    finish(false);
    hint.hidden = !enabled;
    grid.classList.toggle('can-order', enabled);
  };
};
