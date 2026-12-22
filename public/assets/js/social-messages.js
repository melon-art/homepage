(() => {
  'use strict';
  const form = document.getElementById('message-form');
  const login = document.getElementById('message-login');
  const input = document.getElementById('message-body');
  const meter = document.getElementById('message-length');
  const submit = form.querySelector('button');
  const status = document.getElementById('message-status');
  const count = document.getElementById('message-count');
  const list = document.getElementById('message-list');
  const more = document.getElementById('message-more');
  const retry = document.getElementById('message-retry');
  const date = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' });
  let me = null, busy = false, cursor = null;
  login.href = SitePages.entryURL('login.html?next=messages');

  function feedback(message, error = false) {
    status.textContent = message;
    status.dataset.error = String(error);
  }

  function measure(field = input, counter = meter, button = submit) {
    const length = Array.from(field.value).length;
    counter.textContent = length + ' / 500';
    counter.dataset.error = String(length > 500);
    button.disabled = field.readOnly || !field.value.trim() || length > 500;
  }
  input.addEventListener('input', () => measure());

  function setBusy(value) {
    busy = value;
    input.readOnly = more.disabled = retry.disabled = value;
    list.inert = value;
    measure();
  }

  function planetIcon(entry) {
    const icon = document.createElement(entry.initial ? 'span' : 'img');
    icon.className = 'message-planet';
    icon.setAttribute('aria-hidden', 'true');
    if (entry.initial) {
      icon.textContent = entry.initial;
    } else {
      const surface = 'assets/social/planet-' + (parseInt(entry.planet.slice(10, 14), 16) % 6) + '.webp';
      icon.alt = '';
      icon.loading = 'lazy';
      icon.src = entry.photo ? 'api/social/avatar/' + entry.planet : surface;
      if (entry.photo) icon.addEventListener('error', () => { icon.src = surface; }, { once: true });
    }
    return icon;
  }

  function renderEntry(entry, deleteComment) {
    const item = document.createElement('li');
    const content = document.createElement('div');
    const meta = document.createElement('div');
    meta.className = 'message-meta';
    const author = document.createElement('strong');
    author.textContent = '星球 ' + entry.code;
    const time = document.createElement('time');
    const created = new Date(entry.createdAt * 1000);
    time.dateTime = created.toISOString();
    time.textContent = date.format(created);
    meta.append(author, time);
    if (entry.planet === me?.planet) {
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.textContent = '删除';
      remove.onclick = () => {
        if (deleteComment) {
          if (confirm('确定删除这条评论？')) deleteComment(entry.id);
        } else if (confirm('确定删除这条留言及其全部评论和点赞？')) {
          save({ deleteId: entry.id });
        }
      };
      meta.append(remove);
    }
    const body = document.createElement('p');
    body.textContent = entry.body;
    content.append(meta, body);
    if (!deleteComment && 'likes' in entry) attachThread(content, entry);
    item.append(planetIcon(entry), content);
    return item;
  }

  async function load(append = false, notice = '') {
    if (busy) return;
    setBusy(true);
    feedback(notice || '正在读取留言…');
    retry.hidden = true;
    try {
      const query = append ? '?before=' + cursor : '';
      const response = await fetch('api/social/messages' + query, { cache: 'no-store' });
      if (response.status === 404 && ['127.0.0.1', 'localhost', '[::1]'].includes(location.hostname)) {
        feedback('请重启本地网站服务后重新加载留言。', true);
        retry.hidden = false;
        return;
      }
      if (!response.ok) throw new Error();
      const data = await response.json();
      if (me && data.me?.planet !== me.planet) {
        location.reload();
        return;
      }
      me = data.me;
      form.hidden = !me;
      login.hidden = !!me;
      if (me) document.getElementById('message-author').textContent = '以星球 ' + me.code + ' 公开留言';
      count.textContent = data.total + ' 条';
      if (!append) list.replaceChildren();
      list.append(...data.messages.map(entry => renderEntry(entry)));
      cursor = data.messages.at(-1)?.id;
      more.hidden = !data.more;
      if (data.messages.length && !('likes' in data.messages[0]) && ['127.0.0.1', 'localhost', '[::1]'].includes(location.hostname)) {
        feedback(notice + '重启本地网站服务后即可使用评论和点赞。');
      } else feedback(data.total ? notice : '暂无留言');
    } catch {
      feedback(notice + '暂时无法读取留言，请重试。', true);
      retry.hidden = false;
    } finally {
      setBusy(false);
    }
  }

  async function post(change) {
    const response = await fetch('api/social/messages', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ planet: me.planet, ...change }),
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) {
      if (response.status === 401) login.hidden = false;
      throw new Error(result.error || '操作失败，请稍后重试。');
    }
    return result;
  }

  async function save(change) {
    if (busy || !me) return;
    const posting = 'body' in change;
    setBusy(true);
    feedback(posting ? '正在发布…' : '正在删除…');
    try {
      await post(change);
      if (posting) input.value = '';
    } catch (error) {
      if (error instanceof TypeError) {
        feedback('连接中断，请先刷新留言列表确认结果。', true);
        retry.hidden = false;
      } else feedback(error.message, true);
      return;
    } finally {
      setBusy(false);
    }
    await load(false, posting ? '留言已发布。' : '留言已删除。');
  }

  function attachThread(content, entry) {
    const fragment = document.getElementById('message-interactions').content.cloneNode(true);
    const find = selector => fragment.querySelector(selector);
    const like = find('.message-like');
    const toggle = find('.message-discuss');
    const thread = find('.message-thread');
    const notice = find('.thread-status');
    const commentStatus = find('.comment-status');
    const comments = find('ol');
    const editor = find('form');
    const field = find('textarea');
    const counter = find('.comment-length');
    const send = find('form button');
    const older = find('.comment-more');
    const signIn = find('.comment-login');
    let before, pending = false;
    thread.id = 'comments-' + entry.id;
    toggle.setAttribute('aria-controls', thread.id);
    signIn.href = login.href;
    signIn.hidden = !!me;
    editor.hidden = !me;
    if (me) {
      field.id = 'comment-body-' + entry.id;
      counter.id = 'comment-length-' + entry.id;
      field.setAttribute('aria-describedby', counter.id);
      const label = find('label');
      label.htmlFor = field.id;
      label.textContent = '以星球 ' + me.code + ' 公开评论';
      field.oninput = () => measure(field, counter, send);
      measure(field, counter, send);
    }

    function updateCounts() {
      like.setAttribute('aria-pressed', String(entry.liked));
      like.querySelector('span').textContent = (entry.liked ? '已赞 ' : '点赞 ') + entry.likes;
      toggle.querySelector('span').textContent = (thread.hidden ? '评论 ' : '收起评论 ') + entry.comments;
      toggle.setAttribute('aria-expanded', String(!thread.hidden));
    }

    function lock(value) {
      pending = value;
      like.disabled = toggle.disabled = older.disabled = field.readOnly = comments.inert = value;
      measure(field, counter, send);
    }

    async function readComments(append = false) {
      const query = '?messageId=' + entry.id + (append ? '&before=' + before : '');
      commentStatus.textContent = '正在读取评论…';
      older.hidden = true;
      try {
        const response = await fetch('api/social/messages' + query, { cache: 'no-store' });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || '暂时无法读取评论。');
        if (me?.planet !== data.me?.planet) throw new Error('登录状态已改变，请刷新页面。');
        if (!append) comments.replaceChildren();
        for (const comment of data.messages) {
          comments.append(renderEntry(comment, deleteId => interact({ deleteId })));
        }
        before = data.messages.at(-1)?.id;
        entry.comments = data.total;
        updateCounts();
        commentStatus.textContent = data.total ? '' : '暂无评论';
        older.hidden = !data.more;
        older.textContent = '查看更多评论';
        older.onclick = () => showComments(true);
      } catch (error) {
        commentStatus.textContent = error instanceof TypeError ? '暂时无法读取评论。' : error.message;
        older.hidden = false;
        older.textContent = '重新加载评论';
        older.onclick = () => showComments(append);
      }
    }

    async function showComments(append) {
      if (pending) return;
      lock(true);
      try {
        await readComments(append);
      } finally {
        lock(false);
      }
    }

    async function interact(change) {
      if (pending) return;
      if (!me) {
        location.assign(login.href);
        return;
      }
      lock(true);
      notice.textContent = '';
      try {
        const result = await post({ messageId: entry.id, ...change });
        Object.assign(entry, result);
        updateCounts();
        if (!('liked' in change)) {
          if ('body' in change) field.value = '';
          await readComments();
        }
      } catch (error) {
        notice.textContent = error instanceof TypeError ? '连接中断，请刷新后确认结果。' : error.message;
      } finally {
        lock(false);
      }
    }

    like.onclick = () => interact({ liked: !entry.liked });
    toggle.onclick = () => {
      thread.hidden = !thread.hidden;
      updateCounts();
      if (!thread.hidden) showComments(false);
    };
    editor.onsubmit = event => {
      event.preventDefault();
      measure(field, counter, send);
      if (!send.disabled) interact({ body: field.value });
    };
    updateCounts();
    content.append(fragment);
  }

  form.onsubmit = event => {
    event.preventDefault();
    measure();
    if (!submit.disabled) save({ body: input.value });
  };
  more.onclick = () => load(true);
  retry.onclick = () => load();
  SiteStorage.ready.then(() => {
    if (SiteStorage.mode === 'static') feedback('静态预览未连接留言服务。');
    else load();
  });
})();
