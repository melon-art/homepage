import React, {useEffect, useRef, useState} from 'react';
import {readLetter,writeLetter} from './letters.js';

const imageTypes = ['image/jpeg','image/png','image/webp'];

function Thumbnail({item}){
  const [source,setSource] = useState('');
  useEffect(()=>{
    if(!item.file) return;
    const url = URL.createObjectURL(item.file);
    setSource(url);
    return ()=>URL.revokeObjectURL(url);
  },[item.file]);
  return <img src={item.file ? source || undefined : item.src} alt=""/>;
}

export default function CCEditor({content,onClose}){
  const dialog = useRef(null), list = useRef(null), upload = useRef(null);
  const archive = useRef(null);
  const nextId = useRef(0), replacing = useRef(null);
  const [kind,setKind] = useState('notes');
  const [draft,setDraft] = useState(content);
  const [error,setError] = useState('');
  const [busy,setBusy] = useState(false);
  const dirty = content !== draft;
  const canSave = dirty || (content.revision===0 && content.notes.some(item=>item.author));
  const notes = kind === 'notes', rows = draft[kind];
  const noun = notes ? '文字' : '照片';

  useEffect(()=>{
    const el = dialog.current;
    el.showModal();
    return ()=>el.close();
  },[]);
  useEffect(()=>{
    const warn = event=>{event.preventDefault();event.returnValue='';};
    if(dirty) window.addEventListener('beforeunload',warn);
    return ()=>window.removeEventListener('beforeunload',warn);
  },[dirty]);

  function cancel(){
    if(!busy && (!dirty || window.confirm('放弃这次未保存的修改？'))) onClose(false);
  }
  function update(items){
    setDraft({...draft,[kind]:items});
    setError('');
  }
  function edit(index,fields){
    update(rows.map((item,i)=>i===index ? {...item,...fields} : item));
  }
  function move(index,offset){
    const items = rows.slice();
    items.splice(index+offset,0,...items.splice(index,1));
    update(items);
    requestAnimationFrame(()=>list.current?.children[index+offset]?.scrollIntoView({block:'nearest'}));
  }
  function addNote(){
    update([{key:'new-'+nextId.current++, text:''},...rows]);
    requestAnimationFrame(()=>list.current?.querySelector('textarea')?.focus());
  }
  function choose(index=null){
    replacing.current = index;
    upload.current.multiple = index===null;
    upload.current.click();
  }
  function picked(event){
    const files = Array.from(event.target.files);
    event.target.value='';
    if(!files.length) return;
    if(files.some(file=>!imageTypes.includes(file.type) || file.size>5*1024*1024 || !file.size)){
      setError('请选择有效的 JPG、PNG 或 WebP 照片，每张不超过 5 MB。');
      return;
    }
    if(replacing.current!==null){
      edit(replacing.current,{file:files[0],sample:undefined,alt:''});
    }else{
      update([...files.map(file=>({file,alt:'',key:'new-'+nextId.current++})),...rows]);
      list.current.scrollTop=0;
    }
  }
  async function importContent(event){
    const file = event.target.files[0];
    event.target.value='';
    if(!file || busy || dirty || content.revision || rows.length) return;
    setBusy(true);
    setError('');
    try{
      if(file.size>75*1024*1024) throw new Error();
      const data = JSON.parse(await file.text());
      const notes = data.notes.map(({text,sample},i)=>{
        if(sample!=null || typeof text!=='string' || !text.trim()) throw new Error();
        return {...readLetter(text),key:'import-note-'+i};
      });
      const photos = data.photos.map(({image,alt='',sample},i)=>{
        const match = /^data:(image\/(?:jpeg|png|webp));base64,/.exec(image.data);
        if(sample!=null || !match || typeof alt!=='string' || typeof image.name!=='string') throw new Error();
        const bytes = Uint8Array.from(atob(image.data.slice(match[0].length)),c=>c.charCodeAt(0));
        if(!bytes.length || bytes.length>5*1024*1024) throw new Error();
        return {file:new File([bytes],image.name,{type:match[1]}),alt,key:'import-photo-'+i};
      });
      if(!notes.length && !photos.length) throw new Error();
      setDraft({revision:0,notes,photos});
    }catch{
      setError('请使用含文字和照片的 CC 数据文件，每张照片不超过 5 MB。');
    }finally{
      setBusy(false);
    }
  }
  async function save(){
    if(busy || !canSave) return;
    const empty = draft.notes.findIndex(item=>!item.text.trim());
    if(empty!==-1){
      setKind('notes');
      setError('第 '+(empty+1)+' 条文字为空，请填写或删除。');
      requestAnimationFrame(()=>list.current?.querySelectorAll('textarea')[empty]?.focus());
      return;
    }
    setBusy(true);
    setError('');
    try{
      const notes = draft.notes.map(item=>item.sample==null ? {text:writeLetter(item)} : {sample:item.sample});
      const tooLong = notes.findIndex(item=>item.text && Array.from(item.text).length>10000);
      if(tooLong!==-1){
        setKind('notes');
        throw new Error('第 '+(tooLong+1)+' 条文字含署名超过 10,000 字，请缩短后保存。');
      }
      const photos = draft.photos.map(({file,sample,keep,alt})=>{
        if(file) return {image:{name:file.name,blob:file},alt};
        return sample==null ? {keep,alt} : {sample,alt};
      });
      onClose(await SiteStorage.saveCC({notes,photos},draft.revision));
    }catch(e){
      setError(e.message);
      setBusy(false);
    }
  }

  return <dialog className="cc-editor" ref={dialog} aria-labelledby="cc-editor-title"
    onCancel={e=>{e.preventDefault();cancel();}}>
    <div className="cc-editor-body">
      <div className="cc-editor-head">
        <h2 id="cc-editor-title">编辑 PKUCC</h2>
        <button onClick={cancel} disabled={busy} aria-label="关闭">×</button>
      </div>
      <div className="cc-tools">
        {['notes','photos'].map((key,i)=><button key={key} aria-pressed={key===kind}
          disabled={busy} onClick={()=>{setKind(key);setError('');}}>
          {i?'我们记得':'我们想说'} · {draft[key].length}
        </button>)}
        <button className="cc-add" disabled={busy} onClick={()=>notes?addNote():choose()}>
          {notes?'＋ 新增文字':'＋ 上传照片'}
        </button>
        <input hidden ref={upload} type="file" accept={imageTypes.join(',')} onChange={picked}/>
      </div>
      <div className="cc-editor-info">
        <span>{notes?'含署名每条最多 10,000 字':'JPG、PNG、WebP，每张 ≤ 5 MB'}</span>
        {!content.revision && !dirty && !draft.notes.length && !draft.photos.length && <>
          <button disabled={busy} onClick={()=>archive.current.click()}>导入图文</button>
          <input hidden ref={archive} type="file" accept=".json" onChange={importContent}/>
        </>}
        {rows.some(item=>item.sample!=null)&&<button disabled={busy} onClick={()=>{
          if(window.confirm('从当前列表移除所有示例'+noun+'？保存后生效。')) update(rows.filter(item=>item.sample==null));
        }}>移除示例{noun}</button>}
      </div>
      <ol key={kind} ref={list} className="cc-edit-list">
        {!rows.length&&<li>暂无{noun}</li>}
        {rows.map((row,i)=><li key={row.key}>
          {notes?<>
            <input type="text" aria-label={'第 '+(i+1)+' 条署名'} value={row.author||''}
              maxLength={80} placeholder="署名（选填）" disabled={busy}
              onChange={e=>edit(i,{author:e.target.value,sample:undefined})}/>
            <textarea aria-label={'第 '+(i+1)+' 条文字'} value={row.text} rows={4} disabled={busy}
              placeholder="写下想说的话" maxLength={10000}
              onChange={e=>edit(i,{text:e.target.value,sample:undefined})}/>
          </>:
            <div className="cc-edit-photo">
              <Thumbnail item={row}/>
              <input type="text" aria-label={'第 '+(i+1)+' 张照片说明'} value={row.alt} disabled={busy}
                maxLength={160} placeholder="图片说明（选填）" onChange={e=>edit(i,{alt:e.target.value})}/>
              <button disabled={busy} onClick={()=>choose(i)}>替换</button>
            </div>}
          <div className="cc-actions">
            <span>{i+1}{row.sample!=null?' · 示例':''}</span>
            <button disabled={busy||i===0} onClick={()=>move(i,-1)}>上移</button>
            <button disabled={busy||i===rows.length-1} onClick={()=>move(i,1)}>下移</button>
            <button className="cc-delete" disabled={busy} onClick={()=>{
              if(window.confirm('删除第 '+(i+1)+(notes?' 条文字':' 张照片')+'？保存后生效。')) update(rows.filter(item=>item!==row));
            }}>删除</button>
          </div>
        </li>)}
      </ol>
      {error&&<p role="alert">{error}</p>}
      <div className="cc-editor-foot">
        <span>{SiteStorage.online?'答对后可查看':'仅保存到本机'}</span>
        <button disabled={busy} onClick={cancel}>取消</button>
        <button className="cc-save" onClick={save} disabled={busy||!canSave}>{busy?'保存中…':'保存修改'}</button>
      </div>
    </div>
  </dialog>;
}
