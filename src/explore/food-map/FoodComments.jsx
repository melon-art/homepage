import React,{useEffect,useState} from 'react';

const login='login.html?next=food-comments';
const date=new Intl.DateTimeFormat('zh-CN',{dateStyle:'medium',timeStyle:'short'});

async function request(query='',data){
  let response;
  try{
    response=await fetch('api/food-map/comments'+query,data?{
      method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)
    }:{cache:'no-store'});
  }catch{
    throw new Error(data?'连接中断，请刷新确认提交结果。':'连接中断，请稍后重试。');
  }
  if(!query&&!data&&response.status===404)throw new Error('评论服务尚未启用。');
  const value=await response.json().catch(()=>null);
  if(!response.ok||!value)throw new Error(value?.error||'评论服务暂不可用。');
  return value;
}

function Composer({me,reply,busy,send}){
  const [body,setBody]=useState('');
  const length=Array.from(body).length;
  const action=reply?'回复':'评论';
  return <form onSubmit={async e=>{
    e.preventDefault();
    if(await send({body}))setBody('');
  }}>
    <label>以星球 {me.code} 公开{action}
      <textarea required value={body} readOnly={busy} rows={reply?2:3}
        onChange={e=>setBody(e.target.value)} placeholder={reply?'写下你的回复…':'在大融城吃到了什么？分享你的点单建议…'}/>
    </label>
    <div className="food-comment-row">
      <span className={length>500?'is-error':''}>{length} / 500</span>
      <button className="food-comment-action" disabled={busy||!body.trim()||length>500}>发布{action}</button>
    </div>
  </form>;
}

function Avatar({entry}){
  if(entry.initial)return <span className="food-planet" aria-hidden="true">{entry.initial}</span>;
  const planet='assets/social/planet-'+(parseInt(entry.planet.slice(10,14),16)%6)+'.webp';
  return <img className="food-planet" alt="" loading="lazy" src={entry.photo?'api/social/avatar/'+entry.planet:planet}
    onError={e=>{if(!e.currentTarget.src.endsWith(planet))e.currentTarget.src=planet}}/>;
}

function Thread({parent,account,onCount}){
  const [page,setPage]=useState(null),[error,setError]=useState('');
  const [busy,setBusy]=useState(false),[open,setOpen]=useState(null);
  const me=page?.me;
  const entries=page?.messages||[];
  async function load(append=false){
    setBusy(true);setError('');
    const params=new URLSearchParams();
    if(parent)params.set('messageId',parent);
    if(append)params.set('before',entries.at(-1).id);
    try{
      const data=await request(params.size?'?'+params:'');
      if((parent||page)&&(parent?account:me)?.planet!==data.me?.planet)throw new Error('登录状态已改变，请刷新页面。');
      setPage(append?{...data,messages:[...entries,...data.messages]}:data);
      onCount?.(data.total);
    }catch(err){setError(err.message)}
    finally{setBusy(false)}
  }
  useEffect(()=>{load()},[parent]);
  function update(id,fields){
    setPage(p=>({...p,messages:p.messages.map(item=>item.id===id?{...item,...fields}:item)}));
  }
  async function send(change){
    if(busy||!me)return false;
    setBusy(true);setError('');
    try{
      const result=await request('',{planet:me.planet,...(parent?{messageId:parent}:{}),...change});
      if('liked' in change)update(change.messageId,result);
      else await load();
      return true;
    }catch(err){setError(err.message);return false}
    finally{setBusy(false)}
  }
  return <>
    {!parent&&<div className="food-comment-row">
      <h2 id="food-comments-title">评论区</h2>
      {page&&<span>{page.total} 条</span>}
      {!me&&<a className="food-comment-action" href={login}>登录后评论</a>}
    </div>}
    {me&&<Composer me={me} reply={!!parent} busy={busy} send={send}/>}
    {page&&!entries.length&&!error&&<p className="food-comment-status">{parent?'暂无回复':'暂无评论'}</p>}
    {error&&<p className="food-comment-status" role="status">{error} <button disabled={busy} onClick={()=>load()}>重新加载</button></p>}
    <ol aria-busy={busy}>
      {entries.map(entry=><li key={entry.id}>
        <Avatar entry={entry}/>
        <div>
          <div className="food-comment-row">
            <strong>星球 {entry.code}</strong><time dateTime={new Date(entry.createdAt*1000).toISOString()}>{date.format(entry.createdAt*1000)}</time>
            {me?.planet===entry.planet&&<button disabled={busy} onClick={()=>{
              if(confirm(parent?'确定删除这条回复？':'确定删除这条评论及其回复与点赞？'))send({deleteId:entry.id});
            }}>删除</button>}
          </div>
          <p>{entry.body}</p>
          {!parent&&<>
            <div className="food-comment-actions">
              <button disabled={busy} aria-pressed={entry.liked} onClick={()=>me?send({messageId:entry.id,liked:!entry.liked}):location.assign(login)}>
                <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 21 3 12C-3 5 6-1 12 6c6-7 15-1 9 6Z"/></svg>
                {entry.liked?'已赞':'点赞'} {entry.likes}
              </button>
              <button aria-expanded={open===entry.id} onClick={()=>setOpen(open===entry.id?null:entry.id)}>
                <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 4h16v13H9l-5 4Z"/></svg>
                {open===entry.id?'收起回复':'回复'} {entry.comments}
              </button>
            </div>
            {open===entry.id&&<div className="food-replies">
              {!me&&<a href={login}>登录后回复</a>}
              <Thread parent={entry.id} account={me} onCount={comments=>update(entry.id,{comments})}/>
            </div>}
          </>}
        </div>
      </li>)}
    </ol>
    {page?.more&&<button disabled={busy} onClick={()=>load(true)}>查看更多{parent?'回复':'评论'}</button>}
  </>;
}

export default function FoodComments(){
  return <section className="food-comments" id="food-comments" aria-labelledby="food-comments-title">
    <div className="food-comment-divider" aria-hidden="true">✦</div>
    <Thread/>
  </section>;
}
