/* Article reader and public comments. */
(() => {
  'use strict';
  const params = new URLSearchParams(location.search);
  const target = document.getElementById('article-detail');
  const node = (tag, text, className) => {
    const element = document.createElement(tag);
    if (text) element.textContent = text;
    if (className) element.className = className;
    return element;
  };
  function unavailable(message) {
    target.replaceChildren(node('h1', '文章暂不可用'), node('p', message));
    target.classList.add('detail-unavailable');
  }
  function showComments(articleId) {
    const section = document.getElementById('article-comments');
    const list = document.getElementById('comment-list');
    const form = document.getElementById('comment-form');
    const login = document.getElementById('comment-login');
    const status = document.getElementById('comment-feedback');
    const listStatus = document.getElementById('comment-list-status');
    const more = document.getElementById('comment-more');
    const controls = document.getElementById('comment-controls').content;
    const dateFormat = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'long', timeStyle: 'short' });
    const loginURL = 'login.html?' + new URLSearchParams({ next: 'blog-article', article: articleId });
    let me = null;

    section.hidden = false;
    login.href = loginURL;
    if (BlogArticles.demo || window.SiteStorage?.mode === 'static') {
      listStatus.textContent = '当前预览无法连接公开评论。';
      return;
    }

    async function request(query = {}, change) {
      const params = new URLSearchParams({ articleId, ...query });
      const options = { cache: 'no-store' };
      if (change) {
        options.method = 'POST';
        options.headers = { 'Content-Type': 'application/json' };
        options.body = JSON.stringify({ planet: me, ...change });
      }
      const response = await fetch('api/blog/comments?' + params, options);
      const data = await response.json();
      if (!response.ok) {
        if (change && response.status === 401) login.hidden = false;
        throw new Error(data.error || '暂时无法连接评论服务。');
      }
      return data;
    }

    function commentAvatar(comment) {
      const fallback = node('span', comment.initial || Array.from(comment.name.trim())[0] || '访', 'comment-avatar');
      fallback.setAttribute('aria-hidden', 'true');
      if (comment.initial || !/^[a-f0-9]{24}$/.test(comment.planet)) return fallback;
      const image = node('img', '', 'comment-avatar');
      image.alt = '';
      image.loading = 'lazy';
      const surface = 'assets/social/comment-planet-' + (parseInt(comment.planet.slice(10, 14), 16) % 6) + '.webp';
      image.src = comment.photo ? 'api/social/avatar/' + comment.planet + '?size=96' : surface;
      image.addEventListener('error', () => {
        if (comment.photo && image.getAttribute('src') !== surface) image.src = surface;
        else image.replaceWith(fallback);
      });
      return image;
    }

    function bindComposer(composer, input, feedback, save) {
      const submit = composer.querySelector('[type="submit"]');
      input.addEventListener('input', () => input.setCustomValidity(''));
      composer.addEventListener('submit', async event => {
        event.preventDefault();
        if (submit.disabled) return;
        const body = input.value.trim();
        if (!body) {
          input.setCustomValidity('请填写内容。');
          input.reportValidity();
          return;
        }
        submit.disabled = input.readOnly = true;
        feedback.textContent = '';
        try {
          await save(body);
          input.value = '';
        } catch (error) {
          feedback.textContent = error.message + ' 输入仍保留。';
        } finally {
          submit.disabled = input.readOnly = false;
        }
      });
    }

    function loadPages(container, button, feedback, render, parentId) {
      let before = null;
      async function load() {
        if (button.disabled) return;
        button.disabled = true;
        try {
          const query = parentId === undefined ? {} : { parentId };
          if (before !== null) query.before = before;
          const page = await request(query);
          if (parentId === undefined && before === null) {
            me = page.me;
            login.hidden = Boolean(me);
            form.hidden = !me;
          }
          for (const entry of page.entries) {
            if (!container.querySelector('[data-comment-id="' + entry.id + '"]')) container.append(render(entry));
          }
          if (page.entries.length) before = page.entries.at(-1).id;
          container.hidden = !container.children.length;
          feedback.textContent = container.hidden && parentId === undefined ? '暂无评论' : '';
          button.hidden = !page.more;
          return true;
        } catch (_) {
          feedback.textContent = '暂时无法读取评论。';
          button.hidden = false;
          button.textContent = '重试';
          return false;
        } finally {
          button.disabled = false;
        }
      }
      const label = button.textContent;
      button.addEventListener('click', async () => {
        if (await load()) button.textContent = label;
      });
      return load;
    }

    function replyThread(comment, actions) {
      const toggle = controls.querySelector('.comment-reply-toggle').cloneNode(true);
      const thread = node('div', '', 'comment-thread');
      const replies = node('ol', '', 'comment-replies');
      const feedback = node('div', '', 'reply-feedback');
      const pageButton = node('button', '查看更多回复', 'comment-more');
      pageButton.type = 'button';
      pageButton.hidden = true;
      feedback.setAttribute('role', 'status');
      replies.setAttribute('aria-label', '回复');
      replies.hidden = true;
      thread.id = 'comment-thread-' + comment.id;
      thread.hidden = true;
      toggle.setAttribute('aria-controls', thread.id);
      const count = toggle.querySelector('span');
      count.textContent = '回复 ' + comment.replyCount;
      actions.append(toggle);
      if (me) {
        const composer = node('form', '', 'reply-form');
        const input = node('textarea');
        input.setAttribute('aria-label', '写回复');
        input.placeholder = '写回复…';
        input.rows = 3;
        input.maxLength = 1000;
        input.required = true;
        const submit = node('button', '提交回复');
        submit.type = 'submit';
        const replyStatus = node('span', '', 'reply-feedback');
        replyStatus.setAttribute('role', 'status');
        composer.append(input, submit, replyStatus);
        bindComposer(composer, input, replyStatus, async body => {
          const reply = await request({}, { body, parentId: comment.id });
          if (!replies.querySelector('[data-comment-id="' + reply.id + '"]')) replies.prepend(commentEntry(reply, true));
          replies.hidden = false;
          comment.replyCount += 1;
          count.textContent = '回复 ' + comment.replyCount;
          replyStatus.textContent = '回复已发布。';
        });
        thread.append(composer);
      } else {
        const link = node('a', '登录后回复', 'comment-login');
        link.href = loginURL;
        thread.append(link);
      }
      thread.append(feedback, replies, pageButton);
      const load = loadPages(replies, pageButton, feedback, reply => commentEntry(reply, true), comment.id);
      let loaded = false;
      toggle.addEventListener('click', async () => {
        thread.hidden = !thread.hidden;
        toggle.setAttribute('aria-expanded', String(!thread.hidden));
        if (!thread.hidden && !loaded) loaded = await load();
      });
      return thread;
    }

    function commentEntry(comment, reply = false) {
      const item = node('li', '', reply ? 'comment-reply-item' : 'comment-item');
      item.dataset.commentId = comment.id;
      const content = node('div', '', 'comment-content');
      const meta = node('div', '', 'comment-meta');
      const date = new Date(comment.createdAt * 1000);
      const time = node('time', dateFormat.format(date));
      time.dateTime = date.toISOString();
      meta.append(node('strong', comment.name), time);
      const actions = node('div', '', 'comment-entry-actions');
      const like = controls.querySelector('.comment-like').cloneNode(true);
      const likeStatus = node('div', '', 'reply-feedback');
      likeStatus.setAttribute('role', 'status');
      function showLike({ liked, likes }) {
        like.setAttribute('aria-pressed', String(liked));
        like.querySelector('span').textContent = (liked ? '已赞 ' : '点赞 ') + likes;
      }
      showLike(comment);
      like.addEventListener('click', async () => {
        if (!me) {
          location.assign(loginURL);
          return;
        }
        like.disabled = true;
        likeStatus.textContent = '';
        try {
          const updated = await request({}, { entryId: comment.id, liked: like.getAttribute('aria-pressed') !== 'true' });
          showLike(updated);
        } catch (error) {
          likeStatus.textContent = error.message;
        } finally {
          like.disabled = false;
        }
      });
      actions.append(like);
      content.append(meta, node('p', comment.body), actions, likeStatus);
      if (!reply) content.append(replyThread(comment, actions));
      item.append(commentAvatar(comment), content);
      return item;
    }

    const load = loadPages(list, more, listStatus, commentEntry);
    bindComposer(form, form.elements.namedItem('message'), status, async body => {
      const comment = await request({}, { body });
      list.prepend(commentEntry(comment));
      list.hidden = false;
      listStatus.textContent = '';
      status.textContent = '评论已发布。';
      list.firstElementChild.querySelector('.comment-reply-toggle').focus({ preventScroll: true });
    });
    load();
  }
  async function load() {
    document.getElementById('detail-demo-notice').hidden = !BlogArticles.demo;
    try {
      const articles = await BlogArticles.load();
      const article = articles.find(item => item.id === params.get('id'));
      if (!article) { unavailable('没有找到这篇文章，链接可能已失效。'); return; }
      document.title = article.title + ' · 个人博客';
      const header = node('header', '', 'detail-heading');
      header.append(node('h1', article.title));
      const meta = node('p', '', 'detail-meta');
      if (article.publishedAt) {
        const date = node('time', article.publishedAt.replaceAll('-', '.'));
        date.dateTime = article.publishedAt;
        meta.append(date);
      }
      if (BlogArticles.demo) meta.append(node('span', '演示文章'));
      header.append(meta);
      target.replaceChildren(header);
      if (article.cover) {
        const figure = node('figure', '', 'detail-cover');
        const image = node('img');
        image.alt = '';
        image.decoding = 'async';
        const fallback = node('figcaption', '封面暂时无法显示'); fallback.hidden = true;
        image.addEventListener('error', () => {
          if (image.getAttribute('src').startsWith('api/blog/image/')) {
            image.src = article.cover;
            return;
          }
          image.hidden = true;
          fallback.hidden = false;
        });
        figure.append(image, fallback);
        target.append(figure);
        const wide = figure.clientWidth * window.devicePixelRatio > 720;
        const filename = article.cover.match(/^assets\/(?:uploads|published)\/([a-f0-9]{64}\.(?:png|jpg|webp))$/)?.[1];
        image.fetchPriority = matchMedia('(width > 820px)').matches ? 'high' : 'auto';
        image.src = filename && !BlogArticles.demo && window.SiteStorage?.mode !== 'static'
          ? 'api/blog/image/' + (wide ? 'cover' : 'cover-small') + '/' + filename : article.cover;
      }
      const body = node('div', '', 'detail-body');
      const blocks = BlogArticles.demo ? article.content || [] :
        article.body.split(/\r?\n\s*\r?\n/).map(text => ({ type: 'paragraph', text }));
      if (!blocks.length) body.append(node('p', '正文待添加。'));
      for (const block of blocks) {
        const tag = block.type === 'heading' ? 'h2' : 'p';
        body.append(node(tag, block.text));
      }
      target.append(body);
      if (article.tags?.length) {
        const tags = node('ul', '', 'article-tags'); tags.setAttribute('aria-label', '文章标签');
        article.tags.forEach(tag => tags.append(node('li', tag)));
        target.append(tags);
      }
      await window.SiteStorage?.ready;
      showComments(article.id);
    } catch (_) { unavailable('文章加载失败，请刷新重试，或从顶部「个人博客」打开目录。'); }
  }
  load();
})();
