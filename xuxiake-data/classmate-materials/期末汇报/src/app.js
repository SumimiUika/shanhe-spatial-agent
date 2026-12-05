(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const svg = $("map-svg");
  const ns = "http://www.w3.org/2000/svg";
  const phases = new Map(CHAPTERS.map(c => [c.id, c]));
  const points = ROWS.map(([id,name,modern,date,phase,lon,lat,evidence,theme,note,source,citation,label]) =>
    ({id,name,modern,date,phase,lon,lat,evidence,theme,note,source,citation,label}));
  const pointById = new Map(points.map(p => [p.id,p]));
  const excerpts = {tiantai:"停足仙筏橋，觀石樑臥虹，飛瀑噴雪，幾不欲臥。", tengchong:"遙望峽中蒸騰之氣，東西數處，鬱然勃發，如濃煙卷霧。"};
  const waterLabels = [
    [122.6,26.8,"东 海"],[113.5,21.8,"南 海"],[121.8,36.4,"黄 海"],
    [115.35,30.05,"长 江"],[111.6,23.3,"珠 江"],[101.8,25.9,"云 贵 高 原",true],
    [117.6,33.6,"江 淮",true],[107.8,35.8,"秦 岭",true],
  ];
  let index = 0, selected = null, lines = true, diaryOnly = false, timer = null;
  let view = {cx:500,cy:374,k:1}, W = 0, H = 0, minK = 1, drag = null, suppressClick = false;
  const project = (lon,lat) => [(lon - 96) * 34, (42 - lat) * 39];
  const screen = ([x,y]) => [(x - view.cx) * view.k + W/2, (y - view.cy) * view.k + H/2];
  const here = () => CHAPTERS[index];
  const matching = () => index === 0 ? points : points.filter(p => p.phase === here().id);
  const visible = () => matching().filter(p => !diaryOnly || p.evidence === "diary");
  const node = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text) n.textContent = text;
    return n;
  };
  const shape = (tag, attrs, text) => {
    const n = document.createElementNS(ns, tag);
    for (const [k,v] of Object.entries(attrs)) n.setAttribute(k,v);
    if (text) n.textContent = text;
    return n;
  };
  function button(cls,text,onClick){
    const b = node("button",cls,text); b.type = "button";
    b.addEventListener("click",onClick); return b;
  }
  function link([title,url]){
    const a = node("a","source-link",title + " ↗"); a.href = url; a.target = "_blank"; a.rel = "noopener noreferrer"; return a;
  }

  const baseLayer = shape("g",{});
  const gridLayer = shape("g",{"aria-hidden":"true","pointer-events":"none"});
  const nameLayer = shape("g",{"aria-hidden":"true","pointer-events":"none"});
  $("world").append(baseLayer,gridLayer,nameLayer);
  baseLayer.append(
    shape("path",{d:BASEMAP.land,fill:"#f1ead6",stroke:"#b3bda5","stroke-width":1,"vector-effect":"non-scaling-stroke","fill-rule":"evenodd"}),
    shape("path",{d:BASEMAP.rivers,fill:"none",stroke:"#6f9c95","stroke-width":1.02,opacity:.73,"vector-effect":"non-scaling-stroke"}),
    shape("path",{d:BASEMAP.lakes,fill:"#bbd1bd",stroke:"#9db6a4","stroke-width":.6,"vector-effect":"non-scaling-stroke"}),
  );
  const gridLines = shape("path",{fill:"none",stroke:"#708574","stroke-width":.55,"stroke-dasharray":"2 5",opacity:.54,"vector-effect":"non-scaling-stroke"});
  gridLayer.append(gridLines);
  for(const phase of CHAPTERS.filter(c => c.color)){
    const arrow = shape("marker",{id:`arrow-${phase.id}`,viewBox:"0 0 10 10",refX:9,refY:5,markerWidth:8,markerHeight:8,orient:"auto",markerUnits:"userSpaceOnUse"});
    arrow.append(shape("path",{d:"M0 0 10 5 0 10 2.5 5Z",fill:phase.color})); $("map-defs").append(arrow);
  }
  const closeEnough = (p,q) => p.lon === q.lon && p.lat === q.lat;
  function groups(){
    const m = new Map();
    for (const p of visible()){
      const key = `${p.lon},${p.lat}`;
      if (!m.has(key)) m.set(key,[]);
      m.get(key).push(p);
    }
    return [...m.values()];
  }
  function boundView(){
    const extraX = W / (view.k * 2), extraY = H / (view.k * 2);
    const limit = (v,mid,reach) => Math.min(mid+reach,Math.max(mid-reach,v));
    view.cx = limit(view.cx,510,Math.max(300,520-extraX*.25));
    view.cy = limit(view.cy,383,Math.max(220,390-extraY*.25));
  }
  function overviewView(){
    // Fit the plotted historical region, reserving room for map furniture.
    const compact = W < 550;
    fitPoints(points, compact ? 41 : 78, compact ? 47 : 54, 75, 1.65);
  }
  function fitPoints(ps,padX,padTop,padBottom,maxK){
    const xy = ps.map(p=>project(p.lon,p.lat));
    const xs=xy.map(v=>v[0]),ys=xy.map(v=>v[1]);
    const x0=Math.min(...xs),x1=Math.max(...xs),y0=Math.min(...ys),y1=Math.max(...ys);
    const k=Math.max(minK,Math.min((W-padX*2)/Math.max(x1-x0,80),(H-padTop-padBottom)/Math.max(y1-y0,70),maxK));
    view={cx:(x0+x1)/2,cy:(y0+y1)/2+(padBottom-padTop)/(2*k),k};
  }
  function fit(){
    if(!W || !H) return;
    const ps=matching();
    if(index===0 || !ps.length) overviewView();
    else fitPoints(ps,W<550?49:95,49, W<550?78:66, W<550?2.45:3.1);
    draw();
  }
  function draw(){
    if(!W || !H) return;
    const [ox,oy]=screen([0,0]);
    baseLayer.setAttribute("transform",`translate(${ox} ${oy}) scale(${view.k})`);
    gridLayer.replaceChildren(gridLines);
    nameLayer.replaceChildren();
    let d="";
    for(let lon=96;lon<=128;lon+=4){
      const [x]=screen(project(lon,0)); if(x<0||x>W)continue;
      d+=`M${x} 0V${H}`;
      if(x>15 && x<W-52) gridLayer.append(shape("text",{x:x+3,y:15,class:"grid-label"},`${lon}°E`));
    }
    for(let lat=16;lat<=44;lat+=4){
      const [,y]=screen(project(0,lat)); if(y<0||y>H)continue;
      d+=`M0 ${y}H${W}`;
      if(y>29 && y<H-57) gridLayer.append(shape("text",{x:5,y:y-3,class:"grid-label"},`${lat}°N`));
    }
    gridLines.setAttribute("d",d);
    const routeLayer=$("routes"); routeLayer.replaceChildren();
    if(lines && !diaryOnly){
      for(const r of ROUTES){
        if(index!==0 && r.phase!==here().id) continue;
        const q=r.stops.map(id=>pointById.get(id)).map(p=>screen(project(p.lon,p.lat)));
        const stop=q.length-1, command=[`M${q[0]}`];
        for(let j=1;j<=stop;j++){
          const [x0,y0]=q[j-1]; let [x1,y1]=q[j];
          const dist=Math.hypot(x1-x0,y1-y0);
          const bend=r.type==="direction" ? Math.min(115,Math.max(34,Math.abs(r.bend*view.k))) : Math.min(Math.abs(r.bend*view.k),dist*.22)*Math.sign(r.bend);
          const mx=(x0+x1)/2, my=(y0+y1)/2+(r.type==="direction"?-bend:bend);
          if(j===stop && dist>20){
            const s=11/Math.hypot(x1-mx,y1-my);
            x1-=(x1-mx)*s;y1-=(y1-my)*s;
          }
          command.push(`Q${mx},${my} ${x1},${y1}`);
        }
        routeLayer.append(shape("path",{d:command.join(" "),stroke:phases.get(r.phase).color,fill:"none","stroke-width":index===0?2.2:3,
          "stroke-linecap":"round",opacity:r.type==="direction"?.70:.58,
          "stroke-dasharray":r.type==="direction"?"7 6":"none","pointer-events":"none","marker-end":`url(#arrow-${r.phase})`}));
      }
    }
    const layer=$("pins");
    const focusedId=document.activeElement?.dataset?.point;
    layer.replaceChildren();
    const mark=groups().map(group=>{
      const p=group.find(v=>v.id===selected?.id) || group.find(v=>v.evidence==="diary") || group.find(v=>v.evidence==="record") || group[0];
      const [x,y]=screen(project(p.lon,p.lat));
      return {p,group,x,y,active:group.some(v=>v.id===selected?.id)};
    }).filter(({x,y})=>x>=0&&y>=0&&x<=W&&y<=H);
    const key=$("map").querySelector(".map-key");
    const caption=$("map").querySelector(".map-caption");
    const occupied=[{x:W-52,y:5,w:52,h:173},{x:key.offsetLeft-3,y:key.offsetTop-4,w:key.offsetWidth+6,h:key.offsetHeight+8},
      {x:caption.offsetLeft-3,y:caption.offsetTop-4,w:caption.offsetWidth+6,h:caption.offsetHeight+8}];
    for(const {x,y} of mark) occupied.push({x:x-6,y:y-6,w:12,h:12});
    const overlaps=(a,b)=>a.x<b.x+b.w&&a.x+a.w>b.x&&a.y<b.y+b.h&&a.y+a.h>b.y;
    const free=rect=>rect.x>3&&rect.x+rect.w<W-3&&rect.y>17&&rect.y+rect.h<H-3&&!occupied.some(v=>overlaps(v,rect));
    const labels=shape("g",{"aria-hidden":"true"});
    for(const {p,group,x,y,active} of mark.slice().sort((a,b)=>Number(b.active)-Number(a.active)||Number(b.group.some(v=>v.label))-Number(a.group.some(v=>v.label)))){
      if(index===0 && !active && !group.some(v=>v.label)) continue;
      if(index===0 && W<550 && !active && !["江阴","桂林","白水河瀑布","胜境关","腾越","恒山","华山","武夷山","雁荡山","黄冈"].includes(p.name)) continue;
      const w=p.name.length*12+4;
      const options=[[x+10,y-8],[x-w-10,y-8],[x-w/2,y-25],[x-w/2,y+9]];
      for(const [lx,ly] of options){
        const rect={x:lx,y:ly,w,h:16};
        if(!free(rect))continue;
        labels.append(shape("text",{x:lx+2,y:ly+12,class:"place-label"},p.name)); occupied.push(rect); break;
      }
    }
    for(const [lon,lat,text,land] of waterLabels){
      const [x,y]=screen(project(lon,lat)), w=text.length*10;
      if(free({x:x-w/2,y:y-14,w,h:17}))nameLayer.append(shape("text",{x,y,"text-anchor":"middle",class:`water-label${land?" land-label":""}`},text));
    }
    layer.append(labels);
    for(const {p,group,x,y,active} of mark.slice().sort((a,b)=>Number(a.active)-Number(b.active))){
      const col=phases.get(p.phase).color;
      const g=shape("g",{transform:`translate(${x} ${y})`,class:"pin",role:"button",tabindex:0,"data-point":p.id,
        "aria-label":`${p.name}，${p.date}${group.length>1?`，同地 ${group.length} 条记录`:""}`,"aria-pressed":String(active)});
      g.append(shape("title",{},`${p.name} · ${p.date} · ${EVIDENCE[p.evidence][0]}`));
      g.append(shape("circle",{r:10,fill:"transparent",class:"hit"}));
      if(active)g.append(shape("circle",{r:9,fill:"none",stroke:col,"stroke-width":2,"pointer-events":"none"}));
      if(p.evidence==="context") g.append(shape("rect",{x:-3.7,y:-3.7,width:7.4,height:7.4,transform:"rotate(45)",fill:"#f8f2df",stroke:"#64796a","stroke-width":1.4}));
      else g.append(shape("circle",{r:active?5.4:4.7,fill:p.evidence==="diary"?col:"#f8f2df",stroke:p.evidence==="diary"?"#f8f2df":col,"stroke-width":p.evidence==="diary"?1.3:1.75}));
      if(group.length>1)g.append(shape("circle",{cx:5.4,cy:-4.8,r:1.9,fill:"#344839",stroke:"#f8f2df","stroke-width":.6}));
      g.addEventListener("click",()=>{if(!suppressClick) choose(p,false);});
      g.addEventListener("keydown",e=>{
        if(e.key==="Enter"||e.key===" "){e.preventDefault();choose(p,false);}
      });
      layer.append(g);
    }
    if(focusedId) [...layer.querySelectorAll(".pin")].find(el=>el.dataset.point===focusedId)?.focus({preventScroll:true});
    $("zoom-in").disabled=view.k>=5.99; $("zoom-out").disabled=view.k<=minK+.001;
  }

  function drawStory(){
    const chapter=here(), body=$("story-body"), list=$("story-list");
    const id=node("div","chapter-id");
    id.append(node("b","",chapter.code),node("span","",chapter.dates));
    body.replaceChildren(id,node("h2","",chapter.title),node("p","",chapter.intro),node("p","note",chapter.note));
    if(selected){
      const p=selected, rec=node("section","record");
      const h=node("h3","",p.name); h.id="record-title"; h.tabIndex=-1;
      const related=visible().filter(v=>closeEnough(v,p));
      rec.append(h,node("p","record-meta",`${p.date} ｜ ${EVIDENCE[p.evidence][0]} ｜ ${p.theme}`));
      if(related.length>1){
        const alternatives=node("div","alternate");
        alternatives.setAttribute("aria-label","同地不同时期的记录");
        for(const v of related){
          const b=button("",v.date,()=>choose(v,true)); b.setAttribute("aria-pressed",String(v===p)); alternatives.append(b);
        }
        rec.append(alternatives);
      }
      rec.append(node("p","",p.note));
      if(excerpts[p.id])rec.append(node("blockquote","",`“${excerpts[p.id]}”`));
      rec.append(node("p","local",`今地：${p.modern} · 约 ${p.lon.toFixed(2)}°E / ${p.lat.toFixed(2)}°N`),
        node("p","local",`出处：${p.citation}。${EVIDENCE[p.evidence][1]}`),link(SOURCES[p.source]));
      body.append(rec);
    }
    list.replaceChildren();
    if(index===0){
      list.append(node("div","list-title","从一条观察读起"));
      for(const [num,title,pid,subtitle] of OBSERVATIONS){
        const p=pointById.get(pid);
        const b=button("observation","",()=>{setPhase(CHAPTERS.findIndex(c=>c.id===p.phase));choose(p,true);});
        const label=node("span");
        label.append(node("b","",title),node("small","",subtitle));
        b.append(node("i","",num),label,node("em","","↗"));list.append(b);
      }
    }else if(chapter.id!=="gap"){
      const ps=visible();
      list.append(node("div","list-title",`选编节点 · ${ps.length} 条`));
      if(!ps.length) list.append(node("p","local","本阶段的节点来自年谱或旁证。关闭“仅游记点”可查看。"));
      for(const [i,p] of ps.entries()){
        const b=button("stop","",()=>choose(p,true));
        b.setAttribute("aria-pressed",String(p===selected));
        const label=node("span"); label.append(node("b","",p.name),node("small","",`${p.date} · ${EVIDENCE[p.evidence][0]}`));
        b.append(node("i","",String(i+1).padStart(2,"0")),label,node("em","","›")); list.append(b);
      }
    }
  }
  function choose(p,focus){
    if(diaryOnly && p.evidence!=="diary")return;
    stopPlay(); selected=p;
    const [x,y]=screen(project(p.lon,p.lat));
    if(x<15||x>W-45||y<17||y>H-25){[view.cx,view.cy]=project(p.lon,p.lat);}
    drawStory(); draw();
    const h=$("record-title"), panel=$("story-body").parentElement;
    if(h && focus)h.focus({preventScroll:true});
    if(h && panel.scrollHeight>panel.clientHeight && getComputedStyle(panel).overflowY==="auto"){
      panel.scrollTop=Math.max(0,h.offsetTop-panel.offsetTop-12);
    }else if(h && (focus || innerWidth<=760)){
      h.scrollIntoView({block:"nearest"});
    }
  }
  const tabs=CHAPTERS.map((c,i)=>{
    const b=button("time-stop","",()=>setPhase(i));
    b.dataset.id=c.id;
    if(c.color)b.style.setProperty("--chapter",c.color);
    b.append(node("strong","",c.stamp),node("small","",c.tab));
    $("timeline-stops").append(b);return b;
  });
  function sync(){
    $("map-phase").textContent=index===0?"全卷总览":here().tab;
    tabs.forEach((b,i)=>i===index?b.setAttribute("aria-current","true"):b.removeAttribute("aria-current"));
    $("prev").disabled=index===0; $("next").disabled=index===CHAPTERS.length-1;
    $("play").textContent=timer?"Ⅱ 暂停":"▶ 播放";
    $("play").setAttribute("aria-pressed",String(Boolean(timer)));
    $("lines-toggle").setAttribute("aria-pressed",String(lines&&!diaryOnly));
    $("lines-toggle").disabled=diaryOnly;
    $("evidence-toggle").setAttribute("aria-pressed",String(diaryOnly));
  }
  function setPhase(i,manual=true){
    if(manual)stopPlay();
    index=Math.max(0,Math.min(CHAPTERS.length-1,i)); selected=null;
    drawStory(); $("story-body").parentElement.scrollTop=0; sync(); fit();
  }
  function stopPlay(){
    if(timer){clearInterval(timer);timer=null;sync();}
  }
  function togglePlay(){
    if(timer){stopPlay();return;}
    if(index===0||index===CHAPTERS.length-1)setPhase(1,false);
    timer=setInterval(()=>{
      if(index<CHAPTERS.length-1)setPhase(index+1,false);
      if(index===CHAPTERS.length-1)stopPlay();
    },3200);
    sync();
  }
  function zoom(factor,x=W/2,y=H/2){
    const next=Math.min(6,Math.max(minK,view.k*factor));
    view.cx+=(x-W/2)*(1/view.k-1/next); view.cy+=(y-H/2)*(1/view.k-1/next); view.k=next;
    boundView(); draw();
  }
  $("lines-toggle").addEventListener("click",()=>{lines=!lines;sync();draw();});
  $("evidence-toggle").addEventListener("click",()=>{
    stopPlay();diaryOnly=!diaryOnly;
    if(selected && diaryOnly && selected.evidence!=="diary")selected=null;
    drawStory();sync();draw();
  });
  $("prev").addEventListener("click",()=>setPhase(index-1));
  $("next").addEventListener("click",()=>setPhase(index+1));
  $("play").addEventListener("click",togglePlay);
  $("zoom-in").addEventListener("click",()=>zoom(1.33));
  $("zoom-out").addEventListener("click",()=>zoom(1/1.33));
  $("zoom-reset").addEventListener("click",fit);
  $("open-sources").addEventListener("click",()=>{stopPlay();$("sources-dialog").showModal();});
  for (const source of Object.values(SOURCES)){const li=node("li");li.append(link(source));$("source-list").append(li);}
  document.addEventListener("keydown",e=>{
    if(e.altKey||e.ctrlKey||e.metaKey||e.shiftKey||$("sources-dialog").open||!["ArrowLeft","ArrowRight"].includes(e.key))return;
    if(e.target.closest("input,textarea,select,a, [contenteditable=true]"))return;
    e.preventDefault();setPhase(index+(e.key==="ArrowLeft"?-1:1));
    if(e.target.closest("#timeline-stops"))tabs[index].focus();
  });
  svg.addEventListener("wheel",e=>{
    // Let ordinary scroll navigate the surrounding document.
    if(!e.ctrlKey&&!e.metaKey)return;
    e.preventDefault();const rect=svg.getBoundingClientRect();
    zoom(Math.exp(-e.deltaY*.004),e.clientX-rect.left,e.clientY-rect.top);
  },{passive:false});
  svg.addEventListener("pointerdown",e=>{
    if(e.button!==0||!e.isPrimary||e.target.closest(".pin"))return;
    suppressClick=false;
    drag={id:e.pointerId,x:e.clientX,y:e.clientY,cx:view.cx,cy:view.cy};
    svg.setPointerCapture(e.pointerId);
  });
  svg.addEventListener("pointermove",e=>{
    if(!drag||drag.id!==e.pointerId)return;
    const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
    if(!suppressClick&&Math.hypot(dx,dy)<4)return;
    suppressClick=true; svg.classList.add("dragging");
    view.cx=drag.cx-dx/view.k;view.cy=drag.cy-dy/view.k;boundView();draw();
  });
  function end(e){
    if(drag?.id!==e.pointerId)return;
    drag=null;svg.classList.remove("dragging");setTimeout(()=>{suppressClick=false;},0);
  }
  ["pointerup","pointercancel","lostpointercapture"].forEach(event=>svg.addEventListener(event,end));
  new ResizeObserver(()=>{
    W=svg.clientWidth;H=svg.clientHeight;
    if(!W||!H)return;
    minK=Math.min(W/1180,H/900)*.85;
    svg.setAttribute("viewBox",`0 0 ${W} ${H}`); fit();
  }).observe(svg);
  setPhase(0);
})();
