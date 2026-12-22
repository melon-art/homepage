// Registration and account settings use identical thumbnail and privacy controls.
window.createPlanetAvatar = function (form, getName, status) {
  const submit = form.querySelector('[type=submit]');
  const file = form.querySelector('[type=file]');
  const pick = form.querySelector('[id$="choose-avatar"]');
  const clear = form.querySelector('[id$="clear-avatar"]');
  const canvas = form.querySelector('canvas');
  const ctx = canvas.getContext('2d');
  const show = form.elements.showAvatar;
  const help = form.querySelector('[id$="visibility-help"]');
  // null keeps the stored image, an empty string explicitly removes it.
  let avatar = null, hasImage = false;

  function preview() {
    if (!hasImage) {
      const first = Array.from(getName().trim())[0] || '✦';
      ctx.fillStyle = '#f8f5ed';
      ctx.fillRect(0, 0, 128, 128);
      ctx.fillStyle = '#866b35';
      ctx.font = '64px ' + getComputedStyle(document.body).fontFamily;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(first, 64, 67, 108);
    }
    pick.textContent = hasImage ? '更换图片' : '选择图片';
    clear.hidden = !hasImage;
    help.textContent = show.checked
      ? '所有访客都会看到' + (hasImage ? '所选图片' : '账号名首字') + '，它将替代星球外观。'
      : '关闭时，访客只看到行星和编号。';
  }

  show.addEventListener('change', preview);
  document.fonts.ready.then(preview);
  pick.onclick = () => file.click();
  clear.onclick = () => {
    avatar = '';
    hasImage = false;
    status.textContent = '';
    preview();
  };
  file.onchange = async () => {
    const image = file.files[0];
    if (!image) return;
    file.value = '';
    status.textContent = '';
    status.dataset.success = 'false';
    pick.disabled = clear.disabled = submit.disabled = true;
    try {
      if (!['image/png', 'image/jpeg', 'image/webp'].includes(image.type) || image.size > 5 * 1024 * 1024) {
        throw new Error('请选择不超过 5 MB 的 JPG、PNG 或 WebP 图片。');
      }
      const bitmap = await createImageBitmap(image).catch(() => null);
      if (!bitmap) throw new Error('无法读取图片，请重新选择。');
      const side = Math.min(bitmap.width, bitmap.height);
      ctx.fillStyle = '#fff';
      ctx.fillRect(0, 0, 128, 128);
      ctx.drawImage(bitmap, (bitmap.width-side)/2, (bitmap.height-side)/2, side, side, 0, 0, 128, 128);
      bitmap.close();
      // Only send the cropped RGB pixels, without the original image or EXIF.
      const rgba = ctx.getImageData(0, 0, 128, 128).data;
      let rgb = '';
      for (let i = 0; i < rgba.length; i += 4) rgb += String.fromCharCode(rgba[i], rgba[i+1], rgba[i+2]);
      avatar = btoa(rgb);
      hasImage = true;
      preview();
    } catch (error) {
      status.dataset.error = 'true';
      status.textContent = error.message;
    } finally {
      pick.disabled = clear.disabled = submit.disabled = false;
    }
  };

  return {
    preview,
    get value() { return avatar; },
    async load(png) {
      if (png) {
        const image = new Image();
        image.src = 'data:image/png;base64,' + png;
        await image.decode();
        ctx.drawImage(image, 0, 0, 128, 128);
      }
      hasImage = Boolean(png);
      avatar = null;
      preview();
    }
  };
};
