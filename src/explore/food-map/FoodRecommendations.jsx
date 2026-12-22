import React, {useEffect, useLayoutEffect, useRef, useState} from 'react';
import FoodComments from './FoodComments.jsx';
import darongcheng from './darongcheng.json';

const destinations={
  darongcheng:{name:'大融城',location:'北京 · 中关村 ART PARK',directory:darongcheng},
  wudaokou:{name:'五道口',location:'五道口 U-CENTER'},
};

function Icon({name}) {
  const paths={
    back:'M20 12H4m7-7-7 7 7 7',
    grid:'M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z',
    list:'M4 6h1m4 0h11M4 12h1m4 0h11M4 18h1m4 0h11',
    close:'M5 5l14 14M19 5 5 19',
    prev:'M15 5l-7 7 7 7',next:'M9 5l7 7-7 7',
    pin:'M19 10c0 5-7 12-7 12S5 15 5 10a7 7 0 1 1 14 0ZM15 10a3 3 0 1 1-6 0 3 3 0 1 1 6 0Z',
  };
  return <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path d={paths[name]}/></svg>;
}

function ShopCopy({shop,onOpen}) {
  return <div className="food-shop-copy">
    <h3 className="food-shop-review"><button type="button" className="food-shop-open" onClick={onOpen}
      aria-haspopup="dialog" aria-label={shop.name+'，'+shop.review+'，查看详情'}>{shop.review||'评价待补充'}</button></h3>
    <div className="food-shop-meta">
      <span className="food-shop-name">{shop.name}</span>
      {shop.cuisine&&<span className="food-shop-cuisine">{shop.cuisine}</span>}
    </div>
  </div>;
}

const photoSizes={
  grid:'(max-width:315px) 94vw, (max-width:820px) 46vw, (max-width:1120px) 31vw, (max-width:1660px) 23vw, 19vw',
  list:'(max-width:660px) 28vw, clamp(156px,17vw,210px)',
};

function ShopPhoto({shop,eager=false,view}) {
  const [useOriginal,setUseOriginal]=useState(false);
  const [failed,setFailed]=useState(false);
  if(!shop.image||failed)return <div className="food-shop-photo is-missing">图片待补充</div>;
  const srcSet=view&&!useOriginal?shop.srcSet:undefined;
  const thumbnail=view&&!useOriginal&&shop.thumbnail;
  return <img srcSet={srcSet} sizes={srcSet?photoSizes[view]:undefined} src={thumbnail||shop.image}
    alt={shop.alt||shop.name} width={shop.width} height={shop.height} loading={eager?'eager':'lazy'}
    decoding="async" onError={()=>srcSet||thumbnail?setUseOriginal(true):setFailed(true)}/>;
}

function shopWithChanges(shop) {
  const saved=SiteStorage.foodShops?.[shop.id];
  if(!saved)return shop;
  const {image,preview,...fields}=saved;
  return image?{...shop,...fields,image:image.path,thumbnail:preview.path,srcSet:undefined,
    width:undefined,height:undefined,alt:fields.name+'的菜品照片'}:{...shop,...fields};
}

