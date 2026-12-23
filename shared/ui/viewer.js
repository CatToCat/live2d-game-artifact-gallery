/* Shared sliding thumb for the Apple-style viewer segmented controls. */
(function () {
  'use strict';

  function activeBtn(seg) {
    return seg.querySelector('button.on') || seg.querySelector('button[aria-pressed="true"]');
  }

  function place(seg, animate) {
    const thumb = seg.querySelector(':scope > .seg-thumb');
    const btn = activeBtn(seg);
    if (!thumb) return;
    if (!btn) {
      thumb.style.transition = 'none';
      thumb.style.opacity = '0';
      return;
    }
    thumb.style.transition = animate ? '' : 'none';
    thumb.style.transform = `translateX(${btn.offsetLeft - 2}px)`;
    thumb.style.width = `${btn.offsetWidth}px`;
    thumb.style.opacity = '1';
  }

  function init(seg) {
    if (seg.dataset.segInit) return;
    seg.dataset.segInit = '1';
    if (!seg.querySelector(':scope > .seg-thumb')) {
      const thumb = document.createElement('span');
      thumb.className = 'seg-thumb';
      seg.insertBefore(thumb, seg.firstChild);
    }
    const snap = () => requestAnimationFrame(() => place(seg, false));
    snap();
    new MutationObserver(() => {
      if (activeBtn(seg)) place(seg, true);
    }).observe(seg, {subtree:true, attributes:true, attributeFilter:['class','aria-pressed']});
    window.addEventListener('resize', snap);
  }

  function scan() {
    document.querySelectorAll('.app-seg').forEach(init);
  }

  window.initAppSeg = scan;
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', scan);
  else scan();
})();
