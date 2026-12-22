// Share the first-visit flag across public pages, including visits without an account.
(() => {
  'use strict';
  const seenKey = 'homepage.welcomeLetter.seen';
  let seenHere = false;
  const english = () => document.documentElement.lang === 'en';
  const label = (zh, en) => english() ? en : zh;
  const clean = value => typeof value === 'string' ? value.trim() : '';
  function seen() {
    if (seenHere) return true;
    try { return localStorage.getItem(seenKey) === '1'; }
    catch {
      try { return sessionStorage.getItem(seenKey) === '1'; }
      catch { return false; }
    }
  }
  function markSeen() {
    seenHere = true;
    try { localStorage.setItem(seenKey, '1'); }
    catch {
      try { sessionStorage.setItem(seenKey, '1'); } catch { /* In-memory only. */ }
    }
  }

  function button() {
    const el = document.createElement('button');
    el.type = 'button';
    el.className = 'notice-bell';
    el.setAttribute('aria-haspopup', 'dialog');
    el.setAttribute('aria-label', '告示信');
    el.title = '告示信';
    el.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5.5 10a6.5 6.5 0 0 1 13 0c0 3.1.65 4.9 2 6.4.5.6.12 1.6-.7 1.6H4.2c-.82 0-1.2-1-.7-1.6 1.35-1.5 2-3.3 2-6.4ZM9.7 20.5a2.8 2.8 0 0 0 4.6 0M12 2v1.5"/></svg>';
    return el;
  }
  window.SiteNotice = { button };
  // Standalone form headers already contain their language switch. The shared
  // navigation creates its own button before cloning the mobile drawer.
  document.querySelectorAll('.language-toggle').forEach(toggle => toggle.before(button()));

  function show(profile, { automatic = false, preview = false, failed = false } = {}) {
    const zh = clean(profile?.noticeZh), en = clean(profile?.noticeEn);
    if (automatic && (seen() || (!zh && !en) || document.querySelector('dialog[open]'))) return;
    if (document.querySelector('.visitor-letter[open]')) return;
    const dialog = document.createElement('dialog');
    dialog.className = 'visitor-letter';
    dialog.setAttribute('aria-labelledby', 'letter-heading');
    dialog.setAttribute('translate', 'no');
    dialog.innerHTML = `
      <div class="letter-head">
        <svg class="letter-envelope" viewBox="0 0 28 24" aria-hidden="true">
          <path d="M2 10 14 2l12 8v12H2zM2 10l12 7 12-7M2 22l9-7m6 0 9 7"/>
        </svg>
        <h2 id="letter-heading"></h2>
        <button class="letter-close" type="button" autofocus><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg></button>
      </div>
      <div class="letter-body" tabindex="0"></div>
      <div class="letter-actions">
        <button class="letter-language" type="button"></button>
        <button class="letter-done" type="button"></button>
      </div>`;
    const body = dialog.querySelector('.letter-body');
    const switcher = dialog.querySelector('.letter-language');
    const close = dialog.querySelector('.letter-close');
    const done = dialog.querySelector('.letter-done');
    let useEnglish = en ? !zh || english() : !zh && english();
    function render() {
      const text = useEnglish ? en : zh;
      const title = useEnglish ? 'A letter to visitors' : '致访客的一封信';
      dialog.lang = useEnglish ? 'en' : 'zh-CN';
      dialog.querySelector('h2').textContent = title;
      body.textContent = text || (failed ? label('告示信暂时无法读取，请稍后重试。', 'Unable to load the letter. Please try again.')
        : preview ? label('请先填写告示信。', 'Write your letter before previewing it.')
        : label('暂无告示。', 'No announcements yet.'));
      body.scrollTop = 0;
      switcher.hidden = !zh || !en;
      switcher.textContent = useEnglish ? '中文' : 'English';
      close.setAttribute('aria-label', label('关闭', 'Close'));
      done.textContent = preview ? label('继续编辑', 'Back to editing') : label('知道了', 'Got it');
    }
    switcher.addEventListener('click', () => { useEnglish = !useEnglish; render(); });
    for (const control of [close, done]) control.addEventListener('click', () => dialog.close());
    dialog.addEventListener('click', event => {
      if (event.target !== dialog) return;
      const rect = dialog.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX > rect.right ||
          event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
    });
    dialog.addEventListener('close', () => dialog.remove(), { once: true });
    render();
    document.body.append(dialog);
    dialog.showModal();
    if ((zh || en) && !preview) markSeen();
  }

  async function readLetter() {
    if (window.SiteStorage) return SiteStorage.profile({ hydrate: false });
    // Sign-in pages do not load the full content editor.
    let response = await fetch('api/state', { cache: 'no-store' });
    if ([404, 405, 501].includes(response.status)) response = await fetch('data/site.json');
    if (!response.ok) throw new Error('Letter unavailable');
    return (await response.json()).profile;
  }
  document.addEventListener('click', async event => {
    if (event.target.closest('[data-notice-preview]')) {
      const form = document.getElementById('profile-form');
      show({ noticeZh: form.elements.noticeZh.value, noticeEn: form.elements.noticeEn.value }, { preview: true });
      return;
    }
    if (!event.target.closest('.notice-bell')) return;
    try { show(await readLetter()); }
    catch { show(null, { failed: true }); }
  });
  document.addEventListener('DOMContentLoaded', async () => {
    if (seen() || !window.SiteStorage ||
        !document.querySelector('[data-site-navigation], .news-page-header, #root')) return;
    await SiteStorage.ready;
    if (SiteStorage.mode !== 'error') show(SiteStorage.notice, { automatic: true });
  }, { once: true });
})();
