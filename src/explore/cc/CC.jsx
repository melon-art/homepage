import React, {useEffect, useState} from 'react';
import CCEditor from './CCEditor.jsx';
import PhotoViewer from './PhotoViewer.jsx';
import {loadLetters, readLetter} from './letters.js';

// Old previews can contain sample indices. Keep original photo offsets for edits.
function readContent(saved){
  const notes = saved?.notes ?? [];
  const photos = saved?.photos ?? [];
  const revision = saved?.revision ?? 0;
  return {
    revision,
    notes: notes.filter(item=>item.sample==null).map((item,i)=>({
      ...item, ...readLetter(item.text), key:'note-'+revision+'-'+i
    })),
    photos: photos.flatMap((item,i)=>item.sample!=null ? [] : [{
      src:(item.preview || item.image).path, original:item.image.path, filename:item.image.name,
      ...(item.alt!=null ? {alt:item.alt} : {}),
      keep:i, key:'photo-'+revision+'-'+i
    }])
  };
}

const characters = typeof Intl.Segmenter === 'function'
  ? new Intl.Segmenter('zh', {granularity:'grapheme'}) : null;

function excerptFor(text){
  const compact = text.trim().replace(/\s+/gu,' ');
  const parts = [];
  for(const part of characters ? characters.segment(compact) : compact){
    if(parts.length===32) break;
    parts.push(part.segment ?? part);
  }
  const start = parts.join('');
  if (start===compact) return text;
  const cut = start.search(/[，。！？；：][^，。！？；：]{0,10}$/u);
  return (cut >= 15 ? start.slice(0, cut) : start).trimEnd() + '…';
}

function Note({text,author}){
  const [expanded, setExpanded] = useState(false);
  const excerpt = excerptFor(text);
  const signature = author && !expanded && <span className="cc-author">{author}</span>;
  if (excerpt === text) return <p className="cc-note"><span>{text}</span>{signature}</p>;

  return <button type="button" className="cc-note" aria-expanded={expanded}
    onClick={event => {
      const row = event.currentTarget;
      setExpanded(!expanded);
      if(expanded) requestAnimationFrame(()=>row.scrollIntoView({block:'nearest'}));
    }}>
    <span>{expanded ? text : excerpt}</span>
    <span className="cc-note-side">
      <svg viewBox="0 0 20 20" aria-hidden="true"><path d="m4 7 6 6 6-6"/></svg>
      {signature}
    </span>
  </button>;
}

const entryKey = 'homepage.cc.president.v1';

function hasAnswered(){
  try { return localStorage.getItem(entryKey)==='passed'; }
  catch { return false; }
}

function EntryQuestion({onPass}){
  const [error,setError] = useState('');
  function submit(event){
    event.preventDefault();
    const input = event.currentTarget.elements.namedItem('answer');
    const answer = input.value.trim();
    if(answer!=='木鱼'){
      setError(answer ? '答错了，再试一次吧。' : '请先输入答案。');
      input.focus();
      input.select();
      return;
    }
    try { localStorage.setItem(entryKey,'passed'); }
    catch { /* Storage may be disabled. Allow this visit. */ }
    onPass();
  }
  return <div className="cc-entry">
    <form className="cc-question" onSubmit={submit}>
      <label htmlFor="cc-answer">CC 现任社长是谁？</label>
      <div className="cc-answer-row">
        <input id="cc-answer" name="answer" type="text" autoComplete="off" enterKeyHint="go"
          placeholder="请输入答案" aria-invalid={!!error} aria-describedby={error?'cc-feedback':undefined}
          onChange={()=>setError('')}/>
        <button type="submit">进入 CC</button>
      </div>
      {error&&<p id="cc-feedback" role="alert">{error}</p>}
    </form>
  </div>;
}

export default function CCContent(props){
  const [passed,setPassed] = useState(hasAnswered);
  useEffect(()=>{
    const sync = event=>{
      if(event.key===entryKey || event.key===null) setPassed(hasAnswered());
    };
    window.addEventListener('storage',sync);
    return ()=>window.removeEventListener('storage',sync);
  },[]);
  return passed ? <CCBoard {...props}/> :
    <CCLayout {...props}><EntryQuestion onPass={()=>setPassed(true)}/></CCLayout>;
}

function CCLayout({section,navigate,onEdit,children}){
  return <main className="picker cc-page" aria-label={section.name}>
    <div className="cc-layout">
      <div className="cc-top">
        <a className="cc-back" href="explore.html" onClick={navigate}>
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M21 12H3m7-7-7 7 7 7"/></svg>
          返回探索广场
        </a>
        <div className="cc-title">
          {onEdit&&<button className="cc-edit-trigger" onClick={onEdit}>编辑</button>}
          <h1>PKUCC</h1>
        </div>
      </div>
      {children}
    </div>
  </main>;
}

function CCBoard({section, navigate}){
  const [editing,setEditing] = useState(null);
  const [viewer,setViewer] = useState(null);
  const [saved,setSaved] = useState(false);
  const stored = SiteStorage.cc;
  const needsLetters = !stored && SiteStorage.mode==='file' && !SiteStorage.online;
  const [initial,setInitial] = useState(null);
  useEffect(()=>{
    if(!needsLetters) return;
    const controller = new AbortController();
    loadLetters(controller.signal).then(setInitial).catch(()=>{
      if(!controller.signal.aborted) setInitial({error:true});
    });
    return ()=>controller.abort();
  },[needsLetters]);
  const status = needsLetters && (!initial ? '正在读取来信…' : initial.error && '来信读取失败，请刷新重试。');
  const content = readContent(stored ?? (needsLetters ? initial : null));
  const {notes,photos} = content;
  function openEditor(){
    setEditing(content);
    setSaved(false);
  }
  return <>
    <CCLayout section={section} navigate={navigate} onEdit={SiteStorage.canEditCC&&!status&&openEditor}>
      <div className="cc-columns">
        <section className="cc-scroll" aria-label="我们想说" tabIndex={0}>
          <ul className="cc-notes">
            {status ? <li className="cc-empty" role="status">{status}</li> :
              notes.map(({text,author,key}) => <li key={key}><Note text={text} author={author}/></li>)}
            {!notes.length&&<li className="cc-empty">暂无文字</li>}
          </ul>
        </section>
        <section className="cc-scroll" aria-label="我们记得" tabIndex={0}>
          <div className="cc-photos">
            {photos.map(({key,src,alt,width,height},i) => <button key={key} type="button"
              aria-haspopup="dialog" onClick={()=>setViewer({photos,index:i})}>
              <img src={src} alt={alt || '照片 '+(i+1)}
                width={width} height={height} loading="lazy" decoding="async"/>
            </button>)}
            {!photos.length&&<p className="cc-empty">暂无照片</p>}
          </div>
        </section>
      </div>
    </CCLayout>
  {viewer&&<PhotoViewer photos={viewer.photos} initialIndex={viewer.index} onClose={()=>setViewer(null)}/>}
  {editing&&<CCEditor content={editing} onClose={ok=>{
    setEditing(null);
    if(ok){
      setSaved(true);
      window.setTimeout(()=>setSaved(false),2200);
    }
  }}/>}
  {saved&&<div className="notice" role="status">已保存修改</div>}
  </>;
}
