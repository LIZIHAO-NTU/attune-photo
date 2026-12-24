// 蒙版：选一块区域，只调这一块。坐标都相对「没裁剪过的照片」，换算在 v2f / f2v 里。
const maskKinds=()=>({sky:t("天空"),subject:t("主体"),background:t("背景"),person:t("人物"),water:t("水面"),plant:t("植物"),building:t("建筑"),mountain:t("山"),ground:t("地面"),
 brush:t("画笔"),object:t("智能选取"),linear:t("线性渐变"),radial:t("径向渐变"),luma:t("亮度范围"),color:t("颜色范围"),all:t("整张照片")});
const AUTO_KINDS=['sky','subject','background','person','water','plant','building','mountain','ground'];
const HAND_KINDS=['brush','object','linear','radial','luma','color','all'];
const MODES=()=>({add:t("加入"),sub:t("减去"),int:t("相交")});
const MSIGN={add:'＋',sub:'－',int:'∩'};
// 常用搭配：一次建好选区和滑块，之后照样能改
const RECIPES=()=>[
 [t("天空更有层次"),'sky',{highlights:-.45,exposure:-.25,dehaze:.15,vibrance:.15}],
 [t("提亮地面"),'linear',{exposure:.45,shadows:.3},{x0:.5,y0:.95,x1:.5,y1:.5}],
 [t("突出中间"),'radial',{exposure:-.6},{cx:.5,cy:.5,rx:.32,ry:.26,soft:.7,invert:true}],
 [t("亮处更暖"),'luma',{temp:.35,vibrance:.1},{lo:.65,hi:1,soft:.6}]];
// 画笔设置，换照片后保留
const BR={r:.04,h:.4,f:1,a:0,e:0};
let KINDS_OK=null,MSPACE=false;
const uid=()=>Math.random().toString(36).slice(2,9);
const curM=()=>E&&E.m.find(m=>m.id===E.mk)||null;
const curP=()=>{const m=curM();return m&&(m.parts.find(p=>p.id===E.mp)||null)};
const isStroke=p=>!!p&&(p.kind==='brush'||p.kind==='object');
// 滑块、曲线、分色调整的对象：蒙版工具里是当前蒙版，其他时候是整张照片
const OPS=()=>E.tool==='mask'&&curM()?curM().ops:E.t;
function maskName(m){if(m.name)return m.name;const p=m.parts[0],n=p?maskKinds()[p.kind]:t("空蒙版");
 const same=E.m.filter(x=>!x.name&&(x.parts[0]||{}).kind===(p||{}).kind);return same.length>1?`${n} ${same.indexOf(m)+1}`:n}
// ---- 坐标 ----
// W、H：原图在屏幕上的大小；cw、ch：画布的大小（有透视校正时画布装得下整张照片，所以原图显得小一些）
function geo(){const c=E.crop||{x:0,y:0,w:1,h:1,angle:0},cw=Z.W/c.w,ch=Z.H/c.h,g=persp(c,cw,ch);return {c,g,cw,ch,W:cw/g.z,H:ch/g.z}}
function v2f(u,v){const {c,g,cw,ch}=geo(),[x,y]=g.src((c.x+u*c.w-.5)*cw,(c.y+v*c.h-.5)*ch);return [x/cw+.5,y/ch+.5]}
function f2v(x,y){const {c,g,cw,ch}=geo(),[u,v]=g.out((x-.5)*cw,(y-.5)*ch);return [(u/cw+.5-c.x)/c.w,(v/ch+.5-c.y)/c.h]}
const longSide=()=>{const {W,H}=geo();return Math.max(W,H)};
// ---- 和后端同步 ----
const draftOf=e=>JSON.stringify([e.m,e.d]);
async function maskSync(){const e=E;if(!e||!e.m.length&&!e.d.length){if(e){e.mt='';e.mj=''}return}
 const j=draftOf(e);if(j===e.mj)return;
 try{const r=await api('/api/mask/draft',{masks:e.m,heal:e.d,shot:e.id});if(E!==e||!r.token)return;e.mt=r.token;
  // 后端替新的污点找好了来源，记下来；这不算一步新操作
  const before=snap();for(const s of r.heal||[]){const d=e.d.find(q=>q.id===s.id);if(d&&d.dx==null&&d.r===s.r&&Math.abs(d.p[0]-s.p[0])<2e-5&&Math.abs(d.p[1]-s.p[1])<2e-5&&d.p.length===s.p.length){d.dx=s.dx;d.dy=s.dy}}
  const k=e.hist.length-1;if(k>=0&&e.hist[k]===before)e.hist[k]=snap();
  e.mj=draftOf(e)===j||e.d.every(q=>q.dx!=null)&&draftOf({m:JSON.parse(j)[0],d:e.d})===draftOf(e)&&JSON.stringify(JSON.parse(j)[1].map(q=>[q.p,q.r]))===JSON.stringify(e.d.map(q=>[q.p,q.r]))?draftOf(e):j;
  if(e.tool==='heal'&&!MDRAG)maskHandles()}catch{}}
