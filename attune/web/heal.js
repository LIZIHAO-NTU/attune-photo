// 去污点：点一下盖掉一处，拖一笔盖掉电线。坐标和蒙版一样，相对没裁剪过的照片。
const HR={r:.008,m:localStorage.getItem('healm')==='fill'?'fill':'heal'};
// 两种修法：搬一块（小污点）/ 内容填充（按四周纹理重建，大一点的东西）。选中一处时改的是这一处
function healMode(m){const s=curS();HR.m=m;localStorage.setItem('healm',m);if(s){if(m==='fill'){s.m='fill';delete s.dx;delete s.dy}else delete s.m;healDone()}else edPanel()}
const curS=()=>E&&E.d.find(s=>s.id===E.ds)||null;
const LOCAL_TOOLS=['mask','heal'];
function healDone(){commit();edPanel();changed()}
function healDel(id){E.d=E.d.filter(s=>s.id!==id);if(E.ds===id)E.ds='';healDone()}
function healSize(v,live){const s=curS();HR.r=v;if(s){s.r=v;delete s.dx;delete s.dy}if(live){$('#hs_r').textContent=Math.round(v*1000);maskHandles();if(s)changed()}else healDone()}
function healView(){E.dust=!E.dust;edPanel();edLoad(false)}
async function healFind(){const e=E;e.finding=true;edPanel();let r;try{r=await api('/api/heal/find',{shot:e.id})}catch{r={}}
 if(E!==e)return;e.finding=false;
 if(!r.heal){edPanel();return modal(`<p>${esc(r.error||t("没有连上软件，请重试。"))}</p>`)}
 const L=longSide(),{W,H}=geo(),far=(a,b)=>{for(let k=0;k<b.p.length;k+=2){const x=b.p[k]*W,y=b.p[k+1]*H,j=Math.min(k+2,b.p.length-2),dx=b.p[j]*W-x,dy=b.p[j+1]*H-y,u=a.p[0]*W-x,v=a.p[1]*H-y,q=Math.max(0,Math.min(1,(u*dx+v*dy)/(dx*dx+dy*dy||1)));if(Math.hypot(u-q*dx,v-q*dy)<=(a.r+b.r)*L)return false}return true};
 const add=r.heal.filter(s=>e.d.every(d=>far(s,d))).slice(0,200-e.d.length).map(s=>({...s,id:uid()}));
 e.d.push(...add);e.ds='';e.hmsg=add.length?t("找到 {n} 处，请检查一下：鸟、桅杆顶也可能被当成灰尘，点中后按 Delete 去掉。",{n:add.length}):t("没找到明显的灰尘。可以打开「看清污点」自己找。");healDone()}
function healPanel(){const s=curS(),v=s?s.r:HR.r;
 return `<section><h3>${t("去污点")} <span class="q" ${action(t("去污点说明"))} onclick="event.stopPropagation();helpM('heal')">?</span></h3>
  <p class="small mut">${t("点一下污点就盖掉；电线、划痕可以拖一笔。虚线圈是从哪里搬来的，不满意就拖走它。")}</p>
  <div class="seg" role="group" aria-label="${t("修法")}">${[['heal',t("搬一块"),t("从旁边找一块干净的搬过来：灰尘、小杂物")],['fill',t("内容填充"),t("按四周的纹理重新织出来：路人、垃圾桶、电线杆这类大一点的东西（实验功能）")]].filter(([k])=>k!=='fill'||EXP()||(s&&s.m==='fill')).map(([k,n,tip])=>{const on=(s?(s.m==='fill'?'fill':'heal'):HR.m)===k;return `<button class="${on?'on':''}" ${pressed(on)} title="${tip}" onclick="healMode('${k}')">${n}</button>`}).join('')}</div>
  ${(s?s.m==='fill':HR.m==='fill')?`<p class="small mut">${t("草地、天空、水面、树叶效果好；楼、栏杆、台阶这类直线会接不上。大一点的地方要算几秒。")}</p>`:''}
  <div class="sl"><label>${t("大小（[ 和 ]）")}</label><output id="hs_r">${Math.round(v*1000)}</output><input type="range" min="1" max="100" value="${Math.round(v*1000)}" aria-label="${t("大小（[ 和 ]）")}" oninput="healSize(this.value/1000,1)" onchange="healDone()"></div>
  <div class="seg"><button class="${E.dust?'on':''}" ${pressed(E.dust)} title="${t("把细小的明暗变化放大，灰尘一眼就能看到（V）")}" onclick="healView()">${t("看清污点")}</button><button ${E.finding?'disabled':''} onclick="healFind()">${E.finding?t("正在找…"):t("自动找灰尘")}</button></div>
  ${E.hmsg?`<p class="small" role="status">${E.hmsg}</p>`:''}
  <p class="small">${t("已盖掉 {n} 处",{n:E.d.length})}</p>
  <div class="seg">${s?`${s.m==='fill'?'':`<button onclick="const s=curS();delete s.dx;delete s.dy;s.p[0]+=1e-5;healDone()">${t("重新找来源")}</button>`}<button onclick="healDel(E.ds)">${t("删除这一处")}</button>`:''}<button ${E.d.length?'':'disabled'} onclick="E.d=[];E.ds='';E.hmsg='';healDone()">${t("全部删除")}</button></div>
  ${E.d.length?`<p class="small mut">${t("同一次拍摄的灰尘都在同一个位置：回到「调色」，在「同步」里勾选「连同去污点」，一次处理整组。")}</p>`:''}</section>`}
