(() => {
  'use strict';

  // Page-local examples only. Titles, topics and notes are inserted as text.
  const terms = [
    { id: 'fall-2025', label: '2025 秋', courses: [
      ['数学分析', 'Mathematical Analysis', 'pine', 'wave', '极限与函数值', '把一条直线上的一个点擦掉，再在同一横坐标的上方补一个点。沿着直线从左右两侧靠近，仍会趋向原来的高度。补上的点改变了函数值，却没有改变极限。'],
      ['线性代数', 'Linear Algebra', 'clay', 'lattice', '行列式的几何意义', '把单位正方形的两条邻边分别拉长到原来的两倍和三倍，面积就变成原来的六倍。再做一次镜面反射，面积不变，行列式却会变号。'],
      ['普通物理', 'General Physics', 'ocean', 'orbits', '圆周运动中的加速度', '匀速圆周运动中，速度的大小保持不变，方向却在不断改变。取相邻两点的速度向量作差，时间间隔越短，差向量的方向就越接近指向圆心的方向。'],
      ['程序设计', 'Programming', 'ochre', 'tree', '二分查找', '在排好序的名单里查找姓名，先看中间一项，再决定保留左半边还是右半边。每次比较都能排除约一半的候选项，前提是名单按同一规则排序。']
    ] },
    { id: 'spring-2026', label: '2026 春', courses: [
      ['概率论', 'Probability Theory', 'slate', 'bell', '条件概率', '掷一次公平的六面骰子。已知结果是偶数时，只剩下 2、4、6 三种等可能的结果，其中大于 3 的有两种，所以条件概率是三分之二。'],
      ['离散数学', 'Discrete Mathematics', 'moss', 'graph', '一笔画与顶点的度', '一笔走完每条边且不重复时，途经的顶点每进入一次就要离开一次。因此，除了起点和终点，所有顶点连接的边数都必须是偶数。'],
      ['数值分析', 'Numerical Analysis', 'wine', 'mesh', '用折线近似曲线', '在曲线上选取一组点，将相邻两点依次连接。曲线弯得越厉害，折线偏离曲线就可能越明显。在这些地方增加采样点，往往比均匀加密更有效。'],
      ['电磁学', 'Electromagnetism', 'teal', 'field', '如何读电场线', '在电场线上选一点，该点的切线沿箭头的方向就是电场方向。两条电场线不能在电场非零的同一点交叉，否则那里就会有两个不同的电场方向。']
    ] },
    { id: 'fall-2026', label: '2026 秋', courses: [
      ['复变函数', 'Complex Analysis', 'clay', 'rings', '复数乘法与旋转', '在复平面上，把一个非零复数乘以虚数单位，相当于将它绕原点逆时针旋转直角，长度保持不变。连续做四次，就回到了出发点。'],
      ['数据结构', 'Data Structures', 'ocean', 'stack', '栈与队列', '一摞盘子通常从最上面拿起，最后放入的先取出，这就是栈。排队等车时，最先到达的人先上车，这就是队列。两者的区别在于取出元素的顺序。'],
      ['微分方程', 'Differential Equations', 'pine', 'flow', '从斜率场看解曲线', '在平面上选取一组网格点，按照方程给出的斜率画出短线段。从一个初始点出发，顺着这些短线段的方向走，就能粗略勾勒出一条解曲线。'],
      ['信号与系统', 'Signals and Systems', 'slate', 'signal', '叠加与相消', '两列振幅和频率相同的正弦波叠加时，如果波峰对着波峰，振幅会加倍。如果一列的波峰总对着另一列的波谷，两列波就会完全抵消。']
    ] }
  ];

  const dialog = document.querySelector('.sample-note');
  const index = document.querySelector('#term-links');
  const shelves = document.querySelector('#terms');
  function element(tag, className, text) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text) el.textContent = text;
    return el;
  }

  const editor = document.querySelector('#course-editor');
  const edit = document.querySelector('#course-edit');
  const add = document.querySelector('#course-add');
  const deleteButton = document.querySelector('#course-delete');
  let canDelete = false;
  const status = document.querySelector('#course-status');
  const samples = terms.flatMap(term => term.courses.map(([title, english, color, figure, topic, body]) =>
    ({ id: 'sample-' + figure, termId: term.id, title, english, color, figure, topic, body, variant: 0 })));
  let catalog = { revision: 0, courses: [] };
  let editing = false, writable = false, aiAvailable = false, artWritable = false, loading = 0;

  function drawCover(button, course) {
    const { title, english, color, image } = course;
    button.className = 'course-book ' + color;
    const cover = element('span', 'book-cover');
    const subtitle = element('span', 'book-subtitle', english || 'English title');
    subtitle.lang = 'en';
    cover.append(element('span', 'book-title', title || '科目标题'), subtitle);
    cover.classList.toggle('long-title', [...title].length > 6 || english.length > 26);
    cover.classList.toggle('compact-title', [...title].length > 6);
    button.title = [title, english].filter(Boolean).join(' · ');
    const lines = () => cover.insertAdjacentHTML('beforeend', CourseArt.draw(course));
    const src = typeof image === 'string' ? image : image?.path;
    if (/^assets\/(uploads|published)\/[a-f0-9]{64}\.webp$/.test(src) || src?.startsWith('data:image/webp;base64,')) {
      const img = element('img');
      img.alt = '';
      img.addEventListener('error', () => { img.remove(); lines(); }, { once: true });
      img.src = src;
      cover.append(img);
    } else lines();
    button.replaceChildren(cover);
  }

  function book(course) {
    const button = element('button');
    drawCover(button, course);
    button.type = 'button';
    button.dataset.course = course.id;
    button.id = 'book-' + course.id;
    button.setAttribute('aria-haspopup', 'dialog');
    button.setAttribute('aria-label', (editing ? '编辑' : '查看') + course.title);
    if (editing) button.append(element('span', 'edit-book', '编辑'));
    button.addEventListener('click', () => {
      if (editing) return openEditor(course);
      selectedId = course.id;
      showDetails();
      dialog.showModal();
      dialog.scrollTop = 0;
    });
    return button;
  }

  const details = document.querySelector('#note-details');
  const noteForm = document.querySelector('#note-form');
  const { overview, materials } = noteForm.elements;
  const noteEdit = document.querySelector('#note-edit');
  const noteClose = document.querySelector('#note-close');
  const noteFeedback = document.querySelector('#note-feedback');
  let courses, selectedId, noteRevision, noteSaving = false, detailsWritable = false;

  function materialLines(course) {
    const lines = (course.materials || '').split(/\r?\n/).map(line => line.trim()).filter(Boolean);
    const remaining = new Map((course.files || []).map(file => [file.title, file]));
    const items = lines.map(title => {
      const file = remaining.get(title);
      remaining.delete(title);
      return { title, file };
    });
    return items.concat([...remaining.values()].map(file => ({ title: file.title, file })));
  }

  // The catalog and the reader share the same stable course IDs and saved content.
  const readerId = new URLSearchParams(location.search).get('course');
  const readerStatus = document.querySelector('#reader-status');
  const readerContent = document.querySelector('#reader-content');
  if (readerId !== null) {
    document.querySelector('#main').hidden = true;
    document.querySelector('#course-reader').hidden = false;
    document.title = '课程资料';
  }

  let filesWritable = false;
  function materialRow({ title: line, file }) {
    const item = element('li');
    if (file) {
      CourseFiles.fileRow(item, file);
      return item;
    }
    const link = line.match(/^(?:(.+?)\s+)?(https?:\/\/\S+)$/i);
    if (link && URL.canParse(link[2])) {
      const anchor = element('a', '', link[1] || link[2]);
      anchor.href = link[2];
      anchor.target = '_blank';
      anchor.rel = 'noopener noreferrer';
      anchor.title = link[2];
      item.append(anchor);
    } else {
      item.textContent = line;
      if (filesWritable && line.length <= 200) CourseFiles.attachButton(item, line);
    }
    return item;
  }

  function renderReader(course) {
    CourseFiles.update(course, catalog.revision, filesWritable, writable);
    readerContent.hidden = !course;
    notify(readerStatus, course ? '' : '未找到这门课程，请返回课程笔记重新选择。');
    if (!course) {
      document.title = '课程资料';
      document.querySelector('#reader-back').href = SitePages.resolve('coursework');
      return;
    }
    document.title = course.title + ' · 课程资料';
    document.querySelector('#reader-back').href = SitePages.resolve('coursework') + '#book-' + encodeURIComponent(course.id);
    drawCover(document.querySelector('#reader-cover'), course);
    document.querySelector('#reader-term').textContent = terms.find(t => t.id === course.termId).label;
    document.querySelector('#reader-title').textContent = course.title;
    document.querySelector('#reader-english').textContent = course.english;
    document.querySelector('#reader-summary').hidden = !course.overview;
    document.querySelector('#reader-overview').textContent = course.overview || '';
    const items = materialLines(course);
    document.querySelector('#reader-items').replaceChildren(...items.map(materialRow));
    document.querySelector('#reader-empty').hidden = !!items.length;
    document.querySelector('#reader-note').hidden = !course.topic;
    document.querySelector('#reader-topic').textContent = course.topic || '';
    document.querySelector('#reader-body').textContent = course.body || '';
  }

  function showDetails() {
    const course = courses.get(selectedId);
    if (!course) {
      dialog.close();
      edit.focus({ preventScroll: true });
      return;
    }
    const term = terms.find(t => t.id === course.termId);
    document.querySelector('#note-term').textContent = term.label;
    document.querySelector('#note-course').textContent = course.title;
    document.querySelector('#note-english').textContent = course.english;
    document.querySelector('#note-enter').href = SitePages.entryURL('course-notes.html?course=' + encodeURIComponent(course.id));
    const summary = document.querySelector('#note-overview');
    summary.textContent = course.overview || '暂无课程概述';
    summary.classList.toggle('note-empty', !course.overview);
    const list = document.querySelector('#note-materials');
    const items = materialLines(course);
    list.replaceChildren(...items.map(item => element('li', '', item.title)));
    list.hidden = !items.length;
    document.querySelector('#note-empty').hidden = !!items.length;
    document.querySelector('#note-sample').hidden = !course.topic;
    document.querySelector('#note-title').textContent = course.topic ? '示例笔记 · ' + course.topic : '';
    document.querySelector('#note-text').textContent = course.body || '';
    noteForm.hidden = true;
    details.hidden = false;
    noteEdit.hidden = !detailsWritable;
  }

  noteEdit.addEventListener('click', () => {
    if (!detailsWritable) return;
    const course = courses.get(selectedId);
    noteRevision = catalog.revision;
    overview.defaultValue = course.overview || '';
    materials.defaultValue = course.materials || '';
    noteForm.reset();
    notify(noteFeedback);
    noteEdit.hidden = details.hidden = true;
    noteForm.hidden = false;
    updateNoteControls();
    overview.focus();
  });

  function noteChanged() {
    return !noteForm.hidden && (overview.value !== overview.defaultValue || materials.value !== materials.defaultValue);
  }
  function leaveDetails(close) {
    if (noteSaving || (noteChanged() && !confirm('放弃未保存的课程详情？'))) return;
    showDetails();
    if (!dialog.open) return;
    if (close) {
      dialog.close();
      // Saving or refreshing the catalog replaces the original book button.
      shelves.querySelector('[data-course="' + CSS.escape(selectedId) + '"]')?.focus({ preventScroll: true });
    } else {
      noteEdit.focus();
    }
  }
  document.querySelector('#note-cancel').addEventListener('click', () => leaveDetails(false));
  noteClose.addEventListener('click', () => leaveDetails(true));
  dialog.addEventListener('cancel', event => { event.preventDefault(); leaveDetails(true); });

  function updateNoteControls() {
    noteClose.disabled = noteSaving;
    const removed = !courses.has(selectedId);
    noteForm.querySelectorAll('textarea, button').forEach(control => {
      control.disabled = noteSaving || (!detailsWritable && control.id !== 'note-cancel') ||
        (removed && control.type === 'submit');
    });
    if (removed) return notify(noteFeedback, '此科目已在其他页面删除。可复制当前内容后关闭。');
    if (!noteForm.hidden && !detailsWritable) notify(noteFeedback, '当前无法保存，请检查连接和管理员登录状态。');
  }

  noteForm.addEventListener('submit', async event => {
    event.preventDefault();
    if (!detailsWritable || noteSaving || noteForm.hidden) return;
    const course = courses.get(selectedId);
    if (!course) return;
    const value = {
      id: course.id, termId: course.termId, title: course.title, english: course.english,
      color: course.color, figure: course.figure, variant: course.variant,
      keepImage: !!course.image?.path, overview: overview.value.trim(), materials: materials.value.trim()
    };
    noteSaving = true;
    updateNoteControls();
    notify(noteFeedback, '正在保存…');
    try {
      catalog = await SiteStorage.saveCourse(value, noteRevision);
      noteForm.hidden = true;
      render();
      dialog.scrollTop = 0;
      noteEdit.focus({ preventScroll: true });
    } catch (error) {
      notify(noteFeedback, error.message || '保存失败，已保留输入，请重试。');
    } finally {
      noteSaving = false;
      updateNoteControls();
    }
  });

  const groups = terms.map(term => {
    const item = element('li');
    const link = element('a');
    link.href = '#' + term.id;
    const count = element('span', 'tag-count');
    link.append(element('span', '', term.label), count);
    item.append(link);
    index.append(item);
    const section = element('section', 'term');
    section.id = term.id;
    section.tabIndex = -1;
    const heading = element('h2', '', term.label);
    heading.id = term.id + '-title';
    section.setAttribute('aria-labelledby', heading.id);
    const row = element('div', 'book-row');
    section.append(heading, row);
    shelves.append(section);
    return { row, count, term };
  });

  function render() {
    courses = new Map(samples.map(c => [c.id, c]));
    for (const saved of catalog.courses) {
      const sample = courses.get(saved.id);
      const same = sample && sample.title === saved.title && sample.english === saved.english;
      courses.set(saved.id, same ? { ...sample, ...saved } : saved);
    }
    for (const id of catalog.deletedSamples || []) courses.delete(id);
    if (readerId !== null) return renderReader(courses.get(readerId));
    edit.hidden = add.hidden = !writable;
    edit.setAttribute('aria-pressed', String(editing));
    edit.textContent = editing ? '完成' : '编辑';
    const label = document.querySelector('#sample-label');
    label.hidden = writable || ![...courses.values()].some(c => c.topic);
    label.textContent = catalog.courses.length ? '含示例课程' : '示例课程';
    for (const { row, term, count } of groups) {
      const items = [...courses.values()].filter(c => c.termId === term.id);
      count.textContent = String(items.length);
      row.replaceChildren(...items.map(book));
      if (!items.length) row.append(element('p', 'term-empty', '本学期暂无科目'));
    }
    if (dialog.open) {
      if (noteForm.hidden) showDetails();
      updateNoteControls();
    }
  }

  function notify(target, message = '') {
    target.textContent = message;
    target.hidden = !message;
  }
  let firstLoad = true;
  async function refresh() {
    const request = ++loading;
    try {
      const state = await SiteStorage.refresh();
      if (request !== loading) return;
      const allowed = SiteStorage.mode === 'file' && state.canEditCourses === true;
      document.querySelector('#course-login').hidden = SiteStorage.mode !== 'file' || !!state.user?.id ||
        !['localhost', '127.0.0.1', '[::1]'].includes(location.hostname);
      aiAvailable = allowed && state.canGenerateCourseImage;
      artWritable = allowed && state.canEditCourseArt === true;
      canDelete = allowed && state.canDeleteCourses === true;
      if (editor.open) deleteButton.hidden = !original || !allowed;
      const next = state.courseNotes || { revision: 0, courses: [] };
      const canEditDetails = allowed && state.canEditCourseDetails === true;
      const canEditFiles = allowed && state.canEditCourseFiles === true;
      if (firstLoad || allowed !== writable || canEditFiles !== filesWritable ||
          canEditDetails !== detailsWritable || catalog.revision !== next.revision) {
        filesWritable = canEditFiles;
        detailsWritable = canEditDetails;
        writable = allowed;
        if (!allowed) editing = false;
        catalog = next;
        render();
        if (firstLoad && readerId === null && location.hash.startsWith('#book-')) {
          const book = document.getElementById(location.hash.slice(1));
          book?.focus({ preventScroll: true });
          book?.scrollIntoView({ block: 'center', behavior: 'instant' });
        }
        firstLoad = false;
        markTerm();
      }
      notify(status, allowed && !canEditDetails ? '请重启本地网站服务并刷新页面，再编辑课程详情。' : '');
    } catch (_) {
      if (request !== loading) return;
      if (readerId !== null) {
        firstLoad = true;
        filesWritable = false;
        CourseFiles.update(null, 0, false, false);
        notify(readerStatus, '课程资料读取失败，请刷新重试。');
        return;
      }
      detailsWritable = writable = editing = false;
      deleteButton.hidden = true;
      render();
      notify(status, '课程目录读取失败，当前显示上次加载的内容或示例。请刷新重试。');
    }
  }

  edit.addEventListener('click', () => {
    editing = !editing;
    render();
  });
  add.addEventListener('click', () => openEditor(null));

  const form = document.querySelector('#course-form');
  const { title: nameField, english, termId } = form.elements;
  for (const term of terms) termId.add(new Option(term.label, term.id));
  const prompt = document.querySelector('#cover-prompt');
  const mode = document.querySelector('#cover-mode');
  const feedback = document.querySelector('#course-feedback');
  const generate = document.querySelector('#generate-cover');
  const undo = document.querySelector('#undo-cover');
  const preview = element('div');
  document.querySelector('#course-preview').append(preview);
  const settings = document.querySelector('#line-settings');
  const shuffle = document.querySelector('#random-cover');
  const main = document.querySelector('#line-main');
  const overlay = document.querySelector('#line-overlay');
  const cloth = document.querySelector('#line-color');
  const density = document.querySelector('#line-density');
  const angle = document.querySelector('#line-angle');
  const { figures, colors } = CourseArt;
  for (const [id, [label]] of Object.entries(figures)) {
    main.add(new Option(label, id));
    overlay.add(new Option(label, id));
  }
  for (const [id, [label]] of Object.entries(colors)) cloth.add(new Option(label, id));
  let original, expected, style, automatic, busy = false, dirty = false;
  function design(request = '', random = false) {
    return CourseArt.design(nameField.value + ' ' + english.value, request, style, random);
  }
  function syncLines() {
    const lines = style.lineArt;
    main.value = style.figure;
    overlay.value = lines?.overlay || '';
    cloth.value = style.color;
    density.value = lines?.density || 2;
    angle.value = lines?.angle ?? (style.variant ? (style.variant % 11 - 5) * 3 : 0);
    document.querySelector('#angle-value').value = angle.value + '°';
    const swatch = document.querySelector('#line-swatch');
    swatch.className = cloth.value;
    swatch.replaceChildren(preview.querySelector('svg,img').cloneNode(true));
    const names = [main, overlay].filter(el => el.value).map(el => el.selectedOptions[0].text);
    document.querySelector('#line-description').textContent = style.image ? '调整后将替换当前插图' :
      [colors[cloth.value][0], names.join(' + '), density.selectedOptions[0].text, angle.value + '°'].join(' · ');
  }
  settings.addEventListener('input', () => {
    automatic = false;
    dirty = true;
    style = {
      color: cloth.value, figure: main.value, variant: style.variant,
      lineArt: { overlay: overlay.value, density: Number(density.value), angle: Number(angle.value) }
    };
    showPreview();
    notify(feedback);
  });
  shuffle.addEventListener('click', () => {
    automatic = false;
    dirty = true;
    style = design(prompt.value.trim(), true);
    showPreview();
    notify(feedback);
  });
  function showPreview() {
    if (automatic) style = design();
    drawCover(preview, { ...style, title: nameField.value.trim(), english: english.value.trim() });
    syncLines();
    undo.hidden = !original || style === original;
  }
  function showHelp() {
    const ai = mode.value === 'ai';
    shuffle.hidden = settings.hidden = ai;
    generate.disabled = ai && !aiAvailable;
    document.querySelector('#cover-help').textContent = ai
      ? (aiAvailable ? '点击生成将仅把提示词发送给 OpenAI，可能产生费用。' : '服务端未配置 AI 生图，请使用本地线稿。')
      : '本地绘制，无需联网。可组合两种图案，留空点「换一款」随机选图。';
  }
  function openEditor(course) {
    if (!writable) return;
    form.reset();
    original = course;
    deleteButton.hidden = !course;
    expected = catalog.revision;
    automatic = !course;
    style = course;
    dirty = false;
    settings.open = false;
    termId.disabled = !!course;
    termId.value = course?.termId || index.querySelector('[aria-current]')?.hash.slice(1) || terms[0].id;
    nameField.value = course?.title || '';
    english.value = course?.english || '';
    document.querySelector('#editor-title').textContent = course ? '编辑科目' : '新增科目';
    notify(feedback);
    showHelp();
    showPreview();
    editor.showModal();
    nameField.focus();
  }
  form.addEventListener('input', event => {
    dirty = true;
    if ([nameField, english].includes(event.target)) showPreview();
  });
  mode.addEventListener('change', showHelp);
  document.querySelector('#auto-cover').addEventListener('click', () => {
    mode.value = 'local';
    showHelp();
    dirty = automatic = true;
    showPreview();
    notify(feedback);
  });
  undo.addEventListener('click', () => {
    automatic = false;
    style = original;
    showPreview();
    notify(feedback);
  });
  function setBusy(value) {
    busy = value;
    form.querySelector('fieldset').disabled = value;
    form.querySelectorAll('.course-footer button').forEach(button => { button.disabled = value; });
  }
  generate.addEventListener('click', async () => {
    const request = prompt.value.trim();
    if (!request) { notify(feedback, '请先输入插图提示词。'); prompt.focus(); return; }
    if (busy) return;
    setBusy(true);
    try {
      let next = design(request);
      if (mode.value === 'ai') {
        notify(feedback, '正在生成插图，请稍候…');
        const image = await SiteStorage.generateCourseImage(request);
        const check = new Image();
        check.src = image;
        await check.decode();
        next.image = image;
      }
      style = next;
      automatic = false;
      dirty = true;
      showPreview();
      notify(feedback, '预览已更新，保存科目后生效。');
    } catch (error) {
      notify(feedback, error.message || '生成失败，已保留原封面。');
    } finally { setBusy(false); }
  });
  function cancel() {
    if (!busy && (!dirty || confirm('放弃未保存的修改？'))) editor.close();
  }
  document.querySelector('#course-cancel').addEventListener('click', cancel);
  deleteButton.addEventListener('click', async () => {
    if (!original || !writable || busy) return;
    const { id, termId, title } = original;
    const term = terms.find(item => item.id === termId);
    if (!confirm(`确定删除 ${term.label} 的「${title}」吗？\n课程概述和资料清单也会移除，删除后无法撤销。`)) return;
    setBusy(true);
    notify(feedback, '正在删除…');
    try {
      if (!canDelete) await refresh();
      if (!canDelete) {
        notify(feedback, '当前服务无法删除科目。请重启本地网站服务并确认管理员已登录。');
        return;
      }
      const book = document.getElementById('book-' + id);
      const neighbor = book?.nextElementSibling || book?.previousElementSibling;
      catalog = await SiteStorage.saveCourse({ action: 'delete', id, termId }, expected);
      editor.close();
      render();
      const target = (neighbor && document.getElementById(neighbor.id)) || document.getElementById(termId);
      target.focus({ preventScroll: true });
      target.scrollIntoView({ block: 'center' });
      markTerm();
    } catch (error) {
      notify(feedback, error.message || '删除失败，请重试。');
    } finally { setBusy(false); }
  });
  editor.addEventListener('cancel', event => { event.preventDefault(); cancel(); });
  window.addEventListener('beforeunload', event => {
    if ((editor.open && dirty) || (dialog.open && noteChanged())) { event.preventDefault(); event.returnValue = ''; }
  });
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (busy) return;
    const title = nameField.value.trim(), en = english.value.trim();
    if (!title || !en) { notify(feedback, '请填写科目标题和英文名。'); return; }
    if (style.lineArt && !artWritable) {
      await refresh();
      if (!artWritable) {
        notify(feedback, '当前服务无法保存新版线稿。请保留此窗口，重启本机网站服务并确认管理员已登录，再点保存。');
        return;
      }
    }
    const value = {
      id: original?.id, termId: termId.value, title, english: en,
      color: style.color, figure: style.figure, variant: style.variant, lineArt: style.lineArt || null,
      keepImage: !!style.image?.path, image: typeof style.image === 'string' ? style.image : null
    };
    setBusy(true);
    notify(feedback, '正在保存…');
    try {
      catalog = await SiteStorage.saveCourse(value, expected);
      const id = original?.id || catalog.courses.at(-1).id;
      editor.close();
      render();
      const saved = [...shelves.querySelectorAll('[data-course]')].find(b => b.dataset.course === id);
      saved?.focus({ preventScroll: true });
      saved?.scrollIntoView({ block: 'nearest' });
      markTerm();
    } catch (error) {
      notify(feedback, error.message || '保存失败，请保留输入并重试。');
    } finally { setBusy(false); }
  });
  const links = [...index.querySelectorAll('a')];
  const sections = [...shelves.children];
  function markTerm() {
    if (readerId !== null) return;
    const selected = sections.find(section => '#' + section.id === location.hash);
    const atEnd = scrollY + innerHeight >= document.documentElement.scrollHeight - 2;
    const current = atEnd && (selected || scrollY > 0)
      ? (selected && selected.getBoundingClientRect().top >= 0 ? selected : sections.at(-1))
      : sections.filter(section => section.getBoundingClientRect().top <= innerHeight * .34).pop() || sections[0];
    for (const link of links) {
      if (link.hash === '#' + current.id) link.setAttribute('aria-current', 'location');
      else link.removeAttribute('aria-current');
    }
  }
  window.addEventListener('scroll', markTerm, { passive: true });
  window.addEventListener('resize', markTerm);
  window.addEventListener('hashchange', markTerm);
  SiteStorage.subscribe(refresh);
  window.addEventListener('pageshow', refresh);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
  refresh();
})();