const shapeOf=()=>JSON.stringify(E.m.map(m=>[m.id,m.parts.map(p=>({...p,mode:0,on:0,invert:0}))]));
async function maskCheck(){const e=E,key=shapeOf();if(!e.m.length||!e.mt||e.mck===key)return;e.mck=key;
 let r;try{r=await api('/api/mask/check',{shot:e.id,token:e.mt,t:noiseOps(e)})}catch{return}
 if(E!==e||!r.parts)return;e.mc={};for(const p of r.parts)e.mc[p.part]=p;if(e.tool==='mask'&&!MDRAG)edPanel()}
// 选区叠加色：拍红墙、红花时红色看不清，可以换成绿、蓝、白（Shift+O），记在本机
// 后三种会盖住照片，只在看当前选区时临时用：不记，新建选区时回到红色，不然一点画笔照片就没了
// 选区显示方式；后三种：黑白（选中是白、其余黑），只看选中（其余盖黑 / 盖白：暗调、夜景用白底看得清）
const MOVC=['#f03c32','#2ed06e','#3c8cff','#ffffff','bw','only','onlyw'];
const MOVSW={bw:'linear-gradient(90deg,#000 50%,#fff 50%)',only:'linear-gradient(90deg,#000 50%,transparent 50%)',onlyw:'linear-gradient(90deg,#fff 50%,transparent 50%)'};
const MOVN=4;let MOVI=null;
function movIdx(){if(MOVI===null){const k=+localStorage.getItem('movc')||0;MOVI=k<MOVN?k:0}return MOVI}
function movColor(){return MOVC[movIdx()]}
function movNext(){MOVI=(movIdx()+1)%MOVC.length;localStorage.setItem('movc',MOVI<MOVN?MOVI:0);maskOverlay();if(E&&E.tool==='mask')edPanel()}
// 还什么都没选：没涂过的画笔、没点过颜色的颜色范围
const noPick=m=>m.parts.every(p=>isStroke(p)?!p.strokes.length:p.kind==='color'&&!p.colors.length)
// 按显示方式设置选区层（和它下面的黑底）
function movStyle(o,u){const c=movColor(),bw=c==='bw',only=c==='only'||c==='onlyw';let bk=$('#mbk');
 if(!bk){bk=document.createElement('div');bk.id='mbk';o.parentNode.insertBefore(bk,o)}
 bk.style.display=bw&&o.style.display==='block'?'block':'none';
 o.style.background=bw?'#fff':c==='onlyw'?'#fff':only?'#000':c;o.style.opacity=bw||only?'1':'';
 const url=u||o.dataset.u;if(u)o.dataset.u=u;if(!url)return;
 o.style.maskImage=o.style.webkitMaskImage=only?`linear-gradient(#000,#000),url("${url}")`:`url("${url}")`;
 o.style.maskComposite=only?'exclude':'';o.style.webkitMaskComposite=only?'xor':''}
function maskOverlay(){const o=$('#mov');if(!o||!E)return;const m=curM(),on=E.tool==='mask'&&E.ov&&m&&m.parts.length&&E.mt&&!(movIdx()>=MOVN&&noPick(m));
 maskHandles();if(!on){o.style.display='none';movStyle(o);E.mou='';return}
 const n=noiseOps(E),u=`/mask/${E.id}?m=${E.mt}&k=${enc(m.id)}`+(Object.keys(n).length?'&t='+enc(JSON.stringify(n)):'')+geoQ();if(E.mou===u){o.style.display='block';movStyle(o);mcanClear();return}
 E.mou=u;const im=new Image();im.onload=()=>{if(!E||E.mou!==u)return;o.style.display='block';movStyle(o,u);mcanClear()};im.src=u}
function maskAfter(){if(E.tool==='mask'){maskOverlay();maskCheck()}else if(E.tool==='heal')mcanClear()}
// ---- 增删改 ----
function newPart(kind,mode='add'){const p={id:uid(),kind,mode,on:true,invert:false,feather:0,grow:0};
 if(isStroke(p))p.strokes=[];
 if(kind==='linear')Object.assign(p,{x0:.5,y0:.15,x1:.5,y1:.6});
 if(kind==='radial')Object.assign(p,{cx:.5,cy:.5,rx:.22,ry:.16,angle:0,soft:.5});
 if(kind==='luma')Object.assign(p,{lo:.6,hi:1,soft:.3});
 if(kind==='color')Object.assign(p,{colors:[],range:.4});
 return p}
function maskDone(){commit();edPanel();changed()}
function maskNew(kind,ops={},over={}){if(E.m.length>=20)return modal(`<p>${t("一张照片最多 20 个蒙版。")}</p>`);
 const p=Object.assign(newPart(kind),over),m={id:uid(),name:'',on:true,invert:false,amount:1,ops:{...ops},parts:[p]};
 E.m.push(m);E.mk=m.id;partPick(p,!Object.keys(ops).length);maskDone()}
