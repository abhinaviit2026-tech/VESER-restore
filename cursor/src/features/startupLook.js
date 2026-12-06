export function startupLook(surface, height = 0.5) {
  const view = surface.ownerDocument.defaultView;
  const timers = [0.24, 0.76, 0.5].map((fraction, index) => setTimeout(() => {
    const bounds = surface.getBoundingClientRect();
    if (bounds.width && bounds.height) {
      surface.dispatchEvent(new view.PointerEvent('pointermove', {
        clientX: bounds.left + bounds.width * fraction,
        clientY: bounds.top + bounds.height * height,
        pointerType: 'mouse', bubbles: true,
      }));
    }
    if (index === 2) stop();
  }, [0, 690, 1390][index]));

  function stop(event) {
    if (event && !event.isTrusted) return;
    timers.forEach(clearTimeout);
    view.removeEventListener('pointermove', stop, true);
    view.removeEventListener('pointerdown', stop, true);
  }
  view.addEventListener('pointermove', stop, true);
  view.addEventListener('pointerdown', stop, true);
  return stop;
}