function ShopEditor({shop,onCancel,onSave}) {
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [photo,setPhoto]=useState(null);
  const [reading,setReading]=useState(false);
  const request=useRef(0);
  function selectFile(event){
    const input=event.target,file=input.files[0],id=++request.current;
    setPhoto(null);
    setError('');
    setReading(false);
    if(!file)return;
    if(!['image/jpeg','image/png','image/webp'].includes(file.type)||file.size>5*1024*1024){
      input.value='';
      setError('请选择不超过 5 MB 的 JPG、PNG 或 WebP 照片。');
      return;
    }
    setReading(true);
    const reader=new FileReader();
    reader.onloadend=async()=>{
      if(id!==request.current)return;
      try{
        if(reader.error)throw reader.error;
        const img=new Image();
        img.src=reader.result;
        await img.decode();
        if(id===request.current)setPhoto({name:file.name,data:reader.result});
      }catch{
        if(id===request.current){input.value='';setError('照片读取失败，请换一张。')}
      }finally{if(id===request.current)setReading(false)}
    };
    reader.readAsDataURL(file);
  }
  async function submit(event){
    event.preventDefault();
    if(busy||reading)return;
    const fields=new FormData(event.currentTarget);
    const value={id:shop.id};
    for(const key of ['name','location','cuisine','reason','review'])value[key]=fields.get(key).trim();
    value.dishes=fields.getAll('dish').map(s=>s.trim()).filter(Boolean);
    if(value.dishes.length<3||new Set(value.dishes).size!==value.dishes.length){
      setError('请填写 3 至 4 道不同的推荐菜。');return;
    }
    if(photo)value.image=photo;
    setBusy(true);setError('');
    try{
      await SiteStorage.saveFoodShop(value,shop.revision||0);
      onSave();
    }catch(err){setError(err.message);setBusy(false)}
  }
  return <form className="food-editor" onSubmit={submit}>
    <h2 id="food-detail-title">编辑餐厅</h2>
    <fieldset disabled={busy}>
      <label>店名<input name="name" defaultValue={shop.name} required maxLength={40}/></label>
      <label>种类<input name="cuisine" defaultValue={shop.cuisine} required maxLength={24}/></label>
      <label className="food-editor-wide">位置<input name="location" defaultValue={shop.location} required maxLength={100}/></label>
      <div className="food-editor-wide food-editor-dishes">
        <span>推荐菜（3 至 4 道）</span>
        {[0,1,2,3].map(i=><input key={i} aria-label={'推荐菜 '+(i+1)} name="dish" defaultValue={shop.dishes[i]||''}
          required={i<3} maxLength={40} placeholder={i===3?'第四道，可选':''}/>)}
      </div>
      <label className="food-editor-wide">推荐理由<textarea name="reason" defaultValue={shop.reason} rows="3" required maxLength={500}/></label>
      <label className="food-editor-wide">一句话评价<textarea name="review" defaultValue={shop.review} rows="2" required maxLength={100}/></label>
      <div className="food-editor-wide food-edit-photo">
        <img alt="当前照片预览" src={photo?.data||shop.image}/>
        <label>更换封面照片（JPG、PNG、WebP，最多 5 MB）<input type="file" accept="image/jpeg,image/png,image/webp" onChange={selectFile}/></label>
      </div>
    </fieldset>
    {error&&<p role="alert">{error}</p>}
    <div className="food-editor-actions">
      <button type="button" disabled={busy} onClick={onCancel}>取消</button>
      <button className="food-primary" disabled={busy||reading}>{busy?'正在保存…':reading?'读取照片…':'保存修改'}</button>
    </div>
  </form>;
}