// ---- 画布 ----
function healDraw(s){const L=longSide(),i=1/Z.s,line=(p,dx,dy)=>{let d='';for(let k=0;k<p.length;k+=2)d+=(k?'L':'M')+pt(p[k]+dx,p[k+1]+dy);return d};let h='';
 for(const q of E.d){const on=q.id===E.ds,r=q.r*L,one=q.p.length<4,c=pt(q.p[0],q.p[1]),hit=Math.max(r,7*i);
  if(on&&q.dx!=null){const a=pt(q.p[0]+q.dx,q.p[1]+q.dy);h+=`<path d="M${c}L${a}" opacity=".6"/>`+(one?`<circle class="hs" cx="${a[0]}" cy="${a[1]}" r="${hit}" data-src="${q.id}" stroke-dasharray="${5*i}"/>`:`<path class="hl" d="${line(q.p,q.dx,q.dy)}" stroke-width="${2*r}" data-src="${q.id}"/>`)}
  h+=one?`<circle class="hs ${on?'on':''}" cx="${c[0]}" cy="${c[1]}" r="${hit}" data-spot="${q.id}" tabindex="0" role="button" aria-label="${t("污点")}"/>`:`<path class="hl ${on?'on':''}" d="${line(q.p,0,0)}" stroke-width="${2*Math.max(r,3*i)}" data-spot="${q.id}" tabindex="0" role="button" aria-label="${t("污点")}"/>`}
 s.setAttribute('viewBox',`0 0 ${Z.W} ${Z.H}`);s.innerHTML=h;s.style.setProperty('--sw',1.6*i)}
function healDown(e){if(MSPACE||!Z.W)return false;const at=ev=>{const q=npt(ev);return v2f(q.x,q.y)},[x0,y0]=at(e),d=e.target.dataset||{};e.preventDefault();
 if(d.src||d.spot){const s=E.d.find(q=>q.id===(d.src||d.spot)),o=JSON.parse(JSON.stringify(s));E.ds=s.id;let moved=false;
  drag(ev=>{const [x,y]=at(ev),dx=x-x0,dy=y-y0;if(!moved&&Math.hypot(ev.clientX-e.clientX,ev.clientY-e.clientY)<3)return;moved=true;
   if(d.src){s.dx=o.dx+dx;s.dy=o.dy+dy}else{s.p=o.p.map((v,k)=>v+(k%2?dy:dx));if(o.dx!=null){delete s.dx;delete s.dy}}maskHandles();if(d.src)changed()},()=>{if(moved)healDone();else edPanel()});return true}
 const q=npt(e);if(q.x<0||q.y<0||q.x>1||q.y>1)return true;
 if(E.d.length>=200){modal(`<p>${t("一张照片最多盖 200 处。")}</p>`);return true}
 const s={id:uid(),p:[x0,y0],r:HR.r},{W,H}=geo(),L=longSide();let lq=q,last=[x0,y0];strokeDraw({r:s.r},q,q);
 drag(ev=>{const n=npt(ev),[x,y]=v2f(n.x,n.y);maskCursor(ev);if(Math.hypot((x-last[0])*W,(y-last[1])*H)<Math.max(2,s.r*L*.5)||s.p.length>=800)return;strokeDraw({r:s.r},lq,n);lq=n;last=[x,y];s.p.push(x,y)},
  ()=>{if(HR.m==='fill')s.m='fill';E.d.push(s);E.ds=s.id;E.hmsg='';healDone()});return true}
function healKey(e){const k=e.key,s=curS();
 if(k==='Escape'||k==='q'||k==='Q'){setTool('tone');return true}
 if(k==='['||k===']'){healSize(Math.min(.1,Math.max(.001,(s?s.r:HR.r)*(k==='['?.85:1.18))));return true}
 if(k==='v'||k==='V'){healView();return true}
 if((k==='Delete'||k==='Backspace')&&s&&e.target.tagName!=='INPUT'){healDel(s.id);return true}
 const id=e.target.dataset&&e.target.dataset.spot;if(id&&(k==='Enter'||k===' ')){E.ds=id;edPanel();return true}
 return false}