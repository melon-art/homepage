// Run against the module server: PLAYWRIGHT_MODULE=<installed playwright> node tests/food-map-mobile.cjs
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const base=process.env.FOOD_MAP_URL||'http://127.0.0.1:8774';
const output=path.resolve(process.env.FOOD_MAP_OUTPUT||'.local/food-map/design-sync');
fs.mkdirSync(output,{recursive:true});

async function geometry(page){
  return page.evaluate(()=>{
    const rect=selector=>{const r=document.querySelector(selector).getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height,right:r.right,bottom:r.bottom}};
    const canvas=document.querySelector('.food-map-canvas'),matrix=new DOMMatrix(getComputedStyle(canvas).transform);
    const banner=document.querySelector('.storage-banner')?rect('.storage-banner'):null;
    return {viewport:rect('.food-map-viewport'),map:rect('.food-atlas'),header:rect('.navigation-surface'),banner,heading:rect('.food-map-heading'),zoom:matrix.a,scrollX,scrollY,innerWidth,innerHeight,documentWidth:document.documentElement.scrollWidth,documentHeight:document.documentElement.scrollHeight};
  });
}
function covers(g){
  const {viewport:v,map:m}=g;
  assert(m.x<=v.x+.6&&m.y<=v.y+.6&&m.right>=v.right-.6&&m.bottom>=v.bottom-.6,'map must cover viewport');
  assert(Math.abs(v.bottom-g.innerHeight)<1,'map reaches screen bottom');
  assert(Math.abs(g.header.y)<1,'navigation at top of screen');
  if(g.banner)assert(Math.abs(g.banner.y-g.header.bottom)<1,'notice visible below navigation');
  assert(Math.abs(v.y-(g.banner||g.header).bottom)<1,'map begins below navigation and notice');
  assert.equal(g.documentWidth,g.innerWidth);assert(g.documentHeight<=g.innerHeight+1);
  assert.equal(g.scrollX,0);assert.equal(g.scrollY,0);
}
async function touch(cdp,type,points){
  await cdp.send('Input.dispatchTouchEvent',{type,touchPoints:points.map((p,i)=>({x:p.x,y:p.y,id:p.id??i+1,radiusX:2,radiusY:2,force:1}))});
}
async function drag(cdp,from,to){
  await touch(cdp,'touchStart',[from]);
  for(let i=1;i<=8;i++)await touch(cdp,'touchMove',[{x:from.x+(to.x-from.x)*i/8,y:from.y+(to.y-from.y)*i/8}]);
  await touch(cdp,'touchEnd',[]);
}
async function pinch(cdp,center,start,end){
  await touch(cdp,'touchStart',[{x:center.x-start/2,y:center.y,id:1},{x:center.x+start/2,y:center.y,id:2}]);
  for(let i=1;i<=10;i++){
    const spread=start+(end-start)*i/10;
    await touch(cdp,'touchMove',[{x:center.x-spread/2,y:center.y,id:1},{x:center.x+spread/2,y:center.y,id:2}]);
  }
  await touch(cdp,'touchEnd',[]);
}
async function waitForMap(page){
  await page.locator('#darongcheng-marker').waitFor();
  await page.evaluate(()=>Promise.all([document.fonts.ready,...[...document.querySelectorAll('.food-region-illustration')].map(image=>image.decode())]));
  await page.waitForFunction(()=>{
    const shell=document.querySelector('.navigation-shell.is-ready');
    return shell&&Math.abs(shell.getBoundingClientRect().height-shell.querySelector('.navigation-surface').getBoundingClientRect().height)<1;
  });
  await page.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(()=>done()))));
}
async function open(page,url=base+'/food-map.html'){
  await page.goto(url);await waitForMap(page);
}

