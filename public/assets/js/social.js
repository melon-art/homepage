(() => {
  'use strict';
  const sky = document.querySelector('.sky');
  const canvas = sky.querySelector('canvas');
  const count = sky.querySelector('.sky-count');
  const group = document.getElementById('planets');
  const motion = document.getElementById('motion');
  const find = document.getElementById('find');
  const join = document.getElementById('join');
  const retry = document.getElementById('retry');
  const selection = document.getElementById('selection');
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const tau = Math.PI * 2;
  const tracks = [
    { radius: .36, diameter: .19, start: Math.PI / 4, period: 84 },
    { radius: .56, diameter: .23, start: -.2, period: 123 },
    { radius: .76, diameter: .27, start: 3.93, period: 168 },
    { radius: .96, diameter: .31, start: -1.32, period: 216 }
  ];

  // Split the largest gaps in turn: 0°, 180°, 90°, 270°, 45°, 225°…
  // Every slot is independent of how many planets follow it.
  function orbitSlot(index) {
    const track = index < 4 ? 0 : 1 + (index - 4) % 3;
    let slot = index < 4 ? index : Math.floor((index - 4) / 3);
    let angle = tracks[track].start;
    for (let step = Math.PI; slot; step /= 2) {
      if (slot % 2) angle += step;
      slot = Math.floor(slot / 2);
    }
    return { ...tracks[track], angle };
  }
  let planets = [], selected = null, mine = null, hoveredSphere = null;
  let elapsed = 0, frame = 0, last = 0, paused = reduced.matches;
  let rx, ry, tilt, compact;

  SiteStorage.ready.then(() => {
    if (SiteStorage.englishName) document.querySelector('.wordmark').textContent = SiteStorage.englishName;
  });
  join.href = SitePages.entryURL('login.html?next=social');

  // Draw the engraved plate only on resize or selection. The buttons use the
  // same projection as their tracks, including on a portrait screen.
  function draw() {
    const { width, height } = canvas.getBoundingClientRect();
    const dpr = Math.min(devicePixelRatio, 2);
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    const ctx = canvas.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, width * dpr / 2, height * dpr / 2);
    const style = getComputedStyle(sky);
    const brass = style.getPropertyValue('--brass');
    const line = style.getPropertyValue('--track');
    const gold = style.getPropertyValue('--gold');
    compact = width <= 720;
    rx = width * (compact ? .40 : .435);
    ry = (height - (compact ? 275 : 200)) * .47;
    tilt = compact ? -.15 : -.34;
    const unit = Math.min(rx, ry);
    const sun = Math.max(42, Math.min(142, unit * .46));
    sky.style.setProperty('--sun', sun + 'px');
    let seed = 35;
    const random = () => (seed = seed * 16807 % 2147483647) / 2147483647;
    function dot(x, y, r) {
      ctx.beginPath();
      ctx.arc(x, y, r, 0, tau);
      ctx.fill();
    }
    function star(x, y, r) {
      ctx.beginPath();
      for (let i = 0; i < 8; i++) {
        const a = i * tau / 8, radius = i % 2 ? r * .17 : r;
        ctx.lineTo(x + Math.cos(a) * radius, y + Math.sin(a) * radius * 1.35);
      }
      ctx.fill();
    }
    ctx.fillStyle = brass;
    for (let i = 0; i < width * height / 2100; i++) {
      const x = (random() - .5) * width, y = (random() - .5) * height;
      ctx.globalAlpha = .2 + random() * .52;
      if (random() < .06) star(x, y, 2 + random() * 5);
      else dot(x, y, .28 + random() * .95);
    }
    ctx.save();
    ctx.transform(rx, ry * tilt, 0, ry, 0, 0);
    // A sparse band of dust between the middle orbits.
    for (let i = 0; i < (compact ? 750 : 2200); i++) {
      const a = random() * tau;
      const radius = .66 + (random() + random() + random() - 1.5) * .045;
      ctx.globalAlpha = .1 + random() * .56;
      dot(Math.cos(a) * radius, Math.sin(a) * radius, (.25 + random() ** 4 * 1.2) / rx);
    }
    ctx.restore();
    function orbit(radius, color, opacity, dash = []) {
      ctx.beginPath();
      ctx.save();
      ctx.transform(rx, ry * tilt, 0, ry, 0, 0);
      ctx.arc(0, 0, radius, 0, tau);
      ctx.restore();
      ctx.strokeStyle = color;
      ctx.lineWidth = 1;
      ctx.setLineDash(dash);
      ctx.globalAlpha = opacity;
      ctx.stroke();
      ctx.setLineDash([]);
    }
    orbit(1.26, line, .32);
    orbit(1.29, line, .36, [2, 6]);
    orbit(1.1, line, .48, [4, 6]);
    orbit(.46, line, .45, [2, 5]);
    for (const { radius } of tracks) {
      const active = selected?.radius === radius;
      orbit(radius, active ? gold : line, active ? .95 : .73);
    }
    ctx.strokeStyle = brass;
    ctx.lineWidth = .8;
    for (let i = 0; i < 360; i++) {
      const a = i * tau / 360;
      const x = Math.cos(a), y = Math.sin(a);
      const length = i % 30 === 0 ? 12 : i % 5 === 0 ? 6 : 2;
      const left = .96 * rx * x, top = .96 * ry * (y + tilt * x);
      ctx.globalAlpha = i % 5 ? .4 : .78;
      ctx.beginPath();
      ctx.moveTo(left, top);
      ctx.lineTo(left + length * x, top + length * y);
      ctx.stroke();
      if (i % 30 === 0) star(left, top, 3);
    }
    const halo = ctx.createRadialGradient(0, 0, 0, 0, 0, sun * 1.5);
    halo.addColorStop(0, '#ffbe4e');
    halo.addColorStop(.34, '#ffce6a80');
    halo.addColorStop(1, '#ffecb400');
    ctx.fillStyle = halo;
    ctx.globalAlpha = 1;
    dot(0, 0, sun * 1.5);
    ctx.strokeStyle = '#d7902b';
    for (let i = 0; i < 240; i++) {
      const a = i * tau / 240;
      const len = (.55 + random() * .19 + (i % 10 ? 0 : .15)) * sun;
      ctx.globalAlpha = .23 + random() * .4;
      ctx.beginPath();
      ctx.moveTo(.53 * sun * Math.cos(a), .53 * sun * Math.sin(a));
      ctx.lineTo(len * Math.cos(a), len * Math.sin(a));
      ctx.stroke();
    }
    // Bound the common reference length, keeping all four sizes proportional.
    const base = Math.min(116 / tracks[3].diameter, Math.max(22 / tracks[0].diameter, unit));
    for (const planet of planets) {
      planet.button.style.setProperty('--size', base * planet.diameter + 'px');
    }
    position();
  }

  function position() {
    for (const planet of planets) {
      const angle = planet.angle + elapsed * tau / planet.period;
      const x = Math.cos(angle) * planet.radius;
      const y = Math.sin(angle) * planet.radius + tilt * x;
      planet.button.style.transform = 'translate(' + x * rx + 'px,' + y * ry + 'px)';
      planet.button.classList.toggle('label-above', y > .6);
    }
  }
  function animate(now) {
    if (last) elapsed += Math.min(80, now - last) / 1000;
    last = now;
    position();
    frame = requestAnimationFrame(animate);
  }
  function syncMotion() {
    cancelAnimationFrame(frame);
    last = 0;
    motion.querySelector('span').textContent = paused ? '开始公转' : '暂停公转';
    motion.querySelector('path').setAttribute('d', paused ? 'M10 8l6 4-6 4z' : 'M10 8v8M14 8v8');
    if (!paused && planets.length && !document.hidden && !hoveredSphere) {
      frame = requestAnimationFrame(animate);
    }
  }

  function choose(planet) {
    selected = planet;
    for (const p of planets) p.button.setAttribute('aria-pressed', String(p === planet));
    selection.replaceChildren();
    if (planet) {
      const info = document.createElement('strong');
      info.textContent = planet.title + ' · ' + planet.period + ' 秒一圈';
      const close = document.createElement('button');
      close.setAttribute('aria-label', '取消选择');
      close.textContent = '×';
      close.onclick = () => { choose(null); planet.button.focus({ preventScroll: true }); };
      selection.append(info, close);
    } else if (planets.length) {
      selection.textContent = '每颗行星代表一个账号，点选可查看轨道。';
    }
    draw();
  }
  function makePlanet(key, i, keys, appearance) {
    const button = document.createElement('button');
    const title = (key === mine ? '我' : '星球') + ' ' + (appearance?.code || key.slice(0, 6).toUpperCase());
    button.className = 'planet';
    button.classList.toggle('mine', key === mine);
    button.classList.toggle('crowded', keys.length > 6);
    button.setAttribute('aria-label', key === mine ? '我的星球 ' + title.slice(2) : title);
    // Textures belong to the random public key, independently of layout.
    const textureId = parseInt(key.slice(10, 14), 16) % 6;
    const avatar = appearance?.photo || appearance?.initial;
    const ringed = !avatar && (textureId === 0 || textureId === 4);
    const planet = { button, title, key, appearance, ...orbitSlot(i) };
    function texture(src, className) {
      const image = document.createElement('img');
      image.src = src;
      image.alt = '';
      image.className = className;
      button.append(image);
      return image;
    }
    const rings = 'assets/social/rings.webp';
    const surface = 'assets/social/planet-' + textureId + '.webp';
    if (ringed) texture(rings, 'rings');
    let sphere;
    if (appearance?.initial) {
      sphere = document.createElement('b');
      sphere.className = 'sphere initial';
      sphere.textContent = appearance.initial;
      button.append(sphere);
    } else if (appearance?.photo) {
      sphere = texture('api/social/avatar/' + key, 'sphere');
      sphere.addEventListener('error', () => { sphere.src = surface; }, { once: true });
    } else {
      sphere = texture(surface, 'sphere');
    }
    sphere.draggable = false;
    sphere.onpointerenter = event => {
      if (event.pointerType !== 'mouse') return;
      hoveredSphere = sphere;
      syncMotion();
    };
    sphere.onpointerleave = sphere.onpointercancel = event => {
      if (event.pointerType !== 'mouse' || hoveredSphere !== sphere) return;
      hoveredSphere = null;
      syncMotion();
    };
    if (ringed) texture(rings, 'rings front');
    const label = document.createElement('span');
    label.textContent = title;
    button.append(label);
    button.onclick = () => choose(selected === planet ? null : planet);
    button.onkeydown = event => {
      const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
      if (!step) return;
      event.preventDefault();
      const next = planets[(i + step + planets.length) % planets.length];
      next.button.focus({ preventScroll: true });
      choose(next);
    };
    return planet;
  }
  function locate() {
    const own = planets.find(p => p.key === mine);
    if (own) {
      choose(own);
      own.button.focus({ preventScroll: true });
    }
  }
  function render(data) {
    const activeKey = selected?.key;
    const focusedKey = planets.find(p => p.button === document.activeElement)?.key;
    mine = data.mine;
    hoveredSphere = null;
    planets = data.planets.map((key, i, keys) => makePlanet(key, i, keys, data.appearance?.[key]));
    group.replaceChildren(...planets.map(p => p.button));
    const number = document.createElement('strong');
    number.textContent = planets.length;
    count.replaceChildren(number, ' 颗行星');
    find.hidden = !mine;
    join.hidden = !!mine;
    motion.hidden = !planets.length;
    choose(planets.find(p => p.key === activeKey) || null);
    if (!planets.length) selection.textContent = '还没有行星，注册后就会出现你的星球。';
    planets.find(p => p.key === focusedKey)?.button.focus({ preventScroll: true });
    syncMotion();
  }
  async function load() {
    retry.hidden = true;
    count.textContent = '正在读取星图…';
    try {
      await SiteStorage.ready;
      if (SiteStorage.mode === 'static') {
        count.textContent = '静态预览';
        selection.textContent = '此版本未连接账号服务。';
        return;
      }
      const response = await fetch('api/social/planets', { cache: 'no-store', credentials: 'same-origin' });
      if (!response.ok) throw new Error();
      render(await response.json());
      if (location.hash === '#mine') locate();
    } catch {
      count.textContent = '星图暂不可用';
      selection.textContent = '无法读取行星，请稍后重试。';
      retry.hidden = false;
    }
  }
  retry.onclick = load;
  find.onclick = locate;
  motion.onclick = () => { paused = !paused; syncMotion(); };
  reduced.addEventListener('change', () => { paused = reduced.matches; syncMotion(); });
  document.addEventListener('visibilitychange', async () => {
    syncMotion();
    if (document.hidden || SiteStorage.mode !== 'file') return;
    // A different tab can sign out, switch accounts, or change membership.
    try {
      const response = await fetch('api/social/planets', { cache: 'no-store' });
      if (!response.ok) throw new Error();
      const data = await response.json();
      if (data.mine !== mine) location.reload();
      else if (data.planets.length !== planets.length ||
          data.planets.some((key, i) => planets[i].key !== key ||
            JSON.stringify(data.appearance?.[key]) !== JSON.stringify(planets[i].appearance))) render(data);
      else {
        // A new photo can replace an old one without changing the public flags.
        for (const planet of planets) {
          if (planet.appearance?.photo) planet.button.querySelector('.sphere').src = 'api/social/avatar/' + planet.key;
        }
      }
    } catch {
      if (mine) location.reload();
    }
  });
  sky.addEventListener('keydown', event => {
    if (event.key === 'Escape' && selected) choose(null);
  });
  addEventListener('pageshow', event => { if (event.persisted) location.reload(); });
  new ResizeObserver(draw).observe(sky);
  load();
})();
