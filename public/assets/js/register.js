(() => {
  const form = document.getElementById('register-form');
  const status = document.getElementById('status');
  const backLink = document.getElementById('register-back');
  const switching = new URLSearchParams(location.search).has('switch');
  if (switching) {
    backLink.href = 'login.html?switch=1';
    backLink.textContent = '返回切换账号';
  }

  form.addEventListener('submit', async event => {
    event.preventDefault();
    status.textContent = '正在注册…';
    try {
      const response = await fetch('api/auth/register', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'same-origin',
        body: JSON.stringify(Object.fromEntries(new FormData(form))),
      });
      const value = await response.json();
      if (!response.ok) throw new Error(value.error || '注册失败。');
      status.textContent = '注册成功，请登录。';
      form.reset();
    } catch (error) {
      status.textContent = error.message;
    }
  });
})();