function partPick(p,fresh){E.mp=p.id;E.madd='';E.mdraw=fresh&&(p.kind==='linear'||p.kind==='radial')?p.id:'';BR.e=0;if(fresh){E.ov=true;if(movIdx()>=MOVN)MOVI=null}}
function maskAdd(kind){const m=curM();if(!m)return maskNew(kind);if(m.parts.length>=20)return modal(`<p>${t("一个蒙版最多 20 个部分。")}</p>`);
 const p=newPart(kind,E.madd||'add');m.parts.push(p);partPick(p,true);maskDone()}
function maskPick(id){E.mk=E.mk===id?'':id;const m=curM();E.mp=m&&m.parts.length?m.parts[m.parts.length-1].id:'';E.madd='';E.mdraw='';edPanel();maskAfter()}
// inv：复制并反选（选了天空，复制一份反过来就是地面；新的那份滑块清零，方便单独调）
function maskCopy(inv){if(E.m.length>=20)return modal(`<p>${t("一张照片最多 20 个蒙版。")}</p>`);const m=curM(),c=JSON.parse(JSON.stringify(m));c.id=uid();c.name=maskName(m)+(inv?t("（反选）"):t("（副本）"));c.parts.forEach(p=>p.id=uid());
 if(inv){c.invert=!m.invert;c.ops={}}
 E.m.splice(E.m.indexOf(m)+1,0,c);E.mk=c.id;E.mp=c.parts.length?c.parts[0].id:'';maskDone()}
function maskDel(id){E.m=E.m.filter(m=>m.id!==id);if(E.mk===id){E.mk='';E.mp=''}maskDone()}
function maskMove(d){const i=E.m.findIndex(m=>m.id===E.mk),j=i+d;if(j<0||j>=E.m.length)return;[E.m[i],E.m[j]]=[E.m[j],E.m[i]];maskDone()}
function partDel(id){const m=curM();m.parts=m.parts.filter(p=>p.id!==id);if(E.mp===id)E.mp=m.parts.length?m.parts[m.parts.length-1].id:'';maskDone()}
// 双击蒙版名字就地改名；清空 = 回到自动的名字
function maskRename(id){const b=document.querySelector(`[data-focus="mask-${id}"]`),m=E.m.find(x=>x.id===id);if(!b||!m)return;
 const i=document.createElement('input');i.value=maskName(m);i.className='mname';i.maxLength=40;i.setAttribute('aria-label',t("蒙版名字"));let done=false;
 const fin=ok=>{if(done)return;done=true;const v=i.value.trim();if(ok&&v!==maskName(m))maskSet(m,'name',v);else edPanel()};
 i.onkeydown=e=>{e.stopPropagation();if(ime(e))return;if(e.key==='Enter')fin(true);if(e.key==='Escape')fin(false)};i.onblur=()=>fin(true);b.replaceWith(i);i.focus();i.select()}
// 蒙版名字上点右键（或键盘的菜单键 / Shift+F10）：和 Lightroom 一样，常用操作都在这里
function maskMenu(e,id){const m=E.m.find(x=>x.id===id);if(!m)return;const i=E.m.indexOf(m);
 const sel=f=>()=>{E.mk=id;E.mp=m.parts.length?m.parts[m.parts.length-1].id:'';f()};
 ctxMenu(e,[[t("改名"),()=>maskRename(id)],[t("复制"),sel(()=>maskCopy())],[t("复制并反选"),sel(()=>maskCopy(true))],
  [m.invert?t("取消整个反选"):t("整个反选"),()=>maskSet(m,'invert',!m.invert)],[m.on?t("隐藏"):t("显示"),()=>maskSet(m,'on',!m.on)],'-',
  [t("上移"),sel(()=>maskMove(-1)),i>0],[t("下移"),sel(()=>maskMove(1)),i<E.m.length-1],'-',[t("删除"),()=>maskDel(id)]])}
