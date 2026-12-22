window.showStorageReport = function (request) {
  const byId = id => document.getElementById(id);
  const report = byId('storage-report');
  const status = byId('storage-status');
  const refresh = byId('storage-refresh');
  const warning = byId('storage-warning');
  const bar = report.querySelector('.disk-bar');
  document.title = '存储空间管理 · 个人网站';
  byId('storage').hidden = false;

  function size(bytes) {
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    let i = 0;
    while (bytes >= 1024 && i < units.length - 1) {
      bytes /= 1024;
      i++;
    }
    return Number(bytes.toFixed(i ? 2 : 0)) + ' ' + units[i];
  }

  function row(name, bytes, note) {
    const item = document.createElement('li');
    const label = document.createElement('span');
    const amount = document.createElement('span');
    label.textContent = name;
    amount.textContent = size(bytes);
    if (note) {
      const hint = document.createElement('small');
      hint.textContent = note;
      label.append(hint);
    }
    item.append(label, amount);
    return item;
  }

  function files(key, label, list) {
    const sum = list.reduce((total, item) => total + item.bytes, 0);
    byId(key + '-summary').textContent = label + ' · ' + list.length + ' 个 · ' + size(sum);
    const element = byId(key + '-list');
    element.replaceChildren();
    let shown = 0;
    function more() {
      for (const file of list.slice(shown, shown + 20)) {
        const date = new Date(file.modified * 1000).toLocaleDateString('zh-CN');
        element.append(row(file.name, file.bytes, file.section + ' · ' + date));
        shown++;
      }
      if (shown < list.length) {
        const next = document.createElement('li');
        const button = document.createElement('button');
        button.className = 'save-button';
        button.textContent = '显示更多';
        button.onclick = () => { next.remove(); more(); };
        next.append(button);
        element.append(next);
      }
    }
    if (list.length) more();
    else element.textContent = '暂无符合条件的附件。';
  }

  function render({ online, disk, sections, users, unassigned, large, unused, largeThreshold }) {
    const reserved = disk.total - disk.used - disk.free;
    const low = disk.free < disk.total * 0.1 || disk.free < 2 * 1024 ** 3;
    byId('storage-disk').textContent = online ? '正式站服务器磁盘' : '本机项目所在磁盘';
    byId('storage-free').textContent = '可用 ' + size(disk.free);
    byId('storage-summary').textContent = '总容量 ' + size(disk.total) + ' · 已用 ' + size(disk.used)
      + (reserved > 0 ? ' · 系统预留 ' + size(reserved) : '');
    bar.firstElementChild.style.width = (100 * (disk.total - disk.free) / disk.total) + '%';
    bar.classList.toggle('low', low);
    warning.hidden = !low;
    warning.textContent = low ? '磁盘可用空间不足' + (disk.free < 2 * 1024 ** 3 ? ' 2 GB' : ' 10%')
      + '，请检查大文件和备份。' : '';
    const entries = Object.entries(sections).sort((a, b) => b[1] - a[1]);
    byId('storage-total').textContent = size(entries.reduce((sum, [, bytes]) => sum + bytes, 0));
    byId('storage-sections').replaceChildren(...entries.map(([name, bytes]) => row(name, bytes)));
    files('large', '大文件（≥ ' + size(largeThreshold) + '）', large);
    files('unused', '未引用附件', unused);
    byId('storage-users').replaceChildren(
      ...users.sort((a, b) => b.bytes - a.bytes).map(user => row(user.username, user.bytes,
        '#' + user.id + (user.role === 'editor' ? ' · 管理员' : ' · 普通用户'))),
      row('未归属', unassigned)
    );
    status.textContent = (online ? '正式站' : '本地预览，与正式站独立') + ' · 更新于 ' + new Date().toLocaleTimeString('zh-CN');
    report.hidden = false;
  }

  let revision = 0;
  function clear() {
    revision++;
    report.hidden = true;
    for (const list of report.querySelectorAll('ul')) list.replaceChildren();
    status.textContent = '';
  }
  async function load() {
    const current = ++revision;
    refresh.disabled = true;
    status.dataset.error = 'false';
    status.textContent = '正在统计存储空间…';
    try {
      const result = await request();
      if (current === revision) render(result);
    } catch (error) {
      if (current !== revision) return;
      clear();
      status.dataset.error = 'true';
      status.textContent = error instanceof SyntaxError ? '无法读取统计数据，请确认服务已更新后刷新。' : error.message;
    } finally {
      refresh.disabled = false;
    }
  }
  refresh.addEventListener('click', load);
  addEventListener('pagehide', clear);
  addEventListener('pageshow', event => { if (event.persisted) load(); });
  load();
};
