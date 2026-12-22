/* File entries are separate from free-form course descriptions. */
(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const editor = byId('material-editor'), form = byId('material-form');
  const add = byId('material-add'), input = byId('material-file'), name = byId('material-name');
  const feedback = byId('material-feedback'), status = byId('material-status');
  let course, revision, allowed, draft, busy = false;
  function message(node, text = '') {
    node.textContent = text;
    node.hidden = !text;
  }
  function button(label, className, handler) {
    const node = document.createElement('button');
    node.type = 'button';
    node.className = className;
    node.textContent = label;
    node.addEventListener('click', handler);
    return node;
  }
  function update(current, version, writable, admin) {
    course = current;
    revision = version;
    allowed = writable && !!current;
    if (SiteStorage.online) {
      input.accept = '.pdf,.jpg,.jpeg,.png';
      byId('material-help').textContent = '支持 PDF、JPG 和 PNG，每份不超过 100 MB。Office 文档请先导出为 PDF。保存后所有读者均可下载原件。';
    }
    add.hidden = !allowed;
    message(status, admin && !writable ? '请重启本地网站服务并刷新，再添加资料。' : '');
    byId('material-save').disabled = !allowed;
    if (editor.open && !allowed) message(feedback, '课程或编辑权限已变更，无法保存。');
    if (viewer.open && !current?.files?.some(item => item.id === active?.id)) viewer.close();
  }
  function openEditor(title = '') {
    if (!allowed || busy) return;
    draft = { course, revision, title };
    form.reset();
    name.value = title;
    name.readOnly = !!title;
    byId('material-heading').textContent = title ? '关联文件' : '添加资料';
    message(feedback);
    editor.showModal();
  }
  add.addEventListener('click', () => openEditor());
  byId('material-cancel').addEventListener('click', () => editor.close());
  editor.addEventListener('cancel', event => { if (busy) event.preventDefault(); });
  editor.addEventListener('close', () => { form.reset(); draft = null; });
  input.addEventListener('change', () => {
    message(feedback);
    const file = input.files[0];
    if (!file) return;
    if (SiteStorage.online && !/\.(pdf|jpe?g|png)$/i.test(file.name)) {
      input.value = '';
      return message(feedback, '线上支持 PDF、JPG 和 PNG，请先将 Office 文档导出为 PDF。');
    }
    if (!/\.(pdf|pptx?|jpe?g|png|docx?)$/i.test(file.name) || !file.size || file.size > 100 * 1024 * 1024) {
      input.value = '';
      return message(feedback, '请选择支持的格式，文件不能为空或超过 100 MB。');
    }
    if (!draft.title && (!name.value.trim() || name.value === draft.defaultName)) {
      name.value = draft.defaultName = file.name.replace(/\.[^.]+$/, '');
    }
  });
  function readFile(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result.split(',')[1]);
      reader.onerror = () => reject(new Error('文件读取失败，请重新选择。'));
      reader.readAsDataURL(file);
    });
  }
  async function makeFirstPage(file) {
    let task;
    try {
      const engine = await import(vendor + 'pdf.min.js');
      engine.GlobalWorkerOptions.workerSrc = vendor + 'pdf.worker.min.js';
      task = engine.getDocument({ data: new Uint8Array(await file.arrayBuffer()), isEvalSupported: false,
        cMapUrl: vendor + 'cmaps/', cMapPacked: true, standardFontDataUrl: vendor + 'standard_fonts/', wasmUrl: vendor + 'wasm/' });
      const doc = await task.promise;
      const sheet = await doc.getPage(1);
      const { width, height } = sheet.getViewport({ scale: 1 });
      const viewport = sheet.getViewport({ scale: Math.min(1600 / width, 2400 / height) });
      const canvas = document.createElement('canvas');
      canvas.width = Math.ceil(viewport.width);
      canvas.height = Math.ceil(viewport.height);
      await sheet.render({ canvas, viewport }).promise;
      const data = canvas.toDataURL('image/webp', .84);
      if (data.startsWith('data:image/webp;base64,') && data.length <= 6 * 1024 * 1024) return { data, pages: doc.numPages };
    } catch (_) {
      // The original remains readable via PDF.js even if this browser cannot encode a preview.
    } finally { task?.destroy(); }
  }
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (!allowed || busy || !draft) return;
    const file = input.files[0], title = name.value.trim();
    if (!file || !title) return message(feedback, '请选择文件并填写资料名称。');
    const { id, termId, english, color, figure, variant } = draft.course;
    busy = form.querySelector('fieldset').disabled = true;
    message(feedback, /\.(docx?|pptx?)$/i.test(file.name) ? '正在本机生成预览并保存，请稍候…' : '正在保存…');
    try {
      const firstPage = SiteStorage.online && /\.pdf$/i.test(file.name) ? await makeFirstPage(file) : undefined;
      const upload = { name: file.name, data: await readFile(file) };
      await SiteStorage.saveCourse({
        action: 'add-file', id, termId, title: draft.course.title, english, color, figure, variant,
        fileTitle: title, upload, firstPage
      }, draft.revision);
      editor.close();
    } catch (error) {
      message(feedback, error.message || '保存失败，请重试。');
    } finally {
      busy = form.querySelector('fieldset').disabled = false;
    }
  });
  window.addEventListener('beforeunload', event => {
    if (editor.open && input.files.length) { event.preventDefault(); event.returnValue = ''; }
  });

  function attachButton(item, title) {
    const attach = button('关联文件', 'material-action', () => openEditor(title));
    attach.setAttribute('aria-label', '关联文件 · ' + title);
    item.append(attach);
  }
  function fileRow(item, entry) {
    const row = document.createElement('div');
    row.className = 'material-row';
    const open = button(entry.title, 'material-open', () => showPreview(entry));
    open.setAttribute('aria-haspopup', 'dialog');
    const kind = document.createElement('span');
    kind.textContent = entry.file.name.split('.').pop().toUpperCase();
    row.append(open, kind);
    if (allowed) {
      const remove = button('移除', 'material-action', async () => {
        if (!allowed || busy || !confirm('从本课程移除文件「' + entry.title + '」？')) return;
        busy = remove.disabled = true;
        try {
          await SiteStorage.saveCourse({ action: 'remove-file', id: course.id,
            termId: course.termId, fileId: entry.id }, revision);
        } catch (error) {
          message(status, error.message || '移除失败，请刷新后重试。');
        } finally { busy = remove.disabled = false; }
      });
      remove.setAttribute('aria-label', '移除文件 · ' + entry.title);
      row.append(remove);
    }
    item.append(row);
  }

  const viewer = byId('material-preview'), stage = byId('preview-stage');
  const hint = byId('preview-feedback'), download = byId('preview-download');
  const prev = byId('preview-prev'), next = byId('preview-next'), pages = byId('preview-pages');
  const smaller = byId('preview-smaller'), larger = byId('preview-larger'), fit = byId('preview-fit');
  let active, documentTask, pdf, picture, page, zoom, renderTask, renderId = 0;
  let first, pageCount, opening, loadingImage, session = 0;
  const vendor = new URL('assets/js/pdfjs-5.6.205/', document.baseURI).href;
  function assetURL(asset) {
    if (!/^assets\/(uploads|published)\/[a-f0-9]{64}\.(bin|pdf|png|jpg)$/.test(asset.path)) throw new Error();
    return new URL(asset.path, document.baseURI).href;
  }
  async function asset(asset) {
    const response = await fetch(assetURL(asset));
    if (!response.ok) throw new Error();
    const blob = await response.blob();
    if (blob.size !== asset.size) throw new Error();
    return blob;
  }
  function controls() {
    pages.hidden = !pageCount;
    if (pageCount) {
      byId('preview-page').textContent = page + ' / ' + pageCount;
      prev.disabled = page === 1;
      next.disabled = page >= pageCount;
    }
    smaller.disabled = zoom <= 0.5;
    larger.disabled = zoom >= 3;
    fit.textContent = Math.round(zoom * 100) + '%';
  }
  async function openPDF(source, ticket) {
    const engine = await import(vendor + 'pdf.min.js');
    if (session !== ticket) return;
    engine.GlobalWorkerOptions.workerSrc = vendor + 'pdf.worker.min.js';
    const task = documentTask = engine.getDocument({
      url: assetURL(source), disableAutoFetch: true, disableStream: true,
      rangeChunkSize: 65536, cMapUrl: vendor + 'cmaps/', cMapPacked: true,
      standardFontDataUrl: vendor + 'standard_fonts/', wasmUrl: vendor + 'wasm/', isEvalSupported: false
    });
    task.onProgress = ({ loaded, total }) => {
      if (session === ticket && !first && !pdf && total && loaded > 0) {
        message(hint, '正在读取文档… ' + Math.min(100, Math.round(100 * loaded / total)) + '%');
      }
    };
    const result = await task.promise;
    if (session !== ticket) return;
    pdf = result;
    pageCount = pdf.numPages;
  }
  async function paint() {
    if (!viewer.open || !active || loadingImage) return;
    const source = active.preview || active.file;
    if (!picture && source.type.startsWith('image/')) return;
    const id = ++renderId;
    renderTask?.cancel();
    controls();
    const width = Math.max(100, stage.clientWidth - 24);
    try {
      const image = picture || (page === 1 && first);
      if (image) {
        image.style.width = Math.round(Math.min(image.naturalWidth, width) * zoom) + 'px';
        stage.replaceChildren(image);
        stage.scrollTo(0, 0);
        message(hint);
        if (picture || zoom <= 1.25) return;
      }
      if (!image) {
        stage.replaceChildren();
        message(hint, pageCount ? '正在读取第 ' + page + ' 页…' : '正在加载预览…');
      }
      if (!pdf) {
        opening ||= openPDF(source, session);
        await opening;
        if (id !== renderId) return;
        controls();
      }
      const sheet = await pdf.getPage(page);
      if (id !== renderId) return;
      const viewport = sheet.getViewport({ scale: width * zoom / sheet.getViewport({ scale: 1 }).width });
      const ratio = Math.min(2, window.devicePixelRatio || 1,
        Math.sqrt(12000000 / (viewport.width * viewport.height)));
      const canvas = document.createElement('canvas');
      canvas.width = Math.ceil(viewport.width * ratio);
      canvas.height = Math.ceil(viewport.height * ratio);
      canvas.style.width = viewport.width + 'px';
      canvas.setAttribute('aria-label', '第 ' + page + ' 页');
      renderTask = sheet.render({ canvas, viewport, transform: [ratio, 0, 0, ratio, 0, 0] });
      await renderTask.promise;
      if (id !== renderId) return;
      stage.replaceChildren(canvas);
      stage.scrollTo(0, 0);
      message(hint);
    } catch (_) {
      if (id === renderId) {
        if (!pdf) {
          opening = null;
          documentTask?.destroy();
          documentTask = null;
        }
        if (page === 1 && first) message(hint, '已显示首页图。高清预览暂时不可用，可下载原文件。');
        else message(hint, '此页无法显示，可下载原文件查看。');
      }
    }
  }
  async function showPreview(entry) {
    const ticket = ++session;
    active = entry;
    loadingImage = true;
    zoom = page = 1;
    download.disabled = false;
    byId('preview-title').textContent = entry.title;
    message(hint, '正在加载预览…');
    controls();
    viewer.showModal();
    try {
      const source = entry.preview || entry.file;
      if (source.type.startsWith('image/')) {
        const blob = await asset(source);
        if (ticket !== session) return;
        const img = new Image();
        img.alt = entry.title;
        img.src = URL.createObjectURL(blob);
        try { await img.decode(); } finally { URL.revokeObjectURL(img.src); }
        if (ticket !== session) return;
        picture = img;
      } else if (/^assets\/(uploads|published)\/[a-f0-9]{64}\.webp$/.test(entry.firstPage?.path) &&
                 Number.isSafeInteger(entry.firstPage.pages) && entry.firstPage.pages > 0) {
        const img = new Image();
        img.alt = '第 1 页';
        img.src = entry.firstPage.path;
        try {
          await img.decode();
          if (ticket !== session) return;
          first = img;
          pageCount = entry.firstPage.pages;
        } catch (_) {
          if (ticket !== session) return;
          // Missing preview images fall back to PDF.js.
        }
      }
      loadingImage = false;
      paint();
    } catch (_) {
      if (ticket === session) message(hint, '无法载入预览，请尝试下载原文件。');
    }
  }
  download.addEventListener('click', async () => {
    const entry = active;
    download.disabled = true;
    try {
      const blob = await asset(entry.file);
      if (active !== entry) return;
      const link = document.createElement('a');
      link.href = URL.createObjectURL(blob);
      link.download = entry.file.name;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 60000);
    } catch (_) {
      if (active === entry) message(hint, '原文件下载失败，请刷新后重试。');
    } finally { download.disabled = false; }
  });
  byId('preview-close').addEventListener('click', () => viewer.close());
  viewer.addEventListener('close', () => {
    loadingImage = false;
    ++session;
    ++renderId;
    renderTask?.cancel();
    documentTask?.destroy();
    stage.replaceChildren();
    active = pdf = picture = documentTask = renderTask = first = opening = pageCount = null;
  });
  prev.onclick = () => { --page; paint(); };
  next.onclick = () => { ++page; paint(); };
  smaller.onclick = () => { zoom -= .25; paint(); };
  larger.onclick = () => { zoom += .25; paint(); };
  fit.onclick = () => { zoom = 1; paint(); };
  viewer.addEventListener('keydown', event => {
    if (!pageCount) return;
    if (event.key === 'ArrowLeft') prev.click();
    if (event.key === 'ArrowRight') next.click();
  });
  let resize;
  window.addEventListener('resize', () => {
    clearTimeout(resize);
    resize = setTimeout(paint, 150);
  });
  window.CourseFiles = { update, attachButton, fileRow };
})();