function maskSet(o,k,v,live){o[k]=v;if(live){const el=$('#mv_'+k);if(el)el.textContent=Math.round(v*100);changed(1)}else maskDone()}
function brushUndo(){const p=curP();if(isStroke(p)&&p.strokes.length){p.strokes.pop();maskDone()}}
// ---- 面板 ----
function maskPanel(){const m=curM(),p=curP(),K=maskKinds(),M=MODES();
 if(!MHINT){MHINT={};api('/api/mask_hint').then(r=>{MHINT=r||{};if(E&&E.tool==='mask'&&curM())edPanel()})}
 if(!KINDS_OK)api('/api/mask/kinds').then(r=>{KINDS_OK=r;if(E&&E.tool==='mask')edPanel()});
 const ok=k=>!KINDS_OK||KINDS_OK[k]!=='none';
 const grid=fn=>`<p class="small mut">${t("自动识别")}</p><div class="mgrid">${AUTO_KINDS.map(k=>`<button ${ok(k)?'':'disabled'} title="${ok(k)?'':t("要先安装识别模型")}" onclick="${fn}('${k}')">${K[k]}</button>`).join('')}</div>
  <p class="small mut">${t("自己选")}</p><div class="mgrid">${HAND_KINDS.map(k=>`<button onclick="${fn}('${k}')">${K[k]}</button>`).join('')}</div>`;
 const eye=(on,call,name)=>`<button class="mi" ${pressed(on)} aria-label="${t("显示或隐藏：{name}",{name:esc(name)})}" title="${t("显示或隐藏")}" onclick="${call}">${on?'●':'○'}</button>`;
 let h=`<section><h3>${t("蒙版")} <span class="q" ${action(t("蒙版说明"))} onclick="event.stopPropagation();helpM('mask')">?</span><span class="grow"></span>${m?`<button class="${E.ov?'on':''}" ${pressed(E.ov)} title="${t("用红色显示选中的地方（O）")}" onclick="E.ov=!E.ov;edPanel();maskOverlay()">${t("显示选区")}</button><button class="mi movc" style="--c:${MOVSW[movColor()]||movColor()}" title="${t("换一种选区显示方式：红、绿、蓝、白、黑白、只看选中（黑底 / 白底）（Shift+O）")}" aria-label="${t("换一种选区显示方式：红、绿、蓝、白、黑白、只看选中（黑底 / 白底）（Shift+O）")}" onclick="movNext()"></button>`:''}</h3>
  ${E.m.map(x=>{const n=maskName(x);return `<div class="mrow ${x.id===E.mk?'on':''}">${eye(x.on,`maskSet(E.m.find(m=>m.id==='${x.id}'),'on',${!x.on})`,n)}<button class="mname" aria-expanded="${x.id===E.mk}" data-focus="mask-${x.id}" title="${t("双击改名字；右键有更多操作")}" onclick="maskPick('${x.id}')" ondblclick="maskRename('${x.id}')" oncontextmenu="maskMenu(event,'${x.id}')">${esc(n)}</button><button class="mi" aria-label="${t("改名：{name}",{name:esc(n)})}" title="${t("改名字（也可以双击名字）")}" onclick="maskRename('${x.id}')">✎</button><button class="mi" aria-label="${t("删除：{name}",{name:esc(n)})}" title="${t("删除")}" onclick="maskDel('${x.id}')">✕</button></div>`}).join('')}
  ${m?`<p><button onclick="E.mk='';E.mp='';edPanel();maskOverlay()">${t("＋ 新建蒙版")}</button></p>`:grid('maskNew')+`<p class="small mut">${t("常用搭配")}</p><div class="mgrid two">${RECIPES().map(([n,k],i)=>`<button ${ok(k)?'':'disabled'} onclick="const r=RECIPES()[${i}];E.ov=false;maskNew(r[1],r[2],r[3])">${n}</button>`).join('')}</div>`}</section>`;
 if(!m)return h;
 h+=`<section><h3>${t("选区")}</h3><p><input type="text" value="${esc(m.name)}" placeholder="${esc(maskName(m))}" aria-label="${t("蒙版名字")}" maxlength="40" onchange="maskSet(curM(),'name',this.value.trim())"></p>
  ${m.parts.map((x,i)=>{const c=(E.mc||{})[x.id]||{},n=K[x.kind];return `<div class="mrow ${x.id===E.mp?'on':''}">${eye(x.on,`maskSet(curM().parts[${i}],'on',${!x.on})`,n)}
   <select aria-label="${t("{name}的组合方式",{name:n})}" onchange="maskSet(curM().parts[${i}],'mode',this.value)">${Object.keys(M).map(k=>`<option value="${k}" ${x.mode===k?'selected':''}>${MSIGN[k]} ${M[k]}</option>`).join('')}</select>
   <button class="mname" data-focus="part-${x.id}" onclick="E.mp='${x.id}';E.mdraw='';edPanel();maskHandles()">${n}<span class="mut small">${c.error?' !':c.area!=null?` ${c.area>0&&c.area<.01?'<1':Math.round((x.invert?1-c.area:c.area)*100)}%`:''}</span></button>
   <button class="mi" ${pressed(x.invert)} title="${t("反选")}" aria-label="${t("反选：{name}",{name:n})}" onclick="maskSet(curM().parts[${i}],'invert',${!x.invert})">◐</button><button class="mi" title="${t("删除")}" aria-label="${t("删除：{name}",{name:n})}" onclick="partDel('${x.id}')">✕</button></div>${c.error?`<p class="small warnt">${esc(c.error)}</p>`:''}`}).join('')}
  <div class="seg">${Object.keys(M).map(k=>`<button class="${E.madd===k?'on':''}" ${pressed(E.madd===k)} onclick="E.madd=E.madd==='${k}'?'':'${k}';edPanel()">${MSIGN[k]} ${M[k]}…</button>`).join('')}</div>${E.madd?grid('maskAdd'):''}
  ${p?partPanel(p):''}${maskHint(m)}
  ${mRow('amount',t("蒙版强度"),m.amount,'curM()')}
  <div class="seg"><button class="${m.invert?'on':''}" ${pressed(m.invert)} onclick="maskSet(curM(),'invert',${!m.invert})">${t("整个反选")}</button><button onclick="maskCopy()">${t("复制")}</button><button onclick="maskCopy(true)" title="${t("复制一份并反选，例如选了天空，反过来就是地面")}">${t("复制并反选")}</button><button onclick="maskMove(-1)" ${E.m.indexOf(m)?'':'disabled'}>${t("上移")}</button><button onclick="maskMove(1)" ${E.m.indexOf(m)<E.m.length-1?'':'disabled'}>${t("下移")}</button></div></section>`;
 return h+toneSections()+`<section><button class="full" onclick="curM().ops={};maskDone()">${t("复位这个蒙版的滑块")}</button></section>`}
