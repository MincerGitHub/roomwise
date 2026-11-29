/** Native buttons keep their behavior; only a registered CSS number animates. */
export function installPressFeedback(root: HTMLElement) {
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  const animations = new Map<HTMLElement, Animation>();
  let held: HTMLElement | null = null;

  function buttonFrom(target: EventTarget | null) {
    const button = target instanceof Element ? target.closest<HTMLButtonElement>('button') : null;
    return button && root.contains(button) && !button.disabled && button.getAttribute('aria-disabled') !== 'true'
      && !button.classList.contains('context-menu-dismiss') ? button : null;
  }

  function animate(button: HTMLElement, frames: Keyframe[], options: KeyframeAnimationOptions) {
    animations.get(button)?.cancel();
    const animation = button.animate(frames, options);
    animations.set(button, animation);
    animation.onfinish = () => {
      if (animations.get(button) === animation && held !== button) {
        animation.cancel();
        animations.delete(button);
      }
    };
  }

  function press(button: HTMLElement) {
    if (reducedMotion.matches || held === button) return;
    release();
    const current = getComputedStyle(button).getPropertyValue('--press-scale').trim() || '1';
    held = button;
    animate(button, [{'--press-scale': current}, {'--press-scale': '.965'}], {
      duration: 100, easing: 'cubic-bezier(.2,.8,.3,1)', fill: 'forwards',
    });
  }

  function release() {
    const button = held;
    held = null;
    if (!button) return;
    if (reducedMotion.matches || !button.isConnected) {
      animations.get(button)?.cancel();
      animations.delete(button);
      return;
    }
    const start = Number(getComputedStyle(button).getPropertyValue('--press-scale')) || .965;
    // Analytic damped spring: mass 1, stiffness 440, damping 26.
    // Initial displacement is continuous with the held state; overshoot is tiny.
    const frames: Keyframe[] = [];
    const damping = 13, frequency = Math.sqrt(440 - damping * damping);
    for (let step = 0; step <= 36; step++) {
      const seconds = step / 36 * .52;
      const displacement = (start - 1) * Math.exp(-damping * seconds)
        * (Math.cos(frequency * seconds) + damping / frequency * Math.sin(frequency * seconds));
      frames.push({'--press-scale': String(step === 36 ? 1 : 1 + displacement), offset: step / 36});
    }
    animate(button, frames, {duration: 520, easing: 'linear', fill: 'forwards'});
  }

  const pointerDown = (event: PointerEvent) => {
    if (event.button === 0) {const button = buttonFrom(event.target); if (button) press(button);}
  };
  const keyDown = (event: KeyboardEvent) => {
    if (!event.repeat && (event.key === ' ' || event.key === 'Enter')) {
      const button = buttonFrom(event.target); if (button) press(button);
    }
  };
  const keyUp = (event: KeyboardEvent) => {if (event.key === ' ' || event.key === 'Enter') release();};
  const reset = () => {
    held = null;
    animations.forEach(animation => animation.cancel());
    animations.clear();
  };
  root.addEventListener('pointerdown', pointerDown, true);
  root.addEventListener('keydown', keyDown, true);
  window.addEventListener('pointerup', release, true);
  window.addEventListener('pointercancel', release, true);
  window.addEventListener('keyup', keyUp, true);
  window.addEventListener('blur', reset);
  reducedMotion.addEventListener('change', reset);
  return () => {
    reset();
    root.removeEventListener('pointerdown', pointerDown, true);
    root.removeEventListener('keydown', keyDown, true);
    window.removeEventListener('pointerup', release, true);
    window.removeEventListener('pointercancel', release, true);
    window.removeEventListener('keyup', keyUp, true);
    window.removeEventListener('blur', reset);
    reducedMotion.removeEventListener('change', reset);
  };
}