function ShopDetails({shops,start,onClose}) {
  const dialog=useRef(null);
  const [index,setIndex]=useState(start);
  const [editing,setEditing]=useState(null);
  const [expanded,setExpanded]=useState(false);
  const [photoIndex,setPhotoIndex]=useState(0);
  const [saved,setSaved]=useState(false);
  const shop=shops[index];
  const photo=shop.photos[photoIndex];
  const currentPhoto=photoIndex===0?shop:{image:photo.image,alt:shop.name+' · 原帖 P'+photo.number};
  const step=delta=>{setPhotoIndex(0);setSaved(false);setIndex(i=>(i+delta+shops.length)%shops.length)};
  useEffect(()=>{dialog.current.showModal()},[]);
  useLayoutEffect(()=>{
    dialog.current.scrollTop=0;
    if(dialog.current.open)dialog.current.querySelector('input,button')?.focus({preventScroll:true});
  },[index,editing,expanded]);
  function key(event){
    if(!editing&&(event.key==='ArrowLeft'||event.key==='ArrowRight')){
      event.preventDefault();
      step(event.key==='ArrowLeft'?-1:1);
    }
  }
  function close(){
    if(expanded)setExpanded(false);
    else if(!editing)dialog.current.close();
  }
  return <dialog ref={dialog} className={'food-detail'+(expanded?' is-expanded':'')+(editing?' is-editing':'')}
    aria-labelledby="food-detail-title" onClose={onClose} onKeyDown={key}
    onCancel={event=>{if(editing||expanded){event.preventDefault();setExpanded(false)}}}
    onClick={event=>{if(event.target===dialog.current)close()}}>
    {editing?<ShopEditor shop={editing} onCancel={()=>setEditing(null)} onSave={()=>{setPhotoIndex(0);setEditing(null);setSaved(true)}}/>:
    <div className="food-detail-inner">
      <div className="food-detail-tools">
        <button type="button" disabled={shops.length===1} aria-label="上一家" onClick={()=>step(-1)}><Icon name="prev"/></button>
        <span>{index+1} / {shops.length}</span>
        <button type="button" disabled={shops.length===1} aria-label="下一家" onClick={()=>step(1)}><Icon name="next"/></button>
        <button type="button" aria-label={expanded?'返回餐厅详情':'关闭详情'} onClick={close}><Icon name="close"/></button>
      </div>
      <div className="food-detail-gallery">
      <button type="button" className="food-detail-photo" aria-label={expanded?'收起照片':'查看'+shop.name+'大图'}
        onClick={()=>setExpanded(!expanded)}>
        <ShopPhoto shop={currentPhoto} key={currentPhoto.image} eager/>
      </button>
      <div className="food-detail-pager" role="group" aria-label="选择餐厅照片">
        {shop.photos.map(({number},i)=><button type="button" key={number} aria-pressed={i===photoIndex}
          aria-label={'第'+(i+1)+'张照片'} onClick={()=>setPhotoIndex(i)}>
          {shop.thumbnail&&i===0?'封面':'P'+number}
        </button>)}
      </div>
      </div>
      <div className="food-detail-copy" aria-live="polite">
        <div className="food-detail-kicker">{shop.cuisine}<span>大融城食记</span></div>
        <h2 id="food-detail-title">{shop.name}</h2>
        <p className="food-detail-place"><Icon name="pin"/>{shop.location}</p>
        <blockquote>{shop.review}</blockquote>
        <h3>推荐菜</h3>
        <ul>{shop.dishes.map(dish=><li key={dish}>{dish}</li>)}</ul>
        <h3>推荐理由</h3>
        <p>{shop.reason}</p>
        <p className="food-detail-source">探店来源 · 小红书 @{shop.author}{shop.id==='moji'?'（图中文字）':''}</p>
        {SiteStorage.canEditFoodShops?<div className="food-detail-admin">
          <button type="button" onClick={()=>{setEditing(shop);setSaved(false)}}>编辑餐厅</button>
          {saved&&<span role="status">已保存</span>}
        </div>:document.body.dataset.signedIn==='true'&&!SiteStorage.isViewer?
          <p className="food-detail-admin">编辑餐厅功能待主服务重启后启用。</p>:
          !SiteStorage.isViewer&&SiteStorage.mode==='file'&&
          <a className="food-admin-login" href={'login.html?next=food-map&shop='+shop.id}>管理员登录</a>}
      </div>
    </div>}
  </dialog>;
}