const mRow=(k,label,v,obj,mn=0)=>`<div class="sl"><label>${label}</label><output id="mv_${k}">${Math.round(v*100)}</output><input type="range" min="${mn*100}" max="100" value="${Math.round(v*100)}" aria-label="${label}" oninput="maskSet(${obj},'${k}',this.value/100,1)" onchange="maskDone()"></div>`;
const bRow=(k,label,mn,mx)=>`<div class="sl"><label>${label}</label><output id="mb_${k}">${Math.round(BR[k]*(k==='r'?500:100))}</output><input type="range" min="${mn}" max="${mx}" value="${Math.round(BR[k]*(k==='r'?500:100))}" aria-label="${label}" oninput="BR.${k}=this.value/${k==='r'?500:100};$('#mb_${k}').textContent=this.value"></div>`;
function partPanel(p){let h='';
 if(isStroke(p)){const smart=p.kind==='object';
  h+=`<p class="small mut">${smart?t("在想要的东西上随便涂几笔，会自动找到整个物体。多选了就用「不要」涂掉，少选了就再补一笔。"):t("在照片上涂。按住 Alt 临时擦除，按住空格拖动照片。")}</p>
  <div class="seg"><button class="${BR.e?'':'on'}" ${pressed(!BR.e)} onclick="BR.e=0;edPanel()">${smart?t("想要"):t("涂抹")}</button><button class="${BR.e?'on':''}" ${pressed(!!BR.e)} onclick="BR.e=1;edPanel()">${smart?t("不要"):t("擦除")}</button><button ${p.strokes.length?'':'disabled'} onclick="brushUndo()">${t("撤回一笔")}</button></div>
  ${bRow('r',t("大小（[ 和 ]）"),1,100)}`+(smart?'':bRow('h',t("硬度"),0,100)+bRow('f',t("流量"),1,100)+`<p><label class="small"><input type="checkbox" ${BR.a?'checked':''} onchange="BR.a=+this.checked"> ${t("自动贴边：只涂颜色相近的地方")}</label></p>`)}
 if(p.kind==='linear')h+=`<p class="small mut">${t("在照片上拖出渐变：起点一侧完全生效，终点一侧不生效。")}</p>`;
 if(p.kind==='radial')h+=`<p class="small mut">${t("在照片上拖出椭圆，圆点可以移动、缩放和旋转。")}</p>`+mRow('soft',t("边缘过渡"),p.soft,'curP()');
 if(p.kind==='luma')h+=`<p class="small mut">${t("按亮度选。也可以在照片上点一下，选中和那里亮度接近的地方。")}</p>`+mRow('lo',t("最暗"),p.lo,'curP()')+mRow('hi',t("最亮"),p.hi,'curP()')+mRow('soft',t("过渡"),p.soft,'curP()');
 if(p.kind==='color')h+=`<p class="small mut">${t("在照片上点想选的颜色，最多 5 处。")}</p><p>${p.colors.map((c,i)=>`<button class="chip" style="background:rgb(${c.map(v=>Math.round(v*255)).join()})" title="${t("去掉这个颜色")}" aria-label="${t("去掉第 {n} 个颜色",{n:i+1})}" onclick="curP().colors.splice(${i},1);maskDone()"></button>`).join('')}</p>`+mRow('range',t("范围"),p.range,'curP()');
 if(p.kind==='sky'&&KINDS_OK&&KINDS_OK.sky==='basic')h+=`<p class="small mut">${t("现在用的是基础识别，日落、夜景和树枝缝隙可能选不准。")} <button onclick="modelsOpen(['people'])">${t("下载识别模型")}</button></p>`;
 if(p.kind!=='all'&&p.kind!=='linear'&&p.kind!=='radial')h+=mRow('feather',t("羽化"),p.feather,'curP()')+mRow('grow',t("边缘收缩 / 扩张"),p.grow,'curP()',-1);
 return h}