(async()=>{
  const browser=await chromium.launch({headless:true,channel:'msedge'}),results=[];
  try{
    for(const size of [{width:320,height:740},{width:390,height:844},{width:430,height:932},{width:844,height:390}]){
      const page=await browser.newPage({viewport:size,isMobile:true,hasTouch:true}),errors=[];
      page.on('pageerror',e=>errors.push(e.message));
      await open(page);const initial=await geometry(page);covers(initial);
      if(size.width<=820){
        await page.getByRole('button',{name:'打开导航菜单'}).tap();
        const drawer=page.getByRole('dialog');
        await drawer.waitFor();
        assert.equal(await drawer.getByRole('link',{name:'探索广场'}).getAttribute('href'),base+'/explore.html');
        await drawer.getByRole('button',{name:'关闭导航菜单'}).tap();
        await drawer.waitFor({state:'hidden'});covers(await geometry(page));
      }
      const cdp=await page.context().newCDPSession(page),v=initial.viewport,center={x:v.width/2,y:v.y+v.height*.58};
      await pinch(cdp,center,55,165);const zoomed=await geometry(page);covers(zoomed);assert(zoomed.zoom>2.5);
      // Zoom is in the map camera, not a browser-page zoom.
      assert.equal(await page.evaluate(()=>visualViewport.scale),1);
      const focusBefore={x:(center.x-zoomed.map.x)/zoomed.map.width,y:(center.y-zoomed.map.y)/zoomed.map.height};
      assert(Math.abs(focusBefore.x-(center.x-initial.map.x)/initial.map.width)<.01);
      assert(Math.abs(focusBefore.y-(center.y-initial.map.y)/initial.map.height)<.01);
      await drag(cdp,center,{x:center.x+70,y:center.y-55});
      const moved=await geometry(page);covers(moved);assert(moved.map.x>zoomed.map.x+50);assert(moved.map.y<zoomed.map.y-40);
      assert(Math.abs(moved.heading.x-initial.heading.x)<.1&&Math.abs(moved.heading.y-initial.heading.y)<.1);
      // Repeated pans toward every edge cannot reveal space outside the image.
      for(const [dx,dy] of [[120,80],[-120,-80],[120,-80],[-120,80]]){
        for(let i=0;i<4;i++)await drag(cdp,center,{x:center.x+dx,y:center.y+dy});
        covers(await geometry(page));
      }
      await pinch(cdp,center,180,15);const minimum=await geometry(page);covers(minimum);assert.equal(minimum.zoom,1);
      await page.getByRole('button',{name:'放大地图',exact:true}).click();assert((await geometry(page)).zoom>1);
      await page.getByRole('button',{name:'重置地图视野'}).click();assert.equal((await geometry(page)).zoom,1);
      await page.getByRole('button',{name:'缩小地图',exact:true}).isDisabled().then(value=>assert(value));
      // Focusing a clipped destination pans it into view without scrolling the page.
      for(const region of ['darongcheng','wudaokou']){
        const link=page.locator('#'+region+'-marker');await link.focus();
        const box=await link.boundingBox();assert(box.x>=-.5&&box.x+box.width<=size.width+.5);
        assert(box.y>=v.y-.5&&box.y+box.height<=size.height+.5);
        await link.press('Enter');await page.locator('.food-recommendations').waitFor();assert(page.url().includes('food-map-'+region+'.html'));
        await page.getByRole('link',{name:'返回美食地图'}).click();await waitForMap(page);
        assert.equal(page.url(),base+'/food-map.html#'+region+'-marker');
        const spot=await page.locator('#'+region+'-marker .food-beacon').boundingBox();
        assert(spot.x>=0&&spot.x+spot.width<=size.width&&spot.y>=v.y&&spot.y+spot.height<=size.height);
        covers(await geometry(page));
      }
      // A slow drag starting on a link must not become a click.
      const link=page.locator('#darongcheng-marker');await link.focus();const box=await link.boundingBox();
      const start={x:box.x+box.width/2,y:box.y+box.height*.28};
      await drag(cdp,start,{x:start.x+24,y:start.y});
      assert.equal(new URL(page.url()).pathname,'/food-map.html');
      const tapBox=await link.boundingBox();await page.touchscreen.tap(tapBox.x+tapBox.width/2,tapBox.y+tapBox.height*.28);
      await page.locator('.food-recommendations').waitFor();assert(page.url().includes('food-map-darongcheng.html'));
      await open(page,base+'/food-map.html#wudaokou-marker');
      await page.locator('#wudaokou-marker .food-beacon').tap();
      await page.locator('.food-recommendations').waitFor();assert(page.url().includes('food-map-wudaokou.html'));
      await open(page);await page.emulateMedia({reducedMotion:'reduce'});
      await page.getByRole('button',{name:'放大地图',exact:true}).click();covers(await geometry(page));
      await page.getByRole('button',{name:'重置地图视野'}).click();
      if(size.width===390)await page.screenshot({path:path.join(output,'mobile-viewport-390.png')});
      assert.equal(errors.length,0);results.push({size,initial,zoomed,moved,minimum,errors});await page.close();
    }
    // Rotation / browser viewport changes re-cover the frame, including after zooming.
    const rotation=await browser.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true});await open(rotation);
    await rotation.getByRole('button',{name:'放大地图',exact:true}).click();
    await rotation.setViewportSize({width:844,height:390});await rotation.waitForTimeout(100);covers(await geometry(rotation));
    await rotation.setViewportSize({width:390,height:660});await rotation.waitForTimeout(100);covers(await geometry(rotation));await rotation.close();
    const failure=await browser.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true});let failed=false;
    await failure.route('**/beijing-sunset-map.webp*',route=>{if(!failed){failed=true;return route.abort()}return route.continue()});
    await failure.goto(base+'/food-map.html?preview=food-map');await failure.getByRole('button',{name:'重新加载地图'}).waitFor();
    assert.equal(await failure.locator('.food-beacon').count(),0);
    await failure.getByRole('button',{name:'重新加载地图'}).click();await waitForMap(failure);covers(await geometry(failure));await failure.close();
    // Desktop keeps the full-width natural-ratio image and no mobile controls.
    const desktop=await browser.newPage({viewport:{width:1440,height:1000}});await open(desktop);const desktopGeometry=await geometry(desktop);
    assert(Math.abs(desktopGeometry.map.width-1440)<1);assert(Math.abs(desktopGeometry.map.height-1440*2730/4830)<1);
    assert.equal(await desktop.locator('.food-map-controls').count(),0);assert.equal(await desktop.locator('.food-map-canvas').getAttribute('style'),null);
    await desktop.screenshot({path:path.join(output,'mobile-viewport-desktop.png'),fullPage:true});await desktop.close();
    const baseline=require('node:child_process').execFileSync('git',['rev-parse','--short','HEAD'],{encoding:'utf8'}).trim();
    fs.writeFileSync(path.join(output,'mobile-viewport-checks.json'),JSON.stringify({date:new Date().toISOString(),baseline,results,rotation:'passed',failureRetry:'passed',desktopGeometry},null,2));
    console.log(JSON.stringify({passed:results.map(r=>r.size),rotation:'passed',failureRetry:'passed',desktop:'passed'}));
  }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
