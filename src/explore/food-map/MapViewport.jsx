import React,{useEffect,useLayoutEffect,useRef,useState} from 'react';
import {poster,regions,project} from './poster-geography.js';

const mobileQuery='(max-width:620px), (max-width:950px) and (pointer:coarse)';
const maxZoom=4;
const clamp=(value,min,max)=>Math.max(min,Math.min(max,value));

// One camera moves the image, labels, illustrations and links together.
export default function MapViewport({children,ready}) {
  const viewport=useRef(null),canvas=useRef(null),camera=useRef(null),actions=useRef(null);
  const [mobile,setMobile]=useState(()=>matchMedia(mobileQuery).matches);
  const [limits,setLimits]=useState({min:true,max:false});
  useEffect(()=>{
    const media=matchMedia(mobileQuery),refresh=()=>setMobile(media.matches);
    media.addEventListener('change',refresh);
    return()=>media.removeEventListener('change',refresh);
  },[]);

  useLayoutEffect(()=>{
    if(!mobile)return;
    const frame=viewport.current,layer=canvas.current,pointers=new Map();
    let gesture=null,suppressClick=false;
    const point=event=>{const box=frame.getBoundingClientRect();return {x:event.clientX-box.left,y:event.clientY-box.top}};
    const sample=()=>{
      const points=[...pointers.values()];
      if(!points.length)return null;
      const a=points[0],b=points[1]||a;
      return {x:(a.x+b.x)/2,y:(a.y+b.y)/2,distance:Math.hypot(b.x-a.x,b.y-a.y)};
    };
    const apply=next=>{
      const zoom=clamp(next.zoom,1,maxZoom);
      const view={...next,zoom,x:clamp(next.x,next.width-next.baseWidth*zoom,0),y:clamp(next.y,next.height-next.baseHeight*zoom,0)};
      camera.current=view;
      layer.style.width=view.baseWidth+'px';
      layer.style.transform=`translate3d(${view.x}px,${view.y}px,0) scale(${zoom})`;
      setLimits(previous=>{
        const min=zoom<=1.001,max=zoom>=maxZoom-.001;
        return previous.min===min&&previous.max===max?previous:{min,max};
      });
    };
    const center=(view,x=.5,y=.5)=>({...view,x:view.width/2-x*view.baseWidth*view.zoom,y:view.height/2-y*view.baseHeight*view.zoom});
    const reset=()=>{
      const view=camera.current;
      if(view)apply(center({...view,zoom:1}));
    };
    const zoomAt=(zoom,x,y)=>{
      const view=camera.current;if(!view)return;
      const next=clamp(zoom,1,maxZoom),ratio=next/view.zoom;
      apply({...view,zoom:next,x:x-(x-view.x)*ratio,y:y-(y-view.y)*ratio});
    };
    const reveal=id=>{
      const region=regions.find(item=>item.id+'-marker'===id),view=camera.current;
      if(!region||!view)return;
      const [x,y]=project(...region.anchor);
      apply(center(view,x/poster.width,y/poster.height));
    };
    const measure=()=>{
      const {width,height}=frame.getBoundingClientRect();
      if(!width||!height)return;
      const baseWidth=Math.max(width,height*poster.width/poster.height),baseHeight=baseWidth*poster.height/poster.width;
      const previous=camera.current;
      const view={width,height,baseWidth,baseHeight,zoom:previous?.zoom||1,x:0,y:0};
      if(previous){
        apply(center(view,(previous.width/2-previous.x)/(previous.baseWidth*previous.zoom),(previous.height/2-previous.y)/(previous.baseHeight*previous.zoom)));
      }else{
        apply(center(view));
        reveal(location.hash.slice(1));
      }
      pointers.clear();gesture=null;
    };
    const down=event=>{
      if(event.button!==0&&event.pointerType==='mouse')return;
      if(!pointers.size)suppressClick=false;
      pointers.set(event.pointerId,point(event));
      if(pointers.size>1)suppressClick=true;
      gesture=sample();
      // Capture on the link itself so a stationary tap keeps native navigation.
      (event.target.closest('.food-region-marker')||frame).setPointerCapture(event.pointerId);
    };
    const move=event=>{
      if(!pointers.has(event.pointerId)||!camera.current)return;
      const previous=pointers.get(event.pointerId),next=point(event);
      if(Math.hypot(next.x-previous.x,next.y-previous.y)>0)event.preventDefault();
      pointers.set(event.pointerId,next);
      const current=sample(),view=camera.current;
      if(!gesture){gesture=current;return;}
      if(pointers.size>1){
        const zoom=clamp(view.zoom*(gesture.distance?current.distance/gesture.distance:1),1,maxZoom),ratio=zoom/view.zoom;
        apply({...view,zoom,x:current.x-(gesture.x-view.x)*ratio,y:current.y-(gesture.y-view.y)*ratio});
        suppressClick=true;
      }else{
        // Accumulate small moves as well; a slow drag must never open a link.
        const travel=(previous.travel||0)+Math.hypot(next.x-previous.x,next.y-previous.y);
        pointers.set(event.pointerId,{...next,travel});
        if(travel>6)suppressClick=true;
        apply({...view,x:view.x+current.x-gesture.x,y:view.y+current.y-gesture.y});
      }
      gesture=current;
    };
    const up=event=>{
      if(event.type==='pointercancel')suppressClick=true;
      pointers.delete(event.pointerId);gesture=sample();
    };
    const click=event=>{if(suppressClick&&event.detail!==0){event.preventDefault();event.stopPropagation();}};
    const key=event=>{
      if(event.target!==frame||!camera.current)return;
      const view=camera.current,delta={ArrowLeft:[60,0],ArrowRight:[-60,0],ArrowUp:[0,60],ArrowDown:[0,-60]}[event.key];
      if(delta){event.preventDefault();apply({...view,x:view.x+delta[0],y:view.y+delta[1]});}
      else if(['+','=','-','Home'].includes(event.key)){
        event.preventDefault();
        if(event.key==='Home')reset();else zoomAt(view.zoom*(event.key==='-'?1/1.4:1.4),view.width/2,view.height/2);
      }
    };
    const focus=event=>{
      const link=event.target.closest('.food-region-marker');if(!link)return;
      const box=link.querySelector('.food-beacon').getBoundingClientRect(),bounds=frame.getBoundingClientRect();
      if(box.left<bounds.left+8||box.right>bounds.right-8||box.top<bounds.top+8||box.bottom>bounds.bottom-8)reveal(link.id);
    };
    const hash=()=>reveal(location.hash.slice(1));
    actions.current={reset,zoom:factor=>{const view=camera.current;if(view)zoomAt(view.zoom*factor,view.width/2,view.height/2)}};
    const observer=new ResizeObserver(measure);observer.observe(frame);measure();
    const handlers={pointerdown:down,pointermove:move,pointerup:up,pointercancel:up,lostpointercapture:up,keydown:key,focusin:focus};
    Object.entries(handlers).forEach(([name,handler])=>frame.addEventListener(name,handler));
    frame.addEventListener('click',click,true);window.addEventListener('hashchange',hash);
    return()=>{
      observer.disconnect();Object.entries(handlers).forEach(([name,handler])=>frame.removeEventListener(name,handler));
      frame.removeEventListener('click',click,true);window.removeEventListener('hashchange',hash);
      layer.style.removeProperty('width');layer.style.removeProperty('transform');camera.current=null;actions.current=null;
    };
  },[mobile]);

  return <>
    <div className="food-map-viewport" ref={viewport} tabIndex={mobile?0:undefined} role={mobile?'group':undefined} aria-label={mobile?'地图，可拖动或双指缩放；方向键移动，加减号缩放，Home复位':undefined}>
      <div className="food-map-canvas" ref={canvas}>{children}</div>
    </div>
    {mobile&&ready&&<div className="food-map-controls" role="group" aria-label="地图视野">
      <button type="button" aria-label="放大地图" disabled={limits.max} onClick={()=>actions.current?.zoom(1.4)}><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14M12 5v14"/></svg></button>
      <button type="button" aria-label="缩小地图" disabled={limits.min} onClick={()=>actions.current?.zoom(1/1.4)}><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14"/></svg></button>
      <button type="button" aria-label="重置地图视野" onClick={()=>actions.current?.reset()}><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 4H4v4m12-4h4v4M4 16v4h4m12-4v4h-4"/></svg></button>
    </div>}
  </>;
}