// ---- 画布上的手柄 ----
let MDRAG=null;
const pt=(x,y)=>{const [u,v]=f2v(x,y);return [u*Z.W,v*Z.H]};
function maskHandles(){const s=$('#msvg');if(!s||!E)return;if(E.tool==='heal'){const c=$('#stage').classList;c.toggle('painting',!MSPACE);c.remove('picking');return Z.W&&healDraw(s)}const p=E.tool==='mask'?curP():null;
 const st=$('#stage');st.classList.toggle('painting',isStroke(p)&&!MSPACE);st.classList.toggle('picking',!!p&&(p.kind==='color'||p.kind==='luma'||!!E.mdraw)&&!MSPACE);
 if(!isStroke(p))$('#mcur').style.display='none';
 if(!p||!Z.W||(p.kind!=='linear'&&p.kind!=='radial')||E.mdraw){s.innerHTML='';return}
 s.setAttribute('viewBox',`0 0 ${Z.W} ${Z.H}`);const i=1/Z.s,line=(a,b,d='')=>`<path d="M${a}L${b}" ${d}/>`,dot=(q,h,l)=>`<circle cx="${q[0]}" cy="${q[1]}" r="${7*i}" data-h="${h}" tabindex="0" role="button" aria-label="${l}"/>`;
 let g='';
 if(p.kind==='linear'){const {W,H}=geo(),dx=(p.x1-p.x0)*W,dy=(p.y1-p.y0)*H,n=Math.hypot(dx,dy)||1,L=(geo().g.on?.6:2)*(W+H),ox=-dy/n*L/W,oy=dx/n*L/H;
  for(const k of [0,.5,1]){const x=p.x0+(p.x1-p.x0)*k,y=p.y0+(p.y1-p.y0)*k;g+=line(pt(x-ox,y-oy),pt(x+ox,y+oy),k===1?`stroke-dasharray="${6*i}"`:k?`opacity=".6"`:'')}
  g+=line(pt(p.x0,p.y0),pt(p.x1,p.y1))+dot(pt(p.x0,p.y0),'a',t("渐变起点"))+dot(pt((p.x0+p.x1)/2,(p.y0+p.y1)/2),'c',t("移动"))+dot(pt(p.x1,p.y1),'b',t("渐变终点"))}
 else{const ell=k=>'M'+Array.from({length:49},(_,j)=>pt(...radialAt(p,Math.cos(j*Math.PI/24)*k,Math.sin(j*Math.PI/24)*k))).join('L');
  g+=`<path d="${ell(1)}"/><path d="${ell(1-p.soft)}" stroke-dasharray="${6*i}"/>`+line(pt(...radialAt(p,0,-1)),pt(...radialAt(p,0,-1.25)))+dot(pt(p.cx,p.cy),'c',t("移动"))+dot(pt(...radialAt(p,1,0)),'x',t("宽度"))+dot(pt(...radialAt(p,0,1)),'y',t("高度"))+dot(pt(...radialAt(p,0,-1.25)),'r',t("旋转"))}
 s.innerHTML=g;s.style.setProperty('--sw',1.6*i)}
function radialAt(p,a,b){const {W,H}=geo(),L=Math.max(W,H),r=p.angle*Math.PI/180,u=a*p.rx*L,v=b*p.ry*L;return [p.cx+(u*Math.cos(r)-v*Math.sin(r))/W,p.cy+(u*Math.sin(r)+v*Math.cos(r))/H]}
function handleMove(p,h,o,x,y,dx,dy){const {W,H}=geo(),L=Math.max(W,H);
 if(p.kind==='linear'){if(h==='a'||h==='c'){p.x0=o.x0+dx;p.y0=o.y0+dy}if(h==='b'||h==='c'){p.x1=o.x1+dx;p.y1=o.y1+dy}return}
 if(h==='c'){p.cx=o.cx+dx;p.cy=o.cy+dy;return}
 const u=(x-p.cx)*W,v=(y-p.cy)*H,r=o.angle*Math.PI/180;
 if(h==='x')p.rx=Math.min(3,Math.max(.01,Math.abs(u*Math.cos(r)+v*Math.sin(r))/L));
 if(h==='y')p.ry=Math.min(3,Math.max(.01,Math.abs(v*Math.cos(r)-u*Math.sin(r))/L));
 if(h==='r')p.angle=((Math.atan2(v,u)*180/Math.PI+90+540)%360)-180}
