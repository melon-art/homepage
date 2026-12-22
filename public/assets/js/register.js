(() => {
  const form = document.getElementById('register-form');
  const status = document.getElementById('status');
  const backLink = document.getElementById('register-back');
  const params = new URLSearchParams(location.search);
  const switching = params.has('switch');
  const next = params.get('next');
  if (next === 'social' || next === 'messages') backLink.href = 'login.html?next=' + next;
  if (switching) {
    backLink.href = 'login.html?switch=1';
    backLink.textContent = '返回切换账号';
  }

  const fields = form.elements;
  const submit = form.querySelector('[type=submit]');
  const picker = createPlanetAvatar(form, () => fields.username.value, status);
  fields.username.addEventListener('input', picker.preview);
  function updateMode() {
    const random = fields.numberMode.value === 'random';
    fields.planetCode.disabled = random;
    document.getElementById('code-field').hidden = random;
    document.getElementById('code-help').textContent = random
      ? '编号在星图上公开，默认随机分配六位。'
      : '编号在星图上公开，英文字母统一显示为大写。';
  }
  for (const radio of fields.numberMode) radio.addEventListener('change', updateMode);
  updateMode();
  picker.preview();

  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (submit.disabled) return;
    status.dataset.success = 'false';
    status.textContent = '正在注册…';
    const data = {
      username: fields.username.value, password: fields.password.value,
      avatar: picker.value || '', showAvatar: fields.showAvatar.checked,
      planetCode: fields.planetCode.disabled ? '' : fields.planetCode.value,
    };
    const customized = data.avatar || data.showAvatar || data.planetCode;
    form.inert = submit.disabled = true;
    try {
      // An old server must not silently discard the user's planet settings.
      const response = await fetch(customized ? 'api/auth/register-planet' : 'api/auth/register', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'same-origin',
        body: JSON.stringify(data),
      });
      const value = await response.json().catch(() => ({}));
      if (customized && (response.status === 404 || (response.status === 403 && value.error !== '请求来源无效。'))) {
        throw new Error('当前服务尚未支持星球设置。请重启网站服务后重试，已填写的内容会保留。');
      }
      if (!response.ok) throw new Error(value.error || '注册失败。');
      status.dataset.success = 'true';
      status.textContent = '注册成功，请登录。';
      form.reset();
      updateMode();
      await picker.load('');
    } catch (error) {
      status.textContent = error.message;
    } finally {
      form.inert = submit.disabled = false;
    }
  });
})();
