(() => {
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
      if (params.get('next') === 'course-notes') location.replace('course-notes.html');
      else location.replace(user.role === 'editor' ? 'settings.html' : 'index.html');
    });
  }

  const controls = document.getElementById('account-controls');
  if (controls) {
    const summary = document.getElementById('account-summary');
    const loginLink = document.getElementById('account-login');
    const usernameForm = document.getElementById('username-form');
    const passwordForm = document.getElementById('password-form');
    const deleteForm = document.getElementById('delete-account-form');
    const usernameStatus = usernameForm.querySelector('[role="status"]');
    const passwordStatus = passwordForm.querySelector('[role="status"]');
    const deleteStatus = deleteForm.querySelector('[role="status"]');
    let currentUsername;
    const showUsername = username => {
      currentUsername = username;
      summary.textContent = '当前账号 · ' + username;
      usernameForm.elements.username.value = username;
    };
    request('me').then(({ user }) => {
      if (user?.id) {
        showUsername(user.username);
        controls.hidden = false;
      } else {
        summary.textContent = '登录后可以管理账号。';
        loginLink.hidden = false;
      }
    }).catch(() => {
      summary.dataset.error = 'true';
      summary.textContent = '无法读取账号，请刷新后重试。';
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