function mcanClear(){const c=$('#mcan');if(c&&!MDRAG)c.width=c.width}
// 按着没松手时换了照片：这一笔作废，不能画到另一张上
function drag(move,up){MDRAG={};const e0=E,mv=e=>{if(E===e0)move(e)},end=()=>{removeEventListener('pointermove',mv);removeEventListener('pointerup',end);removeEventListener('pointercancel',end);MDRAG=null;if(E===e0)up();else mcanClear()};
 addEventListener('pointermove',mv);addEventListener('pointerup',end);addEventListener('pointercancel',end)}
// 蒙版工具下，照片上的按下动作；返回 false 表示交给平移
function maskDown(e){const p=curP();if(!p||MSPACE||!Z.W)return false;
 const at=ev=>{const q=npt(ev);return v2f(q.x,q.y)},[x0,y0]=at(e),h=e.target.dataset&&e.target.dataset.h;
 if(h&&e.target.closest('#msvg')){e.preventDefault();const o={...p};
  drag(ev=>{const [x,y]=at(ev);handleMove(p,h,o,x,y,x-x0,y-y0);maskHandles();changed(1)},maskDone);return true}
 if(E.mdraw===p.id){e.preventDefault();const {W,H}=geo(),L=Math.max(W,H),o={...p};let moved=false;
  drag(ev=>{const [x,y]=at(ev);if(!moved&&Math.hypot((x-x0)*W,(y-y0)*H)<L*.01)return;moved=true;
   if(p.kind==='linear')Object.assign(p,{x0,y0,x1:x,y1:y});else Object.assign(p,{cx:x0,cy:y0,rx:Math.max(.01,Math.abs(x-x0)*W/L),ry:Math.max(.01,Math.abs(y-y0)*H/L),angle:0});
   E.mdraw='';maskHandles();E.mdraw=p.id;changed(1)},()=>{E.mdraw='';if(!moved)Object.assign(p,o);maskDone()});return true}
 if(isStroke(p)){e.preventDefault();const q=npt(e);if(q.x<-.2||q.y<-.2||q.x>1.2||q.y>1.2)return true;
  const st={e:+(!!BR.e!==e.altKey),r:BR.r,h:p.kind==='object'?1:BR.h,f:p.kind==='object'?1:BR.f,a:p.kind==='object'?0:BR.a,p:[x0,y0]};let last=[x0,y0];
  // 数位笔：记下每个点的压力，越轻笔越细（鼠标、触摸板不记）
  const pen=e.pointerType==='pen'&&e.pressure>0&&p.kind!=='object',pr=c=>+Math.max(0,Math.min(1,c.pressure||0)).toFixed(2);if(pen)st.w=[pr(e)];
  const {W,H}=geo(),L=Math.max(W,H);strokeDraw(st,q,q,pen?pr(e):1);let lq=q;
  drag(ev=>{for(const c of ev.getCoalescedEvents?.().length?ev.getCoalescedEvents():[ev]){const n=npt(c),[x,y]=v2f(n.x,n.y);if(Math.hypot((x-last[0])*W,(y-last[1])*H)<Math.max(1,st.r*L*.08*(pen?Math.max(.15,pr(c)):1)))continue;
    strokeDraw(st,lq,n,pen?pr(c):1);lq=n;last=[x,y];if(st.p.length>=6000)strokeThin(st);st.p.push(+x.toFixed(4),+y.toFixed(4));if(pen)st.w.push(pr(c))}maskCursor(ev)},()=>{p.strokes.push(st);E.ov=E.ov||!Object.keys(curM().ops).length;maskDone()});return true}
 if(p.kind==='color'||p.kind==='luma'){e.preventDefault();maskSample(p,x0,y0);return true}
 return false}
// 一笔画得很长：每隔一个点留一个，接着往下记，后半段不会丢
function strokeThin(s){const p=[];for(let i=0;i<s.p.length;i+=4)p.push(s.p[i],s.p[i+1]);s.p=p;if(s.w)s.w=s.w.filter((_,i)=>i%2===0)}
function strokeDraw(s,a,b,w=1){const c=$('#mcan');if(!c)return;if(c.width!==Math.round(Z.W)||c.height!==Math.round(Z.H)){c.width=Math.round(Z.W);c.height=Math.round(Z.H)}
 const x=c.getContext('2d');x.globalAlpha=1;x.strokeStyle=s.e?'#9db4c8':'#f03c32';x.lineCap='round';x.lineWidth=2*s.r*longSide()*Math.max(.15,w);x.beginPath();x.moveTo(a.x*Z.W,a.y*Z.H);x.lineTo(b.x*Z.W+.01,b.y*Z.H);x.stroke()}
function maskCursor(e){const c=$('#mcur');if(!c||!E||!LOCAL_TOOLS.includes(E.tool))return;const heal=E.tool==='heal',over=heal&&e.target.dataset&&(e.target.dataset.spot||e.target.dataset.src)&&!MDRAG,show=(heal?!over:isStroke(curP()))&&!MSPACE&&Z.W;c.style.display=show?'block':'none';if(!show)return;
 const r=$('#stage').getBoundingClientRect(),d=2*(heal?HR.r:BR.r)*longSide()*Z.s;Object.assign(c.style,{width:d+'px',height:d+'px',left:e.clientX-r.left-d/2+'px',top:e.clientY-r.top-d/2+'px'})}
