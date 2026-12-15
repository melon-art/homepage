/* Blog gallery uses the existing browser database so local photos remain available. */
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
  let database, returnFocus, activePhoto;
  let lightboxPhotos = [], selected = 0, pendingFiles = [], pendingAlbum = '';
  let activeAlbum = new URLSearchParams(location.search).get('album') || '';
  let busy = true;
  let loaded = false, editing = false;
  const photoURL = photo => photo.url;
  const findAlbum = id => albums.find(album => album.id === id);
  const albumPhotos = id => photos.filter(photo => photo[4] === id);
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
  function transaction(storeName, mode, action) {
    return new Promise((resolve, reject) => {
      const tx = database.transaction(storeName, mode);
      let result;
      tx.oncomplete = () => resolve(result);
      tx.onabort = () => reject(tx.error || new Error('存储事务中断'));
      tx.onerror = () => {};
      const request = action(tx.objectStore(storeName));
      if (request) request.onsuccess = () => { result = request.result; };
    });
  }
  function setBusy(value) {
    busy = value;
    add.disabled = value || !database;
    newAlbum.disabled = value || !database;
    edit.disabled = value || !database;
    retry.disabled = value || !database;
    grid.setAttribute('aria-busy', String(value));
  }
  function refreshOptions(select, selectedId) {
    select.replaceChildren(...albums.map(album => {
      const option = element('option', '', album.name);
      option.value = album.id;
      option.selected = album.id === selectedId;
      return option;
    }));
  }
  function addSavedPhoto(record) {
    const id = findAlbum(record.albumId) ? record.albumId : 'unfiled';
    const photo = [record.id, record.name, record.width, record.height, id];
    photo.url = URL.createObjectURL(record.file);
    photo.local = true;
    photo.record = record;
    photos.push(photo);
  }
  function fitGrid() {
    if (!grid.clientWidth) return;
    const styles = getComputedStyle(grid);
    const gap = parseFloat(styles.rowGap), row = parseFloat(styles.gridAutoRows);
    for (const button of grid.children) {
      button.style.gridRowEnd = `span ${Math.ceil((button.getBoundingClientRect().height + gap) / (row + gap))}`;
    }
  }
  function renderPhoto(photo, collection) {
    const button = element('button', 'gallery-photo');
    button.type = 'button';
    button.dataset.photoId = photo[0];
    button.dataset.albumId = photo[4];
    button.setAttribute('aria-label', `查看大图：${photo[1]}`);
    button.setAttribute('aria-haspopup', 'dialog');
    const image = element('img');
    image.alt = photo[1]; image.width = photo[2]; image.height = photo[3];
    image.decoding = 'async';
    const caption = element('span', 'gallery-caption', photo[1]);
    image.addEventListener('load', fitGrid);
    image.addEventListener('error', () => {
      image.hidden = true; button.classList.add('is-failed');
      caption.textContent = `${photo[1]} · 图片暂时无法显示，点击重试`;
      fitGrid();
    });
    image.src = photoURL(photo);
    button.append(image, caption);
    button.addEventListener('click', () => {
      if (button.classList.contains('is-failed')) {
        image.hidden = false; button.classList.remove('is-failed');
        caption.textContent = photo[1]; image.src = photoURL(photo);
      } else {
        lightboxPhotos = [...collection]; selected = lightboxPhotos.indexOf(photo);
        returnFocus = button; renderLarge();
        document.documentElement.classList.add('gallery-viewing');
        dialog.showModal(); close.focus();
      }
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
    heading.textContent = overview ? '画廊' : album?.name || '相册暂不可用';
    document.title = `${heading.textContent} · 个人博客`;
    albumBack.hidden = overview;
    const writable = localOnly && loaded;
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
    context.textContent = context.hidden ? '' : '当前浏览器没有这本相册。';
    count.hidden = !album;
    count.textContent = album ? `${collection.length} 张照片` : '';
    count.parentElement.hidden = overview;
    renderAlbumDirectory(visibleAlbums);
    document.getElementById('gallery-empty').hidden = !overview || visibleAlbums.length > 0 || !loaded;
    grid.classList.toggle('is-album-overview', overview);
    grid.setAttribute('aria-label', overview ? '相册与同册照片' : `${album?.name || '相册'}的照片`);
    grid.replaceChildren();
    if (overview) {
      for (const [albumIndex, item] of visibleAlbums.entries()) {
        const members = albumPhotos(item.id);
        const previewPhotos = members.slice(0, 8);
        // Each album keeps its nearby sequence; its entry replaces one existing photo.
        const coverIndex = previewPhotos.length ? (albumIndex + 1) % previewPhotos.length : 0;
        const coverPhoto = previewPhotos[coverIndex];
        const cover = element('a', 'album-cover' + (coverPhoto ? '' : ' is-empty'));
        cover.href = albumURL(item.id).href;
        cover.dataset.albumId = item.id;
        cover.setAttribute('aria-label', `进入相册：${item.name}，${members.length}张照片`);
        if (coverPhoto) {
          cover.dataset.photoId = coverPhoto[0];
          const image = element('img');
          image.width = coverPhoto[2]; image.height = coverPhoto[3]; image.alt = '';
          image.addEventListener('load', fitGrid);
          image.addEventListener('error', () => {
            image.hidden = true; cover.classList.add('is-empty', 'is-failed'); fitGrid();
          });
          image.src = photoURL(coverPhoto); cover.append(image);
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
    largeImage.hidden = false; largeImage.src = photoURL(photo); largeImage.alt = photo[1];
    source.textContent = `${findAlbum(photo[4])?.name || '未分组'}`;
    remove.hidden = !activeAlbum || !photo.local;
    remove.setAttribute('aria-label', `删除照片：${photo[1]}`);
    document.getElementById('lightbox-album-label').hidden = !photo.local;
    refreshOptions(photoAlbum, photo[4]);
    lightboxError.hidden = true;
    title.textContent = photo[1]; counter.textContent = `${selected + 1} / ${lightboxPhotos.length}`;
    previous.disabled = selected === 0; next.disabled = selected === lightboxPhotos.length - 1;
  }
  function step(direction) {
    const index = selected + direction;
    if (index < 0 || index >= lightboxPhotos.length) return;
    selected = index; renderLarge(); if (document.activeElement.disabled) close.focus();
  }
  new ResizeObserver(fitGrid).observe(grid);
  close.addEventListener('click', () => dialog.close());
  previous.addEventListener('click', () => step(-1)); next.addEventListener('click', () => step(1));
  largeImage.addEventListener('error', () => { largeImage.hidden = true; title.textContent = '图片暂时无法显示，请关闭后重试'; });
  dialog.addEventListener('close', () => {
    document.documentElement.classList.remove('gallery-viewing');
    (returnFocus?.isConnected ? returnFocus : document.getElementById('gallery-title')).focus({ preventScroll: true });
  });
  dialog.addEventListener('click', event => { if (event.target === dialog || event.target.closest('.lightbox-stage figure')) dialog.close(); });
  dialog.addEventListener('keydown', event => {
    if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') { event.preventDefault(); step(event.key === 'ArrowLeft' ? -1 : 1); }
  });
  async function initializePhotos() {
    if (!localOnly) { loaded = true; report(''); renderGallery(); return; }
    document.querySelector('.gallery-upload').hidden = false;
    try {
      database = await new Promise((resolve, reject) => {
        const request = indexedDB.open('blog-gallery-demo-photos-v1', 2);
        request.onupgradeneeded = () => {
          if (!request.result.objectStoreNames.contains('photos')) request.result.createObjectStore('photos', { keyPath: 'id' });
          if (!request.result.objectStoreNames.contains('albums')) request.result.createObjectStore('albums', { keyPath: 'id' });
        };
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => reject(request.error);
        request.onblocked = () => { report('请关闭其他旧版画廊页面，升级后会自动读取原有照片。', true); };
      });
      database.onversionchange = () => { database.close(); setBusy(true); report('照片存储已更新，请刷新页面。', true); };
      const savedAlbums = await transaction('albums', 'readonly', store => store.getAll());
      savedAlbums.sort((a, b) => a.createdAt - b.createdAt).forEach(album => { if (!findAlbum(album.id)) albums.push(album); });
      const saved = await transaction('photos', 'readonly', store => store.getAll());
      // The demo's predefined album names were never stored. Recover them only for real photos.
      albums.push(...previousGroups.filter(group => saved.some(photo => photo.albumId === group.id)));
      saved.sort((a, b) => a.createdAt - b.createdAt).forEach(addSavedPhoto);
      loaded = true;
      renderGallery(); report(''); setBusy(false);
    } catch (_) { report('无法读取画廊照片存储，请允许浏览器存储后刷新重试。已有照片未被修改。', true); }
  }
  async function preparePhoto(file, albumId) {
    if (!file.size || file.size > 10 * 1024 * 1024) throw new Error('每张照片须大于0且不超过10 MB');
    const bytes = new Uint8Array(await file.slice(0, 12).arrayBuffer());
    const isJpeg = bytes[0] === 255 && bytes[1] === 216 && bytes[2] === 255;
    const isPng = [137,80,78,71,13,10,26,10].every((value, index) => bytes[index] === value);
    const isWebp = String.fromCharCode(...bytes.slice(0,4)) === 'RIFF' && String.fromCharCode(...bytes.slice(8,12)) === 'WEBP';
    if (!isJpeg && !isPng && !isWebp) throw new Error('请选择 JPG、PNG 或 WebP 图片');
    const url = URL.createObjectURL(file);
    try {
      const image = new Image(); image.src = url;
      try { await image.decode(); } catch (_) { throw new Error('图片无法读取，请重新选择有效图片'); }
      return { id: crypto.randomUUID(), name: file.name, file, width: image.naturalWidth, height: image.naturalHeight, createdAt: Date.now(), albumId };
    } finally { URL.revokeObjectURL(url); }
  }
  async function importPhotos(files, albumId) {
    if (!files.length || busy || !database || albumId !== activeAlbum || !findAlbum(albumId)) return;
    setBusy(true); retry.hidden = true;
    const valid = [], errors = [];
    try {
      for (let index = 0; index < files.length; index++) {
        report(`正在检查照片 ${index + 1} / ${files.length}…`);
        try { valid.push(await preparePhoto(files[index], albumId)); }
        catch (error) { errors.push(`${files[index].name}：${error.message || '图片无法读取'}`); }
      }
      if (valid.length) {
        report(`正在保存 ${valid.length} 张照片…`);
        await transaction('photos', 'readwrite', store => { valid.forEach(record => store.add(record)); });
        valid.forEach(addSavedPhoto);
      }
      pendingFiles = []; pendingAlbum = ''; fileInput.value = '';
      renderGallery();
      report([valid.length ? `已添加 ${valid.length} 张照片到「${findAlbum(albumId).name}」，刷新后仍可查看。` : '未添加照片。', ...errors].join('\n'), errors.length > 0);
    } catch (_) {
      pendingFiles = files; pendingAlbum = albumId; retry.hidden = activeAlbum !== albumId;
      report('照片未能保存，可能是存储空间不足或存储被禁用。已有照片未改动，可重试添加。', true);
    } finally { setBusy(false); }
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
    event.preventDefault(); if (activeAlbum || busy || !database) return;
    const name = albumName.value.trim();
    if (!name || [...name].length > 24 || albums.some(album => album.name.toLowerCase() === name.toLowerCase())) {
      createError.textContent = '请输入不重复的相册名称，最多24字。'; createError.hidden = false; return;
    }
    setBusy(true); createError.hidden = true;
    const record = { id: crypto.randomUUID(), name, createdAt: Date.now() };
    try {
      await transaction('albums', 'readwrite', store => store.add(record));
      albums.push(record); albumName.value = ''; closeCreate(); openAlbum(record.id);
      report(`已创建「${name}」，可以向这本相册添加照片。`);
    } catch (_) { createError.textContent = '相册保存失败，名称已保留，请重试。'; createError.hidden = false; }
    finally { setBusy(false); }
  });
  photoAlbum.addEventListener('change', async () => {
    const photo = activePhoto; if (busy || !photo?.local || !findAlbum(photoAlbum.value)) return;
    const nextId = photoAlbum.value;
    setBusy(true); photoAlbum.disabled = true; remove.disabled = true; lightboxError.hidden = true;
    try {
      const record = { ...photo.record, albumId: nextId };
      let updated = false;
      await transaction('photos', 'readwrite', store => {
        const request = store.get(photo[0]);
        request.onsuccess = () => {
          if (!request.result || request.result.albumId !== photo.record.albumId) return;
          store.put(record);
          updated = true;
        };
      });
      if (!updated) throw new Error('照片已在另一页面修改');
      photo.record = record; photo[4] = nextId;
      renderGallery(); dialog.close();
      report(`已将「${photo[1]}」移到「${findAlbum(nextId).name}」。`);
    } catch (_) { photoAlbum.value = photo[4]; lightboxError.textContent = '移动失败，原相册与照片保留，请重试。'; lightboxError.hidden = false; }
    finally { photoAlbum.disabled = false; remove.disabled = false; setBusy(false); }
  });
  async function deletePhoto(photo, fromLightbox = false) {
    if (busy || !activeAlbum || !photo?.local || photo[4] !== activeAlbum || !confirm(`从画廊删除「${photo[1]}」？原始文件将保留。`)) return;
    setBusy(true);
    remove.disabled = true;
    photoAlbum.disabled = true;
    try {
      await transaction('photos', 'readwrite', store => store.delete(photo[0]));
      photos.splice(photos.indexOf(photo), 1);
      URL.revokeObjectURL(photo.url);
      renderGallery();
      if (fromLightbox) dialog.close();
      report('已删除照片。');
    } catch (_) {
      const message = '删除失败，照片仍保留，请重试。';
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
      await new Promise((resolve, reject) => {
        const tx = database.transaction(['photos', 'albums'], 'readwrite');
        tx.oncomplete = resolve;
        tx.onabort = () => reject(tx.error);
        tx.objectStore('albums').delete(album.id);
        const request = tx.objectStore('photos').openCursor();
        request.onsuccess = () => {
          const cursor = request.result;
          if (!cursor) return;
          if (cursor.value.albumId === album.id) cursor.update({ ...cursor.value, albumId: 'unfiled' });
          cursor.continue();
        };
      });
      albums.splice(albums.indexOf(album), 1);
      for (const photo of albumPhotos(album.id)) {
        photo[4] = 'unfiled';
        photo.record.albumId = 'unfiled';
      }
      if (pendingAlbum === album.id) {
        pendingAlbum = '';
        pendingFiles = [];
        fileInput.value = '';
      }
      renderGallery();
      report(`已删除相册「${album.name}」，册内照片已移到「未分组」。`);
    } catch (_) {
      report('删除失败，相册和照片仍保留，请重试。', true);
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
