(() => {
  const entryURL = path => window.SitePages?.entryURL(path) || path;
  for (const link of document.querySelectorAll('a[href^="account-settings.html"], a[href^="login.html"]')) {
    link.href = entryURL(link.getAttribute('href'));
  }
  async function request(path, data) {
    const options = { cache: 'no-store', credentials: 'same-origin' };
    if (data) {
      options.method = 'POST';
      options.headers = { 'Content-Type': 'application/json' };
      options.body = JSON.stringify(data);
    }
    const response = await fetch('api/auth/' + path, options);
    const value = await response.json();
    if (!response.ok) throw new Error(value.error || '请求失败，请重试。');
    return value;
  }

  async function run(button, status, action) {
    button.disabled = true;
    status.dataset.error = 'false';
    status.textContent = '正在处理…';
    try {
      await action();
    } catch (error) {
      status.dataset.error = 'true';
      status.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  }

  function bindForm(form, status, action) {
    form.addEventListener('submit', event => {
      event.preventDefault();
      const button = form.querySelector('button[type="submit"]');
      if (button.disabled) return;
      const data = Object.fromEntries(new FormData(form));
      run(button, status, () => action(data));
    });
  }

  function bindLogout(status, done) {
    const button = document.getElementById('logout-button');
    button.addEventListener('click', () => run(button, status, async () => {
      await request('logout', {});
      done();
    }));
  }

  const login = document.getElementById('login-form');
  if (login) {
    const status = document.getElementById('status');
    const session = document.getElementById('login-session');
    const params = new URLSearchParams(location.search);
    const switching = params.has('switch');
    const next = params.get('next');
    const article = params.get('article') || '';
    if (next === 'social' || next === 'messages') {
      document.getElementById('register-link').href = entryURL('register.html?next=' + next);
    }
    if (switching) {
      document.querySelector('h1').textContent = '切换账号';
      document.getElementById('register-link').href = 'register.html?switch=1';
    }
    if (params.has('signed-out')) status.textContent = '已退出登录。';
    if (params.has('account-deleted')) status.textContent = '账号已注销。';
    request('me').then(({ user }) => {
      if (!user?.id) return;
      session.querySelector('p').textContent = '当前账号 · ' + user.username;
      document.getElementById('login-session-actions').hidden = switching;
      session.hidden = false;
    }).catch(() => {});
    if (!switching) bindLogout(status, () => location.replace('login.html?signed-out=1'));
    bindForm(login, status, async data => {
      const { user } = await request('login', data);
      if (params.get('next') === 'home') location.replace(entryURL('index.html'));
      else if (params.get('next') === 'course-notes') location.replace(entryURL('course-notes.html'));
      else if (params.get('next') === 'food-comments') location.replace(entryURL('food-map-darongcheng.html') + '#food-comments');
      else if (params.get('next') === 'food-map') {
        const shop = params.get('shop') || '';
        location.replace(entryURL('food-map-darongcheng.html') + (/^[a-z]{1,24}$/.test(shop) ? '#shop-' + shop : ''));
      }
      else if (next === 'messages') location.replace(entryURL('social.html#messages'));
      else if (next === 'social') location.replace(entryURL('social.html#mine'));
      else if (next === 'blog-article' && /^[A-Za-z0-9_-]{1,100}$/.test(article)) {
        location.replace(entryURL('blog-article.html?id=' + article + '#article-comments'));
      }
      else location.replace(entryURL(user.role === 'editor' ? 'settings.html' : 'index.html'));
    });
  }

  function settingsNavigation(nav, { showEditor, canManageAccounts = false }) {
    const current = nav.dataset.settingsNav;
    const managing = current === 'account' && canManageAccounts && managementView;
    nav.innerHTML = `
      <a href="settings.html" data-item="basic">基本信息</a>
      <a href="explore-manage.html" data-item="explore">探索广场</a>
      <details class="blog-settings-menu">
        <summary>博客</summary>
        <div>
          <a href="blog-settings.html" data-item="blog">个人信息</a>
          <a href="blog-articles-settings.html" data-item="articles">文章编辑</a>
        </div>
      </details>
      <a href="account-settings.html" data-item="account" id="personal-link">账号设置</a>
      <a href="account-settings.html?manage=1" data-item="manage" id="management-link" hidden>账号管理</a>
      <a href="account-settings.html?manage=storage" data-item="storage" id="storage-link" hidden>存储空间管理</a>`;
    const personal = nav.querySelector('#personal-link');
    if (!showEditor) {
      personal.textContent = '账号';
      nav.replaceChildren(personal);
    } else {
      nav.querySelector('#management-link').hidden = !canManageAccounts;
      nav.querySelector('#storage-link').hidden = !canManageAccounts;
      const menu = nav.querySelector('details');
      const key = 'settings.blog.open';
      menu.open = current === 'blog' || current === 'articles';
      try { menu.open ||= sessionStorage.getItem(key) === '1'; } catch {}
      menu.addEventListener('toggle', () => {
        try { sessionStorage.setItem(key, menu.open ? '1' : '0'); } catch {}
      });
    }
    for (const link of nav.querySelectorAll('a')) {
      if (link.dataset.item === (managing || current)) link.setAttribute('aria-current', 'page');
      link.href = current === 'basic' && link.dataset.item === 'basic' ? '#basic-info' : entryURL(link.getAttribute('href'));
    }
    return managing;
  }

  function showManagement() {
    document.title = '账号管理 · 个人网站';
    const panel = document.getElementById('management');
    const list = document.getElementById('accounts');
    const count = document.getElementById('account-count');
    const search = document.getElementById('account-search');
    const refresh = document.getElementById('refresh-accounts');
    const status = document.getElementById('management-status');
    const template = document.getElementById('account-row');
    const date = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' });
    panel.hidden = false;
    let revision = 0;

    function filter() {
      const query = search.value.trim().toLowerCase();
      let matches = 0;
      for (const row of list.children) {
        row.hidden = !row.querySelector('bdi').textContent.toLowerCase().includes(query);
        if (!row.hidden) matches++;
      }
      count.textContent = '共 ' + list.children.length + ' 个账号' + (query ? '，匹配 ' + matches + ' 个' : '');
    }

    function render({ accounts, actorId }) {
      const fragment = document.createDocumentFragment();
      for (const account of accounts) {
        const { id, username, role, enabled, createdAt, version } = account;
        const admin = role === 'editor';
        const row = template.content.firstElementChild.cloneNode(true);
        row.querySelector('bdi').textContent = username;
        row.querySelector('.account-meta').textContent =
          '#' + id + ' · 注册于 ' + date.format(createdAt * 1000) + (enabled ? ' · 已启用' : ' · 已停用');
        const label = row.querySelector('.account-role');
        label.textContent = admin ? '管理员' : '普通用户';
        label.dataset.admin = String(admin);
        const cv = row.querySelector('select[name="cvDownload"]');
        cv.options[0].textContent = '跟随角色（' + (admin ? '允许' : '禁止') + '）';
        cv.value = account.cvDownload || 'inherit';
        cv.disabled = !enabled || id === actorId || !account.cvDownload;
        cv.dataset.id = id;
        cv.setAttribute('aria-label', '下载简历 · ' + username);
        cv.addEventListener('change', () => {
          const choice = cv.selectedOptions[0].textContent;
          if (confirm('将「' + username + '」的简历下载权限设为「' + choice + '」？')) {
            load({ actorId, id, version, cvDownload: cv.value });
          } else cv.value = account.cvDownload;
        });
        if (id === actorId || !enabled) {
          row.querySelector('.account-action').textContent = id === actorId ? '当前账号' : '';
        } else {
          const button = row.querySelector('button');
          button.dataset.id = id;
          button.textContent = admin ? '撤销管理员' : '设为管理员';
          button.setAttribute('aria-label', button.textContent + ' · ' + username);
          button.addEventListener('click', () => {
            const name = '「' + username + '」（#' + id + '）';
            const message = admin
              ? '确定撤销' + name + '的管理员权限？对方将恢复为普通用户。'
              : '确定将' + name + '设为管理员？对方重新登录后可以管理全部账号和网站内容，包括草稿及私有相册。';
            if (confirm(message)) load({ actorId, id, version, role: admin ? 'viewer' : 'editor' });
          });
        }
        fragment.append(row);
      }
      list.replaceChildren(fragment);
      filter();
    }

    function clear() {
      revision++;
      list.replaceChildren();
      count.textContent = status.textContent = '';
    }

    async function load(change) {
      const current = ++revision;
      refresh.disabled = true;
      list.inert = true;
      status.dataset.error = 'false';
      status.textContent = change ? '正在保存…' : '正在读取账号…';
      try {
        const data = await request(change?.cvDownload ? 'permissions' : change ? 'role' : 'accounts', change);
        if (current !== revision) return;
        render(data);
        status.textContent = !change ? '' : change.cvDownload ? '简历下载权限已更新。' : change.role === 'editor'
          ? '已设为管理员，对方需重新登录。' : '已恢复为普通用户。';
      } catch (error) {
        if (current !== revision) return;
        list.replaceChildren();
        count.textContent = '';
        status.dataset.error = 'true';
        status.textContent = error.message || '无法读取账号，请刷新列表。';
      } finally {
        if (current === revision) {
          refresh.disabled = false;
          list.inert = false;
          const control = change?.cvDownload ? 'select' : 'button';
          if (change) list.querySelector(control + '[data-id="' + change.id + '"]')?.focus({ preventScroll: true });
        }
      }
    }
    search.addEventListener('input', filter);
    refresh.addEventListener('click', () => load());
    document.addEventListener('visibilitychange', () => document.hidden ? clear() : load());
    addEventListener('pagehide', clear);
    load();
  }

  const nav = document.querySelector('[data-settings-nav]');
  const controls = document.getElementById('account-controls');
  const mode = new URLSearchParams(location.search).get('manage');
  const managementView = mode === 'storage' ? 'storage' : mode === '1' ? 'manage' : '';
  if (nav && !controls) {
    // Content settings already require editor access. Only account management needs a separate check.
    settingsNavigation(nav, { showEditor: true });
    request('me').then(({ user, canManageAccounts }) => {
      if (user?.role !== 'editor') settingsNavigation(nav, { showEditor: false });
      else {
        nav.querySelector('#management-link').hidden = !canManageAccounts;
        nav.querySelector('#storage-link').hidden = !canManageAccounts;
      }
    }).catch(() => {});
    return;
  }
  if (controls) {
    const account = document.getElementById('account');
    account.hidden = Boolean(managementView);
    const summary = document.getElementById('account-summary');
    const loginLink = document.getElementById('account-login');
    const usernameForm = document.getElementById('username-form');
    const planetForm = document.getElementById('planet-form');
    const passwordForm = document.getElementById('password-form');
    const deleteForm = document.getElementById('delete-account-form');
    const usernameStatus = usernameForm.querySelector('[role="status"]');
    const planetStatus = planetForm.querySelector('[role="status"]');
    const passwordStatus = passwordForm.querySelector('[role="status"]');
    const deleteStatus = deleteForm.querySelector('[role="status"]');
    let currentUsername;
    const planetFields = planetForm.querySelector('fieldset');
    const planetPicker = createPlanetAvatar(planetForm, () => currentUsername || '', planetStatus);
    const random = planetForm.elements.random;
    let planetVersion;

    async function loadPlanet(planet) {
      planetForm.elements.code.value = planet.code;
      planetForm.elements.code.disabled = random.checked = false;
      planetForm.elements.showAvatar.checked = planet.showAvatar;
      await planetPicker.load(planet.avatar);
      planetVersion = planet.version;
      planetFields.disabled = false;
      planetStatus.textContent = '';
    }
    random.onchange = () => { planetForm.elements.code.disabled = random.checked; };
    const showUsername = username => {
      currentUsername = username;
      summary.textContent = '当前账号 · ' + username;
      usernameForm.elements.username.value = username;
      planetPicker.preview();
    };
    request('me').then(({ user, canManageAccounts }) => {
      const view = settingsNavigation(nav, { showEditor: user?.role === 'editor', canManageAccounts });
      if (view) {
        if (view === 'storage') window.showStorageReport(() => request('storage'));
        else showManagement();
        return;
      }
      account.hidden = false;
      if (user?.id) {
        showUsername(user.username);
        request('planet').then(loadPlanet).catch(error => {
          planetStatus.dataset.error = 'true';
          planetStatus.textContent = '无法读取星体设置，请确认服务已更新后刷新。';
        });
        controls.hidden = false;
      } else {
        summary.textContent = '登录后可以管理账号。';
        loginLink.hidden = false;
      }
    }).catch(() => {
      account.hidden = false;
      summary.dataset.error = 'true';
      summary.textContent = '无法读取账号，请刷新后重试。';
    });
    bindForm(planetForm, planetStatus, async data => {
      if (!planetVersion) return;
      planetFields.disabled = true;
      try {
        const planet = await request('planet', {
          code: random.checked ? '' : data.code,
          avatar: planetPicker.value, showAvatar: planetForm.elements.showAvatar.checked, version: planetVersion,
        });
        await loadPlanet(planet);
        planetStatus.textContent = '星体设置已保存。';
      } finally {
        planetFields.disabled = false;
      }
    });
    bindForm(usernameForm, usernameStatus, async data => {
      const { username } = await request('username', data);
      showUsername(username);
      usernameStatus.textContent = '账号名已保存。';
    });
    bindForm(passwordForm, passwordStatus, async data => {
      if (data.password !== data.confirmPassword) throw new Error('两次输入的新密码不一致。');
      await request('password', data);
      passwordForm.reset();
      passwordStatus.textContent = '密码已更新，其他登录会话已退出。';
    });
    bindForm(deleteForm, deleteStatus, async ({ currentPassword }) => {
      if (!confirm('确定永久注销当前账号？此操作无法撤销。')) {
        deleteStatus.textContent = '';
        return;
      }
      await request('delete-account', { username: currentUsername, currentPassword });
      location.replace('login.html?account-deleted=1');
    });
    bindLogout(document.getElementById('logout-status'), () => location.replace('login.html?signed-out=1'));
  }

  addEventListener('pageshow', event => {
    if (event.persisted) location.reload();
  });
})();
