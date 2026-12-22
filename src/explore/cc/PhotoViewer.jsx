import React, {useLayoutEffect, useRef, useState} from 'react';

export default function PhotoViewer({photos,initialIndex,onClose}){
  const dialog = useRef(null);
  const [index,setIndex] = useState(initialIndex);
  const [status,setStatus] = useState('loading');
  const photo = photos[index];
  const original = photo.original || photo.src;

  // Close before React detaches the dialog so focus returns to its thumbnail.
  useLayoutEffect(()=>{
    const element = dialog.current;
    element.showModal();
    return ()=>element.close();
  },[]);

  function step(offset){
    const next = index+offset;
    if(next<0 || next>=photos.length) return;
    setStatus('loading');
    setIndex(next);
  }

  return <dialog ref={dialog} className="cc-viewer" aria-label="照片预览"
    onCancel={event=>{event.preventDefault();onClose();}}
    onClick={event=>{if(event.target===event.currentTarget) onClose();}}
    onKeyDown={event=>{
      if(event.key==='ArrowLeft') step(-1);
      if(event.key==='ArrowRight') step(1);
    }}>
    <div className="cc-viewer-tools">
      {status==='ready'&&<a href={original} download={photo.filename || original.split('/').pop()}>
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4"/></svg>
        下载原图
      </a>}
      <button type="button" aria-label="关闭预览" onClick={onClose}>
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m5 5 14 14M19 5 5 19"/></svg>
      </button>
    </div>
    <div className="cc-viewer-frame" onClick={event=>{if(event.target===event.currentTarget) onClose();}}>
      {status!=='error'&&<img key={photo.key} src={original} alt={photo.alt || '照片 '+(index+1)}
        onLoad={()=>setStatus('ready')} onError={()=>setStatus('error')}/>}
      {status!=='ready'&&<span role="status">{status==='error'?'原图加载失败，请稍后重试。':'正在加载原图…'}</span>}
    </div>
    <div className="cc-viewer-nav">
      <button type="button" aria-label="上一张" disabled={index===0} onClick={()=>step(-1)}>
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 5-7 7 7 7"/></svg>
      </button>
      <span aria-live="polite">{index+1} / {photos.length}</span>
      <button type="button" aria-label="下一张" disabled={index===photos.length-1} onClick={()=>step(1)}>
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 5 7 7-7 7"/></svg>
      </button>
    </div>
  </dialog>;
}
