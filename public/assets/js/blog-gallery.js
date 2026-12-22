/* Gallery editing uses project files; visitors read the deployed gallery snapshot. */
(() => {
  'use strict';
  const photos = [];
  const albums = [{ id: 'unfiled', name: '未分组' }];
  const previousGroups = [
    { id: 'cc', name: 'cc' },
    { id: 'portraits', name: '写真' },
    { id: 'photography', name: '摄影' },
  ];
  const grid = document.getElementById('gallery-grid');
  const dialog = document.getElementById('gallery-lightbox');
  const largeImage = document.getElementById('lightbox-image');
  const title = document.getElementById('lightbox-title');
  const counter = document.getElementById('lightbox-counter');
  const previous = document.getElementById('lightbox-previous');
  const next = document.getElementById('lightbox-next');
  const close = document.getElementById('lightbox-close');
  const source = document.getElementById('lightbox-source');
  const remove = document.getElementById('lightbox-remove');
  const trashIcon = document.getElementById('gallery-trash-icon');
  remove.append(trashIcon.content.cloneNode(true));
  const add = document.getElementById('gallery-add');
  const fileInput = document.getElementById('gallery-files');
  const uploadStatus = document.getElementById('gallery-upload-status');
  const retry = document.getElementById('gallery-retry');
  const edit = document.getElementById('gallery-edit');
  const visibility = document.getElementById('album-visibility');
  const visibilityHelp = document.getElementById('album-visibility-help');
  const importLegacy = document.getElementById('gallery-import-legacy');
  const uploadHelp = document.getElementById('gallery-upload-help');
  const heading = document.getElementById('gallery-title');
  const newAlbum = document.getElementById('album-new');
  const createForm = document.getElementById('album-create');
  const albumName = document.getElementById('album-name');
  const createError = document.getElementById('album-create-error');
  const albumBack = document.getElementById('album-back');
  const photoAlbum = document.getElementById('lightbox-album');
  const lightboxError = document.getElementById('lightbox-error');
  const localOnly = ['127.0.0.1', 'localhost', '[::1]'].includes(location.hostname);
  let gallery, writable = false, returnFocus, activePhoto;
  let lightboxPhotos = [], selected = 0, pendingFiles = [], pendingAlbum = '';
  let activeAlbum = new URLSearchParams(location.search).get('album') || '';
  let busy = true;
  let loaded = false, editing = false;
  let previewIndex = 0, gridFrame = 0;
  const photoURL = photo => photo.url;
  const findAlbum = id => albums.find(album => album.id === id);
  const albumPhotos = id => photos.filter(photo => photo[4] === id);
  const enableOrder = bindGalleryOrder(grid, async photoIds => {
    if (!writable || !activeAlbum || busy) return;
    setBusy(true);
    try {
      await save('order-photos', { id: activeAlbum, photoIds });
      renderGallery();
      report('');
    } catch (error) {
      report('排序未保存。' + error.message, true);
    } finally { setBusy(false); }
  });
  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text) node.textContent = text;
    return node;
  }
  function report(message, error = false) {
    uploadStatus.textContent = message;
    uploadStatus.classList.toggle('is-error', error);
    uploadStatus.hidden = !message;
  }
  function setBusy(value) {
    busy = value;
    for (const control of [add, newAlbum, edit, retry, visibility, importLegacy]) control.disabled = value || !writable;
    grid.setAttribute('aria-busy', String(value));
  }
  function loadGallery(value) {
    gallery = value;
    albums.splice(1, albums.length - 1, ...value.albums);
    const prefix = writable ? 'api/gallery-assets/' : 'assets/gallery-published/';
    photos.length = 0;
    for (const record of value.photos) {
      const { image } = record;
      if (!image?.path?.startsWith(prefix) || !/^[a-f0-9]{64}[.](png|jpg|webp)$/.test(image.path.slice(prefix.length))) continue;
      const photo = [record.id, image.name, record.width, record.height, record.albumId];
      photo.url = image.path;
      if (writable) {
        photo.thumbnail = image.path.replace('api/gallery-assets/', 'api/gallery-assets/previews/');
      } else if (record.thumbnail !== image.path && /^assets\/gallery-published\/(?:[a-f0-9]{64}\.webp|previews\/[a-f0-9]{64}\.(png|jpg|webp))$/.test(record.thumbnail)) {
        photo.thumbnail = record.thumbnail;
      }
      photo.local = writable;
      photos.push(photo);
    }
  }
  async function save(action, value) {
    loadGallery(await SiteStorage.saveBlogGallery(action, value, gallery.revision));
  }
  function refreshOptions(select, selectedId) {
    select.replaceChildren(...albums.map(album => {
      const option = element('option', '', album.name);
      option.value = album.id;
      option.selected = album.id === selectedId;
      return option;
    }));
  }
  function fitGrid() {
    if (!grid.clientWidth) return;
    const styles = getComputedStyle(grid);
    const gap = parseFloat(styles.rowGap), row = parseFloat(styles.gridAutoRows);
    const items = [...grid.children];
    const spans = items.map(item => Math.ceil((item.getBoundingClientRect().height + gap) / (row + gap)));
    items.forEach((item, index) => {
      const span = `span ${spans[index]}`;
      if (item.style.gridRowEnd !== span) item.style.gridRowEnd = span;
    });
  }
  function scheduleGrid() {
    if (gridFrame) return;
    gridFrame = requestAnimationFrame(() => { gridFrame = 0; fitGrid(); });
  }
  function previewImage(photo, alt, onError) {
    const image = element('img');
    image.alt = alt;
    image.width = photo[2];
    image.height = photo[3];
    image.decoding = 'async';
    const index = previewIndex++;
    if (index >= 4) image.loading = 'lazy';
    if (index === 0) image.fetchPriority = 'high';
    image.addEventListener('load', scheduleGrid);
    image.addEventListener('error', () => onError(image));
    if (photo.thumbnail) image.src = photo.thumbnail;
    else onError(image);
    return image;
  }
  function renderPhoto(photo, collection) {
    const button = element('button', 'gallery-photo');
    button.type = 'button';
    button.dataset.photoId = photo[0];
    button.dataset.albumId = photo[4];
    button.setAttribute('aria-label', `查看大图：${photo[1]}`);
    button.setAttribute('aria-haspopup', 'dialog');
    const caption = element('span', 'gallery-caption', photo[1]);
    const image = previewImage(photo, photo[1], image => {
      image.hidden = true; button.classList.add('is-failed');
      caption.textContent = `${photo[1]} · 预览暂不可用，点击查看大图`;
      scheduleGrid();
    });
    button.append(image, caption);
    button.addEventListener('click', () => {
      lightboxPhotos = [...collection]; selected = lightboxPhotos.indexOf(photo);
      returnFocus = button;
      document.documentElement.classList.add('gallery-viewing');
      dialog.showModal(); renderLarge(); close.focus();
    });
    return button;
  }
  function albumURL(id) {
    const url = new URL(location.href);
    if (id) url.searchParams.set('album', id); else url.searchParams.delete('album');
    return url;
  }
  function setAlbum(id) {
    activeAlbum = id;
    editing = false;
    renderGallery();
  }
  function openAlbum(id) {
    history.pushState(null, '', albumURL(id));
    setAlbum(id);
    heading.focus({ preventScroll: true });
    document.getElementById('blog-gallery').scrollIntoView({ block: 'start', behavior: 'instant' });
  }
  function withDelete(card, label, name, action) {
    if (!editing) return card;
    const item = element('div', 'gallery-editable');
    Object.assign(item.dataset, card.dataset);
    const button = element('button', 'gallery-delete');
    button.append(trashIcon.content.cloneNode(true));
    button.type = 'button';
    button.setAttribute('aria-label', `${label}：${name}`);
    button.addEventListener('click', action);
    item.append(card, button);
    return item;
  }
  function photoCard(photo, collection) {
    return withDelete(renderPhoto(photo, collection), '删除照片', photo[1], () => deletePhoto(photo));
  }
  function renderAlbumDirectory(visibleAlbums) {
    const directory = document.getElementById('album-directory');
    const focusedId = directory.contains(document.activeElement) ? document.activeElement.dataset.albumId : null;
    const entries = [{ id: '', name: '全部相册' }, ...visibleAlbums];
    directory.replaceChildren(...entries.map(({ id, name }) => {
      const row = element('li');
      const button = element('button');
      button.type = 'button';
      button.dataset.albumId = id;
      button.setAttribute('aria-pressed', String(activeAlbum === id));
      button.append(element('span', '', name));
      if (id) button.append(element('span', 'tag-count', String(albumPhotos(id).length)));
      button.addEventListener('click', () => { if (activeAlbum !== id) openAlbum(id); });
      row.append(button);
      return row;
    }));
    if (focusedId !== null) {
      [...directory.querySelectorAll('button')].find(button => button.dataset.albumId === focusedId)?.focus({ preventScroll: true });
    }
    document.getElementById('album-directory-empty').hidden = !loaded || visibleAlbums.length > 0;
  }
  function renderGallery() {
    const album = findAlbum(activeAlbum);
    const overview = !activeAlbum;
    const visibleAlbums = albums.filter(item => item.id !== 'unfiled' || albumPhotos(item.id).length);
    const collection = overview ? photos : album ? albumPhotos(album.id) : [];
    enableOrder(writable && Boolean(album) && collection.length > 1);
    heading.textContent = overview ? '画廊' : album?.name || '相册暂不可用';
    document.title = `${heading.textContent} · 个人博客`;
    albumBack.hidden = overview;
    importLegacy.hidden = !localOnly || !writable || !overview;
    visibility.hidden = !writable || !album || album.id === 'unfiled';
    visibility.setAttribute('aria-pressed', String(Boolean(album?.public)));
    visibility.textContent = album?.public ? '改为私有' : '设为公开';
    visibilityHelp.hidden = visibility.hidden;
    visibilityHelp.textContent = SiteStorage.online
      ? (album?.public ? '这本相册已公开，新增照片会立即展示。' : '仅管理员可见。设为公开后，访客可以查看整本相册。')
      : album?.public
      ? '已选为公开。下次发布画廊时同步这本相册及册内照片。'
      : '当前为私有。设为公开后，下次发布画廊时会同步整本相册。';
    newAlbum.hidden = !writable || !overview;
    add.hidden = !writable || !album;
    uploadHelp.hidden = add.hidden;
    retry.hidden = add.hidden || pendingAlbum !== activeAlbum || !pendingFiles.length;
    edit.hidden = !writable || !(overview ? visibleAlbums.some(item => item.id !== 'unfiled') : collection.length);
    if (edit.hidden) editing = false;
    edit.textContent = editing ? '完成' : '编辑';
    edit.setAttribute('aria-pressed', String(editing));
    if (!overview) closeCreate();
    const context = document.getElementById('gallery-context');
    const count = document.getElementById('gallery-count');
    context.hidden = overview || Boolean(album);
    context.textContent = context.hidden ? '' : '这本相册目前无法查看。';
    count.hidden = !album;
    count.textContent = album ? `${collection.length} 张照片` : '';
    count.parentElement.hidden = overview;
    renderAlbumDirectory(visibleAlbums);
    document.getElementById('gallery-empty').hidden = !overview || visibleAlbums.length > 0 || !loaded;
    grid.classList.toggle('is-album-overview', overview);
    grid.setAttribute('aria-label', overview ? '相册与同册照片' : `${album?.name || '相册'}的照片`);
    grid.replaceChildren();
    previewIndex = 0;
    if (overview) {
      for (const [albumIndex, item] of visibleAlbums.entries()) {
        const members = albumPhotos(item.id);
        const previewPhotos = members.slice(0, 5);
        // Each album keeps its nearby sequence; its entry replaces one existing photo.
        const coverIndex = previewPhotos.length ? (albumIndex + 1) % previewPhotos.length : 0;
        const coverPhoto = previewPhotos[coverIndex];
        const cover = element('a', 'album-cover' + (coverPhoto ? '' : ' is-empty'));
        cover.href = albumURL(item.id).href;
        cover.dataset.albumId = item.id;
        cover.setAttribute('aria-label', `进入相册：${item.name}，${members.length}张照片`);
        if (coverPhoto) {
          cover.dataset.photoId = coverPhoto[0];
          const image = previewImage(coverPhoto, '', image => {
            image.hidden = true; cover.classList.add('is-empty', 'is-failed'); scheduleGrid();
          });
          cover.append(image);
        }
        const copy = element('span', 'album-cover-copy');
        copy.append(element('strong', '', item.name), element('span', '', `${members.length} 张照片`));
        cover.append(copy);
        cover.addEventListener('click', event => {
          if (event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
          event.preventDefault(); openAlbum(item.id);
        });
        const entry = item.id === 'unfiled' ? cover : withDelete(cover, '删除相册', item.name, () => deleteAlbum(item));
        if (!members.length) grid.append(entry);
        else previewPhotos.forEach((photo, index) => grid.append(index === coverIndex ? entry : renderPhoto(photo, members)));
      }
    } else if (album) grid.append(...collection.map(photo => photoCard(photo, collection)));
    document.getElementById('album-empty').hidden = overview || !album || collection.length > 0;
    fitGrid();
  }
  function renderLarge() {
    const photo = lightboxPhotos[selected]; activePhoto = photo;
    largeImage.hidden = false;
    largeImage.alt = photo[1];
    largeImage.src = photo.thumbnail || photoURL(photo);
    source.textContent = `${findAlbum(photo[4])?.name || '未分组'}`;
    remove.hidden = !activeAlbum || !photo.local;
    remove.setAttribute('aria-label', `删除照片：${photo[1]}`);
    document.getElementById('lightbox-album-label').hidden = !photo.local;
    refreshOptions(photoAlbum, photo[4]);
    lightboxError.hidden = true;
    title.textContent = photo[1]; counter.textContent = `${selected + 1} / ${lightboxPhotos.length}`;
    previous.disabled = selected === 0; next.disabled = selected === lightboxPhotos.length - 1;
    if (photo.thumbnail) {
      const original = new Image();
      original.src = photoURL(photo);
      original.decode().then(() => {
        if (dialog.open && activePhoto === photo) {
          largeImage.hidden = false;
          largeImage.src = original.src;
        }
      }).catch(() => {
        if (dialog.open && activePhoto === photo) {
          lightboxError.textContent = '原图暂时无法加载，请关闭后重试。';
          lightboxError.hidden = false;
        }
      });
    }
  }
  function step(direction) {
    const index = selected + direction;
    if (index < 0 || index >= lightboxPhotos.length) return;
    selected = index; renderLarge(); if (document.activeElement.disabled) close.focus();
  }
  new ResizeObserver(scheduleGrid).observe(grid);
  close.addEventListener('click', () => dialog.close());
  previous.addEventListener('click', () => step(-1)); next.addEventListener('click', () => step(1));
  largeImage.addEventListener('error', () => {
    largeImage.hidden = true;
    if (!activePhoto?.thumbnail) title.textContent = '图片暂时无法显示，请关闭后重试';
  });
  dialog.addEventListener('close', () => {
    document.documentElement.classList.remove('gallery-viewing');
    (returnFocus?.isConnected ? returnFocus : document.getElementById('gallery-title')).focus({ preventScroll: true });
  });
  dialog.addEventListener('click', event => { if (event.target === dialog || event.target.closest('.lightbox-stage figure')) dialog.close(); });
  dialog.addEventListener('keydown', event => {
    if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') { event.preventDefault(); step(event.key === 'ArrowLeft' ? -1 : 1); }
  });
  async function initializePhotos() {
    try {
      let value;
      await SiteStorage.ready;
      if (localOnly || SiteStorage.online) {
        writable = SiteStorage.canEditGallery && SiteStorage.initialized;
        if (writable) value = await SiteStorage.blogGallery();
        if (SiteStorage.online) uploadHelp.textContent = '可多选 JPG／PNG／WebP，每张 ≤30 MB。照片保存到服务器。';
      }
      if (!value) {
        const response = await fetch('data/gallery.published.json', { cache: 'no-cache' });
        if (response.status === 404) value = { albums: [], photos: [] };
        else if (response.ok) value = await response.json();
        else throw new Error('无法读取画廊，请刷新后重试。');
      }
      loadGallery(value);
      loaded = true;
      document.querySelector('.gallery-upload').hidden = !writable;
      renderGallery();
      report(localOnly && !writable ? '请启动新版文件服务，并在设置页完成本机资料初始化。' : '');
    } catch (error) {
      report(error.message || '无法读取画廊，请刷新后重试。', true);
    } finally { setBusy(false); }
  }
  function readLegacyGallery() {
    return new Promise((resolve, reject) => {
      const request = indexedDB.open('blog-gallery-demo-photos-v1');
      let absent = false;
      request.onupgradeneeded = () => { absent = true; request.transaction.abort(); };
      request.onerror = () => absent ? resolve({ albums: [], photos: [] }) : reject(request.error);
      request.onsuccess = () => {
        const db = request.result;
        const stores = ['photos', 'albums'].filter(name => db.objectStoreNames.contains(name));
        if (!stores.length) { db.close(); resolve({ albums: [], photos: [] }); return; }
        const tx = db.transaction(stores, 'readonly');
        const storedPhotos = stores.includes('photos') ? tx.objectStore('photos').getAll() : null;
        const storedAlbums = stores.includes('albums') ? tx.objectStore('albums').getAll() : null;
        tx.oncomplete = () => { db.close(); resolve({ albums: storedAlbums?.result || [], photos: storedPhotos?.result || [] }); };
        tx.onabort = () => { db.close(); reject(tx.error); };
      };
    });
  }
  importLegacy.addEventListener('click', async () => {
    if (busy || !writable || !confirm('将当前浏览器的旧照片和相册复制到本机项目？导入的相册默认私有。')) return;
    setBusy(true);
    let count = 0;
    try {
      const old = await readLegacyGallery();
      const legacyAlbums = new Map(old.albums.filter(album => album.id !== 'unfiled').map(album => [album.id, album]));
      for (const group of previousGroups) {
        if (!legacyAlbums.has(group.id) && old.photos.some(photo => photo.albumId === group.id)) legacyAlbums.set(group.id, group);
      }
      for (const album of legacyAlbums.values()) {
        if (gallery.imported.includes('import-album:' + album.id)) continue;
        const stem = [...album.name].slice(0, 24).join('');
        let name = stem;
        for (let number = 2; albums.some(item => item.name.toLowerCase() === name.toLowerCase()); number++) {
          const suffix = '·' + number;
          name = [...stem].slice(0, 24 - suffix.length).join('') + suffix;
        }
        await save('import-album', { id: album.id, name });
        count++;
      }
      for (const photo of old.photos.sort((a, b) => a.createdAt - b.createdAt)) {
        if (gallery.imported.includes('import-photo:' + photo.id)) continue;
        const record = await preparePhoto(photo.file, findAlbum(photo.albumId) ? photo.albumId : 'unfiled', photo.name);
        report('正在导入旧照片…');
        await save('import-photo', { ...record, id: photo.id });
        count++;
      }
      report(count ? '已导入到本机项目。新导入的相册为私有，原浏览器数据仍保留。' : '没有可新增的旧相册或照片。');
    } catch (error) {
      report((error.message || '无法读取旧相册。') + ' 已保存的记录仍保留，可重新打开画廊后继续导入。', true);
    } finally { renderGallery(); setBusy(false); }
  });
  visibility.addEventListener('click', async () => {
    const album = findAlbum(activeAlbum);
    if (busy || !writable || !album || album.id === 'unfiled') return;
    if (SiteStorage.online && !album.public && !confirm('立即向所有访客公开这本相册及其中的照片？')) return;
    setBusy(true);
    try {
      await save('visibility', { id: album.id, public: !album.public });
      renderGallery();
      report(SiteStorage.online ? '相册可见范围已更新。' : '已保存本机相册的公开状态。');
    } catch (error) { report(error.message, true); }
    finally { setBusy(false); }
  });
  async function preparePhoto(file, albumId, name = file.name) {
    if (!file.size || file.size > 30 * 1024 * 1024) throw new Error('每张照片须大于0且不超过30 MB');
    const bytes = new Uint8Array(await file.slice(0, 12).arrayBuffer());
    const isJpeg = bytes[0] === 255 && bytes[1] === 216 && bytes[2] === 255;
    const isPng = [137,80,78,71,13,10,26,10].every((value, index) => bytes[index] === value);
    const isWebp = String.fromCharCode(...bytes.slice(0,4)) === 'RIFF' && String.fromCharCode(...bytes.slice(8,12)) === 'WEBP';
    if (!isJpeg && !isPng && !isWebp) throw new Error('请选择 JPG、PNG 或 WebP 图片');
    const url = URL.createObjectURL(file);
    try {
      const image = new Image(); image.src = url;
      try { await image.decode(); } catch (_) { throw new Error('图片无法读取，请重新选择有效图片'); }
      const type = isJpeg ? 'image/jpeg' : isPng ? 'image/png' : 'image/webp';
      return { id: crypto.randomUUID(), image: { name, blob: new Blob([file], { type }) },
        width: image.naturalWidth, height: image.naturalHeight, albumId };
    } finally { URL.revokeObjectURL(url); }
  }
  async function importPhotos(files, albumId) {
    if (!files.length || busy || !writable || albumId !== activeAlbum || !findAlbum(albumId)) return;
    setBusy(true); retry.hidden = true;
    pendingFiles = [...files]; pendingAlbum = albumId;
    const errors = [];
    let added = 0;
    try {
      while (pendingFiles.length) {
        const file = pendingFiles[0];
        let record;
        try { record = await preparePhoto(file, albumId); }
        catch (error) {
          errors.push(file.name + '：' + error.message);
          pendingFiles.shift();
          continue;
        }
        report('正在保存照片…');
        await save('add-photo', record);
        pendingFiles.shift();
        added++;
      }
      pendingAlbum = ''; fileInput.value = '';
      report([added ? '已保存 ' + added + ' 张照片。' : '未添加照片。', ...errors].join('\n'), errors.length > 0);
    } catch (error) {
      report(error.message + ' 本次已保存 ' + added + ' 张，其余照片可以重试。', true);
    } finally { renderGallery(); setBusy(false); }
  }
  add.addEventListener('click', () => fileInput.click());
  edit.addEventListener('click', () => { editing = !editing; renderGallery(); });
  fileInput.addEventListener('change', () => importPhotos([...fileInput.files], activeAlbum));
  retry.addEventListener('click', () => importPhotos(pendingFiles, pendingAlbum));
  albumBack.addEventListener('click', event => { if (!event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) { event.preventDefault(); openAlbum(''); } });
  function closeCreate() { createForm.hidden = true; newAlbum.setAttribute('aria-expanded', 'false'); }
  newAlbum.addEventListener('click', () => { createForm.hidden = !createForm.hidden; newAlbum.setAttribute('aria-expanded', String(!createForm.hidden)); if (!createForm.hidden) albumName.focus(); });
  document.getElementById('album-cancel').addEventListener('click', () => { closeCreate(); newAlbum.focus(); });
  createForm.addEventListener('submit', async event => {
    event.preventDefault(); if (activeAlbum || busy || !writable) return;
    const name = albumName.value.trim();
    if (!name || [...name].length > 24 || albums.some(album => album.name.toLowerCase() === name.toLowerCase())) {
      createError.textContent = '请输入不重复的相册名称，最多24字。'; createError.hidden = false; return;
    }
    setBusy(true); createError.hidden = true;
    const record = { id: crypto.randomUUID(), name };
    try {
      await save('create-album', record);
      albumName.value = ''; closeCreate(); openAlbum(record.id);
      report(`已创建「${name}」，可以向这本相册添加照片。`);
    } catch (error) { createError.textContent = error.message; createError.hidden = false; }
    finally { setBusy(false); }
  });
  photoAlbum.addEventListener('change', async () => {
    const photo = activePhoto; if (busy || !photo?.local || !findAlbum(photoAlbum.value)) return;
    const nextId = photoAlbum.value;
    setBusy(true); photoAlbum.disabled = true; remove.disabled = true; lightboxError.hidden = true;
    try {
      await save('move-photo', { id: photo[0], albumId: nextId });
      renderGallery(); dialog.close();
      report(`已将「${photo[1]}」移到「${findAlbum(nextId).name}」。`);
    } catch (error) { photoAlbum.value = photo[4]; lightboxError.textContent = error.message; lightboxError.hidden = false; }
    finally { photoAlbum.disabled = false; remove.disabled = false; setBusy(false); }
  });
  async function deletePhoto(photo, fromLightbox = false) {
    if (busy || !activeAlbum || !photo?.local || photo[4] !== activeAlbum || !confirm(`从画廊删除「${photo[1]}」？原始文件将保留。`)) return;
    setBusy(true);
    remove.disabled = true;
    photoAlbum.disabled = true;
    try {
      await save('delete-photo', { id: photo[0] });
      renderGallery();
      if (fromLightbox) dialog.close();
      report('已删除照片。');
    } catch (error) {
      const message = error.message;
      if (fromLightbox && dialog.open) {
        lightboxError.textContent = message;
        lightboxError.hidden = false;
      } else {
        report(message, true);
      }
    } finally {
      remove.disabled = false;
      photoAlbum.disabled = false;
      setBusy(false);
      if (!fromLightbox) (edit.hidden ? add : edit).focus({ preventScroll: true });
    }
  }
  remove.addEventListener('click', () => deletePhoto(activePhoto, true));

  async function deleteAlbum(album) {
    if (busy || activeAlbum || album.id === 'unfiled') return;
    if (!confirm(`删除相册「${album.name}」？册内照片会移到「未分组」。`)) return;
    setBusy(true);
    try {
      await save('delete-album', { id: album.id });
      if (pendingAlbum === album.id) {
        pendingAlbum = '';
        pendingFiles = [];
        fileInput.value = '';
      }
      renderGallery();
      report(`已删除相册「${album.name}」，册内照片已移到「未分组」。`);
    } catch (error) {
      report(error.message, true);
    } finally {
      setBusy(false);
      (edit.hidden ? newAlbum : edit).focus({ preventScroll: true });
    }
  }
  window.addEventListener('popstate', () => {
    setAlbum(new URLSearchParams(location.search).get('album') || '');
  });
  setBusy(true);
  initializePhotos();
})();