async function maskSample(p,x,y){if(x<0||y<0||x>1||y>1)return;const e=E,r=await api(`/api/mask/sample?id=${E.id}&x=${x}&y=${y}&t=${enc(JSON.stringify(noiseOps(E)))}`);if(E!==e||!r.color)return;
 if(p.kind==='color'){if(p.colors.length>=5)p.colors.shift();p.colors.push(r.color)}
 else{const Y=r.color[0]*.2126+r.color[1]*.7152+r.color[2]*.0722;p.lo=+Math.max(0,Y-.1).toFixed(2);p.hi=+Math.min(1,Y+.1).toFixed(2)}
 maskDone()}
// ---- 键盘 ----
function maskKey(e){const k=e.key,p=curP();
 if(k==='Escape'){if(E.mdraw){E.mdraw='';maskHandles()}else setTool('tone');return true}
 if(k==='m'||k==='M'){setTool('tone');return true}
 if(k==='O'&&e.shiftKey){movNext();return true}
 if((k==='o'||k==='O')&&curM()){E.ov=!E.ov;edPanel();maskOverlay();return true}
 if(k==='['||k===']'){BR.r=Math.min(.2,Math.max(.002,BR.r*(k==='['?.85:1.18)));edPanel();return true}
 if((k==='x'||k==='X')&&isStroke(p)){BR.e=BR.e?0:1;edPanel();return true}
 if((k==='Delete'||k==='Backspace')&&p&&e.target.tagName!=='INPUT'){partDel(p.id);return true}
 const h=e.target.dataset&&e.target.dataset.h,dx=+(k==='ArrowRight')-(k==='ArrowLeft'),dy=+(k==='ArrowDown')-(k==='ArrowUp');
 if(h&&p&&(dx||dy)&&e.target.closest('#msvg')){const s=e.shiftKey?.002:.01,o={...p},[x,y]=p.kind==='linear'?[0,0]:radialAt(p,...({x:[1,0],y:[0,1],r:[0,-1.25],c:[0,0]})[h]);
  handleMove(p,h,o,x+dx*s,y+dy*s,dx*s,dy*s);maskHandles();$('#msvg').querySelector(`[data-h="${h}"]`)?.focus();commit();changed();return true}
 return false}
document.addEventListener('keydown',e=>{if(PAGE==='edit'&&E&&LOCAL_TOOLS.includes(E.tool)&&e.key===' '&&!/INPUT|TEXTAREA|SELECT|BUTTON/.test(e.target.tagName)&&!(e.target.dataset&&e.target.dataset.spot)&&!$('#m').classList.contains('on')){e.preventDefault();e.stopImmediatePropagation();if(!MSPACE){MSPACE=true;maskHandles()}}},true);
document.addEventListener('keyup',e=>{if(e.key===' '&&MSPACE){MSPACE=false;if(E&&PAGE==='edit')maskHandles()}});
// 蒙版预览要和调整用同一张图：只带上降噪这两项（降噪在所有调整之前做）
function noiseOps(e){const o={};for(const k of ['denoise','denoise_color','fill'])if(e.t&&e.t[k])o[k]=e.t[k];return o}

// ---- 学到的蒙版习惯 ----
// 新建的天空（或天空反选）蒙版还没调滑块时，提示这个人平时怎么调，点一下套用
let MHINT=null;
const HINT_LABEL=()=>({exposure:t("曝光"),contrast:t("对比度"),highlights:t("高光"),shadows:t("阴影"),whites:t("白色"),black:t("黑色"),temp:t("色温"),tint:t("色调"),saturation:t("饱和度"),vibrance:t("自然饱和度"),texture:t("纹理"),clarity:t("清晰度"),dehaze:t("去除薄雾")});
function maskHint(m){const p=(m.parts||[]).find(x=>x.on!==false);if(!p||!MHINT||Object.keys(m.ops||{}).length)return '';
 const inv=!!m.invert!==!!p.invert,h=MHINT[p.kind+(inv?'_inv':'')];if(!h)return '';
 const L=HINT_LABEL(),txt=Object.entries(h.ops).filter(([k])=>L[k]).map(([k,v])=>`${L[k]} ${v>0?'+':''}${k==='exposure'?v.toFixed(2):Math.round(v*100)}`).join(t("、"));if(!txt)return '';
 return `<p class="hint small">${t("你调这类蒙版通常是：{ops}（{n} 张）。",{ops:txt,n:h.n})} <button onclick="curM().ops=Object.assign({},MHINT['${p.kind+(inv?'_inv':'')}'].ops);maskDone()">${t("用这个值")}</button></p>`}