function RestaurantDirectory({destination,returnUrl}) {
  const allShops=destination.directory.shops.map(shopWithChanges);
  const [filters,setFilters]=useState([]);
  const cuisines=[...new Set(allShops.map(shop=>shop.cuisine))];
  const active=filters.filter(c=>cuisines.includes(c));
  const shops=active.length?allShops.filter(shop=>active.includes(shop.cuisine)):allShops;
  const visibleIds=shops.map(shop=>shop.id).join(',');
  function toggle(tag){
    setFilters(active.includes(tag)?active.filter(c=>c!==tag):[...active,tag]);
  }
  useEffect(()=>{
    if(location.hash==='#food-comments')document.getElementById('food-comments')?.scrollIntoView();
  },[]);
  const [view,setView]=useState('grid');
  const [selected,setSelected]=useState(()=>{
    const i=allShops.findIndex(shop=>location.hash==='#shop-'+shop.id);
    return i<0?null:{ids:allShops.map(shop=>shop.id),index:i};
  });
  function closeDetail(){
    if(location.hash.startsWith('#shop-'))history.replaceState(history.state,'',location.pathname+location.search);
    setSelected(null);
  }
  const directory=useRef(null);
  useLayoutEffect(()=>{
    if(view!=='grid')return;
    // Each item spans enough tracks for the photo, caption and bottom spacing.
    const track=parseFloat(getComputedStyle(directory.current).gridAutoRows);
    const items=Array.from(directory.current.children);
    const observer=new ResizeObserver(entries=>{
      for(const {target,borderBoxSize} of entries){
        target.style.gridRowEnd='span '+Math.ceil(borderBoxSize[0].blockSize/track);
      }
    });
    items.forEach(item=>observer.observe(item,{box:'border-box'}));
    return ()=>{
      observer.disconnect();
      items.forEach(item=>item.style.removeProperty('grid-row-end'));
    };
  },[view,visibleIds]);
  return <main className="food-recommendations food-directory">
    <div className="food-directory-heading">
      <div>
        <a className="return-link" href={returnUrl}><Icon name="back"/>返回美食地图</a>
        <h1>{destination.name}<span>食记</span></h1>
        <p className="food-recommendations-location"><Icon name="pin"/>{destination.location}</p>
      </div>
      <div className="food-directory-art" aria-hidden="true">
        <svg viewBox="0 0 360 110" preserveAspectRatio="none">
          <path d="M7 78C84 104 86 6 173 30S246 101 354 64" strokeDasharray="5 7"/>
          <circle cx="7" cy="78" r="5"/>
        </svg>
        <img src="explore/assets/darongcheng-demo/art-park.webp" width="460" height="332" alt=""/>
      </div>
    </div>
    <section aria-labelledby="food-shop-count">
      <div className="food-directory-tools">
        <div>
          <h2 id="food-shop-count" aria-live="polite">{shops.length} 家餐厅</h2>
          <p>小红书探店摘录</p>
        </div>
        <div className="food-view-switch" role="group" aria-label="餐厅展示方式">
          {['grid','list'].map(mode=><button key={mode} type="button" aria-pressed={view===mode}
            onClick={()=>setView(mode)}><Icon name={mode}/><span>{mode==='grid'?'图文':'列表'}</span></button>)}
        </div>
      </div>
      <div className="food-filters" role="group" aria-label="按菜品种类筛选，可多选">
        <button type="button" aria-pressed={!active.length} onClick={()=>setFilters([])}>全部</button>
        {cuisines.map(c=><button key={c} type="button" aria-pressed={active.includes(c)} onClick={()=>toggle(c)}>{c}</button>)}
      </div>
      <ul ref={directory} className={`food-shops food-shops-${view}`}>
        {shops.map((shop,i)=><li key={shop.id}>
          <article className="food-shop-card">
            <div className="food-shop-photo"><ShopPhoto key={shop.image} shop={shop} view={view} eager={i<2}/></div>
            <ShopCopy shop={shop} onOpen={()=>setSelected({ids:shops.map(item=>item.id),index:i})}/>
          </article>
        </li>)}
      </ul>
    </section>
    <FoodComments/>
    {selected&&<ShopDetails shops={allShops.filter(shop=>selected.ids.includes(shop.id))} start={selected.index} onClose={closeDetail}/>}
  </main>;
}

export default function FoodRecommendations({regionId='darongcheng'}) {
  const destination=destinations[regionId];
  const returnUrl=`food-map.html#${regionId}-marker`;
  if(destination.directory?.shops.length)return <RestaurantDirectory destination={destination} returnUrl={returnUrl}/>;
  return <main className="food-recommendations">
    <a className="return-link" href={returnUrl}>← 返回美食地图</a>
    <h1>{destination.name}推荐</h1>
    <p className="food-recommendations-location">{destination.location}</p>
    <section className="food-recommendations-empty" aria-label="美食推荐内容">
      <p>推荐内容待添加。</p>
    </section>
  </main>;
}
