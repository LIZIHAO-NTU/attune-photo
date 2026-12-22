
{const t=new URLSearchParams(location.search).get('theme');if(['film','dark','light'].includes(t))localStorage.setItem('theme',t)}
document.documentElement.dataset.theme=localStorage.getItem('theme')||(matchMedia('(prefers-color-scheme: light)').matches?'light':'film');
const $=s=>document.querySelector(s); let P=null, filter='all', focusIdx=0;
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let LANG='zh', messages={}, languages={}, builtinStyles=new Set();
function t(key,values={}){
 const text=Object.hasOwn(messages,key)?messages[key]:key;
 if(typeof text!=='string')return text;
 return text.replace(/\[s:(\w+)\]/g,(_,k)=>Number(values[k])===1?'':'s')
  .replace(/{(\w+)}/g,(token,k)=>Object.hasOwn(values,k)?String(values[k]):token)}
function applyLanguage(data){
 LANG=data.language;messages=data.messages||{};languages=data.languages;
 builtinStyles=new Set(data.builtin_styles||['本色']);
 document.documentElement.lang=LANG;
 document.title=t("同调 Attune Photo");
 $('#mb').setAttribute('aria-label',t("提示"))}
function languageMenu(){
 return `<select id="language" aria-label="${t("界面语言")}">${Object.entries(languages).map(([k,label])=>`<option lang="${k}" value="${k}" ${k===LANG?'selected':''}>${esc(label)}</option>`).join('')}</select>`}
function languageOpen(first=false){
 const browser=navigator.language.split('-')[0].toLowerCase();
 const preferred=Object.hasOwn(languages,browser)?browser:'en';
 const choices=Object.entries(languages).map(([k,label])=>
  `<label lang="${k}"><input type="radio" name="lang" value="${k}" ${k===preferred?'checked':''}> ${esc(label)}</label>`).join('');
 showM(`<h2>${first?'选择界面语言 / Choose your language':t("界面语言")}</h2>
  ${first?`<div class="langs">${choices}</div>`:''}
  <p>${first?'':languageMenu()} <button class="primary" onclick="changeLanguage(this)">${first?'继续 / Continue':t("完成")}</button></p>
  <p role="alert" id="langError"></p>`,first?'input:checked':'#language');
 dialog.first=first}
async function changeLanguage(button){
 const current=dialog;
 button.disabled=true;
 let data;
 try{data=await api('/api/language',{language:$(current.first?'#mb input:checked':'#language').value})}catch{}
 button.disabled=false;
 if(!data||data.error){if(dialog===current)$('#langError').textContent=data?.error||t("语言设置保存失败，请重试。");return}
 applyLanguage(data);
 if(dialog===current)closeM();
 if(current.first)return startPage();
 redrawLanguage()}
function redrawLanguage(){
 if(PAGE==='home')return home();
 if(PAGE==='cull')return render();
 if(PAGE==='export'){
  const top=$('#xside').scrollTop;
  expPage();$('#xside').scrollTop=top;return}
 // 保留编辑对象、撤销栈、待保存计时器和未提交的输入，只重建控件。
 const words=$('#ltw')?.value,adapt=$('#lad')?.checked,scroll=$('.side').scrollTop;
 const images=[$('#eimg'),$('#oimg')],level=$('#lvmsg')?.textContent;
 edFrame();
 if(Z.W&&images[0].naturalWidth){
  for(const image of images)$('#'+image.id).replaceWith(image);
  if(Z.fit)zoomFit();else applyZ();
  hist(images[0])
 }else edLoad(true);
 setWbCursor();edPanel();edStrip();
 if(E.tool==='crop'&&(E.ai||level))refreshCropText(level);
 if($('#ltw'))$('#ltw').value=words||'';
 if($('#lad'))$('#lad').checked=!!adapt;
 $('.side').scrollTop=scroll}
const languageButton=()=>`<button onclick="languageOpen()">${t("界面语言")}</button>`;
const jobStatus=s=>s.status||({'完成':'done','出错':'error'}[s.stage]||'running');
const styleName=name=>builtinStyles.has(name)?t(name):name;
const versionName=v=>!v.user_named&&v.id==='v1'&&v.name==='本色'?t("本色"):v.name;
const slotName=name=>name==='默认'?t("默认"):name;

// 只对程序生成的文字反向匹配。文件名、项目名和用户起的风格名永远不查表。
function reasonText(text){
 if(LANG==='zh')return text;
 const prefix='技术提示：',warning=text.startsWith(prefix);
 const body=warning?text.slice(prefix.length):text;
 const match=/^大面积过曝（(\d+(?:\.\d+)?%)）$/.exec(body);
 const translated=match?t("大面积过曝（{n}）",{n:match[1]}):t(body);
 return translated===body?text:(warning?t("技术提示："):'')+translated}
function tweakText(text){
 const m=/^(.+)(（一点）|（多一些）)$/.exec(text);
 return m?t(m[1])+t(m[2]):t(text)}
function styleNote(note){
 if(!note||LANG==='zh')return note;
 const lut=/^从 (.+) 导入的 LUT$/.exec(note);
 if(lut)return t("从 {n} 导入的 LUT",{n:lut[1]});
 const [base,missing]=note.split('；未还原：');
 if(missing)return t(base)+t("；未还原：{n}",{n:missing.split('、').map(x=>t(x)).join(t("、"))});
 const prefix='从参考图提炼：';
 if(!note.startsWith(prefix))return t(note);
 return t(prefix)+note.slice(prefix.length).split(/、(?!柔和)/).map(x=>{
  const m=/^(阴影偏|高光偏)(.)$/.exec(x);
  return m?t(m[1]+'{n}',{n:t(m[2])}):t(x)}).join(t("、"))}
function shotTime(value){
 if(!value||LANG==='zh')return value||'';
 return value.replace(/^(\d{4})[-:](\d\d)[-:](\d\d)/,(_,y,m,d)=>new Intl.DateTimeFormat(LANG,{dateStyle:'medium'}).format(new Date(+y,+m-1,+d)))}

const action=label=>`role="button" tabindex="0" aria-label="${esc(label)}"`;
const pressed=on=>`aria-pressed="${!!on}"`;
const focusable='button, input, select, textarea, a[href], summary, [tabindex]';
const focusEl=el=>el?.focus({preventScroll:true});
function focusBack(root,fallback){
 const el=document.activeElement;
 if(el===root||!root.contains(el))return null;
 const key=['id','data-focus'].find(a=>el.hasAttribute(a));
 const attrs=key?[key]:['onclick','onchange','href','aria-label'];
 const matches=n=>n.tagName===el.tagName&&attrs.every(a=>n.getAttribute(a)===el.getAttribute(a));
 const same=()=>[...root.querySelectorAll(focusable)].filter(matches);
 const i=same().indexOf(el);
 return ()=>el.isConnected&&el.getClientRects().length?el:same()[i]||fallback?.()}
function put(root,html,fallback){
 const back=focusBack(root,fallback);
 root.innerHTML=html;
 focusEl(back?.())}
const HELP={
 versions:()=>`<h2>${t("调色版本")}</h2><p>${t("同一组照片可以调好几套颜色，例如一套「本色」给自己存档，一套「电影感」发朋友圈。每一套各自记住每张照片的调整，互不覆盖；导出时选导出哪一套。")}</p><p>${t("点名字切换；双击可以改名或删除；点「＋」新建。")}</p>`,
 sync:()=>`<h2>${t("同步到已选")}</h2><p>${t("把这张的风格、强度和你的微调原样同步到其他已选照片，同时用一句话告诉你这次调整做了什么（更亮、更暖……）。结果写进当前的调色版本，每张都还能单独再调。")}</p><p>${t("<b>按每张适配（实验）</b>：不照抄数值，而是按每张照片自己的亮度和颜色重新计算调整量。我们用真实修图检验过：对大多数人的习惯，照搬反而更接近，所以默认关闭。")}</p><p>${t("全部在你的电脑上计算，照片不会上传。")}</p>`,
 status:()=>`<h2>${t("推荐、差一点入选、技术问题是什么意思？")}</h2>
 <p>${t("<b style=\"color:var(--pick)\">推荐</b>：同一组相似照片里，最符合你以往选片习惯的那一张。卡片下面会写出理由。")}</p>
 <p>${t("<b style=\"color:var(--near)\">差一点入选</b>：排名紧挨着入选线的照片。系统最拿不准的就是它们，你加回来或者不加，都能帮它更懂你。")}</p>
 <p>${t("<b style=\"color:var(--rej)\">技术问题</b>：整张不清晰、明显抖动、大面积过曝等客观问题。这只是提醒，不代表照片不好——有时候你就是喜欢那种模糊。")}</p>
 <p>${t("点击照片可以选中 / 取消。你每一次加回或去掉，都会被记下来，下次推荐会更像你。（设置里可以关闭学习。）")}</p>
 <p class="mut">${t("我们不评判照片美不美，只学习你喜欢什么。")}</p>`,
 median:()=>`<h2>${t("去掉走动的人")}</h2><p>${t("站在同一个位置连拍几张（越多越好，隔几秒拍一张更好），每个地方取「大多数时候的样子」，走过的游客、车就消失了，只留下建筑和风景。")}</p><p>${t("一直站着不动的人去不掉；人多到某个地方一直有人挡着，也去不干净。手持可以，软件会对齐。")}</p>`,
 mean:()=>`<h2>${t("慢门效果")}</h2><p>${t("连拍几张叠在一起取平均，效果像长时间曝光：流水和海浪变成丝绸一样，云和人流变得柔和。不用带减光镜。")}</p><p>${t("张数越多越顺滑（十张以上比较明显）；快门本身太快、间隔太长时，会看出一张张叠加的痕迹。")}</p>`,
 stack:()=>`<h2>${t("景深合成")}</h2><p>${t("同一个画面，对焦在近处、中间、远处各拍一张（最好用三脚架），合成一张从前到后都清楚的照片。适合近处有花草石头的风光，和微距。")}</p><p>${t("会自动对齐（包括换对焦时画面轻微的缩放）、每个地方用最清楚的那张，再无缝地融合。结果是一张 16 位的新照片，加进这个项目，原片不动。")}</p><p>${t("合不好的情况：前后景交界处可能有一圈淡淡的虚边；风吹动的树叶、流水会有重影。")}</p>`,
 hdr:()=>`<h2>${t("合成 HDR")}</h2><p>${t("同一个画面拍暗、正常、亮几张（相机的「包围曝光」，每张差 1–2 档），合成一张天空不过曝、暗部也看得清的照片。")}</p><p>${t("会自动对齐（手持也行）、按每张曝光合适的地方合并、动了的东西只用正常那张，再把高光压回来、保留细节。结果是一张 16 位的新照片，加进这个项目，可以和别的照片一样调色、导出。原片不动。")}</p><p>${t("合不好的情况：大片移动的东西（人群、车流、海浪）可能有残影；几张之间换了位置或变了焦。")}</p>`,
 hdrpano:()=>`<h2>${t("HDR 全景")}</h2><p>${t("日出日落、室内带窗户的大场景：一张装不下宽度，也装不下明暗。每个位置用包围曝光拍一组（比如 -2、0、+2），拍完一个位置再转到下一个，相邻位置重叠三成左右。")}</p><p>${t("会先把每个位置合成一张 HDR，再拼成全景。每个位置的张数和档位要一样。比单独做 HDR、全景慢，照片多时每张会读小一点。")}</p>`,
 pano:()=>`<h2>${t("合成全景")}</h2><p>${t("站在同一个位置，转动相机拍几张，相邻两张重叠三成左右，就能拼成一张更宽（或更高）的照片。")}</p><p>${t("会自动对齐、拉直地平线、统一亮度、找不显眼的接缝，再裁掉四周的空白。结果是一张 16 位的新照片，加进这个项目，可以和别的照片一样调色、导出。原片不动。")}</p><p>${t("拼不好的情况：画面里有走动的人或车（会有重影、半截）；手持拍很近的东西（转动时前后景错位）；变了焦或换了位置。")}</p>`,
 compare:()=>`<h2>${t("主体放大对比")}</h2><p>${t("把这一组每张照片里最清晰的区域裁出来并排放大，一眼看出哪张对焦最准，不用一张张点开看。")}</p>`,
 keys:()=>`<h2>${t("快捷键")}</h2><p>${t("← → 移动 · 空格 选中 / 取消 · P 选中 · X 或 U 取消 · 1–5 打星，0 清除 · 加按 Shift 做完跳到下一张 · C 放大对比当前组 · G 打开「调整」 · Ctrl+[ / Ctrl+] 向左 / 向右转 90° · ? 这个列表")}</p><p>${t("「调整」页里还有更多快捷键，点那里的 ⌨ 查看。")}</p>`,
 migrate:()=>`<h2>${t("从老照片学习")}</h2><p>${t("你以前留下了哪些照片、怎么修的，本身就是最好的偏好数据。我们按拍摄时间把「原片」和「成片」一一对上：进了成片的就是你留下的，没进的就是你淘汰的。")}</p>
 <p>${t("学到的只是你自己的习惯，存在你的档案里；不会上传，也不会给别人用。之后你在界面里的每次增删还会继续更新它，新的不如旧的就不启用。")}</p>`,
 nine:()=>`<h2>${t("九图")}</h2><p>${t("从你已选的照片里挑出一组：优先你更可能喜欢的，同时避开太像的（同一组连拍最多一张）。分数最高的放在正中间，其余按冷暖排开。")}</p>
 <p>${t("<b>统一色调</b>：把每张的亮度和冷暖往这一组的中间值拉近一些，不会把夜景拉成白天。也可以给整组套同一个风格。")}</p>
 <p>${t("<b>配文</b>：根据拍摄时间和整体色调给几条朴素的建议，完全离线，不读位置。原图不会被改动。")}</p>`,
 profile:()=>`<h2>${t("档案是什么？")}</h2>
 <p>${t("<b>使用者</b>：一台电脑可以有好几个人用，每个人一份档案，各学各的，互不影响。")}</p>
 <p>${t("<b>「本色」偏好档位</b>：「本色」会慢慢学你的调色习惯。想换一种口味时点「重新开始」，会新建一个空档位；旧档位原样保留，随时可以切回去。")}</p>
 <p>${t("<b>分享</b>：单个风格用一串<b>分享码</b>，复制给朋友就行；整份档案（你的选片偏好、调色偏好和风格）用<b>文件</b>分享。导入别人的东西只会新增，不会覆盖你自己的任何东西；别人的档案导入后是只读的参考档案。")}</p>`,
 look:()=>`<h2>${t("「本色」和「风格」")}</h2>
 <p>${t("<b>本色</b>：还原你拍摄时看到的颜色和明暗，只修正过曝、欠曝和偏色，不额外加风格。它会根据你的习惯慢慢微调，越用越像你想要的样子。")}</p>
 <p>${t("<b>风格</b>：调好的胶片、电影、日系、夜景、黑白等风格，效果固定，每次都一样稳定。用强度滑块控制浓淡。我们会记住你在什么画面下喜欢用哪个风格，但不会改变风格本身。")}</p>`
};
let MODAL=0;
let dialog=null;
const pageFocus=()=>$('#pnav [aria-checked="true"]')||$('#app header button');
const dialogOpener=()=>focusBack($('#app'),pageFocus);
function dialogTabs(){return [...$('#mb').querySelectorAll(focusable)].filter(el=>el.tabIndex>=0&&!el.matches(':disabled')&&el.getClientRects().length)}
function dialogTitle(){
 const title=$('#mb h2');
 $('#mb').setAttribute('aria-label',title?.firstChild?.textContent.trim()||t("提示"))}
function showM(html,initial,back){MODAL++;renderM(html,initial,back)}
function renderM(html,initial,back){
 const box=$('#mb');
 if(!dialog){
  dialog={back:back||dialogOpener()};
  $('#m').classList.add('on');$('#app').inert=true}
 const keep=focusBack(box);
  // 每个弹窗右上角一个 ✕（滚动时也停在顶上）；打开时焦点给第一个真正的控件，不给 ✕
 box.innerHTML=`<button class="mx" title="${t("关闭（Esc）")}" aria-label="${t("关闭")}" onclick="closeM()">✕</button>`+html;dialogTitle();
 ((initial&&box.querySelector(initial))||keep?.()||dialogTabs().find(el=>!el.matches('.mx'))||dialogTabs()[0]||box).focus()}
function modal(html,back){showM(html,null,back)}
function helpM(key){
 if(!dialog)return modal(HELP[key]());
 const box=$('#mb');
 dialog={parent:dialog,content:[...box.childNodes],back:focusBack(box)};
 renderM(HELP[key]())}
// 右键菜单：items 是 [文字, 要做的事, 能不能点]，'-' 是分隔线。Esc、Tab 或点别处关掉，上下键移动，关掉后焦点回到原处
let POPBACK=null;
function popMenu(e,items){e.preventDefault();e.stopPropagation();popClose();POPBACK=e.currentTarget||document.activeElement;
 const m=document.createElement('div');m.id='pmenu';m.setAttribute('role','menu');
 for(const it of items){if(it==='-'){m.appendChild(document.createElement('hr'));continue}
  const [n,f,ok=true]=it,b=document.createElement('button');b.setAttribute('role','menuitem');b.textContent=n;b.disabled=!ok;b.onclick=()=>{popClose();f()};m.appendChild(b)}
 document.body.appendChild(m);
 const r=POPBACK&&POPBACK.getBoundingClientRect?POPBACK.getBoundingClientRect():{left:0,bottom:0};
 const x=e.clientX||r.left,y=e.clientY||r.bottom;
 m.style.left=Math.max(4,Math.min(x,innerWidth-m.offsetWidth-4))+'px';m.style.top=Math.max(4,Math.min(y,innerHeight-m.offsetHeight-4))+'px';
 const live=()=>[...m.querySelectorAll('button:not(:disabled)')];
 m.onkeydown=ev=>{ev.stopPropagation();const l=live(),i=l.indexOf(document.activeElement);
  if(ev.key==='ArrowDown'||ev.key==='ArrowUp'){ev.preventDefault();l[(i+(ev.key==='ArrowDown'?1:-1)+l.length)%l.length].focus()}
  else if(ev.key==='Escape'||ev.key==='Tab'){ev.preventDefault();popClose(true)}};
 setTimeout(()=>document.addEventListener('pointerdown',popOut,true));(live()[0]||m).focus()}
function popOut(e){const m=$('#pmenu');if(m&&!m.contains(e.target))popClose()}
function popClose(back){const m=$('#pmenu');document.removeEventListener('pointerdown',popOut,true);if(!m)return;m.remove();if(back&&POPBACK&&POPBACK.isConnected)POPBACK.focus()}
function closeM(){
 if(!dialog||AILOCK)return;
 const {back,parent,content}=dialog;
 dialog=parent||null;
 if(parent){
  $('#mb').replaceChildren(...content);dialogTitle();(back?.()||dialogTabs()[0]||$('#mb')).focus();return}
 MODAL++;$('#m').classList.remove('on');$('#app').inert=false;
 focusEl(back?.()||pageFocus())}
function dialogKey(e){
 if(e.key==='Escape'){e.preventDefault();if(!dialog.first)closeM()}
 if(e.key!=='Tab')return;
 const tabs=dialogTabs(),i=tabs.indexOf(document.activeElement);
 if(i<0||(e.shiftKey?i===0:i===tabs.length-1)){
  e.preventDefault();((e.shiftKey?tabs[tabs.length-1]:tabs[0])||$('#mb')).focus()}}
function modalCurrent(){const id=MODAL,p=P,page=PAGE;return ()=>MODAL===id&&P===p&&PAGE===page&&$('#m').classList.contains('on')}
function request(u,b){return fetch(u,b?{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(b)}:{})}
async function api(u,b){return (await request(u,b)).json()}
function firstTime(key){const s=P&&P.settings||{}; if(s.experience==='expert')return; if(localStorage.getItem('seen_'+key))return; localStorage.setItem('seen_'+key,1); helpM(key)}
const THEMES=()=>[['film',t("胶片"),'#e8b46a'],['dark',t("暗色"),'#3a3d48'],['light',t("亮色"),'#efe6d6']];
function curTheme(){return localStorage.getItem('theme')||(matchMedia('(prefers-color-scheme: light)').matches?'light':'film')}
const SEGPOS={};
function segS(id,items,cur,label,click){const k=Math.max(0,items.findIndex(x=>x[0]===cur)),from=SEGPOS[id]??k;SEGPOS[id]=k;
 if(from!==k)setTimeout(()=>segMove(id,k),30);
 return `<span class="seg-s ${id}" id="${id}" role="radiogroup" aria-label="${label}">${items.map(([v,html],i)=>`<button role="radio" aria-checked="${i===k}" tabindex="${i===k?0:-1}" class="${i===from?'on':''}" onclick="${click}('${v}')">${html}</button>`).join('')}<span class="knob" aria-hidden="true" style="width:calc((100% - 6px)/${items.length});transform:translateX(${from*100}%)"></span></span>`}
function segMove(id,k){const el=document.getElementById(id);if(!el)return;SEGPOS[id]=k;el.querySelector('.knob').style.transform=`translateX(${k*100}%)`;
 el.querySelectorAll('button').forEach((b,i)=>{b.classList.toggle('on',i===k);b.setAttribute('aria-checked',i===k);b.tabIndex=i===k?0:-1})}
function setTheme(t){localStorage.setItem('theme',t);document.documentElement.dataset.theme=t;segMove('tnav',THEMES().findIndex(x=>x[0]===t))}
const themeBar=()=>segS('tnav',THEMES().map(([k,n,c])=>[k,`<i aria-hidden="true" style="background:${c}"></i>${n}`]),curTheme(),t("界面配色"),'setTheme');
// ---- 反馈：内容全部看得见、能改，由用户自己发出去 ----
const JSERR=[];
const hidePaths=s=>String(s).replace(/[A-Za-z]:[\\/][^\n"']*|\/(?:Users|home|Volumes)\/[^\n"']*/g,'…').slice(0,160);
addEventListener('error',e=>{JSERR.push(`page: ${hidePaths(e.message)} @ ${String(e.filename||'').split('/').pop().split('?')[0]}:${e.lineno}`);if(JSERR.length>8)JSERR.shift()});
addEventListener('unhandledrejection',e=>{JSERR.push('page: '+hidePaths(e.reason&&e.reason.message||e.reason));if(JSERR.length>8)JSERR.shift()});
let FB={};
async function feedbackOpen(){const back=dialogOpener();let r;try{r=await api('/api/feedback')}catch{r={info:'',github:'',email:''}}
 FB=r;const kinds=[['bug',t("遇到问题")],['idea',t("想要的功能")],['taste',t("推荐或颜色不合心意")]],d=JSON.parse(localStorage.getItem('fb_draft')||'{}');
 showM(`<h2>${t("反馈")}</h2><p class="mut">${t("写好后由你自己发出去。程序不会联网，也不会自动发送任何东西。")}</p>
  <p>${kinds.map(([k,n],i)=>`<label style="margin-right:14px"><input type="radio" name="fbk" value="${k}" ${(d.kind||'bug')===k?'checked':''} onchange="fbKeep()"> ${n}</label>`).join('')}</p>
  <p><textarea id="fbT" rows="6" maxlength="4000" aria-label="${t("反馈内容")}" placeholder="${t("当时在做什么？希望是什么样？实际是什么样？")}" oninput="fbKeep()">${esc(d.text)}</textarea></p>
  <p><label><input type="checkbox" id="fbO" checked onchange="$('#fbI').hidden=!this.checked"> ${t("附上诊断信息（下面就是全部内容，可以直接改）")}</label></p>
  <textarea id="fbI" class="mono" rows="6" aria-label="${t("诊断信息")}">${esc([r.info,...JSERR].filter(Boolean).join('\n'))}</textarea>
  <p class="mut small">${t("只有软件版本、系统和出错的代码位置，没有照片、文件名、文件夹路径和你的名字。")}</p>
  <p><button class="primary" onclick="fbCopy()">${t("复制全部")}</button> <button onclick="fbSave()">${t("存成文件")}</button>
   ${r.email?`<button onclick="fbSend('email')">${t("写邮件")}</button>`:''} ${r.github?`<button onclick="fbSend('github')">${t("到 GitHub 提交（公开）")}</button>`:''} <button onclick="closeM()">${t("关闭")}</button></p>
  <p id="fbM" role="status" class="small"></p>`,'#fbT',back)}
const fbKind=()=>$('#mb input[name=fbk]:checked');
const fbKeep=()=>localStorage.setItem('fb_draft',JSON.stringify({kind:fbKind().value,text:$('#fbT').value}));
const fbTitle=()=>`[Attune] ${fbKind().parentNode.textContent.trim()}`;
const fbText=()=>[fbTitle(),$('#fbT').value.trim(),$('#fbO').checked?$('#fbI').value.trim():''].filter(Boolean).join('\n\n');
const fbSaid=x=>{$('#fbM').textContent=x};
async function fbCopy(){const x=fbText();try{await navigator.clipboard.writeText(x);fbSaid(t("已复制，粘贴到微信、邮件或任何地方发给我们就行。"))}
 catch{$('#fbO').checked=true;$('#fbI').hidden=false;$('#fbI').value=x;$('#fbI').focus();$('#fbI').select();fbSaid(t("浏览器不让直接复制。内容已经选中，按 Ctrl+C 复制。"))}}
function fbSave(){const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([fbText()],{type:'text/plain'}));a.download='attune-feedback.txt';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000);fbSaid(t("已存到浏览器的下载文件夹：attune-feedback.txt"))}
function fbSend(way){const [title,...rest]=fbText().split('\n\n'),body=enc(rest.join('\n\n').slice(0,1500));
 window.open(way==='email'?`mailto:${FB.email}?subject=${enc(title)}&body=${body}`:`https://github.com/${FB.github}/issues/new?title=${enc(title)}&body=${body}`,'_blank','noopener')}
let HOME=null, HQ='';
async function home(){PAGE='home';NJ=null;route('');
 HOME=await api('/api/projects'); if(!HOME.experience){askExp();}else visionAsk();
 renderHome()}
function renderHome(){
 const d=HOME;
 put($('#app'),`<header><h1><img class="logo" src="/web/icon.svg" alt="">${t("同调")} <span class="mut" lang="en" ${LANG==="zh"?"":"hidden"} style="font-size:.7em;font-weight:400">Attune Photo</span></h1>
 <input class="search" id="hq" placeholder="${t("搜索项目、日期、相机参数…")}" aria-label="${t("搜索项目")}" value="${esc(HQ)}" oninput="HQ=this.value;rolls()">
 <span class="grow"></span>${themeBar()}<button onclick="profOpen()" title="${t("切换使用者、偏好档位、分享")}">${t("档案：{profile}",{profile:esc(d.profile)})}</button><button onclick="feedbackOpen()">${t("反馈")}</button></header>
 <div class="home"><div class="drop">
  <svg width="34" height="34" viewBox="0 0 24 24" fill="none" stroke-width="1.8" aria-hidden="true"><path d="M12 15V3M7 8l5-5 5 5M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4"/></svg>
  <b style="font-size:16px">${t("放进新的一卷")}</b><span class="mut" style="font-size:12px">${t("导入一个文件夹的照片")}<br>${t("只分析你选的照片，原图不动")}</span>
  <button class="primary" onclick="impOpen()">${t("＋ 导入照片")}</button>
  <button onclick="migOpen()" title="${t("用你以前的原片和成片，直接学会你的选片和调色偏好")}">${t("从老照片学习我的习惯")}</button></div>
 <div class="rolls" id="rolls"></div></div>`,pageFocus);
 rolls()}
const MONTHS=['一','二','三','四','五','六','七','八','九','十','十一','十二'];
function rolls(){const d=HOME,q=HQ.trim().toLowerCase();
 const ps=d.projects.filter(p=>!q||[p.name,p.day,p.created,p.exif].join(' ').toLowerCase().includes(q));
 if(!d.projects.length){$('#rolls').innerHTML=`<p class="mut">${t("还没有项目。点左边「导入照片」，选一个照片文件夹就开始。")}</p>`;return}
 if(!ps.length){$('#rolls').innerHTML=`<p class="mut">${t("没有找到和「{HQ}」有关的项目。",{HQ:esc(HQ)})}</p>`;return}
 let h='',last='';
 for(const p of ps){const day=p.day||p.created.slice(0,10);const m=day.slice(0,7);
  if(m!==last){h+=`<div class="month">${t("{n} · {m}月",{n:day.slice(0,4),m:LANG==='zh'?MONTHS[+day.slice(5,7)-1]:new Intl.DateTimeFormat(LANG,{month:'long'}).format(new Date(2000,+day.slice(5,7)-1,1))})}</div>`;last=m}
  const status=p.exported?t("已导出 · 已选 {selected}",{selected:p.selected}):t("已选 {selected} · 推荐 {picks}",{selected:p.selected,picks:p.picks});
  h+=`<div class="roll"><div class="meta" onclick="openP('${esc(p.id)}')" ${action(t("打开项目：{name}，{n} 张，{status}",{name:p.name,n:p.n,status}))} data-focus="roll-${esc(p.id)}"><b>${esc(p.name)}</b><div>${t("{n} 张 · {status}",{n:p.n,status})}</div><div>${esc(p.exif)}</div></div>
  <div class="strip">${p.thumbs.map(t=>`<img loading="lazy" src="/thumb/${t}?s=200" alt="">`).join('')}</div>
  <span class="acts"><button class="${p.exported?'':'primary'}" onclick="event.stopPropagation();openP('${esc(p.id)}')">${p.exported?t("打开"):t("继续选片")}</button><button onclick="event.stopPropagation();ren(${esc(JSON.stringify(p.id))},${esc(JSON.stringify(p.name))})">${t("重命名")}</button></span></div>`}
 $('#rolls').innerHTML=h}
async function impOpen(into){const back=dialogOpener(),list=(await api('/api/projects')).projects||[];
 showM(`<h2>${t("导入照片")}</h2>
 <p>${t("从系统文件管理器复制照片文件夹的路径，粘贴到这里。")}</p>
 <p><input id="impP" aria-label="${t("照片所在文件夹的完整路径")}" style="width:min(70vw,640px);padding:6px;border-radius:6px" placeholder="${t("照片所在文件夹的完整路径")}"></p>
 <p>${t("放进")} <select id="impI" aria-label="${t("放进哪个项目")}" style="border-radius:6px;padding:4px;max-width:min(60vw,420px)" onchange="$('#impDp').hidden=!!this.value"><option value="">${t("新建一个项目")}</option>${list.map(p=>`<option value="${esc(p.id)}" ${p.id===into?'selected':''}>${esc(p.name)}${t("（{n} 张）",{n:p.n})}</option>`).join('')}</select></p>
 <p class="mut small">${t("同一次出门换了卡、或者相机和手机各拍了一些，可以放进同一个项目一起选、一起调。已经在项目里的照片不会重复加。")}</p>
 <p id="impDp" ${into?'hidden':''}><label><input type="checkbox" id="impD"> ${t("用拍摄日期命名项目（默认用今天的导入日期）")}</label></p>
 <p class="mut">${t("只分析你选的这个文件夹，不会扫描其他地方，也不会改动、移动原图。")}</p>
 <p id="impMsg" class="mut"></p><p><button onclick="impGo()">${t("开始导入")}</button> <button onclick="closeM()">${t("取消")}</button></p>`,'#impP',back)}
async function impGo(){const current=modalCurrent(),into=$('#impI').value,r=await api('/api/import',{folder:$('#impP').value,by_shoot_date:$('#impD').checked,into});
 if(!current())return;
 if(r.error){$('#impMsg').textContent=r.error;return}
 const poll=async()=>{if(!current())return;const s=await api('/api/import/status?job='+r.job);
  if(!current())return;
  if(jobStatus(s)==='done'){
   if(into&&!s.skipped_total){renderM(`<h2>${t("导入完成")}</h2><p>${s.added?t("新加了 {n} 张，项目里现在一共 {m} 张。新照片里推荐的已经选上。",{n:s.added,m:s.n}):t("这些照片已经都在项目里了，没有新加。")}</p><p><button id="impDone" class="primary">${t("打开项目")}</button></p>`);$('#impDone').onclick=()=>{openP(s.project,current)};return}
   if(!s.skipped_total){openP(s.project,current);return}
   renderM(`<h2>${t("导入完成")}</h2><details class="mut"><summary>${t("有 {n} 个文件没法读，已跳过",{n:s.skipped_total})}</summary>
    <ul>${s.skipped.map(x=>`<li>${t("{file}：{why}",{file:esc(x.file),why:esc(x.why)})}</li>`).join('')}</ul>
    ${s.skipped_total>s.skipped.length?`<p>${t("这里只列出前 {n} 个文件。",{n:s.skipped.length})}</p>`:''}</details>
    <p><button id="impDone" class="primary">${t("打开项目")}</button></p>`);
   $('#impDone').onclick=()=>{openP(s.project,current)};return}
  if(jobStatus(s)==='error'){renderM(`<h2>${t("导入没有完成")}</h2><p>${esc(s.error)}</p><p><button onclick="feedbackOpen()">${t("反馈这个问题")}</button> <button onclick="closeM()">${t("知道了")}</button></p>`);return}
  renderM(`<h2>${t("正在导入…")}</h2><p>${esc(s.stage_label||t(s.stage))}${s.total?t("：{done} / {total}",{done:s.done,total:s.total}):''}</p><p class="mut">${t("第一次分析每张照片要一点时间，之后会很快。")}</p>`);setTimeout(poll,800)};poll()}
function migOpen(){showM(`<h2>${t("从老照片学习")} <span class="q" ${action(t("从老照片学习说明"))} onclick="event.stopPropagation();helpM('migrate')">?</span></h2>
 <p>${t("如果你以前就有「相机原片」和「修好的成片」，指给我这两个文件夹，就能直接学到你的选片和调色习惯，不用从零做题。")}</p>
 <p>${t("原片文件夹（存储卡备份，RAW 或 JPG）：")}<br>${inp('mgC',t("相机备份文件夹的完整路径"))}</p>
 <p>${t("成片文件夹（你导出的成片）：")}<br>${inp('mgF',t("成片文件夹的完整路径"))}</p>
 <p><label><input type="checkbox" id="mgB" checked> ${t("同时学习「本色」调色偏好（需要 RAW 原片，多花 10–20 分钟）")}</label></p>
 <p class="mut">${t("只分析这两个文件夹，原图不会被改动。照片越多学得越准；时间主要花在第一次分析画面上（大约每分钟 300–400 张）。")}</p>
 <p id="mgMsg" class="mut"></p><p><button onclick="migGo()">${t("开始")}</button> <button onclick="closeM()">${t("取消")}</button></p>`,'#mgC')}
async function migGo(){const current=modalCurrent(),r=await api('/api/migrate',{cards:$('#mgC').value,finals:$('#mgF').value,color:$('#mgB').checked});
 if(!current())return;
 if(r.error){$('#mgMsg').textContent=r.error;return}
 const poll=async()=>{if(!current())return;const s=await api('/api/import/status?job='+r.job);
  if(!current())return;
  if(jobStatus(s)==='done'){const x=s.result;renderM(`<h2>${t("学好了")}</h2><p>${t("原片 {cards} 张，成片 {finals} 张，其中 {matched} 张原片找到了对应的成片。",{cards:x.cards,finals:x.finals,matched:x.matched})}</p>
   <p>${esc(x.head)}</p>${x.color?`<p>${esc(x.color)}</p>`:''}<p class="mut">${t("以后导入新照片时会自动用上。你在界面里的每次增删也会继续让它更懂你。")}</p><p><button onclick="closeM();home()">${t("好")}</button></p>`);return}
  if(jobStatus(s)==='error'){renderM(`<h2>${t("没有完成")}</h2><p>${esc(s.error)}</p><p><button onclick="feedbackOpen()">${t("反馈这个问题")}</button> <button onclick="closeM()">${t("知道了")}</button></p>`);return}
  renderM(`<h2>${t("正在学习…")}</h2><p>${esc(s.stage_label||t(s.stage))}${s.total?t("：{done} / {total}",{done:s.done,total:s.total}):''}</p><p class="mut">${t("可以先去做别的，关掉这个窗口也会在后台继续（不要关闭程序）。")}</p><p><button onclick="closeM()">${t("放到后台")}</button></p>`);setTimeout(poll,1000)};poll()}
async function reviewOpen(){const back=dialogOpener();const r=await api('/api/review?project='+encodeURIComponent(P.id));
 modal(`<h2>${t("拍摄复盘 · {name}",{name:esc(P.name)})}</h2>${r.sections.map(s=>`<p><b>${esc(s.title)}</b></p>${s.lines.map(l=>`<p class="mut" style="margin:.2em 0 .2em 1em">${esc(l)}</p>`).join('')}`).join('')}
 <p class="mut" style="margin-top:1em">${t("只说事实，不评判照片好不好看。")}</p>`,back)}
let NJ=null;
async function nineOpen(){const p=P,back=dialogOpener();if(!window.STY)window.STY=await api('/api/styles');if(P!==p||PAGE!=='cull')return;
 NJ=null;
 showM(`<h2>${t("九图")} <span class="q" ${action(t("九图说明"))} onclick="event.stopPropagation();helpM('nine')">?</span></h2>
 <p>${t("从已选的照片里挑出")} <select id="nN" aria-label="${t("照片张数")}" style="border-radius:6px;padding:3px">${[9,6,4,3].map(n=>`<option>${n}</option>`).join('')}</select> ${t("张：既多样，又像同一组。")}</p>
 <p><label><input type="checkbox" id="nU" checked> ${t("统一色调（把亮度和冷暖往这一组的中间拉近一些）")}</label></p>
 <p>${t("整组套用：")}<select id="nS" aria-label="${t("整组套用的风格")}" style="border-radius:6px;padding:3px">${STY.map(x=>`<option value="${esc(x.name)}">${esc(styleName(x.name))}</option>`).join('')}</select>
  ${t("强度")} <input type="range" id="nT" aria-label="${t("强度")}" min="0" max="1.5" step="0.05" value="1" style="vertical-align:middle"></p>
 <p><button onclick="nineGo()">${t("生成预览")}</button> <button onclick="closeM()">${t("取消")}</button></p><div id="nOut"></div>`,'#nN',back);firstTime('nine')}
async function nineGo(){MODAL++;NJ=null;const out=$('#nOut');const p=P,current=modalCurrent();
 const r=await api('/api/nine',{project:p.id,n:+$('#nN').value,unify:$('#nU').checked,style:$('#nS').value,strength:+$('#nT').value});
 if(!current())return;
 if(r.error){out.textContent=r.error;return}
 const poll=async()=>{if(!current())return;const s=await api('/api/import/status?job='+r.job);if(!current())return;
  if(jobStatus(s)==='done'){NJ={project:p,job:r.job,modal:MODAL};out.innerHTML=`<p><img src="/nine/${r.job}" alt="${t("九图拼图预览")}" style="max-width:min(80vw,560px);max-height:60vh;border-radius:6px"></p>
   <p class="mut">${t("配文建议（只用拍摄时间和整体色调，不读位置；点一下复制）：")}</p>${s.captions.map(c=>`<p><span class="tab" ${action(t("复制配文：{c}",{c}))} onclick="navigator.clipboard&&navigator.clipboard.writeText(this.textContent);this.classList.add('on')">${esc(c)}</span></p>`).join('')}
   <p>${t("导出到：{n}",{n:inp('nF',t("新文件夹的完整路径"))})} <button onclick="nineExp()">${t("导出这组（01–{n}）",{n:String(s.ids.length).padStart(2,'0')})}</button></p><p id="nMsg" class="mut"></p>`;return}
  if(jobStatus(s)==='error'){out.innerHTML=`<p>${esc(s.error)}</p>`;return}
  out.innerHTML=`<p class="mut">${esc(s.stage_label||t(s.stage))}… ${s.done} / ${s.total}</p>`;setTimeout(poll,700)};poll()}
async function nineExp(){if(!NJ||NJ.project!==P||NJ.modal!==MODAL)return;
 const msg=$('#nMsg'),preview=NJ,current=modalCurrent(),r=await api('/api/export',{project:preview.project.id,folder:$('#nF').value,xmp:false,nine:preview.job});
 if(!current())return;
 if(r.error){msg.textContent=r.error;return}
 const poll=async()=>{if(!current())return;const s=await api('/api/import/status?job='+r.job);if(!current())return;
  if(jobStatus(s)==='done'){msg.textContent=t("已导出 {done} 张到 {folder}",{done:s.done,folder:s.folder});return}
  if(jobStatus(s)==='error'){msg.textContent=s.error;return}
  msg.textContent=t("正在导出… {done} / {total}",{done:s.done,total:s.total});setTimeout(poll,800)};poll()}
const inp=(id,ph)=>`<input id="${id}" style="width:min(60vw,520px);padding:5px;border-radius:6px" placeholder="${esc(ph)}" aria-label="${esc(ph)}">`;
async function profOpen(msg){const back=dialogOpener(),current=dialog;if(!window.STY)window.STY=await api('/api/styles');const d=await api('/api/profile');const s=d.settings;if(current&&dialog!==current)return;
 showM(`<h2>${t("档案")} <span class="q" ${action(t("档案说明"))} onclick="event.stopPropagation();helpM('profile')">?</span></h2>
 <p><label>${t("界面语言")} ${languageMenu()}</label> <button onclick="changeLanguage(this)">${t("应用")}</button></p><p role="alert" id="langError"></p>${msg?`<p style="color:var(--near)">${esc(msg)}</p>`:''}
 <p><b>${t("使用者")}</b>${t("：{n}",{n:d.profiles.map(n=>`<span class="tab ${n===d.current?'on':''}" ${action(t("切换使用者：{n}",{n}))} ${pressed(n===d.current)} onclick="profAct('switch',{name:${esc(JSON.stringify(n))}})">${esc(n)}</span>`).join(' ')})}
  ${inp('pfN',t("新使用者的名字"))} <button onclick="profAct('create',{name:$('#pfN').value})">${t("新建")}</button></p>
 ${s.read_only?`<p class="mut">${t("这是别人分享给你的参考档案：可以用它选片、调色，但不会学习，也不会改变你自己的档案。")}</p>`:''}
 <p><b>${t("「本色」偏好档位")}</b>${t("：{n}",{n:d.slots.map(n=>`<span class="tab ${n===d.active_slot?'on':''}" ${action(t("切换偏好档位：{n}",{n:slotName(n)}))} ${pressed(n===d.active_slot)} onclick="profAct('use_slot',{name:${esc(JSON.stringify(n))}})">${esc(slotName(n))}</span>`).join(' ')})}
  ${s.read_only?'':`<button onclick="profAct('new_slot',{})">${t("重新开始（旧档位保留）")}</button>`}</p>
 <p><label><input type="checkbox" ${s.learning?'checked':''} ${s.read_only?'disabled':''} onchange="profAct('learning',{on:this.checked})"> ${t("自动学习我的选择")}</label>
  <span class="mut">${t("关掉后不再记录任何操作，已学到的偏好保持不变。")}</span></p>
 ${d.channel!=='release'?`<p><label><input type="checkbox" ${s.experimental?'checked':''} ${s.read_only?'disabled':''} onchange="setExperimental(this.checked)"> ${t("显示实验功能")}</label><br>
  <span class="mut small">${t("这些功能还在打磨，效果不一定好，但欢迎试一试，有任何问题或想法都可以点「反馈」告诉我们。目前包括：全景、HDR、HDR 全景、景深合成、去掉走动的人、慢门效果，去污点里的「内容填充」。")}</span></p>`:''}
 <p><b>${t("风格")}</b>${t("（内置 {k} 个 + 你导入的 {n} 个）：{m}",{k:builtinStyles.size-1,n:d.styles.length,m:d.styles.map(x=>`<span class="tab" title="${esc(styleNote(x.note))}">${esc(x.name)}</span>`).join(' ')||`<span class="mut">${t("还没有")}</span>`})}</p>
 <p>${t("分享某个风格：")}<select id="pfS" aria-label="${t("要分享的风格")}" style="border-radius:6px;padding:4px">${(window.STY||[]).concat([]).map(x=>x.name).filter(n=>n!=='本色').map(n=>`<option value="${esc(n)}">${esc(styleName(n))}</option>`).join('')}</select>
  <button onclick="profCode()">${t("生成分享码")}</button> <span id="pfC" class="mut"></span></p>
 <p>${t("导入：{n}",{n:inp('pfI',s.read_only?t("只读档案里只能导入别人的 .paprofile 档案文件"):t("粘贴分享码（PA1-…），或文件路径：.cube / .xmp 预设 / 参考照片 / .paprofile 档案"))})} <button onclick="profImport()">${t("导入")}</button></p>
 <p><button onclick="location.href='/api/profile/export'">${t("导出整份档案（文件）")}</button> <span class="mut">${t("包含学到的偏好和你的风格，不含任何照片和操作记录。")}</span></p>
 <p style="text-align:right"><button onclick="closeM();home()">${t("完成")}</button></p>`,null,back)}
async function profAct(act,body){if(act==='switch'||act==='create')delete (P||{}).settings;const current=dialog,r=await api('/api/profile/'+act,body);if(!r.error){window.STY=null;xReset()}if(dialog===current)profOpen(r.error)}
async function profCode(){if(!window.STY)window.STY=await api('/api/styles');const r=await api('/api/style/code',{name:$('#pfS').value});$('#pfC').textContent=r.code||r.error}
async function profImport(){const current=dialog,v=$('#pfI').value.trim();if(!v)return;
 const r=v.startsWith('PA1-')?await api('/api/style/import_code',{code:v}):await api('/api/style/import_file',{path:v});
 window.STY=null;xReset();if(dialog!==current)return;if(r.error)return profOpen(r.error);
 profOpen(r.profile?t("已导入参考档案「{name}」，在「使用者」里切换过去就能用。",{name:r.name}):t("已导入为新风格「{name}」。",{name:r.name}))}
// 实验功能：还在打磨、效果不稳定的功能，默认不显示（正式版里根本没有这个开关）
const EXP=()=>!!(P&&P.settings&&P.settings.experimental);
async function setExperimental(on){const r=await api('/api/settings',{experimental:on});if(P&&P.settings)P.settings.experimental=!!(r&&r.experimental)}
function askExp(){showM(`<h2>${t("你以前修过图吗？")}</h2><p class="mut">${t("我们会按你的经验决定要不要主动弹出说明。随时可以在设置里改。")}</p>
 <p><button onclick="setExp('beginner')">${t("完全新手")}</button> <button onclick="setExp('app')">${t("用过手机修图 App")}</button> <button onclick="setExp('expert')">${t("有经验（Lightroom 等）")}</button></p>`)}
async function setExp(v){const current=dialog;await api('/api/settings',{experience:v});if(dialog===current){closeM();if(PAGE==='home')visionAsk()}}
async function ren(id,old){const n=prompt(t("项目名称"),old);if(n){await api('/api/rename',{id,name:n});home()}}
async function openP(id,current){if(current&&!current())return;
 const p=await api('/api/project?id='+encodeURIComponent(id));if(current&&!current())return;
 if(current)closeM();
 P=p;NJ=null;render();firstTime('status')}
function groups(){const g=new Map();for(const it of P.items){if(!g.has(it.group))g.set(it.group,[]);g.get(it.group).push(it)}return [...g.values()]}
function visible(it){return filter==='all'||it.status===filter||(filter==='sel'&&P.selected.includes(it.id))||(filter==='star'&&it.stars>0)}
const starText=n=>n?'★'.repeat(n):'';
// 打星：0–5，0 清除。打星的同时算已选
async function setStars(id,n){const p=P,it=p.items.find(i=>i.id===id);if(!it)return;const r=await api('/api/stars',{project:p.id,id,n});
 if(P!==p)return;if(r.error)return modal('<p>'+esc(r.error)+'</p>');
 it.stars=r.stars;p.selected=r.selected;
 if(PAGE==='cull')render();else if(PAGE==='edit'&&E&&E.id===id){edBar();toast(n?t("{n} 星",{n}):t("已清除星级"))}}
function render(){
 PAGE='cull';route('cull/'+P.id);
 const sel=new Set(P.selected),G=groups();
 const cnt=k=>P.items.filter(i=>i.status===k).length;
 let h=`<header><button onclick="home()">${t("← 项目")}</button><h1>${esc(P.name)}</h1>${pagesNav('cull')}${themeBar()}${languageButton()}<div class="hrow">
 <span class="tab ${filter==='all'?'on':''}" data-filter="${filter==='all'}" ${action(t("全部 {n} 张",{n:P.items.length}))} ${pressed(filter==='all')} onclick="setF('all')">${t("全部 {n}",{n:P.items.length})}</span>
 <span class="tab ${filter==='pick'?'on':''}" data-filter="${filter==='pick'}" ${action(t("推荐 {n} 张",{n:cnt('pick')}))} ${pressed(filter==='pick')} onclick="setF('pick')">${t("推荐 {n}",{n:cnt('pick')})}</span>
 <span class="tab ${filter==='near'?'on':''}" data-filter="${filter==='near'}" ${action(t("差一点入选 {n} 张",{n:cnt('near')}))} ${pressed(filter==='near')} onclick="setF('near')">${t("差一点入选 {n}",{n:cnt('near')})}</span>
 <span class="tab ${filter==='reject'?'on':''}" data-filter="${filter==='reject'}" ${action(t("技术问题 {n} 张",{n:cnt('reject')}))} ${pressed(filter==='reject')} onclick="setF('reject')">${t("技术问题 {n}",{n:cnt('reject')})}</span>
 <span class="tab ${filter==='star'?'on':''}" data-filter="${filter==='star'}" ${action(t("有星级的 {n} 张",{n:P.items.filter(i=>i.stars>0).length}))} ${pressed(filter==='star')} onclick="setF('star')">★ ${P.items.filter(i=>i.stars>0).length}</span>
 <span class="tab ${filter==='sel'?'on':''}" data-filter="${filter==='sel'}" ${action(t("已选 {size} 张",{size:sel.size}))} ${pressed(filter==='sel')} onclick="setF('sel')">${t("已选 {size}",{size:sel.size})}</span>
 <span class="q" title="${t("这些标签是什么意思？")}" ${action(t("选片标签说明"))} onclick="event.stopPropagation();helpM('status')">?</span><span class="grow"></span>
 ${verTabs()}
 ${EXP()?`<button onclick="mergeMenu()" title="${t("几张合成一张：全景、HDR、景深合成（实验功能）")}">${t("合成…")}</button>`:''}<button onclick="impOpen(P.id)" title="${t("把更多照片放进这个项目，例如同一次出门的另一张卡")}">${t("＋ 导入")}</button><button onclick="reviewOpen()" title="${t("这次拍摄的客观小结，想看再点")}">${t("拍摄复盘")}</button><button onclick="nineOpen()">${t("九图")}</button><button onclick="quizStart()">${t("构图小测")}</button><button onclick="learn()">${t("用我的增删更新偏好")}</button><span class="q" ${action(t("选片快捷键"))} onclick="event.stopPropagation();helpM('keys')">⌨</span></div></header>`;
 if(P.auto_cull===false)h+=`<p class="warnbar" role="status">${t("这个项目还没有自动推荐：需要先下载画面分析模型，或者分析一下这些照片。")} <button onclick="visionOpen()">${t("开始自动推荐")}</button></p>`;
 if(P.missing)h+=`<p class="warnbar" role="status">${t("这个项目有 {n} 张找不到原片：移动硬盘可能没插上，或者文件被移走了。缩略图能看、能选片，调整和导出要等原片回来。",{n:P.missing})} <button onclick="relink()">${t("硬盘换了盘符？自动找回")}</button></p>`;
 let k=0;
 for(const g of G){const vis=g.filter(visible); if(!vis.length)continue;
  h+=`<div class="group"><div class="ghead">${t("第 {n} 组 · {m} 张 · {k}",{n:g[0].group+1,m:g.length,k:esc(shotTime(g[0].time))})}
  ${g.length>1?`<button onclick="cmp(${g[0].group})" title="${t("放大看这一组的主体，挑最清楚的（C）")}">${t("放大对比")}</button><span class="q" ${action(t("主体放大对比说明"))} onclick="event.stopPropagation();helpM('compare')">?</span>`:''}</div><div class="row">`;
  for(const it of vis){const b={pick:t("推荐"),near:t("差一点入选"),reject:t("技术问题")}[it.status];
   h+=`<div class="card ${sel.has(it.id)?'sel':''}" data-k="${k++}" data-id="${it.id}" title="${esc(it.name)}">
   <img loading="lazy" src="/thumb/${it.id}?s=440" alt="${esc(it.name)}" ${action([t("选中照片：{name}",{name:it.name}),b].filter(Boolean).join(t("，")))} ${pressed(sel.has(it.id))} data-focus="card-${it.id}" onclick="tog(${it.id})">${b?`<span class="badge b-${it.status}">${b}</span>`:''}<span class="chk">${sel.has(it.id)?'✓':''}</span>${it.stars?`<span class="stars" aria-label="${t("{n} 星",{n:it.stars})}">${starText(it.stars)}</span>`:''}<span class="lk${P.edited.includes(it.id)?' on':''}" title="${t("{n}（G）",{n:P.edited.includes(it.id)?t("这组调色里已调过"):t("打开「调整」")})}" ${action(t("调整照片：{name}{m}",{name:it.name,m:P.edited.includes(it.id)? t("，已调整"):""}))} data-focus="adjust-${it.id}" onclick="event.stopPropagation();lookOpen(${it.id})"><span>${t("调整")}</span></span>
   <div class="info">${esc(it.name)} · ${esc(it.exif)}${it.raw?' · RAW':''}<div class="why">${(it.reasons||[]).map(x=>esc(reasonText(x))).join(t("；"))}</div></div></div>`}
  h+='</div></div>'}
 put($('#app'),h,()=>$('#app [data-filter][aria-pressed="true"]')||pageFocus()); mark()}
function setF(f){filter=f;render()}
const verTabs=()=>`<span class="mut" title="${t("同一个项目可以有好几组调色，互不覆盖")}">${t("调色版本")}</span>${P.versions.map(v=>`<span class="tab ${v.id===P.active_version?'on':''}" ${action(t("切换到调色版本：{name}，按 F2 改名或删除",{name:versionName(v)}))} ${pressed(v.id===P.active_version)} aria-keyshortcuts="F2" data-focus="version-${esc(v.id)}" onclick="verAct('switch',{id:'${v.id}'})" ondblclick="verRen('${v.id}',${esc(JSON.stringify(v.name))})">${esc(versionName(v))}</span>`).join('')}<span class="tab" ${action(t("新建调色版本"))} title="${t("新建一组调色（不会覆盖现在这组）")}" onclick="verNew()">＋</span><span class="q" ${action(t("调色版本说明"))} onclick="event.stopPropagation();helpM('versions')">?</span>`;
async function verAct(act,body){if(PAGE==='edit'&&!(await edLeave()))return;const r=await api('/api/version/'+act,Object.assign({project:P.id},body));if(r.error)return modal(`<p>${esc(r.error)}</p>`);
 P=await api('/api/project?id='+P.id);if(PAGE==='edit'&&E)lookOpen(E.id,true);else render()}
function verNew(){modal(`<h2>${t("新建调色版本")}</h2><p class="mut">${t("在同一组照片上再调一套颜色，例如一套「本色」、一套「电影感」。现在这组不会被覆盖，导出时可以选导出哪一组。")}</p>
 <p>${t("名字 {n}",{n:inp('vN',t("例如 电影感"))})}</p><p><label><input type="checkbox" id="vC"> ${t("在现在这组的基础上改（复制每张已做的调整）")}</label></p>
 <p><button onclick="verAct('create',{name:$('#vN').value,copy_from:$('#vC').checked?P.active_version:null});closeM()">${t("新建")}</button> <button onclick="closeM()">${t("取消")}</button></p>`)}
function verRen(id,old){const label=versionName(P.versions.find(v=>v.id===id)||{id,name:old});
 const n=prompt(t("调色版本名称（留空 = 删除这一组）"),label);if(n===null||n===label)return;
 if(n.trim())verAct('rename',{id,name:n});else if(confirm(t("删除这组调色？照片本身不受影响。")))verAct('delete',{id})}
async function tog(id){const p=P,on=!p.selected.includes(id),r=await api('/api/toggle',{project:p.id,id,on});
 if(P!==p)return;
 if(r.error)return modal('<p>'+esc(r.error)+'</p>');
 p.selected=r.selected;if(PAGE==='cull')render()}
async function cmpTogglePhoto(id,g){const current=dialog;await tog(id);if(dialog===current)cmp(g)}
function cmp(g){const its=P.items.filter(i=>i.group===g);const s=P.settings||{};
 const ref=(its.find(i=>i.status==='pick')||its[0]).id;
 const tip=(s.experience!=='expert'&&!localStorage.getItem('seen_compare'))?`<p class="mut">${t("把每张照片里最清晰的区域裁出来并排放大，一眼看出哪张对焦最准。点一张可以选中或取消。")}</p>`:'';
 localStorage.setItem('seen_compare',1);
 modal(`<h2>${t("主体放大对比")}</h2>${tip}<div class="cmp">`+its.map(i=>`<div ${action(t("选中照片：{name}",{name:i.name}))} ${pressed(P.selected.includes(i.id))} onclick="cmpTogglePhoto(${i.id},${g})" style="cursor:pointer"><img src="/crop/${i.id}?ref=${ref}" alt="${esc(i.name)}"><span>${esc(i.name)} ${{pick:t("· 推荐"),near:t("· 差一点"),reject:t("· 技术问题")}[i.status]||''} ${P.selected.includes(i.id)?'✓':''}</span></div>`).join('')+'</div>')}
async function learn(){const back=dialogOpener(),r=await api('/api/learn',{project:P.id});modal(`<h2>${r.updated?t("偏好已更新"):t("这次没有更新")}</h2><p>${esc(r.message||r.error)}</p>`,back)}
// ================= 第 2 步「调整」：左边照片（可缩放拖动），右边一竖栏功能 =================
let PAGE='home',E=null;const Z={s:1,x:0,y:0,W:0,H:0,nat:0,hi:false,fit:true};
const enc=encodeURIComponent;
Object.assign(HELP,{
 crop:()=>`<h2>${t("裁剪与拉直")}</h2><p>${t("拖动框的边和角调整裁剪；选一个比例后框会锁定比例。角度滑块用来拉直，转动后框会自动缩小，保证四角没有空白。")}</p><p>${t("原图不会被改动：裁剪只在预览和导出时生效，随时可以回来改。Enter 完成，Esc 取消。")}</p>`,
 aicrop:()=>`<h2>${t("按你的习惯裁剪")}</h2><p>${t("先试着自动拉直（找楼边、柱子这类竖直线共同的「消失点」，仰拍造成的梯形不会被当成歪；把握不够就不转，交给你手动拉），再按<b>你自己</b>的构图习惯给出几种裁法：比如你喜欢主体更紧、放在三分线、地平线偏低……")}</p><p>${t("这些习惯来自你的构图小测，不是别人的审美。还没学到的时候，它只帮你拉直，不替你决定怎么裁。全部在你的电脑上计算。")}</p>`,
 heal:()=>`<h2>${t("去污点")}</h2><p>${t("适合传感器灰尘、小杂物、细电线。软件会在附近找一块干净、相似的地方搬过来，再把亮度和颜色对齐，只用照片里本来就有的内容。")}</p><p>${t("「内容填充」用来去掉大一点的东西（草地上的路人、海边的垃圾桶）：用很多小块按四周的纹理重新拼出来，和 Photoshop 早年的「内容识别填充」是同一种方法，不是 AI 生成。草地、天空、水面、树叶效果好；楼、栏杆、台阶这类直线接不上。")}</p>
  <p>${t("大面积的人和物体盖不干净：那需要凭空编出背后的画面，我们不做。")}</p>
  <p>${t("Q 打开或关闭 · [ ] 大小 · V 看清污点 · 按住空格拖动照片 · Delete 删除选中的一处")}</p>`,
 mask:()=>`<h2>${t("蒙版：只调一部分")}</h2><p>${t("先选一块地方，再拖滑块，只有选中的地方会变。红色表示选中，拖滑块时会自动隐藏，按 O 再显示。")}</p>
  <p>${t("<b>加入、减去、相交</b>：一个蒙版可以由几部分拼成。例如「天空」减去「画笔」涂过的塔尖；「天空」和「线性渐变」相交，就只压暗天空的上半部分。")}</p>
  <p>${t("<b>几个蒙版</b>从上到下依次生效，重叠的地方效果会叠加。同步到其他照片时，天空、主体这类选区会重新识别。")}</p>
  <p>${t("M 打开或关闭 · O 显示选区 · Shift+O 换选区颜色 · [ ] 画笔大小 · X 涂抹 / 擦除 · 按住 Alt 临时擦除 · 按住空格拖动照片 · Delete 删除这部分")}</p><p class="mut small">${t("蒙版只在同调里和导出的照片上生效，不会写进给 Lightroom 用的 XMP。")}</p>`,
 editkeys:()=>`<h2>${t("调整页快捷键")}</h2><h3>${t("通用")}</h3><p>${t("← → 上一张 / 下一张 · 空格 选中 / 取消 · 1–5 打星，0 清除 · Esc 回到选片 · ? 这个列表")}</p><h3>${t("看照片")}</h3><p>${t("按住 \\ 看原片 · Y 左右对比 · J 过曝提示 · F 对焦峰值 · Z 适应 / 100% · + / - 缩放 · 滚轮缩放，按住拖动照片")}</p><h3>${t("编辑")}</h3><p>${t("Ctrl+Z 撤销 · Ctrl+Shift+Z 或 Ctrl+Y 重做 · Ctrl+H 历史记录 · Ctrl+Shift+C 复制调整 · Ctrl+Shift+V 粘贴调整 · Ctrl+[ / Ctrl+] 向左 / 向右转 90° · 双击滑块名字或按 Delete 复位 · F2 给调色版本改名")}</p><h3>${t("工具")}</h3><p>${t("R 裁剪 · M 蒙版 · Q 去污点 · 再按一次或按 Esc 回到调色")}</p><h3>${t("蒙版")}</h3><p>${KEYFOOT.mask()}</p><h3>${t("去污点")}</h3><p>${KEYFOOT.heal()}</p><h3>${t("裁剪与拉直")}</h3><p>${KEYFOOT.crop()}</p>`,
 outsharp:()=>`<h2>${t("输出锐化")}</h2><p>${t("照片缩小以后会显得有点软，导出时补一点锐化可以抵消。")}</p><p>${t("<b>屏幕</b>：发网上、在手机电脑上看。<b>打印</b>：纸张会吃掉细节，所以锐化更多一些，屏幕上看会稍微偏硬，这是正常的。")}</p><p>${t("调整页里的「锐化」是修图本身的一部分，这里的是针对输出用途额外加的，两者可以同时用。")}</p>`,
 origcopy:()=>`<h2>${t("复制原片")}</h2><p>${t("把这些照片的原始文件（RAW，或相机直出的 JPG）复制一份到导出文件夹，方便之后用 Lightroom、Capture One、Photoshop 等软件重新修。")}</p><p>${t("原片旁边如果已经有 .xmp（别的软件的修图记录），会一起复制。复制完会核对文件大小；原来的文件不会被移动或修改。")}</p><p>${t("同时导出成片和原片时，会分成「成片」「原片」两个文件夹。")}</p>`,
 wb:()=>`<h2>${t("白平衡吸管")}</h2><p>${t("点「白平衡吸管」，再点照片里<b>本来应该是白色或灰色</b>的地方（白墙、灰色路面、云），色温和色调会自动调到让那里变成中性。")}</p><p>${t("点到有颜色的东西上会整张偏色；不满意可以撤销（Ctrl+Z）或者再点一处。")}</p>`,
 curve:()=>`<h2>${t("曲线")}</h2><p>${t("横轴是原来的亮度（左暗右亮），纵轴是调整后的亮度。曲线往上拱，那一段变亮；往下压，变暗。")}</p><p>${t("常用：轻微的 S 形（暗部往下、亮部往上）加对比；把左下角的点往上提，暗部发灰、有胶片感。")}</p><p>${t("红 / 绿 / 蓝 曲线分别调一个颜色通道，可以用来做偏色效果。背景是当前照片的直方图。")}</p>`,
 hsl:()=>`<h2>${t("分色调整（HSL）")}</h2><p>${t("单独调某一种颜色：比如只让天空的蓝更深、只让树叶的绿更柔和，其他颜色不动。")}</p><p>${t("先在上面选「色相 / 饱和度 / 明度」，再拖对应颜色的滑块。色相是把这种颜色往相邻颜色推（比如绿往黄推）。")}</p>`,
 grade:()=>`<h2>${t("三区着色")}</h2><p>${t("给阴影、中间调、高光分别加一点颜色。常见的用法：阴影偏青蓝、高光偏橙，就是电影里常见的冷暖对比。")}</p><p>${t("色相选颜色，浓度决定加多少；「平衡」决定阴影和高光的分界偏向哪边。")}</p>`});
function pagesNav(cur){return segS('pnav',[['cull',t("选片")],['edit',t("调整")],['export',t("导出")]],cur,t("步骤"),'goPage')}
async function goPage(k){if(PAGE==='edit'&&!(await edLeave()))return;
 if(k==='cull'){render();return}
 if(k==='export'){expPage();return}
 const its=lookList();const id=(E&&P.items.some(i=>i.id===E.id))?E.id:(P.selected[0]||(its[0]&&its[0].id));
 if(id)lookOpen(id);else modal(`<p>${t("这个项目里还没有照片。")}</p>`)}
async function goHome(){if(PAGE==='edit'&&!(await edLeave()))return;home()}
const ICON={
 tone:'<svg viewBox="0 0 24 24"><path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/></svg>',
 crop:'<svg viewBox="0 0 24 24"><path d="M6 2v16h16M2 6h16v16"/></svg>',
 heal:'<svg viewBox="0 0 24 24"><circle cx="9" cy="14" r="5"/><circle cx="17.5" cy="6.5" r="3.5" stroke-dasharray="2.2 1.5"/><path d="M12.8 10.6l2-1.8"/></svg>',
 mask:'<svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="1"/><circle cx="12" cy="12" r="4.5" stroke-dasharray="2.4 1.6"/></svg>',
 hold:'<svg viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="14" rx="1"/><rect x="3" y="5" width="9" height="14" fill="currentColor" opacity=".45" stroke="none"/><path d="M12 5v14"/></svg>',
 cmp:'<svg viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="14" rx="1"/><rect x="7.5" y="9" width="9" height="6"/></svg>',
 ai:'<svg viewBox="0 0 24 24"><path d="M6 2v16h16M2 6h16v16"/><path d="M15 1.5l1.1 2.4 2.4 1.1-2.4 1.1L15 8.5l-1.1-2.4L11.5 5l2.4-1.1z" fill="currentColor" stroke="none"/></svg>',
 undo:'<svg viewBox="0 0 24 24"><path d="M9 14L4 9l5-5"/><path d="M4 9h10a6 6 0 0 1 0 12h-3"/></svg>'};
function lookList(){return P.items.filter(i=>visible(i)||(E&&i.id===E.id))}
async function lookOpen(id,rebuild){
 if(PAGE==='edit'&&E){if(E.id===id&&!rebuild)return;if(E.id!==id&&!(await edLeave()))return}
 if(!window.STY)window.STY=await api('/api/styles');
 const e=(P.edits||{})[id]||P.version_default||{};const was=(PAGE==='edit'&&E)?E:null;
 E={id,style:e.style||'本色',s:e.strength??1,t:JSON.parse(JSON.stringify(e.tweak||{})),crop:e.crop?Object.assign({},e.crop):null,
  d:JSON.parse(JSON.stringify(e.heal||[])),ds:'',dust:false,hmsg:'',m:JSON.parse(JSON.stringify(e.masks||[])),mk:'',mp:'',mt:'',mj:'',madd:'',mdraw:'',ov:true,mc:{},
  said:[],unk:[],hist:[],redo:[],dirty:false,tool:was&&LOCAL_TOOLS.includes(was.tool)?was.tool:'tone',cmp:was?was.cmp:'single',sx:was?was.sx:.5,ratio:'orig',hint:[]};
 E.hist=[snap()];
 if(PAGE!=='edit'||rebuild){PAGE='edit';edFrame()}route('edit/'+P.id+'/'+id);
 E.wbPoint=[.5,.5];setWbCursor();edPanel();edStrip();Z.W=0;edLoad(true);firstTime('look');
 api('/api/style_hint?id='+id).then(h=>{if(E&&E.id===id&&Array.isArray(h)){E.hint=h;if(E.tool==='tone')edPanel()}});
 api('/api/denoise_hint?id='+id).then(h=>{if(E&&E.id===id&&h&&h.value){E.dn=h;if(E.tool==='tone')edPanel()}})}
function dnHint(){const h=E.tool==='tone'&&E.dn;if(!h||Math.abs((OPS().denoise||0)-h.value)<.005)return '';
 return `<p class="small mut">${t("ISO {iso} 的照片，你通常降噪 {v}%（{n} 张）。",{iso:h.iso,v:Math.round(h.value*100),n:h.n})} <a href="#" onclick="setT('denoise',${h.value});return false">${t("用这个值")}</a></p>`}
const cropHandles=()=>[["nw",t("左上角")],["n",t("上边")],["ne",t("右上角")],["e",t("右边")],["se",t("右下角")],["s",t("下边")],["sw",t("左下角")],["w",t("左边")]];
function edFrame(){
 put($('#app'),`<div class="ed"><header><button onclick="goHome()">${t("← 项目")}</button><h1>${esc(P.name)}</h1>${pagesNav('edit')}${verTabs()}<span class="q" title="${t("快捷键")}" ${action(t("调整页快捷键"))} onclick="event.stopPropagation();helpM('editkeys')">⌨</span>${themeBar()}${languageButton()}</header>
 <div class="edmain"><div class="left">
  <div class="stage" id="stage" role="group" tabindex="0" aria-label="${t("照片预览，方向键移动，加号和减号缩放")}"><div class="view" id="view"><img id="eimg" alt="${t("调整后的照片")}" draggable="false"><canvas id="clip" aria-hidden="true"></canvas><canvas id="peak" aria-hidden="true"></canvas><img id="oimg" alt="${t("原片")}" draggable="false"><div id="mov"></div><canvas id="mcan"></canvas><svg id="msvg"></svg><div id="cbox" class="cbox" role="group" tabindex="0" aria-label="${t("裁剪框，方向键移动")}" style="display:none">${cropHandles().map(([h,n])=>`<b data-h="${h}" role="group" tabindex="0" aria-label="${t("裁剪框{n}，方向键调整",{n})}"></b>`).join('')}</div></div>
   <div class="split" id="split" role="slider" tabindex="0" aria-label="${t("原片在左侧的比例")}" aria-valuemin="2" aria-valuemax="98" aria-valuenow="50"><span>${t("原片")}</span><span>${t("调整后")}</span></div><div class="olabel">${t("原片（相机直出）")}</div><div id="mcur"></div><div class="busy" id="busy"></div><span id="wbmark" hidden aria-hidden="true"></span></div><span class="sr-only" id="edstatus" role="status"></span>
  <div class="sbar"><button onclick="zoomFit()" title="${t("整张放进窗口（Z 键切换）")}">${t("适应")}</button><button onclick="zoom100()" title="${t("按实际像素看细节（Z 键切换）")}">100%</button><span class="zp" id="zp"></span>
   <span class="grow"></span><span id="ename" class="mut"></span><button id="esel" onclick="edSel()" title="${t("选中 / 取消（空格）")}"></button><span class="grow"></span>
   <button class="ico" title="${t("撤销（Ctrl+Z）")}" aria-label="${t("撤销")}" onclick="undo()">${ICON.undo}</button><button class="ico" title="${t("历史记录（Ctrl+H）")}" aria-label="${t("历史记录")}" onclick="histOpen()">◷</button>
   <button class="ico" id="bcmp" title="${t("对比视图：左边原片、右边调整后，拖中间的线（Y）")}" aria-label="${t("左右对比")}" onclick="cmpToggle()">${ICON.cmp}</button>
   <button class="ico" id="bhold" title="${t("按住看原片（相机直出），松开回到调整后；也可以按住 \\ 键")}" aria-label="${t("按住看原片")}" onpointerdown="hold(true)" onpointerup="hold(false)" onpointercancel="hold(false)" onpointerleave="hold(false)" onblur="hold(false)">${ICON.hold}</button></div>
  <div class="fs" id="fs" role="group" aria-label="${t("胶片条：点一张换过去，也可以按 ← →")}"></div></div>
  <aside class="side"><div class="histo"><canvas id="hist" width="300" height="84" aria-label="${t("直方图")}" title="${t("点一下或按 J：在照片上标出过曝（红）和死黑（蓝）的地方")}" style="cursor:pointer" onclick="clipToggle()"></canvas><div class="ex" id="hex"></div></div><div id="panel"></div></aside>
  <nav class="rail" aria-label="${t("工具")}"><button id="r_tone" title="${t("调色")}" aria-label="${t("调色")}" onclick="setTool('tone')">${ICON.tone}</button><button id="r_heal" title="${t("去污点（Q）")}" aria-label="${t("去污点")}" onclick="setTool('heal')">${ICON.heal}</button><button id="r_mask" title="${t("蒙版：只调一部分（M）")}" aria-label="${t("蒙版")}" onclick="setTool('mask')">${ICON.mask}</button><button id="r_crop" title="${t("裁剪与拉直（R）")}" aria-label="${t("裁剪与拉直")}" onclick="setTool('crop')">${ICON.crop}</button></nav></div></div>`,pageFocus);
 const st=$('#stage');
 st.addEventListener('wheel',e=>{e.preventDefault();const r=st.getBoundingClientRect();zoomAt(Math.exp(-e.deltaY*.0015),e.clientX-r.left,e.clientY-r.top)},{passive:false});
 st.addEventListener('pointerdown',panStart);
 st.addEventListener('pointermove',maskCursor);st.addEventListener('pointerleave',()=>$('#mcur').style.display='none');
 st.addEventListener('dblclick',e=>{if(E.tool==='crop'||E.tool==='heal'||E.tool==='mask'&&curP())return;const r=st.getBoundingClientRect();Z.fit?zoom100(e.clientX-r.left,e.clientY-r.top):zoomFit()});
 $('#split').addEventListener('pointerdown',splitDrag);
 $('#cbox').addEventListener('pointerdown',e=>cropDrag(e,e.target.dataset.h||'move'))}
// ---- 缩放、拖动 ----
function applyZ(){const v=$('#view');if(!v)return;v.style.width=Z.W+'px';v.style.height=Z.H+'px';
 v.style.transform=`translate(${Z.x}px,${Z.y}px) scale(${Z.s})`;v.style.setProperty('--inv',1/Z.s);
 const zp=$('#zp');if(zp)zp.textContent=Z.W&&Z.nat?Math.round(Z.s*Z.W/Z.nat*100)+'%':'';splitPos()}
function fitS(){const r=$('#stage').getBoundingClientRect();return Math.max(.01,Math.min((r.width-32)/Z.W,(r.height-32)/Z.H))}
function zoomFit(){if(!Z.W)return;const r=$('#stage').getBoundingClientRect();Z.s=fitS();Z.x=(r.width-Z.W*Z.s)/2;Z.y=(r.height-Z.H*Z.s)/2;Z.fit=true;applyZ()}
function zoomAt(f,mx,my){if(!Z.W)return;const lo=fitS()*.5,hi=Math.max(fitS()*1.5,4*Math.max(3200,Z.hi?Z.nat:0)/Math.max(Z.W,Z.H));
 const s=Math.max(lo,Math.min(hi,Z.s*f));Z.x=mx-(mx-Z.x)*s/Z.s;Z.y=my-(my-Z.y)*s/Z.s;Z.s=s;Z.fit=false;applyZ();clearTimeout(Z.t);Z.t=setTimeout(maybeHi,250)}
// 找噪点最容易看出来的地方：偏暗（不是死黑）、平滑（没有纹理，噪点不会被细节盖住）的一大块
function noiseSpot(){const im=$('#eimg');if(!im||!im.naturalWidth)return null;const S=192,k=S/Math.max(im.naturalWidth,im.naturalHeight),w=Math.max(8,Math.round(im.naturalWidth*k)),h=Math.max(8,Math.round(im.naturalHeight*k));
 const c=document.createElement('canvas');c.width=w;c.height=h;const g=c.getContext('2d',{willReadFrequently:true});g.drawImage(im,0,0,w,h);const d=g.getImageData(0,0,w,h).data,L=new Float32Array(w*h);
 for(let i=0;i<w*h;i++)L[i]=(.2126*d[i*4]+.7152*d[i*4+1]+.0722*d[i*4+2])/255;
 const B=12;let best=null;
 for(let by=0;by+B<=h;by+=B/2)for(let bx=0;bx+B<=w;bx+=B/2){let m=0,e=0;
  for(let y=by;y<by+B;y++)for(let x=bx;x<bx+B;x++){const v=L[y*w+x];m+=v;if(x>bx)e+=Math.abs(v-L[y*w+x-1]);if(y>by)e+=Math.abs(v-L[(y-1)*w+x])}
  m/=B*B;e/=2*B*(B-1);
  // 太暗（死黑里噪点被压没了）、太亮（噪点本来就少）都不好；越平滑越好
  const dark=m<.03||m>.6?0:Math.exp(-(((m-.18)/.15)**2)),sc=dark*Math.exp(-e/.012);
  if(!best||sc>best.sc)best={sc,x:(bx+B/2)/w,y:(by+B/2)/h}}
 return best&&best.sc>.05?best:null}
function noiseLook(){const p=noiseSpot();if(!p){toast(t("这张照片里没有适合看噪点的平滑暗部，放大到 100% 自己看看。"));return zoom100()}
 const r=$('#stage').getBoundingClientRect(),go=()=>{Z.x=r.width/2-p.x*Z.W*Z.s;Z.y=r.height/2-p.y*Z.H*Z.s;applyZ()};
 const f=()=>{zoomAt((Z.nat/Z.W)/Z.s,r.width/2,r.height/2);go()};if(Z.hi)f();else{f();loadHi(f)}}
function zoom100(mx,my){if(!Z.W)return;const r=$('#stage').getBoundingClientRect();if(mx===undefined){mx=r.width/2;my=r.height/2}
 const go=()=>zoomAt((Z.nat/Z.W)/Z.s,mx,my);if(Z.hi)go();else{go();loadHi(go)}}
function maybeHi(){if(E&&Z.W&&!Z.hi&&Z.s*Z.W>Z.nat*1.1)loadHi()}
function loadHi(cb){if(Z.hi||Z.hiBusy||!E)return;Z.hiBusy=true;const id=E.id,key=snap()+E.tool,u=edURL(true),im=new Image();$('#busy').classList.add('on');
 im.onload=()=>{Z.hiBusy=false;$('#busy').classList.remove('on');if(!E||E.id!==id||snap()+E.tool!==key||!$('#eimg'))return;
  Z.hi=true;Z.nat=im.naturalWidth;$('#eimg').src=u;$('#oimg').src=origURL(true);applyZ();cb&&cb()};
 im.onerror=()=>{Z.hiBusy=false;$('#busy').classList.remove('on')};im.src=u}
function panStart(e){if(e.button!==0||e.target.closest('#cbox')||e.target.closest('#split'))return;
 if(E.tool==='mask'&&maskDown(e)||E.tool==='heal'&&healDown(e))return;
 if(E.pick&&E.tool!=='crop'){e.preventDefault();return wbAt(e)}
 if(TAT&&E.tool==='tone'&&tatDown(e))return;
 const st=$('#stage');st.classList.add('drag');const x0=e.clientX-Z.x,y0=e.clientY-Z.y;
 const mv=ev=>{Z.x=ev.clientX-x0;Z.y=ev.clientY-y0;Z.fit=false;applyZ()};
 const up=()=>{st.classList.remove('drag');removeEventListener('pointermove',mv);removeEventListener('pointerup',up);maybeHi()};
 addEventListener('pointermove',mv);addEventListener('pointerup',up)}
addEventListener('resize',()=>{if(PAGE==='edit'&&Z.fit)zoomFit();else if(PAGE==='edit')applyZ()});
// ---- 出图 ----
function geoQ(){return E.tool!=='crop'&&E.crop?'&c='+enc(JSON.stringify(E.crop)):''}
function edURL(hi){return `/look/${E.id}?style=${enc(E.style)}&s=${E.s}${rv(E.id)}`+(Object.keys(E.t).length?'&t='+enc(JSON.stringify(E.t)):'')+((E.m.length||E.d.length)&&E.mt?'&m='+E.mt:'')+(E.tool==='heal'&&E.dust&&!hi?'&v=dust':'')+(E.smv&&!hi?'&v=sharp':'')+geoQ()+`&w=${hi?'full':1400}`}
function origURL(hi){return `/orig/${E.id}?w=${hi?'full':1400}`+geoQ()}
const LD={busy:0,pend:0};
function edLoad(refit){if(!E)return;if(LD.busy){LD.pend=Math.max(LD.pend,refit?2:1);return}
 LD.busy=1;$('#busy')&&$('#busy').classList.add('on');
 if((E.m.length||E.d.length)&&draftOf(E)!==E.mj)maskSync().then(()=>edFetch(refit));else edFetch(refit)}
function edFetch(refit){if(!E||!$('#eimg')){LD.busy=0;return}const id=E.id,u=edURL(false),im=new Image();
 const next=()=>{LD.busy=0;$('#busy')&&$('#busy').classList.remove('on');if(LD.pend){const r=LD.pend===2;LD.pend=0;edLoad(r)}};
 im.onload=()=>{const ei=$('#eimg');
  if(E&&E.id===id&&ei){$('#edmiss')?.remove();for(const x of [ei,$('#oimg')])if(x)x.style.visibility='';
   if(refit||!Z.W||Math.abs(im.naturalWidth/im.naturalHeight-Z.W/Z.H)>.01){Z.W=im.naturalWidth;Z.H=im.naturalHeight;
    for(const x of [ei,$('#oimg')]){x.style.width=Z.W+'px';x.style.height=Z.H+'px'}$('#oimg').src=origURL(false);zoomFit()}
   ei.src=u;Z.nat=im.naturalWidth;Z.hi=false;hist(im);clipDraw(im);peakDraw(im);cropDraw();applyZ();maskAfter();styleSheet();clearTimeout(Z.t);Z.t=setTimeout(maybeHi,600)}
  next()};
 im.onerror=async()=>{if(E)E.mj='';next();if(!E||E.id!==id)return;
  let r={};try{r=await (await fetch(u)).json()}catch{}
  if(E&&E.id===id&&r.missing)edMissing(r.error)};im.src=u}
async function relink(){const id=PAGE==='edit'&&E&&E.id,pid=P.id,r=await api('/api/relink',{project:pid});
 if(r.error)return toast(r.error);
 toast(r.fixed?t("找回了 {n} 张",{n:r.fixed})+(r.still?t("，还有 {n} 张没找到",{n:r.still}):''):t("别的盘符下也没有找到。插上硬盘后再试，或者照片被挪到了别的文件夹。"));
 if(r.fixed){await openP(pid);if(id)lookOpen(id)}else if(PAGE==='cull'){P=await api('/api/project?id='+pid);render()}}
// 原片读不到：画面清空、说清楚，别让上一张的画面留着（会以为在调这一张）
function edMissing(msg){const st=$('#stage');if(!st)return;for(const x of [$('#eimg'),$('#oimg')])if(x){x.removeAttribute('src');x.style.visibility='hidden'}
 let m=$('#edmiss');if(!m){m=document.createElement('div');m.id='edmiss';m.setAttribute('role','status');st.appendChild(m)}
 m.innerHTML=`<p>${esc(msg)}</p><p><button onclick="relink()" title="${t("移动硬盘每次插上的盘符可能不一样（上次 I:，这次 J:）。在别的盘符下找同样路径、同样大小的文件，找到就改回来。")}">${t("硬盘换了盘符？自动找回")}</button></p>`;
 const p=$('#panel');if(p){p.style.removeProperty('--sheet');p.dataset.sheet=''}
 const hc=$('#hist');if(hc&&hc.getContext)hc.getContext('2d').clearRect(0,0,hc.width,hc.height)}
// 缩略图读不到（原片不在、也没有缓存）：换成占位图，不显示破图标
const MISS_IMG='data:image/svg+xml,'+encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 3 2"><rect width="3" height="2" fill="#555"/><text x="1.5" y="1.32" font-size="1" text-anchor="middle" fill="#bbb" font-family="sans-serif">?</text></svg>');
document.addEventListener('error',e=>{const im=e.target;if(im.tagName==='IMG'&&/\/thumb\//.test(im.src)&&!im.dataset.miss){im.dataset.miss=1;im.src=MISS_IMG;im.title=t("原片找不到了（移动硬盘没插上，或者文件被移走了）")}},true);
// 风格按钮上的小图：大图出来以后再取，换照片、改裁剪、增减风格时更新
function styleSheet(){const p=$('#panel');if(!p||!E||!window.STY)return;
 const id=E.id,u=`/styles/${id}?n=${STY.length}-${enc(STY[STY.length-1].name)}${rv(id)}`+(E.crop?'&c='+enc(JSON.stringify(E.crop)):'');
 if(p.dataset.sheet===u)return;
 if(p.dataset.shot!==''+id)p.style.removeProperty('--sheet');
 p.dataset.sheet=u;p.dataset.shot=id;
 const im=new Image();im.onload=()=>{if(p.dataset.sheet===u)p.style.setProperty('--sheet',`url("${u}")`)};im.onerror=()=>{if(p.dataset.sheet===u)p.dataset.sheet=''};im.src=u}
// 过曝 / 死黑提示（J）：任一通道到顶标红，三个通道都到底标蓝。用 1400 像素的预览算，放大时同样适用
let CLIP=localStorage.getItem('clip_warn')==='1';
// 对焦峰值（F）：把画面里最锐利的边缘标成绿色，看景深落在哪、鸟眼是不是实的。
// 阈值一半看这张自己最锐的地方，一半是固定下限：整张都糊时几乎不出绿点
let PEAK=false;
function peakToggle(){PEAK=!PEAK;const im=$('#eimg');if(im&&im.complete)peakDraw(im);toast(PEAK?t("最清晰的地方标成绿色（再按 F 关掉）"):t("已关闭对焦峰值"))}
function peakDraw(im){const c=$('#peak');if(!c)return;c.style.display=PEAK&&E&&E.tool!=='crop'&&im.naturalWidth?'block':'none';if(c.style.display==='none')return;
 const k=Math.min(1,1600/im.naturalWidth),w=Math.max(3,Math.round(im.naturalWidth*k)),h=Math.max(3,Math.round(im.naturalHeight*k));
 c.width=w;c.height=h;const g=c.getContext('2d');g.drawImage(im,0,0,w,h);const d=g.getImageData(0,0,w,h),p=d.data,Y=new Float32Array(w*h),M=new Float32Array(w*h),H=new Uint32Array(1500);
 for(let i=0,j=0;j<Y.length;i+=4,j++)Y[j]=.299*p[i]+.587*p[i+1]+.114*p[i+2];
 for(let y=1;y<h-1;y++)for(let x=1;x<w-1;x++){const o=y*w+x,a=Y[o-w-1],b=Y[o-w],cc=Y[o-w+1],dd=Y[o-1],f=Y[o+1],gg=Y[o+w-1],hh=Y[o+w],ii=Y[o+w+1];
  const gx=cc+2*f+ii-a-2*dd-gg,gy=gg+2*hh+ii-a-2*b-cc,m=Math.sqrt(gx*gx+gy*gy);M[o]=m;H[Math.min(1499,m|0)]++}
 let n=0,top=1499;const want=M.length*.006;while(top>0&&n<want)n+=H[top--];const T=Math.max(110,.6*top);
 for(let j=0,i=0;j<M.length;j++,i+=4){if(M[j]>T){p[i]=60;p[i+1]=255;p[i+2]=90;p[i+3]=255}else p[i+3]=0}
 g.putImageData(d,0,0)}
function clipToggle(){CLIP=!CLIP;localStorage.setItem('clip_warn',CLIP?'1':'0');const im=$('#eimg');if(im&&im.complete)clipDraw(im);toast(CLIP?t("过曝标红，死黑标蓝（再按 J 关掉）"):t("已关闭过曝提示"))}
function clipDraw(im){const c=$('#clip');if(!c)return;c.style.display=CLIP&&E&&E.tool!=='crop'?'block':'none';if(c.style.display==='none')return;
 const k=Math.min(1,1600/im.naturalWidth),w=Math.max(1,Math.round(im.naturalWidth*k)),h=Math.max(1,Math.round(im.naturalHeight*k));
 c.width=w;c.height=h;const g=c.getContext('2d');g.drawImage(im,0,0,w,h);const d=g.getImageData(0,0,w,h),p=d.data;let hi=0,lo=0;
 for(let i=0;i<p.length;i+=4){const r=p[i],gg=p[i+1],b=p[i+2];
  if(r>=253||gg>=253||b>=253){p[i]=255;p[i+1]=40;p[i+2]=40;p[i+3]=255;hi++}
  else if(r<=2&&gg<=2&&b<=2){p[i]=40;p[i+1]=110;p[i+2]=255;p[i+3]=255;lo++}
  else p[i+3]=0}
 g.putImageData(d,0,0);const n=w*h;c.title=t("过曝 {a}%，死黑 {b}%",{a:(hi/n*100).toFixed(1),b:(lo/n*100).toFixed(1)})}
function hist(im){const c=$('#hist');if(!c)return;const w=160,h=Math.max(1,Math.round(160*im.naturalHeight/im.naturalWidth));
 const o=document.createElement('canvas');o.width=w;o.height=h;const g=o.getContext('2d');g.drawImage(im,0,0,w,h);
 const d=g.getImageData(0,0,w,h).data,B=[0,1,2,3].map(()=>new Array(64).fill(0));
 for(let i=0;i<d.length;i+=4){B[0][d[i]>>2]++;B[1][d[i+1]>>2]++;B[2][d[i+2]>>2]++;B[3][(d[i]*.2126+d[i+1]*.7152+d[i+2]*.0722)>>2]++}
 window.HB=B;curveDraw();
 const mx=Math.max(1,...B.slice(0,3).flatMap(b=>b.slice(1,63)))*1.1,x=c.getContext('2d'),W=c.width,H=c.height;
 x.globalCompositeOperation='source-over';x.fillStyle='#111';x.fillRect(0,0,W,H);x.globalCompositeOperation='lighter';
 ['rgba(235,70,70,.8)','rgba(70,200,90,.8)','rgba(80,130,240,.8)'].forEach((col,k)=>{x.fillStyle=col;x.beginPath();x.moveTo(0,H);
  B[k].forEach((v,i)=>x.lineTo(i*W/63,H-Math.min(1,v/mx)*(H-4)));x.lineTo(W,H);x.closePath();x.fill()});
 x.globalCompositeOperation='source-over'}
// ---- 面板 ----
// 镜头校正做没做：每张问一次，记在这里（edBar 很常调用）
// ---- 画面分析模型（选片的核心）：不在安装包里，第一次问一次，点了才下载；下载后给已导入的项目补上推荐 ----
function visionBody(v){return `<h2>${t("自动选片需要画面分析模型")}</h2>
 <p>${t("分组、推荐、学你的选片口味，都要先「看懂」画面。这个模型约 {mb} MB，只下载一次，不放在安装包里。",{mb:v.mb})}</p>
 <p class="mut small">${t("模型是谷歌开源的 SigLIP（Apache-2.0），从同调的 GitHub 发布页下载；只在你点下载时联网。下载后照片仍然只在你的电脑上分析。没有它也能导入、手动选片和调色。")}</p>
 ${v.waiting?`<p class="mut small">${t("下载后会顺便分析已经导入的 {n} 张照片，补上推荐（你已经选上的照片保留）。",{n:v.photos})}</p>`:''}
 <p><button class="primary" onclick="visionStart()">${t("下载（约 {mb} MB）",{mb:v.mb})}</button> <button onclick="closeM()">${t("以后再说")}</button></p>`}
async function visionAsk(){if(localStorage.getItem('vision_asked'))return;const v=await api('/api/vision');if(v.ready||dialog)return;
 localStorage.setItem('vision_asked','1');showM(visionBody(v))}
async function visionOpen(){const v=await api('/api/vision');if(v.ready)return visionStart();showM(visionBody(v))}
async function visionStart(){const r=await api('/api/vision/start',{});if(r.error)return toast(r.error);
 if(!dialog)showM('');
 const st=await aiWatch(r.job,s=>s.stage_label||t("正在准备…"));closeM();
 if(st.status==='cancelled')return toast(t("已取消。下次可以在选片页接着做。"));
 if(st.status!=='done')return toast(st.error||t("没有成功，请稍后再试。"));
 toast(st.projects?t("模型已就绪，已为 {n} 个项目补上推荐。",{n:st.projects}):t("模型已就绪，以后导入的照片会自动推荐。"));
 if(PAGE==='cull'&&P){P=await api('/api/project?id='+encodeURIComponent(P.id));render()}else if(PAGE==='home')home()}
// ---- AI 降噪：像 Camera Raw 一样单独开一个窗口；算的时候锁住其他操作，显示进度、剩余时间，可以取消 ----
const AIS={};let AILOCK=false,AIJOB=null;
function aiRow(){if(!E)return '';const id=E.id,s=AIS[id];
 if(s===undefined){AIS[id]=null;api('/api/aidn?id='+id).then(r=>{AIS[id]=r||{};if(E&&E.id===id&&E.tool==='tone')edPanel()});return ''}
 if(!s||!s.raw)return '';
 if(!s.supported)return `<p class="mut small">${t("这台相机的 RAW 排列特殊（例如富士 X-Trans），AI 降噪暂不支持，请用上面的降噪。")}</p>`;
 const v=OPS().ai_denoise||0;
 return (s.done&&v?slRow(['ai_denoise',t("AI 降噪"),0,100,1,.01]):'')
  +`<p><button onclick="aiOpen()" title="${t("在 RAW 原始数据上用 AI 去噪，效果接近 Photoshop 的 AI 降噪")}">${s.done&&v?t("AI 降噪设置…"):t("AI 降噪…")}</button></p>`}
function aiBody(s,k){const sec=s.gpu?t("大约 5 秒"):t("大约 30 秒（这台电脑没有可用的显卡加速）");
 return `<h2>${t("AI 降噪")}</h2>
 <p>${t("在 RAW 原始数据上用 AI 模型去掉噪点，再交给「本色」显影。高感光度、夜景效果最明显，细节保留得比普通降噪好很多。")}</p>
 ${s.model?`<div class="sl"><label>${t("强度")}</label><output id="o_ai">${k}%</output><input id="aik" type="range" min="1" max="100" value="${k}" aria-label="${t("AI 降噪强度")}" oninput="$('#o_ai').textContent=this.value+'%'"></div>
  <p class="mut small">${t("推荐 70%：和 Photoshop 默认效果最接近。算好以后还能在右边面板里随时改强度，不用重算。")}</p>
  <p class="mut small">${s.done?t("这张已经算过，点确定直接生效。"):t("每张照片算一次，{sec}。算的时候其他操作会暂停。",{sec})}</p>
  <p><button class="primary" onclick="aiRun()">${s.done?t("确定"):t("开始降噪")}</button> <button onclick="closeM()">${t("取消")}</button>${s.done&&OPS().ai_denoise?` <button onclick="aiOff()">${t("关掉 AI 降噪")}</button>`:''}</p>`
 :`<p class="mut small">${t("第一次用需要下载 AI 模型（约 {mb} MB，只下载一次，不会放进安装包）。模型来自 darktable 开源项目（Okeinla，GPL-3.0），只在你点下载时联网。",{mb:s.mb||104})}</p>
  <p><button class="primary" onclick="aiDownload()">${t("下载模型（约 {mb} MB）",{mb:s.mb||104})}</button> <button onclick="closeM()">${t("以后再说")}</button></p>`}`}
async function aiOpen(){if(!E)return;const id=E.id,s=await api('/api/aidn?id='+id);AIS[id]=s;
 if(!s.supported)return toast(t("AI 降噪只支持 RAW 照片。"));
 showM(aiBody(s,Math.round((OPS().ai_denoise||.7)*100)),'#aik')}
function aiProgress(title,st){if(typeof title==='function')title=title(st);const pct=st.total?Math.round(st.done/st.total*100):0;
 const left=st.eta!=null?t("还剩约 {s} 秒",{s:Math.max(1,Math.round(st.eta))}):t("正在估计剩余时间…");
 renderM(`<div style="min-width:min(360px,80vw)"><h2>${title}</h2><progress max="100" value="${pct}" style="width:100%"></progress><p class="mut small">${pct}% · ${left}</p><p><button onclick="aiCancel()">${t("取消")}</button></p></div>`,'.mut + p button');
 $('#mb .mx').hidden=true}
async function aiWatch(job,title){AIJOB=job;AILOCK=true;aiProgress(title,{done:0,total:1});
 try{for(;;){await new Promise(r=>setTimeout(r,400));const st=await api('/api/import/status?job='+job);
  if(st.status==='running'){aiProgress(title,st);continue}
  return st}}finally{AILOCK=false;AIJOB=null}}
async function aiDownload(){const r=await api('/api/aidn/download',{});if(r.error)return toast(r.error);
 const st=await aiWatch(r.job,t("正在下载 AI 降噪模型"));
 if(st.status!=='done'){closeM();return toast(st.status==='cancelled'?t("已取消下载。"):(st.error||t("模型没有下载成功，请检查网络后再试。")))}
 toast(t("模型已下载。"));closeM();aiOpen()}
async function aiRun(){const id=E.id,k=+$('#aik').value/100;
 if(!AIS[id]||!AIS[id].done){const r=await api('/api/aidn/run',{id});if(r.error)return toast(r.error);
  const st=await aiWatch(r.job,t("正在 AI 降噪"));
  if(st.status!=='done'){closeM();return toast(st.status==='cancelled'?t("已取消，照片没有改动。"):(st.error||t("AI 降噪没有成功。")))}
  AIS[id]={...AIS[id],done:true}}
 closeM();if(!E||E.id!==id)return;
 OPS().ai_denoise=k;commit();edPanel();changed();toast(t("AI 降噪已应用，放大到 100% 看效果。"));setTimeout(noiseLook,600)}
function aiOff(){delete OPS().ai_denoise;commit();closeM();edPanel();changed()}
function aiCancel(){if(AIJOB)api('/api/aidn/cancel',{job:AIJOB})}
const LENS={};
function lensTag(id){const v=LENS[id];
 if(v===undefined){LENS[id]=null;api('/api/lens?id='+id).then(r=>{LENS[id]=(r&&r.state)||'';if(PAGE==='edit'&&E&&E.id===id)edBar()});return ''}
 const m={ok:[t("✓ 镜头校正"),t("畸变、暗角、色差已按这支镜头自己的参数校正")],
  none:[t("未做镜头校正"),t("这张 RAW 里读不到镜头的校正参数（不是尼康 Z 相机拍的，或者是手动 / 转接镜头），畸变和暗角保持原样")],
  camera:[t("相机已校正镜头"),t("JPG 在相机里已经做过镜头校正，这里不再重复做")],
  db:[t("✓ 镜头校正（Lensfun）"),t("畸变、暗角、色差已按 Lensfun 开源镜头库里这支镜头的数据校正（数据许可 CC BY-SA 3.0）")],
  nodb:[t("未做镜头校正"),t("这张 RAW 里没有镜头自带的校正参数。可以下载 Lensfun 开源镜头库（约 0.5 MB，只下载一次），支持佳能、索尼、富士、适马、腾龙等一千多支镜头")]}[v];
 if(!m)return '';
 const dl=v==='nodb'?` <button class="lensdl" onclick="lensDownload(this)" title="${t("从 Lensfun 官方地址下载镜头库，约 0.5 MB；只在你点这里时联网")}">${t("下载镜头库")}</button>`:'';
 return `<span class="lens ${v}" title="${m[1]}">${m[0]}${dl}</span>`}
async function lensDownload(b){b.disabled=true;b.textContent=t("正在下载…");
 const r=await api('/api/lensdb/download',{});
 if(!r||!r.ok){b.disabled=false;b.textContent=t("下载镜头库");toast((r&&r.error)||t("镜头库没有下载成功，请检查网络后再试。"));return}
 for(const k in LENS)delete LENS[k];
 toast(t("镜头库已下载，共 {n} 支镜头。认得出的镜头会自动校正。",{n:r.lenses}));
 if(PAGE==='edit'&&E){edBar();edLoad(true)}}
function edBar(){const it=P.items.find(i=>i.id===E.id),its=lookList(),k=its.findIndex(i=>i.id===E.id);
 $('#ename').textContent=`${it.name} · ${k+1} / ${its.length}`+(it.stars?' · '+starText(it.stars):'');const on=P.selected.includes(E.id);
 $('#eimg').alt=it.name+t("（调整后）");$('#oimg').alt=it.name+t("（原片）");
 const b=$('#esel');b.setAttribute('aria-pressed',on);b.textContent=on?t("✓ 已选"):t("选中");b.classList.toggle('primary',on);
 $('#hex').innerHTML=esc(it.exif).split(' ').map(s=>`<span>${s}</span>`).join('')+lensTag(E.id);
 $('#bcmp').classList.toggle('on',E.cmp==='split');$('#bcmp').setAttribute('aria-pressed',E.cmp==='split');
 ['tone','heal','mask','crop'].forEach(t=>{const b=$('#r_'+t);b.classList.toggle('on',E.tool===t);b.setAttribute('aria-pressed',E.tool===t)});
 const st=$('#stage');st.classList.toggle('cmp',E.cmp==='split'&&E.tool!=='crop');st.classList.toggle('cropping',E.tool==='crop')}
async function edSel(){const p=P,on=!p.selected.includes(E.id),r=await api('/api/toggle',{project:p.id,id:E.id,on});
 if(P!==p)return;
 if(r.error)return modal('<p>'+esc(r.error)+'</p>');
 p.selected=r.selected;if(PAGE!=='edit')return;
 edBar();edStrip();if(E.tool==='tone')edPanel()}
function edStrip(){const its=lookList();put($('#fs'),its.map(i=>`<img loading="lazy" src="/thumb/${i.id}?s=200" title="${esc(i.name)}" alt="${esc(i.name)}" ${action(t("查看照片：{name}{m}",{name:i.name,m:P.selected.includes(i.id)? t("，已选"):""}))} aria-current="${i.id===E.id}" data-focus="strip-${i.id}" class="${i.id===E.id?'cur':''} ${P.selected.includes(i.id)?'sel':''}" onclick="lookOpen(${i.id})">`).join(''),()=>$('#fs .cur'));
 const c=$('#fs .cur');c&&c.scrollIntoView({block:'nearest',inline:'center'})}
async function lookStep(d){const its=lookList(),i=its.findIndex(it=>it.id===E.id),next=its[i+d];if(!next)return;
 const fromStrip=$('#fs').contains(document.activeElement);await lookOpen(next.id);
 if(fromStrip&&$('#fs')?.contains(document.activeElement))focusEl($('#fs .cur'))}
const SATG='linear-gradient(90deg,#888,#e84c4c,#e8c23a,#4cc96b,#4c8de8)';
const HUEG='linear-gradient(90deg,#e84c4c,#e8c23a,#4cc96b,#4cc9c9,#4c6de8,#b04ce8,#e84c4c)';
// [路径, 名字, 最小, 最大, 步长, 显示值 × sc = 存的值, 轨道颜色]
const SL=()=>[['明暗',[['exposure',t("曝光"),-2,2,.05,1],['contrast',t("对比度"),-100,100,1,.01],['highlights',t("高光"),-100,100,1,.01],['shadows',t("阴影"),-100,100,1,.01],['whites',t("白色"),-100,100,1,.02],['blacks',t("黑色"),-100,100,1,.02]]],
 ['白平衡与色彩',[['temp',t("色温"),-100,100,1,.02,'linear-gradient(90deg,#3d6bd8,#bbb,#e8c23a)'],['tint',t("色调"),-100,100,1,.02,'linear-gradient(90deg,#3cae4a,#bbb,#c94fc9)'],['vibrance',t("自然饱和度"),-100,100,1,.01,SATG],['saturation',t("饱和度"),-100,100,1,.01,SATG]]],
 ['质感',[['texture',t("纹理"),-100,100,1,.01],['clarity',t("清晰度"),-100,100,1,.01],['dehaze',t("去除薄雾"),-100,100,1,.01],...(EXP()?[['skyglow',t("去光污染（星空，实验）"),0,100,1,.01]]:[])]],
 ['锐化与降噪',[['sharpen',t("锐化"),0,100,1,.01],['sharpen_mask',t("锐化蒙版"),0,100,1,.01],['denoise',t("降噪"),0,100,1,.01],['denoise_color',t("颜色噪点"),0,100,1,.01],['defringe',t("去紫边"),0,100,1,.01],['defringe_green',t("去绿边"),0,100,1,.01]]],
 ['效果',[['vignette',t("暗角"),-100,100,1,.01],['grain',t("颗粒"),0,100,1,.01],['fade',t("褪色"),0,100,1,.002]]]];
const BANDS=()=>[['Red',t("红"),'#e84c4c'],['Orange',t("橙"),'#e8913a'],['Yellow',t("黄"),'#e8d23a'],['Green',t("绿"),'#4cc96b'],['Aqua',t("青"),'#4cc9c9'],['Blue',t("蓝"),'#4c6de8'],['Purple',t("紫"),'#9a4ce8'],['Magenta',t("品红"),'#e84cc0']];
const HSLM=()=>[[t("色相"),0,.3],[t("饱和度"),1,.01],[t("明度"),2,.01]];
const ZONES=()=>[['shadow',t("阴影"),210],['mid',t("中间调"),35],['high',t("高光"),45]];
const SHUT=JSON.parse(localStorage.getItem('shut')||'{"曲线":1,"分色":1,"三区着色":1,"锐化与降噪":1}');
// ---- 通用：按路径读写调整值（hsl.Red.1、grade.shadow.0 这样的路径） ----
function getP(p){const k=p.split('.');let o=OPS();for(const x of k){if(o==null)return undefined;o=o[x]}return o}
function setPv(p,v){const k=p.split('.');
 if(k.length===1){if(Math.abs(v)<1e-6)delete OPS()[k[0]];else OPS()[k[0]]=+(+v).toFixed(4);return}
 if(k[0]==='hsl'){const h=OPS().hsl=OPS().hsl||{},b=h[k[1]]=h[k[1]]||[0,0,0];b[+k[2]]=+(+v).toFixed(4);if(b.every(x=>!x))delete h[k[1]];if(!Object.keys(h).length)delete OPS().hsl;return}
 if(k[0]==='grade'){const g=OPS().grade=OPS().grade||{};
  if(k[1]==='balance'){if(Math.abs(v)<1e-6)delete g.balance;else g.balance=+(+v).toFixed(3)}
  else{const z=g[k[1]]=g[k[1]]||[ZONES().find(t=>t[0]===k[1])[2],0];z[+k[2]]=+(+v).toFixed(3);if(!z[1])delete g[k[1]]}
  if(!['shadow','mid','high'].some(z=>g[z]))delete OPS().grade}}
const fmt=(v,st)=>st<1?(v>0?'+':'')+(+v).toFixed(2):(v>0?'+':'')+Math.round(v);
const pid=p=>p.replace(/\./g,'_');
// 拖「锐化蒙版」时画面换成黑白：白的地方才锐化（Lightroom 要按住 Alt 才看得到）
function smv(on){if(!E||!!E.smv===!!on)return;E.smv=!!on;changed()}
addEventListener('pointerup',()=>smv(0));
function slRow([p,label,mn,mx,st,sc,tr],def){const raw=getP(p),v=(raw??def??0)/sc,on=raw!=null&&raw!==(def??0)&&raw!==0,sm=p==='sharpen_mask';
 return `<div class="sl ${on?'changed':''}" id="sl_${pid(p)}"><label title="${sm?t("0 是全都锐化；越大越只锐化明显的边缘，天空、墙面这类平滑的地方和上面的噪点不锐化。拖动时画面显示黑白：白的地方才锐化。双击复位"):t("双击复位")}" ondblclick="setT('${p}',${def??0})">${label}</label><output id="o_${pid(p)}">${fmt(v,st)}</output>
 <input type="range" id="r_${pid(p)}" aria-keyshortcuts="Delete" min="${mn}" max="${mx}" step="${st}" value="${v}" aria-label="${label}" ${tr?`style="--track:${tr}"`:''} ${sm?'onpointerdown="smv(1)" onkeydown="smv(1)" onkeyup="smv(0)" ':''}oninput="setT('${p}',this.value*${sc},1,${st},${sc})" onchange="commit()" ondblclick="setT('${p}',${def??0})"></div>`}
function setT(p,v,live,st,sc){setPv(p,+v);
 if(st!==undefined){const o=$('#o_'+pid(p));if(o)o.textContent=fmt(+v/sc,st);const el=$('#sl_'+pid(p));if(el)el.classList.toggle('changed',!!+v)}
 if(!live){commit();edPanel()}else if(E.tool==='mask'&&E.ov){E.ov=false;maskOverlay()}changed()}
function sec(key,title,body,extra=''){return `<section class="${SHUT[key]?'shut':''}"><h3 onclick="toggleSection(this,'${key}')"><span ${action(title)} data-focus="section-${key}" aria-expanded="${!SHUT[key]}"><span class="car" aria-hidden="true">▼</span>${title}</span>${extra}</h3><div class="body">${body}</div></section>`}
function toggleSection(heading,key){
 SHUT[key]=!SHUT[key];localStorage.setItem('shut',JSON.stringify(SHUT));
 heading.parentNode.classList.toggle('shut');
 heading.firstElementChild.setAttribute('aria-expanded',!SHUT[key]);
 if(!SHUT[key]&&key==='曲线')curveDraw()}
// 每个工具面板底部写着这个工具能用的快捷键；点 ⌨ 看完整列表
const KEYFOOT={tone:()=>t("Y 左右对比 · 按住 \\ 看原片 · J 过曝 · F 对焦峰值 · Z 100% · Ctrl+Z 撤销"),mask:()=>t("[ ] 笔刷大小 · X 涂抹 / 擦除 · 按住 Alt 临时擦除 · 按住空格拖动照片 · O 显示选区 · Shift+O 换显示方式 · Delete 删掉选中的部分 · 右键蒙版名字有更多操作 · Esc 或 M 退出"),heal:()=>t("[ ] 圆圈大小 · V 看清灰尘 · Delete 删掉选中的污点 · 按住空格拖动照片 · Esc 或 Q 退出"),crop:()=>t("Enter 或 R 完成 · Esc 取消 · 方向键移动裁剪框，加 Shift 更细")};
function keyFoot(){const f=KEYFOOT[E.tool]||KEYFOOT.tone;return `<section class="keyfoot"><p class="small mut"><button class="q" title="${t("所有快捷键（?）")}" aria-label="${t("所有快捷键（?）")}" onclick="modal(HELP.editkeys())">⌨</button> ${esc(f())}</p></section>`}
function edPanel(){const p=$('#panel');if(!p)return;const ci=$('#eimg');if(ci&&ci.complete&&ci.naturalWidth)clipDraw(ci);edBar();put(p,(E.tool==='crop'?cropPanel():E.tool==='mask'?maskPanel():E.tool==='heal'?healPanel():tonePanel())+keyFoot(),()=>$('#r_'+E.tool));cropDraw();maskHandles();if(E.tool!=='crop')curveDraw()}
const rows=t=>SL().find(s=>s[0]===t)[1].map(r=>slRow(r)).join('');
const helpLabels=()=>({look:t("本色和风格"),wb:t("白平衡吸管"),curve:t("曲线"),hsl:t("分色调整"),grade:t("三区着色"),sync:t("同步到已选"),outsharp:t("输出锐化"),origcopy:t("复制原片")});
const QH=h=>` <span class="q" ${action(helpLabels()[h]+t("说明"))} onclick="event.stopPropagation();helpM('${h}')">?</span>`;
let HSLMODE=0,CCH='curve';
function tonePanel(){const note=(STY.find(s=>s.name===E.style)||{}).note||'';const others=P.selected.filter(i=>i!==E.id).length;
 return sec('风格',t("风格"),`<div class="styles">${STY.map((s,i)=>`<button class="sty ${s.name===E.style?'on':''}" title="${esc(styleNote(s.note))}" ${pressed(s.name===E.style)} onclick="setStyle(${esc(JSON.stringify(s.name))})"><i class="th" style="background-size:100% ${STY.length*100}%;background-position:0 ${i/Math.max(1,STY.length-1)*100}%"></i>${esc(styleName(s.name))}</button>`).join('')}</div>
  ${E.style!=='本色'?`<div class="sl" style="margin-top:8px"><label>${t("强度")}</label><output id="o_str">${Math.round(E.s*100)}%</output><input type="range" min="0" max="150" value="${Math.round(E.s*100)}" aria-label="${t("风格强度")}" oninput="E.s=this.value/100;$('#o_str').textContent=this.value+'%';changed()" onchange="commit()"></div>`:''}
  <p class="mut small">${esc(styleNote(note))}</p>
  ${E.hint&&E.hint.length?`<p class="mut small">${t("类似的画面你常用：{n}",{n:E.hint.slice(0,2).map(h=>`<a href="#" onclick="E.style=${esc(JSON.stringify(h.style))};E.s=${h.strength.toFixed(2)};commit();edPanel();changed();return false">${t("{style}（{m}%）",{style:esc(styleName(h.style)),m:Math.round(h.share*100)})}</a>`).join(t("、"))})}</p>`:''}
  <p><button onclick="recOpen()">${t("推荐风格")}</button> <button onclick="ownOpen()" ${E.style==='本色'&&!Object.keys(E.t).length?'disabled':''} title="${t("把现在的风格、强度和滑块存成一个新风格")}">${t("存成我的风格")}</button>${(STY.find(s=>s.name===E.style)||{}).mine?` <button onclick="ownDel()">${t("删除这个风格")}</button>`:''}</p>`,QH('look'))
 +sec('一句话',t("一句话微调"),`<input id="ltw" aria-label="${t("一句话微调")}" placeholder="${t("例如：再暖一点、天空更蓝、别那么灰")}" onkeydown="if(event.key==='Enter')lookTweak()"><p><button onclick="lookTweak()">${t("试试")}</button></p>
  ${E.said.length||E.unk.length?`<p class="mut small">${E.said.length?t("已调整：")+esc(E.said.map(tweakText).join(t("、"))):''}${E.unk.length?t("　没听懂：{n}（可以换个说法，比如「更亮」「更冷」）",{n:esc(E.unk.join(t("、")))}):''}</p>`:''}<p class="mut small">${t("听懂的话会直接改下面的滑块。")}</p>`)
 +toneSections()
 +sec('效果',t("效果"),rows('效果'))
 +sec('同步',t("同步"),`<p><button class="full" onclick="lookSync()" ${others?'':'disabled'} title="${t("把这张的风格、强度和所有滑块同步到其他已选照片（裁剪不同步）")}">${t("同步到已选的 {others} 张",{others})}</button></p>
  <p><button onclick="clipOpen()" title="Ctrl+Shift+C">${t("复制调整")}</button> <button onclick="clipPaste()" title="Ctrl+Shift+V">${t("粘贴")}</button></p>
  <p><label class="mut small" title="${t("实验功能：按每张照片自己的亮度和颜色重新计算调整量")}"><input type="checkbox" id="lad"> ${t("按每张适配（实验）")}</label></p>${E.m.length?`<p><label class="mut small" title="${t("天空、主体等会在每张照片上重新识别；画笔和渐变按同样的位置复制")}"><input type="checkbox" id="lmk" checked> ${t("连同蒙版（{n} 个）",{n:E.m.length})}</label></p>`:''}${E.d.length?`<p><label class="mut small" title="${t("污点位置一样，干净的来源在每张照片上重新找")}"><input type="checkbox" id="lhl"> ${t("连同去污点（{n} 处）",{n:E.d.length})}</label></p>`:''}`,QH('sync'))
 +`<section><button class="full" onclick="edReset()">${t("复位这张（回到这组的默认）")}</button></section>`}
function toneSections(){return sec('明暗',t("明暗"),rows('明暗'))
 +sec('白平衡与色彩',t("白平衡与色彩"),(E.tool==='mask'?'':`<p><button id="wbp" class="${E.pick?'primary':''}" onclick="wbPick(event.detail===0)" title="${t("点一下这个按钮，再点照片里本该是白色或灰色的地方")}">${E.pick?t("在照片上点一处白色或灰色…"):t("白平衡吸管")}</button></p>`)+rows('白平衡与色彩'),QH('wb'))
 +sec('曲线',t("曲线"),`<div class="seg" style="margin-bottom:6px">${[['curve',t("亮度")],['curve_r',t("红")],['curve_g',t("绿")],['curve_b',t("蓝")]].map(([k,label])=>`<button class="${CCH===k?'on':''}" ${pressed(CCH===k)} aria-label="${t("{label}曲线",{label})}" onclick="CCH='${k}';edPanel()">${label}${OPS()[k]?' ·':''}</button>`).join('')}</div>
  <canvas id="crv" width="300" height="300" style="width:100%;aspect-ratio:1;background:#111;border-radius:4px;touch-action:none;cursor:crosshair" role="group" tabindex="0" aria-label="${t("曲线，方向键移动控制点，向上翻页和向下翻页切换点，回车加点，删除键删点")}"></canvas>
  <p class="small mut" style="display:flex;justify-content:space-between"><span>${t("点一下加点，拖动调整，双击删点")}</span><a href="#" onclick="delete OPS()[CCH];commit();edPanel();changed();return false">${t("复位")}</a></p>`,QH('curve'))
 +sec('分色',t("分色调整（HSL）"),`<div class="seg" style="margin-bottom:6px">${HSLM().map(([t],i)=>`<button class="${HSLMODE===i?'on':''}" ${pressed(HSLMODE===i)} onclick="HSLMODE=${i};edPanel()">${t}</button>`).join('')}<button class="${TAT?'on':''}" ${pressed(TAT)} title="${t("在照片上按住要调的颜色，上下拖动（Esc 结束）")}" onclick="tatToggle()">${t("在照片上拖")}</button></div>
  ${BANDS().map(([b,n,c])=>slRow([`hsl.${b}.${HSLMODE}`,n,-100,100,1,HSLM()[HSLMODE][2],HSLMODE===0?`linear-gradient(90deg,${c}88,${c},${c}88)`:HSLMODE===1?`linear-gradient(90deg,#888,${c})`:`linear-gradient(90deg,#222,${c},#eee)`])).join('')}`,QH('hsl'))
 +sec('三区着色',t("三区着色"),ZONES().map(([z,n,h])=>`<p class="small" style="margin:6px 0 0"><b>${n}</b></p>`+slRow([`grade.${z}.0`,t("色相"),0,360,1,1,HUEG],h)+slRow([`grade.${z}.1`,t("浓度"),0,100,1,.01])).join('')
  +slRow(['grade.balance',t("平衡（偏阴影 ↔ 偏高光）"),-100,100,1,.01]),QH('grade'))
 +sec('质感',t("质感"),rows('质感'))
 +sec('锐化与降噪',t("锐化与降噪"),rows('锐化与降噪')+dnHint()+aiRow()+`<p class="mut small">${t("噪点多少由照片自己测出来，没有噪点的照片几乎不变。放大到 100% 看效果更准。")}</p><p><button onclick="noiseLook()" title="${t("自动找照片里噪点最容易看出来的地方（偏暗、平滑的地方，比如夜空、阴影里的墙），放大到 100% 放在中间。按 Z 回到适应窗口。")}">${t("放大到 100% 看噪点")}</button></p>`)}
// 一句话的轻提示：几秒后自己消失，读屏软件也会念出来
function toast(msg){let el=$('#toast');if(!el){el=document.createElement('div');el.id='toast';el.setAttribute('role','status');document.body.appendChild(el)}
 el.textContent=msg;el.classList.add('on');clearTimeout(el.tm);el.tm=setTimeout(()=>el.classList.remove('on'),2600)}
// ---- 复制 / 粘贴调整（像 Lightroom：可以只挑几项） ----
const CLIPK={light:['exposure','contrast','highlights','shadows','whites','blacks'],detail:['texture','clarity','dehaze','sharpen','sharpen_mask','denoise','denoise_color','ai_denoise','defringe','defringe_green'],effects:['vignette','grain','fade','skyglow']};
const clipGroups=()=>[['style',t("风格和强度")],['light',t("明暗")],['color',t("颜色（白平衡、饱和度、曲线、HSL、三区着色）")],['detail',t("质感、锐化与降噪")],['effects',t("效果")],['masks',t("蒙版")],['heal',t("去污点")],['crop',t("裁剪与拉直")]];
const CLIPDEF={style:1,light:1,color:1,detail:1,effects:1,masks:1,heal:0,crop:0};
function clipGroup(k){for(const g in CLIPK)if(CLIPK[g].includes(k))return g;return 'color'}
function clipCount(){const c={style:E.style!=='本色'||E.s!==1,masks:E.m.length,heal:E.d.length,crop:!!E.crop};for(const k in E.t){c[clipGroup(k)]=1}return c}
function clipOpen(){if(!E)return;const has=clipCount(),pick=JSON.parse(localStorage.getItem('clipPick')||'null')||CLIPDEF;
 showM(`<h2>${t("复制调整")}</h2><p class="mut small">${t("勾选要复制的部分，然后在别的照片上按 Ctrl+Shift+V 粘贴。没调过的部分是灰的。")}</p>
  ${clipGroups().map(([k,n])=>`<p><label class="${has[k]?'':'mut'}"><input type="checkbox" data-clip="${k}" ${pick[k]?'checked':''}> ${n}</label></p>`).join('')}
  <p><button class="primary" onclick="clipCopy()">${t("复制")}</button> <button onclick="closeM()">${t("取消")}</button></p>`)}
function clipCopy(){const pick={};document.querySelectorAll('[data-clip]').forEach(x=>pick[x.dataset.clip]=x.checked);localStorage.setItem('clipPick',JSON.stringify(pick));
 const c={pick,t:{}};if(pick.style){c.style=E.style;c.s=E.s}
 for(const k in E.t)if(pick[clipGroup(k)])c.t[k]=E.t[k];
 if(pick.masks)c.m=E.m;if(pick.heal)c.d=E.d.map(({dx,dy,...s})=>s);if(pick.crop)c.crop=E.crop;
 localStorage.setItem('clip',JSON.stringify(c));closeM();toast(t("已复制。到别的照片上按 Ctrl+Shift+V 粘贴。"))}
function clipPaste(){const c=JSON.parse(localStorage.getItem('clip')||'null');if(!E)return;if(!c)return toast(t("还没有复制调整：先在调好的照片上按 Ctrl+Shift+C。"));
 const geo=JSON.stringify(E.crop||null);
 if(c.pick.style){E.style=c.style;E.s=c.s}
 for(const k of Object.keys(E.t))if(c.pick[clipGroup(k)])delete E.t[k];
 Object.assign(E.t,JSON.parse(JSON.stringify(c.t)));
 if(c.pick.masks){E.m=JSON.parse(JSON.stringify(c.m||[]));E.mk='';E.mp='';E.mj=''}
 if(c.pick.heal){E.d=JSON.parse(JSON.stringify(c.d||[]));E.ds=''}
 if(c.pick.crop)E.crop=c.crop?Object.assign({},c.crop):null;
 commit();edPanel();changed();if(JSON.stringify(E.crop||null)!==geo)edLoad(true);
 toast(t("已粘贴，Ctrl+Z 可以撤销。"))}
// ---- 白平衡吸管 ----
function editCurrent(){const p=P,e=E,version=p.active_version;return ()=>PAGE==='edit'&&P===p&&E===e&&P.active_version===version}
function wbPick(keyboard){
 E.pick=!E.pick;setWbCursor();edPanel();
 if(E.pick&&keyboard){focusEl($('#stage'));announceWb()}}
function setWbCursor(){
 const st=$('#stage');
 st.style.cursor=E.pick?'crosshair':'';
 st.setAttribute('aria-label',E.pick?t("白平衡取样，方向键移动取样点，回车确认"):t("照片预览，方向键移动，加号和减号缩放"));
 $('#wbmark').hidden=!E.pick}
function announceWb(){const [x,y]=E.wbPoint;const mark=$('#wbmark');
 mark.style.left=Z.x+x*Z.W*Z.s+'px';mark.style.top=Z.y+y*Z.H*Z.s+'px';
 $('#edstatus').textContent=t("取样位置，横向 {n}%，纵向 {m}%",{n:Math.round(x*100),m:Math.round(y*100)})}
function wbAt(e){return wbSample(npt(e))}
// ---- 分色：在照片上按住要调的颜色上下拖（和 Lightroom 的「目标调整」一样） ----
// 按下的地方是什么颜色，就按分色的权重（每段色相 ±45° 线性过渡）同时动相关的几段；往上拖加，往下拖减
let TAT=false;
const HCEN={Red:0,Orange:30,Yellow:60,Green:120,Aqua:180,Blue:225,Purple:270,Magenta:315};
function tatToggle(on){TAT=on??!TAT;$('#stage')?.classList.toggle('picking',TAT);edPanel();if(TAT)toast(t("在照片上按住要调的颜色，上下拖动（Esc 结束）"))}
function tatHue(p){const im=$('#eimg');if(!im||!im.naturalWidth)return null;const c=tatHue.c||(tatHue.c=document.createElement('canvas'));c.width=c.height=5;
 const g=c.getContext('2d',{willReadFrequently:true}),x=Math.round(p.x*im.naturalWidth),y=Math.round(p.y*im.naturalHeight);g.drawImage(im,x-2,y-2,5,5,0,0,5,5);
 const d=g.getImageData(0,0,5,5).data;let r=0,gr=0,b=0;for(let i=0;i<d.length;i+=4){r+=d[i];gr+=d[i+1];b+=d[i+2]}r/=6375;gr/=6375;b/=6375;
 const mx=Math.max(r,gr,b),mn=Math.min(r,gr,b);if(mx-mn<.04)return {grey:true};
 const h=mx===r?((gr-b)/(mx-mn)+6)%6:mx===gr?(b-r)/(mx-mn)+2:(r-gr)/(mx-mn)+4;return {h:h*60}}
function tatWeights(h){const w={};let s=0;for(const [b,c] of Object.entries(HCEN)){const v=Math.max(0,1-Math.abs((h-c+540)%360-180)/45);if(v>0){w[b]=v;s+=v}}for(const b in w)w[b]/=s;return w}
function tatDown(e){const p=npt(e);if(p.x<0||p.y<0||p.x>1||p.y>1)return false;e.preventDefault();const c=tatHue(p);if(!c)return true;
 if(c.grey){toast(t("这里几乎没有颜色，分色调不动它。换个有颜色的地方。"));return true}
 const w=tatWeights(c.h),sc=HSLM()[HSLMODE][2],start={},y0=e.clientY;for(const b in w)start[b]=getP(`hsl.${b}.${HSLMODE}`)||0;
 toast(HSLM()[HSLMODE][0]+'：'+Object.entries(w).sort((a,b)=>b[1]-a[1]).map(([b,v])=>`${BANDS().find(x=>x[0]===b)[1]} ${Math.round(v*100)}%`).join(' · '));
 drag(ev=>{const du=(y0-ev.clientY)*100/150;for(const b in w)setPv(`hsl.${b}.${HSLMODE}`,Math.max(-100,Math.min(100,start[b]/sc+du*w[b]))*sc);changed()},()=>{commit();edPanel()});return true}
async function wbSample(p){E.pick=false;setWbCursor();if(p.x<0||p.y<0||p.x>1||p.y>1){edPanel();return}
 const current=editCurrent(),r=await api(`/api/wb?id=${E.id}&style=${enc(E.style)}&s=${E.s}`+geoQ()+`&x=${p.x}&y=${p.y}`);
 if(!current())return;
 if(r.error){edPanel();return modal(`<p>${esc(r.error)}</p>`)}
 setPv('temp',r.temp);setPv('tint',r.tint);commit();edPanel();changed()}
// ---- 曲线 ----
function curvePts(){return (OPS()[CCH]||[[0,0],[1,1]]).map(p=>p.slice())}
function curveFn(pts){const P2=pts.slice().sort((a,b)=>a[0]-b[0]),xs=P2.map(p=>p[0]),ys=P2.map(p=>p[1]),n=xs.length;
 const h=[],d=[];for(let i=0;i<n-1;i++){h.push(xs[i+1]-xs[i]||1e-6);d.push((ys[i+1]-ys[i])/(h[i]))}
 const m=new Array(n);m[0]=d[0];m[n-1]=d[n-2];for(let i=1;i<n-1;i++)m[i]=d[i-1]*d[i]<=0?0:3*(h[i-1]+h[i])/((2*h[i]+h[i-1])/d[i-1]+(h[i]+2*h[i-1])/d[i]);
 return t=>{if(t<=xs[0])return ys[0];if(t>=xs[n-1])return ys[n-1];let k=0;while(k<n-2&&t>xs[k+1])k++;const s=(t-xs[k])/h[k];
  return Math.min(1,Math.max(0,(2*s**3-3*s**2+1)*ys[k]+(s**3-2*s**2+s)*h[k]*m[k]+(-2*s**3+3*s**2)*ys[k+1]+(s**3-s**2)*h[k]*m[k+1]))}}
function curveDraw(){const c=$('#crv');if(!c||!c.offsetWidth)return;const x=c.getContext('2d'),W=c.width,H=c.height,pts=curvePts(),f=curveFn(pts);
 x.clearRect(0,0,W,H);x.fillStyle='#111';x.fillRect(0,0,W,H);
 if(window.HB){const B=HB[{curve:3,curve_r:0,curve_g:1,curve_b:2}[CCH]],mx=Math.max(1,...B.slice(1,63))*1.1;x.fillStyle='#ffffff22';x.beginPath();x.moveTo(0,H);B.forEach((v,i)=>x.lineTo(i*W/63,H-Math.min(1,v/mx)*H));x.lineTo(W,H);x.fill()}
 x.strokeStyle='#ffffff22';x.lineWidth=1;for(let i=1;i<4;i++){x.beginPath();x.moveTo(i*W/4,0);x.lineTo(i*W/4,H);x.moveTo(0,i*H/4);x.lineTo(W,i*H/4);x.stroke()}
 x.beginPath();x.moveTo(0,H);x.lineTo(W,0);x.stroke();
 x.strokeStyle={curve:'#eee',curve_r:'#f06060',curve_g:'#60d080',curve_b:'#6090f0'}[CCH];x.lineWidth=2;x.beginPath();
 for(let i=0;i<=W;i+=2){const y=f(i/W);i?x.lineTo(i,H-y*H):x.moveTo(i,H-y*H)}x.stroke();
 x.fillStyle='#fff';for(const [a,b] of pts){x.beginPath();x.arc(a*W,H-b*H,5,0,7);x.fill()}
 if(c.matches(':focus-visible')){
  const [a,b]=pts[Math.min(E.curvePoint||0,pts.length-1)];
  x.strokeStyle=getComputedStyle(c).getPropertyValue('--accent').trim();x.lineWidth=2;
  x.beginPath();x.arc(a*W,H-b*H,8,0,7);x.stroke()}
 if(!c.dataset.on){
  c.dataset.on=1;c.addEventListener('pointerdown',curveDown);c.addEventListener('dblclick',curveDbl);
  c.addEventListener('focus',curveDraw);c.addEventListener('blur',()=>requestAnimationFrame(curveDraw))}}
function cxy(e){const r=$('#crv').getBoundingClientRect();return [Math.min(1,Math.max(0,(e.clientX-r.left)/r.width)),Math.min(1,Math.max(0,1-(e.clientY-r.top)/r.height))]}
function curveSet(pts){const id=pts.length===2&&pts.every(([a,b])=>Math.abs(a-b)<1e-3);if(id)delete OPS()[CCH];else OPS()[CCH]=pts.map(([a,b])=>[+a.toFixed(4),+b.toFixed(4)]);curveDraw();changed()}
function curveDown(e){e.preventDefault();const [px,py]=cxy(e);let pts=curvePts().sort((a,b)=>a[0]-b[0]);
 let k=pts.findIndex(([a,b])=>Math.hypot(a-px,b-py)<.04);
 if(k<0){if(pts.length>=12)return;const f=curveFn(pts);pts.push([px,f(px)]);pts.sort((a,b)=>a[0]-b[0]);k=pts.findIndex(p=>p[0]===px)}
 const mv=ev=>{curveMove(pts,k,...cxy(ev));curveSet(pts)};
 const up=()=>{removeEventListener('pointermove',mv);removeEventListener('pointerup',up);commit();edPanel()};
 addEventListener('pointermove',mv);addEventListener('pointerup',up);curveSet(pts)}
function curveDbl(e){const [px,py]=cxy(e);const pts=curvePts().sort((a,b)=>a[0]-b[0]);const k=pts.findIndex(([a,b])=>Math.hypot(a-px,b-py)<.05);
 if(k>0&&k<pts.length-1){pts.splice(k,1);curveSet(pts);commit();edPanel()}}
function curveMove(pts,i,x,y){
 const [oldX]=pts[i],lo=i>0?Math.min(oldX,pts[i-1][0]+.01):0,hi=i<pts.length-1?Math.max(oldX,pts[i+1][0]-.01):1;
 pts[i]=[i===0?0:i===pts.length-1?1:Math.min(hi,Math.max(lo,x)),Math.min(1,Math.max(0,y))]}
function curveKey(key,dx,dy,step){
 const pts=curvePts().sort((a,b)=>a[0]-b[0]);
 let i=Math.min(E.curvePoint||0,pts.length-1),change=false;
 if(key==='PageUp')i=Math.max(0,i-1);
 else if(key==='PageDown')i=Math.min(pts.length-1,i+1);
 else if(key==='Enter'){
  const left=Math.min(i,pts.length-2),x=(pts[left][0]+pts[left+1][0])/2;
  if(pts.length<12&&pts[left+1][0]-pts[left][0]>=.02){i=left+1;pts.splice(i,0,[x,curveFn(pts)(x)]);change=true}}
 else if(key==='Delete'){if(i>0&&i<pts.length-1){pts.splice(i,1);i--;change=true}}
 else if(dx||dy){curveMove(pts,i,pts[i][0]+dx*step,pts[i][1]-dy*step);change=true}
 else return false;
 E.curvePoint=i;
 if(change){curveSet(pts);commit()}else curveDraw();
 const [x,y]=pts[i];$('#edstatus').textContent=t("第 {n} 个控制点，共 {m} 个，输入 {k}%，输出 {extra}%",{n:i+1,m:pts.length,k:Math.round(x*100),extra:Math.round(y*100)});
 return true}
// ---- 推荐风格：看几张小样，挑一个，用在这张、这一组或已选的照片上 ----
let REC=null;
function ownOpen(){showM(`<h2>${t("存成我的风格")}</h2><p>${t("包含现在的风格、强度和所有滑块，不包含裁剪和蒙版。以后可以用在别的照片上，也可以在「档案」里生成分享码发给朋友。")}</p>
 <p>${inp('ownN',t("给它起个名字"))}</p><p id="ownM" role="alert" class="mut"></p><p><button class="primary" onclick="ownSave()">${t("保存")}</button> <button onclick="closeM()">${t("取消")}</button></p>`,'#ownN')}
async function ownSave(){const e=E,open=modalCurrent(),r=await api('/api/style/save',{name:$('#ownN').value,style:e.style,strength:e.s,tweak:e.t});
 if(r.error){if(open())$('#ownM').textContent=r.error;return}
 const list=await api('/api/styles');window.STY=list;if(!open()||E!==e)return;
 // 换成新风格后画面不变：原来的强度和滑块已经在它里面
 e.style=r.name;e.s=1;e.t={};commit();closeM();edPanel();changed()}
function ownDel(){const n=E.style;showM(`<h2>${t("删除「{name}」？",{name:esc(n)})}</h2><p>${t("它会从列表里消失。已经用了它的照片不受影响。")}</p><p><button class="primary" onclick="ownDelGo(${esc(JSON.stringify(n))})">${t("删除")}</button> <button onclick="closeM()">${t("取消")}</button></p>`)}
async function ownDelGo(n){const r=await api('/api/style/delete',{name:n});if(r.error)return modal(`<p>${esc(r.error)}</p>`);window.STY=await api('/api/styles');closeM();if(E&&PAGE==='edit')edPanel()}
async function recOpen(skip=[],ids){const back=dialogOpener(),edit=editCurrent();if(!skip.length&&(!(await edSave(false))||!edit()))return;
 const it=P.items.find(i=>i.id===E.id),group=it&&it.group!=null?P.items.filter(i=>i.group===it.group&&i.status!=='reject').map(i=>i.id):[E.id];
 if(!group.includes(E.id))group.push(E.id);ids=ids||group;
 showM(`<h2>${t("推荐风格")}</h2><p class="mut">${t("正在看这组照片…")}</p>`,null,back);const open=modalCurrent();
 let r;try{r=await api('/api/recommend',{project:P.id,ids,skip})}catch{r={error:t("没有连上软件，请重试。")}}
 if(!open()||!edit())return;if(r.error)return modal(`<p>${esc(r.error)}</p>`);
 REC={r,ids,group,skip,pick:null};recDraw()}
const recURL=p=>`/look/${E.id}?style=${enc(p.style)}&s=${p.strength}${rv(E.id)}`+geoQ()+'&w=520';
function recDraw(){const {r,group,skip}=REC,cur=[{style:'本色',strength:1,why:t("默认的自然效果")},...r.picks],sel=P.selected.length;
 renderM(`<h2>${t("推荐风格")}</h2><p class="mut small">${r.learned?t("按你过去给相似画面选的风格来推荐。"):t("还没学到你的口味，先给这种画面的常见搭配。你选得越多，推荐越像你。")}${r.mixed?t("这几张照片的光线差别比较大，建议分开选。"):''}</p>
  <div class="recs">${cur.map((p,i)=>`<button class="rec ${REC.pick===i?'on':''}" ${pressed(REC.pick===i)} data-focus="rec-${i}" onclick="REC.pick=${i};recDraw()"><img src="${esc(recURL(p))}" alt=""><b>${esc(styleName(p.style))}</b><span class="mut small">${esc(p.why)}</span></button>`).join('')}</div>
  <p class="row">${REC.pick==null?`<span class="mut">${t("点一张小样选中它")}</span>`:`<button class="primary" onclick="recApply([E.id])">${t("用在这张")}</button>${group.length>1?`<button onclick="recApply(REC.group)">${t("用在这一组（{n} 张）",{n:group.length})}</button>`:''}${sel>1?`<button onclick="recApply(P.selected)">${t("用在已选（{n} 张）",{n:sel})}</button>`:''}`}
  <span class="sp"></span>${r.more||skip.length?`<button onclick="recOpen(${r.more?`[...REC.skip,...REC.r.picks.map(p=>p.style)]`:'[]'},REC.ids)">${r.more?t("换一批"):t("回到第一批")}</button>`:''}<button onclick="closeM()">${t("取消")}</button></p>`,null)}
async function recSend(url,body){const p=P,version=p.active_version,id=E.id,open=modalCurrent(),edit=editCurrent();
 let r;try{r=await api(url,{project:p.id,version,...body})}catch{r={error:t("没有连上软件，请重试。")}}
 if(!open()||!edit())return null;if(r.error){modal(`<p>${esc(r.error)}</p>`);return null}
 const fresh=await api('/api/project?id='+encodeURIComponent(p.id));if(!open()||!edit())return null;
 if(!fresh.error)Object.assign(P,fresh);E.dirty=false;E.logPending=false;await lookOpen(id,true);return r}
async function recApply(ids){const p=REC.pick===0?{style:'本色',strength:1}:REC.r.picks[REC.pick-1];
 if(ids.length===1&&ids[0]===E.id){E.style=p.style;E.s=p.strength;commit();edPanel();changed();closeM();return}
 const r=await recSend('/api/recommend/apply',{ids,style:p.style,strength:p.strength});if(!r)return;REC.before=r.before;REC.logged=r.logged;
 showM(`<h2>${t("已用在 {n} 张照片上",{n:r.n})}</h2><p class="mut">${t("只换了风格，每张自己的滑块和裁剪都没动。")}</p><p class="row"><button onclick="recUndo()">${t("撤销")}</button><span class="sp"></span><button class="primary" onclick="closeM()">${t("好")}</button></p>`)}
async function recUndo(){if(await recSend('/api/recommend/restore',{before:REC.before,logged:REC.logged}))closeM()}
function setStyle(n){E.style=n;if(n!=='本色'&&!E.s)E.s=1;commit();edPanel();changed()}
// ---- 撤销、保存 ----
const snap=()=>JSON.stringify({style:E.style,s:E.s,t:E.t,crop:E.crop,m:E.m,d:E.d});
function changed(){E.dirty=true;clearTimeout(E.rt);E.rt=setTimeout(()=>edLoad(false),90);saveSoon()}
function commit(){const s=snap();if(E.hist[E.hist.length-1]!==s){E.hist.push(s);if(E.hist.length>80)E.hist.shift();E.redo=[]}}
// 历史记录：每一步写成一句话（「曝光 0.30」「蒙版」），点哪一步就回到哪一步；之后的步骤还能重做
function histLabel(a,b){if(!a)return t("打开时");const A=JSON.parse(a),B=JSON.parse(b),N={};SL().forEach(([,rs])=>rs.forEach(r=>N[r[0]]=[r[1],r[5]]));
 if(A.style!==B.style)return t("风格：{name}",{name:styleName(B.style)});if(A.s!==B.s)return t("风格浓度 {n}",{n:Math.round(B.s*100)});
 const ks=[...new Set([...Object.keys(A.t||{}),...Object.keys(B.t||{})])].filter(k=>JSON.stringify((A.t||{})[k])!==JSON.stringify((B.t||{})[k]));
 if(ks.length===1&&N[ks[0]]){const [n,sc]=N[ks[0]],v=(B.t||{})[ks[0]]||0;return `${n} ${ks[0]==='exposure'?v.toFixed(2):Math.round(v/sc)}`}
 if(ks.length===1&&ks[0]==='hsl')return t("分色调整（HSL）");if(ks.length===1&&ks[0]==='grade')return t("三区着色");if(ks.length===1&&ks[0].startsWith('curve'))return t("曲线");
 if(ks.length)return t("调整 {n} 项",{n:ks.length});
 if(JSON.stringify(A.crop)!==JSON.stringify(B.crop))return t("裁剪");if(JSON.stringify(A.m)!==JSON.stringify(B.m))return t("蒙版");if(JSON.stringify(A.d)!==JSON.stringify(B.d))return t("去污点");return t("一处调整")}
function histOpen(){if(!E)return;const L=E.hist.map((s,i)=>histLabel(E.hist[i-1],s)),R=[...E.redo].reverse().map((s,i,a)=>histLabel(i?a[i-1]:E.hist[E.hist.length-1],s)),cur=E.hist.length-1;
 modal(`<h3>${t("历史记录")}</h3><p class="small mut">${t("点一步回到那时候。回去之后再改，后面的步骤会清掉；不改的话还能重做回来。")}</p><ol class="histl">${[...L.map((l,i)=>`<li><button class="${i===cur?'on':''}" ${pressed(i===cur)} onclick="histGo(${i})">${esc(l)}</button></li>`),...R.map((l,i)=>`<li class="mut"><button onclick="histGo(${cur+1+i})">${esc(l)}</button></li>`)].join('')}</ol>`)}
function histGo(i){if(!E||E.tool==='crop')return;const all=[...E.hist,...[...E.redo].reverse()];if(i<0||i>=all.length)return;
 E.hist=all.slice(0,i+1);E.redo=all.slice(i+1).reverse();restore(E.hist[i]);closeM();toast(t("回到：{name}",{name:histLabel(E.hist[i-1],E.hist[i])}))}
function restore(s){const o=JSON.parse(s),geo=JSON.stringify(o.crop)!==JSON.stringify(E.crop);Object.assign(E,o);E.dirty=true;saveSoon();edPanel();edLoad(geo)}
function undo(){if(!E||E.tool==='crop'||E.hist.length<2)return;E.redo.push(E.hist.pop());restore(E.hist[E.hist.length-1])}
function redo(){if(!E||E.tool==='crop'||!E.redo.length)return;const s=E.redo.pop();E.hist.push(s);restore(s)}
function saveSoon(){const current=editCurrent();clearTimeout(E.sv);E.sv=setTimeout(()=>{if(current())edSave(false)},700)}
async function edSave(log){if(!E)return false;
 const p=P,e=E,id=e.id,version=p.active_version,current=editCurrent();clearTimeout(e.sv);
 // 同一张照片的自动保存和离开时保存按顺序写入。
 while(e.saving){if(!(await e.saving)||!current())return false}
 const state=snap(),{style,s,t:tweak,crop,m,d}=JSON.parse(state),ed={style,strength:s,tweak};if(crop)ed.crop=crop;if(m&&m.length)ed.masks=m;if(d&&d.length)ed.heal=d;
 e.saving=(async()=>{
  let msg='';
  try{
   const r=await request('/api/look/choose',{project:p.id,version,shot:id,...ed,crop:crop||null,log});
   if(!current())return false;
   if(r.status===409){
    msg=t("调色版本已变更，刷新项目失败");
    const fresh=await api('/api/project?id='+encodeURIComponent(p.id));if(!current())return false;
    if(!fresh.error){P=fresh;await lookOpen(id,true);modal(`<p>${t("调色版本已变更，已刷新项目。请确认当前版本后重新调整。")}</p>`);return false}
   }else{
    const data=await r.json();if(!current())return false;
    if(r.ok&&data.ok&&!data.error){
     p.edits[id]=ed;if(p.vedits&&p.vedits[version])p.vedits[version].edits[id]=ed;if(!p.edited.includes(id))p.edited.push(id);
     if(snap()===state){e.logPending=!log&&(e.dirty||e.logPending);e.dirty=false}
     return true;
    }
    msg=data.error||'';
   }
  }catch{}
  if(current()){e.dirty=true;modal(`<p>${t("保存失败。{n}你的调整还在，请重试。",{n:msg?esc(msg)+t("。"):''})}</p><button onclick="closeM();edSave(${log})">${t("重试保存")}</button>`)}
  return false;
 })();
 try{return await e.saving}finally{e.saving=null}}
async function edLeave(){if(!E)return true;if(E.tool==='crop')cropDone(true);
 return !(E.dirty||E.logPending)||(await edSave(true)&&!E.dirty)}
function edReset(){const d=P.version_default||{},g=!!E.crop;E.style=d.style||'本色';E.s=d.strength??1;E.t={};E.crop=null;E.m=[];E.mk='';E.mp='';E.d=[];E.ds='';E.said=[];E.unk=[];commit();edPanel();changed();if(g)edLoad(true)}
async function lookTweak(){const v=$('#ltw').value.trim();if(!v)return;const current=editCurrent(),r=await api('/api/tweak',{text:v,ops:E.t,shot:E.id});
 if(!current())return;
 if(r.error)return modal(`<p>${esc(r.error)}</p>`);
 E.t=r.ops;E.said=E.said.concat(r.understood);E.unk=r.unknown;commit();edPanel();changed()}
async function lookSync(){const back=dialogOpener(),tg=P.selected.filter(i=>i!==E.id);if(!tg.length)return modal(`<p>${t("先在「选片」里选中要同步的照片。")}</p>`);
 const masks=!!($('#lmk')&&$('#lmk').checked),heal=!!($('#lhl')&&$('#lhl').checked),adapt=!!($('#lad')&&$('#lad').checked),project=P.id,src=E.id,version=P.active_version,edit=editCurrent(),m=MODAL;
 if(!(await edSave(true))||!edit()||E.dirty||MODAL!==m)return;
 showM(`<h2>${t("同步中…")}</h2>`,null,back);
 const inModal=modalCurrent(),current=()=>inModal()&&edit();
 const r=await api('/api/sync',{project,src,targets:tg,adapt,masks,heal,version});if(!current())return;
 if(r.error)return modal(`<p>${esc(r.error)}</p>`);
 const poll=async()=>{if(!current())return;const s=await api('/api/import/status?job='+r.job);if(!current())return;
  const said=s.said&&s.said.length?`<p>${t("我理解你想要：")}<b>${esc(s.said.join(t("、")))}</b></p>`:'';
  if(jobStatus(s)==='done'){const p=await api('/api/project?id='+encodeURIComponent(project));if(!current())return;
   if(p.error)return modal(`<p>${t("同步完成，刷新项目失败。{error}",{error:esc(p.error)})}</p>`);
   if(p.active_version!==version)return modal(`<p>${t("同步完成，当前调色版本已变更，请重新打开项目查看结果。")}</p>`);
   Object.assign(P,p);renderM(`<h2>${t("同步好了")}</h2>${said}<p>${t("{done} 张已同步（裁剪不同步，每张保留自己的）。每张都可以再单独微调。",{done:s.done})}</p><p><button onclick="closeM()">${t("好")}</button></p>`);return}
  if(jobStatus(s)==='error'){renderM(`<h2>${t("没有完成")}</h2><p>${esc(s.error)}</p><p><button onclick="feedbackOpen()">${t("反馈这个问题")}</button> <button onclick="closeM()">${t("知道了")}</button></p>`);return}
  renderM(`<h2>${t("同步中…")}</h2>${said}<p>${s.done} / ${s.total}</p>`);setTimeout(poll,600)};poll()}
// ---- 看原片、左右对比 ----
function hold(on){if(!E||E.tool==='crop')return;const st=$('#stage');if(!st)return;st.classList.toggle('hold',on);$('#bhold').classList.toggle('on',on)}
function cmpToggle(){if(!E||E.tool==='crop')return;E.cmp=E.cmp==='split'?'single':'split';edBar();splitPos()}
function splitPos(){const st=$('#stage');if(!st||!E)return;const r=st.getBoundingClientRect(),sx=E.sx*r.width;$('#split').style.left=sx+'px';$('#split').setAttribute('aria-valuenow',Math.round(E.sx*100));
 $('#oimg').style.clipPath=E.cmp==='split'?`inset(0 ${Math.max(0,Z.W-(sx-Z.x)/Z.s)}px 0 0)`:''}
function splitDrag(e){e.preventDefault();e.stopPropagation();const r=$('#stage').getBoundingClientRect();
 const mv=ev=>{E.sx=Math.min(.98,Math.max(.02,(ev.clientX-r.left)/r.width));splitPos()};
 const up=()=>{removeEventListener('pointermove',mv);removeEventListener('pointerup',up)};addEventListener('pointermove',mv);addEventListener('pointerup',up)}
// ---- 裁剪与拉直 ----
const RAT=()=>[['orig',t("原比例")],['free',t("自由")],['1:1','1:1'],['4:5','4:5'],['3:4','3:4'],['4:3','4:3'],['3:2','3:2'],['2:3','2:3'],['16:9','16:9'],['9:16','9:16']];
const cp=o=>Object.assign({},o);
function setTool(t){if(!E)return;if(TAT)tatToggle(false);if(E.tool==='crop'){cropDone();if(!LOCAL_TOOLS.includes(t))return}
 if(LOCAL_TOOLS.includes(t)||LOCAL_TOOLS.includes(E.tool)){const dust=E.tool==='heal'&&E.dust;E.pick=false;setWbCursor();E.tool=E.tool===t?'tone':t==='crop'?'tone':t;E.dust=false;edPanel();maskAfter();maskOverlay();if(dust)edLoad(false);if(LOCAL_TOOLS.includes(E.tool))firstTime(E.tool);if(t!=='crop')return}
 if(t==='crop'){E.pick=false;setWbCursor();E.c0=E.crop?cp(E.crop):null;E.crop=E.crop?cp(E.crop):{x:0,y:0,w:1,h:1,angle:0};E.cbase=cp(E.crop);E.tool='crop';E.ai=null;E.cauto=E.crop.w>.999&&E.crop.h>.999||hasPersp(E.crop);hold(false);edPanel();edLoad(true);firstTime('crop')}}
function cropDone(silent){const c=E.crop;if(c&&Math.abs(c.angle)<.01&&c.w>.999&&c.h>.999&&!hasPersp(c))E.crop=null;E.tool='tone';
 if(JSON.stringify(E.crop)!==JSON.stringify(E.c0)){commit();E.dirty=true;saveSoon()}if(!silent){edPanel();edLoad(true)}else cropDraw()}
function cropCancel(){E.crop=E.c0;E.tool='tone';edPanel();edLoad(true)}
function cropFull(){E.cauto=true;E.crop={x:0,y:0,w:1,h:1,angle:0};E.cbase=cp(E.crop);E.ai=null;edPanel()}
// 透视：公式和 geometry.py 的 _persp 完全一样。src：画布 → 原图；out：原图 → 画布（都以中心为原点）
function persp(c,W,H){const a=(c.angle||0)*Math.PI/180,ca=Math.cos(a),sa=Math.sin(a),L=Math.max(W,H),kv=.006*(c.pv||0),kh=.006*(c.ph||0),sx=1/Math.hypot(1,kh),sy=1/Math.hypot(1,kv);let z=1;
 if(kv||kh)for(const i of [-.5,.5])for(const j of [-.5,.5]){const qx=i*W/L/sx,qy=j*H/L/sy,d=1-(kh*qx+kv*qy);z=Math.max(z,Math.abs(qx/d)/(.5*W/L),Math.abs(qy/d)/(.5*H/L))}
 return {z,on:!!(kv||kh),
  src(x,y){x*=z;y*=z;const d=1+(kh*x+kv*y)/L;if(d<=0)return [1e9,1e9];x*=sx/d;y*=sy/d;return [ca*x-sa*y,sa*x+ca*y]},
  out(x,y){const u=(ca*x+sa*y)/sx,v=(-sa*x+ca*y)/sy,d=(1-(kh*u+kv*v)/L)*z;return [u/d,v/d]},
  css(){const p=ca/sx/z,q=sa/sx/z,r=-sa/sy/z,s=ca/sy/z,g=-kh*z/L,h=-kv*z/L;return `matrix3d(${[p,r,0,g*p+h*r,q,s,0,g*q+h*s,0,0,1,0,0,0,0,1].join()})`}}}
const hasPersp=c=>!!(c&&(c.pv||c.ph));
// 在没有黑角的前提下找最大的框，不一定在正中
function cbest(c){let best=null;const go=(cx,cy)=>{let lo=0,hi=1;for(let i=0;i<14;i++){const m=(lo+hi)/2;if(cvalid(Object.assign({},c,{w:c.w*m,h:c.h*m,x:cx-c.w*m/2,y:cy-c.h*m/2})))lo=m;else hi=m}if(lo>.03&&(!best||lo>best.k*1.002))best={k:lo,cx,cy}};
 go(.5,.5);for(let step=.08;step>.004;step/=3){const o=best||{cx:.5,cy:.5},r=step===.08?5:3;for(let i=-r;i<=r;i++)for(let j=-r;j<=r;j++)go(o.cx+i*step,o.cy+j*step)}
 return best?Object.assign({},c,{w:c.w*best.k,h:c.h*best.k,x:best.cx-c.w*best.k/2,y:best.cy-c.h*best.k/2}):cfit(c)}
function cfull(){const rn=ratioN();return rn?{w:rn>=1?1:rn,h:rn>=1?1/rn:1}:{w:1,h:1}}
function setPersp(patch){const o=E.crop,c=Object.assign({},E.cbase||o,{angle:o.angle,pv:o.pv||0,ph:o.ph||0},patch);for(const k of ['pv','ph'])if(!c[k])delete c[k];
 E.crop=E.cauto?cbest(Object.assign(c,{x:0,y:0},cfull())):cfit(c);cropDraw();const p=$('#pvv');if(p){p.textContent=Math.round(c.pv||0);$('#phv').textContent=Math.round(c.ph||0)}}
async function cropUpright(){const m=$('#upmsg'),e=E,id=E.id;m.textContent=t("正在找竖直的线…");let r;try{r=await api('/api/crop/upright',{shot:id})}catch{r={error:t("没有连上软件，请重试。")}}
 if(E!==e||E.id!==id||E.tool!=='crop')return;const ok=!r.error&&r.angle!=null,flat=ok&&!r.angle&&!r.pv;
 if(ok&&!flat)setPersp({angle:r.angle,pv:r.pv});edPanel();
 $('#upmsg').textContent=flat?t("看起来已经是正的。"):ok?t("已经扶正。觉得上面太重，可以把「竖直」往 0 拖回一点。"):r.error||t("这张照片上不可用（{n}）。",{n:r.why})}
function cropDraw(){const b=$('#cbox');if(!b||!E)return;const on=E.tool==='crop'&&!!E.crop;b.style.display=on?'block':'none';
 const rot=!on?'':hasPersp(E.crop)?persp(E.crop,Z.W,Z.H).css():E.crop.angle?`rotate(${-E.crop.angle}deg)`:'';$('#eimg').style.transform=rot;$('#oimg').style.transform=rot;
 if(!on)return;const c=E.crop;Object.assign(b.style,{left:c.x*100+'%',top:c.y*100+'%',width:c.w*100+'%',height:c.h*100+'%'});
 const a=$('#angv');if(a)a.textContent=(c.angle>0?'+':'')+(+c.angle).toFixed(1)+'°'}
function cvalid(c){const W=Z.W,H=Z.H,g=persp(c,W,H);
 if(c.x<-1e-6||c.y<-1e-6||c.x+c.w>1+1e-6||c.y+c.h>1+1e-6)return false;
 for(const [px,py] of [[c.x,c.y],[c.x+c.w,c.y],[c.x,c.y+c.h],[c.x+c.w,c.y+c.h]]){const [x,y]=g.src((px-.5)*W,(py-.5)*H);
  if(!(Math.abs(x)<=W/2+.5&&Math.abs(y)<=H/2+.5))return false}return true}
function cfit(c){if(cvalid(c))return c;for(const center of [0,1]){const cx=center?.5:c.x+c.w/2,cy=center?.5:c.y+c.h/2;let lo=0,hi=1;
 for(let i=0;i<30;i++){const m=(lo+hi)/2;if(cvalid(Object.assign({},c,{w:c.w*m,h:c.h*m,x:cx-c.w*m/2,y:cy-c.h*m/2})))lo=m;else hi=m}
 if(lo>.05)return Object.assign({},c,{w:c.w*lo,h:c.h*lo,x:cx-c.w*lo/2,y:cy-c.h*lo/2})}return Object.assign({},c,{x:.25,y:.25,w:.5,h:.5})}
function ratioPx(){const k=E.ratio;if(k==='free')return 0;if(k==='orig')return Z.W/Z.H;const [a,b]=k.split(':').map(Number);return a/b}
function ratioN(){const r=ratioPx();return r?r*Z.H/Z.W:0}
function setRatio(k){E.ratio=k;E.cauto=true;const rn=ratioN();if(hasPersp(E.crop)){setPersp({});E.cbase=cp(E.crop)}else if(rn){const c=E.crop,w=rn>=1?1:rn,h=rn>=1?1/rn:1,cx=c.x+c.w/2,cy=c.y+c.h/2;
  E.crop=cfit(Object.assign({},c,{w,h,x:Math.min(Math.max(cx-w/2,0),1-w),y:Math.min(Math.max(cy-h/2,0),1-h)}));E.cbase=cp(E.crop)}
 edPanel()}
function setAngle(v){v=Math.max(-15,Math.min(15,+v||0));if(hasPersp(E.crop))return setPersp({angle:v});E.crop=cfit(Object.assign({},E.cbase||E.crop,{angle:v}));cropDraw()}
function npt(e){const r=$('#stage').getBoundingClientRect();return {x:(e.clientX-r.left-Z.x)/Z.s/Z.W,y:(e.clientY-r.top-Z.y)/Z.s/Z.H}}
function cropDrag(e,h){if(e.button!==0)return;e.preventDefault();e.stopPropagation();const p0=npt(e),b0=cp(E.crop);
 const mv=ev=>{const p=npt(ev);cropMove(h,b0,p.x-p0.x,p.y-p0.y)};
 const up=()=>{removeEventListener('pointermove',mv);removeEventListener('pointerup',up);E.cbase=cp(E.crop)};
 addEventListener('pointermove',mv);addEventListener('pointerup',up)}
function cropMove(h,b0,dx,dy){let b;E.cauto=false;
  if(h==='move'){b=Object.assign({},b0,{x:Math.min(Math.max(b0.x+dx,0),1-b0.w),y:Math.min(Math.max(b0.y+dy,0),1-b0.h)});
   if(!cvalid(b)){const bx=Object.assign({},b0,{x:b.x}),by=Object.assign({},b0,{y:b.y});b=cvalid(bx)?bx:cvalid(by)?by:null}}
  else{let x0=b0.x,y0=b0.y,x1=b0.x+b0.w,y1=b0.y+b0.h;const m=.03;
   if(h.includes('w'))x0=Math.min(Math.max(x0+dx,0),x1-m);if(h.includes('e'))x1=Math.max(Math.min(x1+dx,1),x0+m);
   if(h.includes('n'))y0=Math.min(Math.max(y0+dy,0),y1-m);if(h.includes('s'))y1=Math.max(Math.min(y1+dy,1),y0+m);
   b=Object.assign({},b0,{x:x0,y:y0,w:x1-x0,h:y1-y0});const rn=ratioN();
   if(rn){if(h==='n'||h==='s'){const w=b.h*rn;b.x=b0.x+b0.w/2-w/2;b.w=w}
    else if(h==='e'||h==='w'){const hh=b.w/rn;b.y=b0.y+b0.h/2-hh/2;b.h=hh}
    else{const hh=b.w/rn;if(h.includes('n'))b.y=y1-hh;b.h=hh}}}
  if(b&&cvalid(b)){E.crop=b;E.ai&&(E.ai.k=-1);cropDraw()}}
function cropPanel(){const c=E.crop||{angle:0};
 return `<section><h3>${t("裁剪与拉直")} <span class="q" ${action(t("裁剪与拉直说明"))} onclick="event.stopPropagation();helpM('crop')">?</span></h3>
  <p style="display:flex;gap:6px;align-items:center"><button class="ai primary" onclick="cropAI()" title="${t("先自动拉直，再按你学到的构图习惯给出裁法")}">${t("{ai}按你的习惯裁剪",{ai:ICON.ai})}</button><span class="q" ${action(t("按你的习惯裁剪说明"))} onclick="event.stopPropagation();helpM('aicrop')">?</span></p>
  ${E.ai?aiBox(E.ai):''}</section>
 <section><h3>${t("方向")}</h3><div class="seg"><button onclick="rotate(-1)" title="${t("向左转 90°（Ctrl+[）")}">${t("↺ 向左转")}</button><button onclick="rotate(1)" title="${t("向右转 90°（Ctrl+]）")}">${t("↻ 向右转")}</button></div>
   <p class="mut small">${t("相机朝天或朝地拍时常把方向记错，在这里转正。所有版本一起转，画过的蒙版、去污点跟着转。")}</p></section>
  <section><h3>${t("比例")}</h3><div class="seg">${RAT().map(([k,t])=>`<button class="${E.ratio===k?'on':''}" ${pressed(E.ratio===k)} onclick="setRatio('${k}')">${t}</button>`).join('')}</div></section>
 <section><h3>${t("角度")}<span class="grow"></span><output id="angv" class="small"></output></h3>
  <div class="sl"><input type="range" aria-keyshortcuts="Delete" min="-15" max="15" step="0.1" value="${c.angle}" aria-label="${t("拉直角度")}" style="--track:linear-gradient(90deg,var(--line),var(--line))" oninput="setAngle(this.value)" ondblclick="setAngle(0);this.value=0"></div>
  <p><button onclick="cropLevel()">${t("自动拉直")}</button> <button onclick="setAngle(0);edPanel()">${t("角度归零")}</button></p><p class="mut small" id="lvmsg"></p></section>
 <section><h3>${t("透视")}</h3>${[['pv',t("竖直")],['ph',t("水平")]].map(([k,n])=>`<div class="sl"><label>${n}</label><output id="${k}v">${Math.round(c[k]||0)}</output><input type="range" min="-100" max="100" step="1" value="${c[k]||0}" aria-label="${t("透视")} ${n}" oninput="setPersp({${k}:+this.value})" ondblclick="this.value=0;setPersp({${k}:0})"></div>`).join('')}
  <p><button onclick="cropUpright()">${t("扶正竖线")}</button> <button onclick="setPersp({pv:0,ph:0});edPanel()">${t("透视归零")}</button></p><p class="mut small" id="upmsg" role="status">${t("楼房往后倒时用。只补正拍摄角度，不改内容。")}</p></section>
 <section><p><button onclick="cropFull()">${t("复位裁剪")}</button></p><p style="display:flex;gap:8px"><button class="primary" style="flex:1" onclick="cropDone()">${t("完成（Enter）")}</button><button onclick="cropCancel()">${t("取消（Esc）")}</button></p>
  <p class="mut small">${t("拖动框和四角调整；在框外拖动可以移动照片，滚轮缩放。原图不会被改动。")}</p></section>`}
function lvText(a,why){return a?t("按{n}，建议转 {m}{k}°（已经转好，不对就点「角度归零」）。",{n:why||t("竖直的线"),m:a>0?'+':'',k:a.toFixed(1)}):(a===0?t("看起来已经是正的。"):t("这张照片上自动拉直不可用（{n}），请拖动下面的角度滑块手动拉直。",{n:why||t("把握不够")}))}
function aiBox(a){if(a.loading)return `<p class="mut small">${t("正在看这张照片…")}</p>`;
 if(!a.learned)return `<p class="small">${lvText(a.angle,a.why)}</p><p class="mut small">${t("还没学到你的构图习惯，所以这次只做了拉直，不替你决定怎么裁。做一次构图小测（约 1 分钟），以后这里会按你的习惯给出裁法。")}</p><p><button onclick="quizStart()">${t("去做构图小测")}</button></p>`;
 return `<p class="small">${t("{n}按你的习惯给了 {m} 种裁法：",{n:lvText(a.angle,a.why),m:a.crops.length})}</p><div class="seg">${a.crops.map((c,i)=>`<button class="${a.k===i?'on':''}" ${pressed(a.k===i)} aria-label="${t("裁法 {n}",{n:'ABCDE'[i]})}" onclick="aiPick(${i})">${'ABCDE'[i]}</button>`).join('')}</div>
 <p class="mut small">${a.describe.map(esc).join(t("；"))}</p>`}
async function cropAI(){firstTime('aicrop');const rp=ratioPx(),id=E.id;E.ai={loading:true};edPanel();
 const r=await api(`/api/crop/suggest?id=${id}`+(E.ratio!=='orig'&&rp?`&aspect=${rp}`:''));
 if(!E||E.id!==id||E.tool!=='crop')return;E.ai=r;
 if(r.learned&&r.crops.length){aiPick(0);return}
 if(r.angle){E.cbase={x:0,y:0,w:1,h:1,angle:0};setAngle(r.angle)}edPanel()}
async function refreshCropText(level){
 // 只取新语言的说明，不重新套用建议，也不改变正在拖动的裁剪框。
 const current=editCurrent(),ai=E.ai,lang=LANG;
 const r=await api('/api/crop/suggest?id='+E.id);
 if(!current()||E.tool!=='crop'||ai!==E.ai||lang!==LANG||r.error)return;
 if(ai&&!ai.loading){ai.why=r.why;ai.describe=r.describe;edPanel()}
 if(level)$('#lvmsg').textContent=lvText(r.angle,r.why)}
function aiPick(i){const c=cp(E.ai.crops[i]);delete c.label;E.crop=c;E.cauto=false;E.cbase=cp(c);E.ai.k=i;edPanel()}
async function cropLevel(){$('#lvmsg').textContent=t("正在找水平线…");const id=E.id;const r=await api(`/api/crop/suggest?id=${id}`);if(!E||E.id!==id||E.tool!=='crop')return;
 if(r.angle){E.cbase=E.cbase||cp(E.crop);setAngle(r.angle)}edPanel();$('#lvmsg').textContent=lvText(r.angle,r.why)}
// ---- 键盘 ----
function editorControlKey(e){
 if(!E||e.ctrlKey||e.metaKey||e.altKey)return false;
 const target=e.target,k=e.key,dx=+(k==='ArrowRight')-(k==='ArrowLeft'),dy=+(k==='ArrowDown')-(k==='ArrowUp');
 const step=e.shiftKey?.002:.01;
 if(target.id==='crv'){if(!curveKey(k,dx,dy,step))return false}
 else if(target.closest('#cbox')&&(dx||dy)){
  if(Z.W){cropMove(target.dataset.h||'move',E.crop,dx*step,dy*step);E.cbase=cp(E.crop);
   const c=E.crop;$('#edstatus').textContent=t("裁剪框：横向 {n}%，纵向 {m}%，宽 {k}%，高 {extra}%",{n:Math.round(c.x*100),m:Math.round(c.y*100),k:Math.round(c.w*100),extra:Math.round(c.h*100)})}}
 else if(target.id==='split'&&(dx||dy||k==='Home'||k==='End')){
  E.sx=k==='Home'?.02:k==='End'?.98:Math.min(.98,Math.max(.02,E.sx+(dx-dy)*step));splitPos()}
 else if(target.id==='stage'){
  if(E.pick&&(dx||dy)){
   E.wbPoint=E.wbPoint.map((v,i)=>Math.max(0,Math.min(1,v+[dx,dy][i]*step)));announceWb()}
  else if(E.pick&&(k===' '||k==='Enter')){if(Z.W)wbSample({x:E.wbPoint[0],y:E.wbPoint[1]})}
  else if(dx||dy){Z.x+=dx*(e.shiftKey?5:25);Z.y+=dy*(e.shiftKey?5:25);Z.fit=false;applyZ();maybeHi()}
  else if(k==='+'||k==='='||k==='-'){
   const r=target.getBoundingClientRect();zoomAt(k==='-'?.8:1.25,r.width/2,r.height/2);if(E.pick)announceWb()}
  else return false}
 else return false;
 e.preventDefault();return true}
function edKey(e){const t=e.target,tag=t.tagName,typing=(tag==='INPUT'&&t.type!=='range'&&t.type!=='checkbox'&&t.type!=='radio')||tag==='TEXTAREA'||tag==='SELECT';if(typing)return;
 const k=e.key;
 if(TAT&&k==='Escape'){tatToggle(false);return}
 if((e.ctrlKey||e.metaKey)&&(k==='z'||k==='Z')){e.preventDefault();e.shiftKey?redo():undo();return}
 if((e.ctrlKey||e.metaKey)&&(k==='h'||k==='H')){e.preventDefault();histOpen();return}
 if((e.ctrlKey||e.metaKey)&&(k==='y'||k==='Y')){e.preventDefault();redo();return}
 if((e.ctrlKey||e.metaKey)&&e.shiftKey&&(k==='c'||k==='C')){e.preventDefault();clipOpen();return}
 if((e.ctrlKey||e.metaKey)&&e.shiftKey&&(k==='v'||k==='V')){e.preventDefault();clipPaste();return}
 if(e.ctrlKey||e.metaKey||e.altKey)return;
 if(E.tool==='crop'){if(k==='Enter'){e.preventDefault();cropDone()}else if(k==='Escape')cropCancel();else if(k==='r'||k==='R')cropDone();return}
 if(E.tool==='mask'&&maskKey(e)||E.tool==='heal'&&healKey(e)){e.preventDefault();return}
 if(k==='ArrowRight'||k==='ArrowLeft'){if(tag==='INPUT')return;e.preventDefault();lookStep(k==='ArrowRight'?1:-1)}
 else if(k==='\\'){e.preventDefault();hold(true)}
 else if(k==='y'||k==='Y')cmpToggle();
 else if(k==='j'||k==='J')clipToggle();
 else if(k==='f'||k==='F')peakToggle();
 else if(k==='r'||k==='R')setTool('crop');
 else if(k==='m'||k==='M')setTool('mask');
 else if(k==='q'||k==='Q')setTool('heal');
 else if(k==='z'||k==='Z'){Z.fit?zoom100():zoomFit()}
 else if(k===' '){e.preventDefault();edSel()}
 else if(/^[0-5]$/.test(k)){e.preventDefault();setStars(E.id,+k)}
 else if(k==='Escape')goPage('cull');
 else if(k==='?')modal(HELP.editkeys())}
document.addEventListener('keyup',e=>{if(PAGE==='edit'&&(e.key==='\\'||(e.target.id==='bhold'&&(e.key===' '||e.key==='Enter'))))hold(false)});
// ================= 第 3 步「导出」 =================
const XDEF={fmt:'jpeg',size:3000,quality:95,naming:'stem',prefix:'',originals:'none',xmp:true,artist:'',copyright:'',sharpen:'none',base:'',sub:true};
const X=Object.assign({version:null,job:null,custom:2400,pid:null,asked:false,plan:''},XDEF);
let XP=null,xGeneration=0;
// 换了使用者：导出页的方案、文件夹、作者都属于上一个人，全部清掉（T10 H14）
function xReset(){xGeneration++;XP=null;Object.assign(X,{version:null,job:null,custom:2400,pid:null,asked:false,plan:''},XDEF)}
const SIZES=()=>[[0,t("原尺寸"),t("照片本身的最大尺寸，文件最大")],[3000,t("长边 3000 像素"),t("推荐：清晰，文件适中")],[2048,t("长边 2048 像素"),t("朋友圈、微博")],[1440,t("长边 1440 像素"),t("小红书、Instagram")],[-1,t("自定义"),'']];
const ORIG=()=>[['none',t("不复制原片"),''],['raw',t("复制 RAW"),t("没有 RAW 的照片复制相机 JPG")],['all',t("RAW 和相机 JPG 都复制"),'']];
const NAMES=()=>[['stem',t("原文件名")],['date',t("拍摄日期_原文件名")],['seq',t("项目名_序号")],['custom',t("自定义文字_序号")]];
const SHARP=()=>[['none',t("不锐化")],['screen',t("屏幕")],['print',t("打印")]];
const vOf=()=>(P.vedits||{})[X.version]||{edits:P.edits||{},default:P.version_default||{}};
// 和后端用同一套导出命名规则，预览也要避开 Windows 设备名。
function safeName(n){const s=n.replace(/[<>:"\/\\|?*\x00-\x1f]/g,'_').replace(/^[ .]+|[ .]+$/g,'')||t("照片");
 const dot=s.indexOf('.'),stem=(dot<0?s:s.slice(0,dot)).replace(/ +$/,'');
 return /^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]|CONIN\$|CONOUT\$)$/.test(stem.toUpperCase())
  ?stem+'_'+(dot<0?'':s.slice(dot)):s}
// 分隔符由本地服务提供，保留根目录和 POSIX 路径里合法的反斜杠。
function xFolder(){const b=X.base||(XP&&XP.downloads)||'';if(!X.sub||!b)return b;const sep=XP.path_sep;
 return b+(b.endsWith(sep)||(sep==='\\'&&b.endsWith('/'))?'':sep)+safeName(P.name)}
const xPlan=()=>Object.fromEntries(Object.keys(XDEF).map(k=>[k,X[k]]));
function xPlanText(p){const f=XP.formats.find(x=>x[0]===p.fmt);
 return [p.fmt==='none'?t("只导出原片"):(f?t(f[1]):p.fmt),p.fmt!=='none'?(p.size?t("长边 {size}",{size:p.size}):t("原尺寸")):'',p.originals!=='none'?(p.originals==='raw'?t("+ 复制 RAW"):t("+ 复制 RAW 和 JPG")):'',
  p.artist?t("作者：")+p.artist:'',p.base?t("到 ")+p.base:''].filter(Boolean).join(' · ')}
async function expPage(){
 if(!XP){
  const p=P,page=PAGE,generation=xGeneration,r=await api('/api/export/plans');
  if(P!==p||PAGE!==page||generation!==xGeneration)return;
  if(r.error)return modal('<p>'+esc(r.error)+'</p>');
  XP=r}
 PAGE='export';route('export/'+P.id);if(X.pid!==P.id){X.pid=P.id;X.job=null;X.version=null}if(!X.version||!(P.vedits||{})[X.version])X.version=P.active_version;
 put($('#app'),`<div class="ed"><header><button onclick="goHome()">${t("← 项目")}</button><h1>${esc(P.name)}</h1>${pagesNav('export')}${themeBar()}${languageButton()}</header>
 <div class="edmain"><div class="left"><div class="xgrid" id="xgrid"></div></div><aside class="side" id="xside" style="width:380px"></aside></div></div>`,pageFocus);
 xGrid();xSide()}
function lookURLof(id,w){const v=vOf(),e=v.edits[id]||Object.assign({tweak:{}},v.default);
 return `/look/${id}?style=${enc(e.style||'本色')}&s=${e.strength??1}${rv(id)}`+(e.tweak&&Object.keys(e.tweak).length?'&t='+enc(JSON.stringify(e.tweak)):'')+(e.crop?'&c='+enc(JSON.stringify(e.crop)):'')+`&w=${w}`}
function xGrid(){const ids=P.selected,v=vOf();if(!ids.length){$('#xgrid').innerHTML=`<p class="mut">${t("还没有选中照片。回到「选片」点照片选中，再来导出。")}</p>`;return}
 $('#xgrid').innerHTML=ids.map(id=>{const it=P.items.find(i=>i.id===id)||{name:id},e=v.edits[id];
  return `<div class="xc"><img loading="lazy" src="${lookURLof(id,440)}" alt="${esc(it.name)}" ${action(t("调整照片：{name}",{name:it.name}))} onclick="lookOpen(${id})" style="cursor:pointer" title="${t("点一下回去调整")}"><div><span>${esc(it.name)}</span>${e?`<span class="pill">${t("已调整")}</span>`:''}${e&&e.crop?`<span class="pill">${t("已裁剪")}</span>`:''}${it.status==='reject'?`<span class="pill warn">${t("技术问题")}</span>`:''}</div></div>`}).join('')}
function xUse(p){Object.assign(X,XDEF,p);X.asked=true;if(p.size&&!SIZES().some(z=>z[0]===p.size))X.custom=p.size;xSide()}
async function xPlanSave(){const n=prompt(t("给这个导出方案起个名字（例如「发小红书」「给客户」「印刷」）"),X.plan||'');if(!n)return;
 const plans=XP,r=await api('/api/export/plans',{action:'save',name:n,plan:xPlan()});
 if(XP!==plans)return;
 if(r.error)return modal(`<p>${esc(r.error)}</p>`);XP=Object.assign(XP,r);X.plan=n;xSide()}
async function xPlanDel(){if(!X.plan||!confirm(t("删除方案「{plan}」？（只删这个设置，不影响任何照片）",{plan:X.plan})))return;
 const plans=XP,r=await api('/api/export/plans',{action:'delete',name:X.plan});
 if(XP!==plans)return;
 if(r.error)return modal('<p>'+esc(r.error)+'</p>');
 XP=Object.assign(XP,r);X.plan='';xSide()}
async function xPick(){const plans=XP,b=$('#xpick');b.disabled=true;b.textContent=t("在弹出的窗口里选…");
 const r=await api('/api/pickdir',{start:X.base||XP.downloads});if(XP!==plans)return;b.disabled=false;
 if(r.error){modal(`<p>${esc(r.error)}</p>`)}else if(r.path){X.base=r.path}xSide()}
const radio=(name,list,cur,set)=>`<div class="opt">${list.map(([v,t,d])=>`<label><input type="radio" name="${name}" ${cur===v?'checked':''} onchange="${set}('${v}')"> <span>${t}${d?` <span class="mut">${d}</span>`:''}</span></label>`).join('')}</div>`;
function xSet(k,v){X[k]=v;X.plan='';xSide()}
const xHasOutput=()=>X.fmt!=='none'||X.originals!=='none';
function xSize(input){const n=Number(input.value);
 X.custom=X.size=input.value!==''&&Number.isFinite(n)?Math.max(320,Math.min(12000,Math.trunc(n))):2400;
 input.value=X.size;X.plan=''}
function xSide(){const ids=P.selected,v=vOf(),E2=v.edits,item=i=>P.items.find(t=>t.id===i)||{};
 const edited=ids.filter(i=>E2[i]).length,cropped=ids.filter(i=>E2[i]&&E2[i].crop).length,
  tight=ids.filter(i=>{const c=E2[i]&&E2[i].crop;return c&&c.w*c.h<.3}).length,rej=ids.filter(i=>item(i).status==='reject').length,raw=ids.some(i=>item(i).raw),noraw=ids.filter(i=>!item(i).raw).length;
 const fin=X.fmt!=='none',both=fin&&X.originals!=='none',folder=xFolder(),first=item(ids[0]).name||'DSC_0001',ext=fin?({jpeg:'.jpg',tiff16:'.tif',tiff8:'.tif',png:'.png',webp:'.webp',avif:'.avif'})[X.fmt]:'';
 const chk=[ids.length?['ok','✓',t("{n} 张已选{m}",{n:ids.length,m:xHasOutput()?t("，全部导出"):''})]:['bad','✗',t("还没有选中照片")],
  ...(!xHasOutput()?[['bad','✗',t("请选择成片格式或复制原片")]]:[]),
  ...(fin?[['ok','✓',t("{edited} 张按你的调整导出{m}",{edited,m:ids.length-edited?t("；其余 {n} 张按这组的默认「{m}」",{n:ids.length-edited,m:esc(styleName((v.default||{}).style||'本色'))}):''})],
   ...(cropped?[['ok','✓',t("{cropped} 张带裁剪 / 拉直",{cropped})]]:[]),
   ...(tight?[['warn','!',t("{tight} 张裁得比较紧（保留不到三成画面），导出后会小于所选尺寸",{tight})]]:[]),
   ['ok','✓',t("嵌入 sRGB 色彩配置：在任何屏幕、浏览器、打印店看到的颜色都一致")]]:[]),
  ...(X.originals==='raw'&&noraw?[['ok','✓',t("{noraw} 张没有 RAW，会复制相机 JPG",{noraw})]]:[]),
  ...(both?[['ok','✓',t("成片放进「成片」文件夹，原片放进「原片」文件夹")]]:[]),
  ...(rej?[['warn','!',t("{rej} 张被标为「技术问题」（例如模糊），确认一下是不是故意留下的",{rej})]]:[]),
  ...(X.fmt!=='none'?[['ok','✓',t("成片不带位置信息（GPS 已去掉），只保留拍摄时间、相机和镜头")]]:[]),
  ...(X.originals!=='none'?[['warn','!',t("原片副本和原文件一模一样：如果相机在原片里记了位置，副本里也会有")]]:[]),
  ['ok','✓',t("原图不会被改动或移动；原片是复制一份，复制完会核对")]];
 const preset=SIZES().some(z=>z[0]===X.size&&z[0]>=0),lossy=['jpeg','webp','avif'].includes(X.fmt);
 const ask=!X.asked&&XP.last?`<section class="ask"><p><b>${t("按上次的方案导出？")}</b></p><p class="small mut">${esc(xPlanText(XP.last))}</p><p style="display:flex;gap:8px"><button class="primary" onclick="xUse(XP.last)">${t("按上次的来")}</button><button onclick="X.asked=true;xSide()">${t("重新设置")}</button></p></section>`:'';
 put($('#xside'),ask+`<section><h3>${t("导出方案")}</h3><div style="display:flex;gap:6px"><select aria-label="${t("导出方案")}" style="flex:1" onchange="if(this.value){X.plan=this.value;xUse(XP.saved.find(s=>s.name===this.value).plan);X.plan=this.value;xSide()}">
   <option value="">${XP.saved.length?t("选一个存过的方案…"):t("还没有存过方案")}</option>${XP.saved.map(s=>`<option ${s.name===X.plan?'selected':''}>${esc(s.name)}</option>`).join('')}</select>
   <button onclick="xPlanSave()" title="${t("把下面的设置存成一个方案，下次一键用")}">${t("存成方案")}</button>${X.plan?`<button onclick="xPlanDel()" title="${t("删除这个方案")}">${t("删除")}</button>`:''}</div></section>
 <section><h3>${t("调色版本")}</h3>${P.versions.length>1?`<div class="seg">${P.versions.map(x=>`<button class="${x.id===X.version?'on':''}" onclick="X.version='${x.id}';xGrid();xSide()">${esc(versionName(x))}</button>`).join('')}</div>`:`<p class="small">${esc(versionName(P.versions[0]))}</p>`}</section>
 <section><h3>${t("成片格式")}</h3>${radio('xfmt',[...XP.formats.map(([key,label,note])=>[key,t(label),t(note)]),['none',t("不导出成片"),t("只复制原片")]],X.fmt,'xSetFmt')}</section>
 ${fin?`<section><h3>${t("尺寸")}</h3><div class="opt">${SIZES().map(([s,t,d])=>`<label><input type="radio" name="xs" ${(s>=0?X.size===s:!preset)?'checked':''} onchange="xSet('size',${s<0?'X.custom':s})"> <span>${t} <span class="mut">${d}</span></span></label>`).join('')}
   ${!preset?`<label>${t("长边")} <input type="number" min="320" max="12000" step="1" value="${X.size}" style="width:90px;padding:2px 6px" onchange="xSize(this)"> ${t("像素")}</label>`:''}
  ${X.size===0&&raw?`<span class="mut">${t("RAW 会完整解码，比较慢（每张几秒）。")}</span>`:''}</div></section>
 ${lossy?`<section><h3>${t("画质")}</h3><div class="seg">${[[95,t("高")],[90,t("标准")],[80,t("小文件")]].map(([q,label])=>`<button class="${X.quality===q?'on':''}" onclick="xSet('quality',${q})">${t("{label}（{q}）",{label,q})}</button>`).join('')}</div></section>`:''}
 <section><h3>${t("输出锐化{n}",{n:QH('outsharp')})}</h3><div class="seg">${SHARP().map(([k,t])=>`<button class="${X.sharpen===k?'on':''}" onclick="xSet('sharpen','${k}')">${t}</button>`).join('')}</div></section>`:''}
 <section><h3>${t("原片{n}",{n:QH('origcopy')})}</h3>${radio('xo',ORIG(),X.originals,'xSetOrig')}</section>
 ${fin?`<section><h3>${t("文件名")}</h3><div class="opt">${NAMES().map(([k,t])=>`<label><input type="radio" name="xn" ${X.naming===k?'checked':''} onchange="xSet('naming','${k}')"> ${t}</label>`).join('')}</div>
  ${X.naming==='custom'?`<p><input value="${esc(X.prefix)}" placeholder="${esc(P.name)}" aria-label="${t("文件名前面的文字")}" oninput="X.prefix=this.value;X.plan='';$('#xeg').textContent=xEg()"></p>`:''}
  <p class="mut small">${t("例如：")}<span id="xeg">${esc(xEg())}</span></p></section>`:''}
 <section><h3>${t("作者与版权")} <span class="mut small">${t("（可以不填）")}</span></h3>
  <p><input value="${esc(X.artist)}" placeholder="${t("作者，例如：张三 / Zhang San")}" aria-label="${t("作者")}" oninput="X.artist=this.value;X.plan=''"></p>
  <p><input value="${esc(X.copyright)}" placeholder="${t("版权，例如：© 2026 张三")}" aria-label="${t("版权")}" oninput="X.copyright=this.value;X.plan=''"></p>
  <p class="mut small">${t("写进照片信息里（EXIF 和 XMP），中文也可以。不会印在照片上。")}</p></section>
 <section><h3>${t("星级")}</h3><p><label class="small"><input type="checkbox" ${X.xmp?'checked':''} onchange="X.xmp=this.checked;X.plan=''"> ${t("同时写 .xmp 星级文件（Lightroom、Bridge 可以直接读）")}</label></p></section>
 <section><h3>${t("导出到")}</h3><div style="display:flex;gap:6px"><input id="xf" value="${esc(X.base||XP.downloads)}" oninput="X.base=this.value;X.plan='';$('#xff').textContent=xFolder()" aria-label="${t("导出到哪个文件夹")}" style="flex:1"><button id="xpick" onclick="xPick()">${t("选择…")}</button></div>
  <p><label class="small"><input type="checkbox" ${X.sub?'checked':''} onchange="X.sub=this.checked;X.plan='';$('#xff').textContent=xFolder()"> ${t("在里面新建一个「{n}」文件夹",{n:esc(safeName(P.name))})}</label></p>
  <p class="mut small">${t("会导出到：")}<span id="xff" style="word-break:break-all">${esc(folder)}</span>${both?t("（里面分「成片」「原片」两个文件夹）"):''}</p>
  ${X.base&&X.base!==XP.downloads?`<p class="small"><a href="#" onclick="X.base='';X.plan='';xSide();return false">${t("改回「下载」文件夹")}</a></p>`:''}</section>
 <section><h3>${t("导出前检查")}</h3><ul class="chk2">${chk.map(([c,i,t])=>`<li><span class="i ${c}">${i}</span><span>${t}</span></li>`).join('')}</ul></section>
 <section id="xrun">${xRun()}</section>`,()=>$('#xside select'))}
function xSetFmt(v){xSet('fmt',v)}
function xSetOrig(v){xSet('originals',v)}
function xEg(){const it=P.items.find(t=>t.id===P.selected[0])||{},n=it.name||'DSC_0001',ext=({jpeg:'.jpg',tiff16:'.tif',tiff8:'.tif',png:'.png',webp:'.webp',avif:'.avif'})[X.fmt]||'';
 const d=(it.time||'').slice(0,10).replace(/[-:]/g,'')||'20260101';
 return ({stem:safeName(n),date:safeName(d+'_'+n),seq:safeName(P.name)+'_001',custom:safeName(X.prefix||P.name)+'_001'})[X.naming]+ext}
function xRun(){const j=X.job;
 if(j&&j.state){const s=j.state;
  if(jobStatus(s)==='done'){const ls=s.long_side;return `<p><b>${t("导出完成")}</b>${t("：{done} 张{m}{k}",{done:s.done,m:ls?t("，长边 {n} 像素",{n:ls[0]===ls[1]?ls[0]:ls.join('–')}):'',k:s.copied?t("；复制了 {copied} 个原片文件",{copied:s.copied}):''})}</p><p class="mut small">${esc(s.folder)}</p>${s.failed_total?`<p class="small warnt">${t("有 {n} 张照片读不出来，已跳过：{list}",{n:s.failed_total,list:esc(s.failed.join(t("、")))+(s.failed_total>s.failed.length?'…':'')})}</p>`:''}${s.mask_lost_total?`<p class="small warnt">${t("有 {n} 张照片的蒙版没识别到要选的东西，那部分没有调整：{list}",{n:s.mask_lost_total,list:esc(s.mask_lost.join(t("、")))+(s.mask_lost_total>s.mask_lost.length?'…':'')})}</p>`:''}<p style="display:flex;gap:8px"><button class="primary" onclick="api('/api/reveal',{job:X.job.id})">${t("打开文件夹")}</button><button onclick="X.job=null;xSide()">${t("再导出一次")}</button></p>`}
  if(jobStatus(s)==='error')return `<p style="color:var(--rej)">${t("没有完成：{error}",{error:esc(s.error)})}</p><p><button onclick="feedbackOpen()">${t("反馈这个问题")}</button> <button onclick="X.job=null;xSide()">${t("知道了")}</button></p>`;
  return `<p>${t("正在导出… {done} / {m}",{done:s.done,m:s.total||P.selected.length})}</p><div class="bar"><i style="width:${s.total?100*s.done/s.total:0}%"></i></div>`}
 return `<button class="primary full" style="padding:9px" ${P.selected.length&&xHasOutput()?'':'disabled'} onclick="xGo()">${t("导出 {n} 张",{n:P.selected.length})}</button><p class="mut small" id="xmsg"></p>`}
async function xGo(){if(!xHasOutput())return;const p=xPlan(),plans=XP,project=P;
 const r=await api('/api/export',{project:P.id,folder:xFolder(),xmp:X.xmp,version:X.version,size:X.size,quality:X.quality,naming:X.naming,
  fmt:X.fmt,originals:X.originals,artist:X.artist,copyright:X.copyright,sharpen:X.sharpen,prefix:X.prefix,plan:p});
 if(XP!==plans||P!==project)return;
 if(r.error){$('#xmsg').textContent=r.error;return}
 XP.last=p;X.asked=true;
 X.job={id:r.job,state:{stage:'排队中',done:0,total:P.selected.length}};$('#xrun').innerHTML=xRun();
 const poll=async()=>{const s=await api('/api/import/status?job='+r.job);if(!X.job||X.job.id!==r.job)return;X.job.state=s;if(PAGE==='export'&&$('#xrun'))$('#xrun').innerHTML=xRun();
  if(jobStatus(s)==='running')setTimeout(poll,700)};poll()}
let Q=null;
function quizStart(){modal(`<h2>${t("构图小测")}</h2><p>${t("每题是同一张照片的三种裁法，选你最喜欢的一张。拿不准就点「差不多」，都不喜欢就点「都不好」——没有对错，我们只是想知道你的习惯。")}</p>
 <p><button onclick="quizGo(5)">${t("快速 · 约 1 分钟")}</button> <button onclick="quizGo(12)">${t("标准 · 约 3 分钟")}</button> <button onclick="quizGo(30)">${t("深入 · 8–10 分钟")}</button></p>`)}
async function quizGo(n){const current=dialog;showM(`<p>${t("正在准备题目…")}</p>`);
 const qs=await api(`/api/quiz?project=${P.id}&n=${n}`);if(dialog!==current)return;Q={qs,i:0,ans:[]};quizShow()}
function quizShow(){const q=Q.qs[Q.i];if(!q)return quizEnd();
 const name=P.items.find(it=>it.id===q.shot)?.name;
 showM(`<h2>${t("第 {n} / {m} 题",{n:Q.i+1,m:Q.qs.length})}</h2><div class="cmp">`+q.options.map((o,k)=>`<div ${action(t("裁法 ")+ 'ABC'[k])} onclick="quizAns(${k})" style="cursor:pointer"><img class="qimg" alt="${esc(name?name+t("（裁法 ")+'ABC'[k]+t("）"):t("裁法 ")+'ABC'[k])}" src="/qcrop/${q.shot}?x=${o.crop.x}&y=${o.crop.y}&w=${o.crop.w}&h=${o.crop.h}"><span>${'ABC'[k]}</span></div>`).join('')+
 `</div><p><button onclick="quizAns(null)">${t("差不多")}</button> <button onclick="quizAns(-1)">${t("都不好")}</button> <span class="mut">${t("都不好的题不会用来学习，但会提醒我们换一种出题方式")}</span></p>`,'.cmp [role="button"]')}
function quizAns(k){const q=Q.qs[Q.i];Q.ans.push({options:q.options.map(o=>o.feats),chosen:(k===null||k<0)?null:k,chosen_key:(k===null||k<0)?null:q.options[k].key,repeat_of:q.repeat_of??null});Q.i++;quizShow()}
async function quizEnd(){const current=dialog,r=await api('/api/quiz',{answers:Q.ans});if(dialog!==current)return;
 if(r.error)return modal('<p>'+esc(r.error)+'</p>');
 modal(`<h2>${t("你的构图习惯")}</h2><ul>${r.describe.map(s=>`<li>${s}</li>`).join('')}</ul><p class="mut">${t("有效回答 {n} 题{m}。这只描述你的习惯，不代表好坏；以后裁切建议会参考它，你可以随时重测。",{n:r.n,m:r.consistency!=null?t("，重复题一致率 {n}%",{n:Math.round(r.consistency*100)}):''})}</p>`)}
// 保留卡片空白处的鼠标操作，键盘焦点落在有名字的控件上。
$('#app').addEventListener('click',e=>{
 if(e.target.closest('button,a,[role="button"]'))return;
 const card=e.target.closest('.card,.roll');
 card?.querySelector('[role="button"]').click()});
function mark(){document.querySelectorAll('.card').forEach(c=>c.classList.toggle('focus',+c.dataset.k===focusIdx))}
function controlKey(e){
 if(e.ctrlKey||e.metaKey||e.altKey)return false;
 const t=e.target,k=e.key,radio=t.closest('.seg-s [role="radio"]');
 if(radio&&['ArrowLeft','ArrowRight','Home','End'].includes(k)){
  const buttons=[...radio.parentNode.querySelectorAll('[role="radio"]')],i=buttons.indexOf(radio);
  const next=buttons[k==='Home'?0:k==='End'?buttons.length-1:(i+(k==='ArrowLeft'?-1:1)+buttons.length)%buttons.length];
  e.preventDefault();focusEl(next);if(next!==radio)next.click();return true}
 if((k==='F2'&&t.matches('[aria-keyshortcuts="F2"]'))||
    (k==='Delete'&&t.matches('input[type="range"][ondblclick]'))){
  e.preventDefault();if(!e.repeat)t.dispatchEvent(new MouseEvent('dblclick',{bubbles:true}));return true}
 if(k!=='Enter'&&k!==' ')return false;
 if(t.matches('#bhold')){
  e.preventDefault();hold(true);return true}
 if(t.matches('[role="button"]:not(button):not(input):not(a)')){
  e.preventDefault();if(!e.repeat)t.click();return true}
 return t.matches('button, a[href], input:not([type="range"]), select, textarea, summary, [contenteditable="true"]')}
document.addEventListener('keydown',e=>{
 if(e.defaultPrevented)return;
 if(dialog){
  dialogKey(e);if(!e.defaultPrevented)controlKey(e);return}
 if(PAGE==='edit'&&editorControlKey(e))return;
 if(controlKey(e)||!P)return;
 if(PAGE==='edit')return edKey(e);if(PAGE!=='cull')return;
 if(e.target.matches('input,select,textarea,[contenteditable="true"]'))return;
 const cs=[...document.querySelectorAll('.card')];if(e.key==='ArrowRight'){focusIdx=Math.min(cs.length-1,focusIdx+1)}else if(e.key==='ArrowLeft'){focusIdx=Math.max(0,focusIdx-1)}
 else if(e.key===' '||/^[pPxXuU]$/.test(e.key)||/^(Digit|Numpad)[0-5]$/.test(e.code)){
  // P 选中、X / U 取消、数字打星（和 Lightroom 一样）；按住 Shift 做完自动跳到下一张，连续选片不用再按方向键
  e.preventDefault();const c=cs[focusIdx];if(!c)return;const id=+c.dataset.id,k=e.key.toLowerCase(),on=P.selected.includes(id);
  const job=k===' '?tog(id):k==='p'?(on?null:tog(id)):(k==='x'||k==='u')?(on?tog(id):null):setStars(id,+e.code.slice(-1));
  if(!e.shiftKey)return;Promise.resolve(job).then(()=>{const cs2=[...document.querySelectorAll('.card')];focusIdx=Math.min(cs2.length-1,focusIdx+1);mark();
   if(e.target.closest('.card'))focusEl(cs2[focusIdx]?.querySelector('img'));cs2[focusIdx]&&cs2[focusIdx].scrollIntoView({block:'nearest'})});return}
 else if(e.key==='c'||e.key==='C'){const c=cs[focusIdx];if(c){const it=P.items.find(i=>i.id==c.dataset.id);cmp(it.group)}return}
 else if(e.key==='g'||e.key==='G'){const c=cs[focusIdx];if(c)lookOpen(+c.dataset.id);return}
 else if(e.key==='?'){modal(HELP.keys());return}else return;
 if(e.target.closest('.card'))focusEl(cs[focusIdx]?.querySelector('img'));
 mark();cs[focusIdx]&&cs[focusIdx].scrollIntoView({block:'nearest'})});
document.addEventListener('focusin',e=>{
 const card=e.target.closest('.card');if(card)focusIdx=+card.dataset.k});
function route(h){if(location.hash.slice(1)!==h)history.replaceState(null,'','#'+h)}
async function startPage(){const m=location.hash.slice(1).split('/');
 if(m.length>=2&&['cull','edit','export'].includes(m[0])){try{P=await api('/api/project?id='+encodeURIComponent(m[1]));if(P.error)throw 0;
  if(m[0]==='edit'&&m[2])return lookOpen(+m[2]);if(m[0]==='export')return expPage();return render()}catch(e){}}
 return home()}
(async()=>{
 const data=await api('/api/language');
 applyLanguage(data);
 if(data.first)languageOpen(true);else startPage()})();

// ---- 合成全景 ----
// 自动推荐：至少三张、同一方向、一直往一边转的才推荐；其余的自己勾
// 「合成…」：先选做哪一种
function mergeMenu(){const back=dialogOpener(),it=(k,name,tip)=>`<p><button class="full" style="width:100%;text-align:left;padding:.6em .9em" onclick="closeM();panoOpen('${k}')"><b>${name}</b><br><span class="small mut">${tip}</span></button></p>`;
 showM(`<h2>${t("几张合成一张")}</h2>${it('pano',t("全景"),t("把同一个位置转动相机拍的几张拼成一张全景"))}${it('hdr',t("HDR"),t("把同一个画面拍的暗、正常、亮几张合成一张，高光和暗部都留住"))}${it('hdrpano',t("HDR 全景"),t("每个位置拍一组包围曝光，转着拍几个位置：先各自合成 HDR，再拼成全景"))}${it('stack',t("景深合成"),t("把对焦在近处、远处的几张合成一张，从前到后都清楚"))}${it('median',t("去掉走动的人"),t("同一个位置连拍几张，只留下没动的东西：走过的游客、车都会消失"))}${it('mean',t("慢门效果"),t("连拍几张叠在一起：流水、云、人流变得柔和，不用减光镜"))}<p><button onclick="closeM()">${t("取消")}</button></p>`,null,back)}
// 全景、HDR、景深合成共用一个窗口，只是文字和接口不同
const MERGE=k=>k==='median'||k==='mean'?{api:'/api/'+k,title:k==='median'?t("去掉走动的人"):t("慢门效果"),help:k==='median'?t("去掉走动的人说明"):t("慢门效果说明"),
  finding:t("正在找画面没动的连拍…"),found:t("这些是画面没动的连拍："),none:t("这个项目里没有自动认出来的连拍（至少三张、参数一样、相机没动）。可以在下面自己勾。"),
  fail:t("没有合成"),done:k==='median'?t("走动的人去掉了"):t("慢门效果合成好了"),busy:t("正在合成…")}
 :k==='stack'?{api:'/api/stack',title:t("景深合成"),help:t("景深合成说明"),finding:t("正在找像是一组景深合成的照片…"),found:t("这些像是一组景深合成："),
  none:t("这个项目里没有自动认出来的景深合成（连拍、参数一样、清楚的地方在不同位置）。可以在下面自己勾。"),fail:t("没有合成"),done:t("景深合成好了"),busy:t("正在合成景深…")}
 :k==='hdrpano'?{api:'/api/hdrpano',title:t("HDR 全景"),help:t("HDR 全景说明"),finding:t("正在找像是转着相机拍的几组包围曝光…"),found:t("这些像是一组 HDR 全景："),
  none:t("这个项目里没有自动认出来的 HDR 全景（要连着两组以上、张数一样的包围曝光）。可以在下面自己勾。"),fail:t("没有拼成"),done:t("HDR 全景拼好了"),busy:t("正在合成 HDR 全景…")}
 :k==='hdr'?{api:'/api/hdr',title:t("合成 HDR"),help:t("合成 HDR 说明"),finding:t("正在找像是一组包围曝光的照片…"),found:t("这些像是一组包围曝光："),
  none:t("这个项目里没有自动认出来的包围曝光（连拍、只有曝光不同、每张差 0.6 档以上）。可以在下面自己勾。"),fail:t("没有合成"),done:t("HDR 合成好了"),busy:t("正在合成 HDR…")}
 :{api:'/api/pano',title:t("合成全景"),help:t("合成全景说明"),finding:t("正在找像是一组全景的照片…"),found:t("这些像是一组全景："),
  none:t("这个项目里没有自动认出来的全景（要至少三张、同一方向、一直往同一边转）。可以在下面自己勾。"),fail:t("没有拼成"),done:t("全景拼好了"),busy:t("正在合成全景…")};
async function panoOpen(kind='pano'){
 const back=dialogOpener(),p=P,K=MERGE(kind),head=`<h2>${K.title} <span class="q" ${action(K.help)} onclick="event.stopPropagation();helpM('${kind}')">?</span></h2>`;
 showM(`${head}<p class="mut">${K.finding}</p>`,null,back);
 const cur=modalCurrent();let runs=[];try{runs=(await api(K.api+'/suggest',{project:p.id})).runs||[]}catch{}
 if(!cur())return;
 const cs=[...document.querySelectorAll('.card')],fid=+(cs[focusIdx]?.dataset.id||p.items[0]?.id),k=Math.max(0,p.items.findIndex(i=>i.id===fid));
 const near=p.items.slice(Math.max(0,k-5),k+(kind==='hdrpano'||kind==='median'||kind==='mean'?20:7)),pre=new Set(runs.find(r=>r.includes(fid))||[fid]);
 const strip=ids=>ids.map(i=>`<img src="/thumb/${i}?s=200" alt="" style="height:56px;border-radius:3px">`).join(' ');
 renderM(`${head}
  ${runs.length?`<p>${K.found}</p>${runs.map((r,n)=>`<p class="pano-run">${strip(r)} <button class="primary" onclick="panoGo(${esc(JSON.stringify(r))},'${kind}')">${t("合成这 {n} 张",{n:r.length})}</button></p>`).join('')}`:`<p class="mut">${K.none}</p>`}
  <p>${t("自己挑（当前照片前后几张，按拍摄时间排）：")}</p>
  <div class="pano-pick">${near.map(i=>`<label title="${esc(i.name)}"><input type="checkbox" value="${i.id}" ${pre.has(i.id)?'checked':''}><img src="/thumb/${i.id}?s=200" alt="${esc(i.name)}"></label>`).join('')}</div>
  ${kind==='pano'||kind==='hdrpano'?`<p><label title="${t("拼完后四周常有弯弯的空白。不勾：裁成最大的完整矩形；勾上：少裁一些，剩下零碎的角用照片里别处的纹理补上（天空、草地、树林效果好，楼房、栏杆这种规整的东西会接不上）。")}"><input type="checkbox" id="panoFill" ${localStorage.getItem('panofill')==='1'?'checked':''} onchange="localStorage.setItem('panofill',this.checked?'1':'0')"> ${t("少裁一些，四周的空角用内容填充补上")}</label></p>`:''}
  <p id="panoMsg" class="mut" role="status"></p>
  <p><button onclick="panoGo([...document.querySelectorAll('.pano-pick input:checked')].map(x=>+x.value),'${kind}')">${t("合成勾选的照片")}</button> <button onclick="closeM()">${t("取消")}</button></p>`,'.pano-pick input')}
async function panoGo(ids,kind='pano'){const K=MERGE(kind);
 if(ids.length<2){$('#panoMsg').textContent=t("至少勾两张");return}
 const cur=modalCurrent(),r=await api(K.api,{project:P.id,ids,fill:(kind==='pano'||kind==='hdrpano')&&localStorage.getItem('panofill')==='1'});if(!cur())return;
 if(r.error){$('#panoMsg').textContent=r.error;return}
 const poll=async()=>{if(!cur())return;const s=await api('/api/import/status?job='+r.job);if(!cur())return;
  if(jobStatus(s)==='error'){renderM(`<h2>${K.fail}</h2><p>${esc(s.error)}</p><p><button onclick="panoOpen('${kind}')">${t("换几张再试")}</button> <button onclick="closeM()">${t("知道了")}</button></p>`);return}
  if(jobStatus(s)==='done'){const pid=P.id;
   renderM(`<h2>${K.done}</h2><p><img src="/thumb/${s.shot}?s=600" alt="" style="max-width:100%;max-height:50vh;border-radius:4px"></p>
    <p>${kind==='hdrpano'&&s.used===s.n?t("{w} × {h} 像素，{n} 个位置都拼上了。已经加进这个项目并选上。",{w:s.width,h:s.height,n:s.n}):kind!=='pano'&&kind!=='hdrpano'&&s.used===s.n?t("{w} × {h} 像素，{n} 张合成。已经加进这个项目并选上。",{w:s.width,h:s.height,n:s.n}):t("{w} × {h} 像素，用上了 {used} / {n} 张。已经加进这个项目并选上。",{w:s.width,h:s.height,used:s.used,n:s.n})}</p>
    ${s.used<s.n?`<p class="mut">${t("有几张和其他照片对不上，没用上。")}</p>`:''}
    <p><button class="primary" id="panoEdit">${t("去调整")}</button> <button id="panoStay">${t("留在选片")}</button></p>`);
   $('#panoEdit').onclick=async()=>{closeM();await openP(pid);lookOpen(s.shot)};
   $('#panoStay').onclick=async()=>{closeM();await openP(pid)};return}
  renderM(`<h2>${K.busy}</h2><p>${esc(s.stage_label||t(s.stage))}${s.total?t("：{done} / {total}",{done:s.done,total:s.total}):''}</p><p class="mut">${t("原尺寸拼接要一两分钟，可以先做别的。")}</p>`);setTimeout(poll,900)};poll()}

// ---- 转 90° ----
// 方向是照片本身的（和相机记的方向标记一样），所有版本一起转；后台把蒙版、去污点、裁剪一起换算
// 转过的照片地址带上次数，浏览器才会重新取图
const ROTV={},rv=id=>ROTV[id]?'&rv='+ROTV[id]:'';
async function rotate(q,id){
 if(PAGE==='edit'&&E){id=E.id;if(E.dirty&&!(await edSave(false)))return}
 if(!id)return;
 const r=await api('/api/rotate',{id,q});if(r.error){toast(r.error);return}
 ROTV[id]=(ROTV[id]||0)+1;
 const fresh=await api('/api/project?id='+P.id);if(fresh.error)return;
 P=fresh;if(PAGE==='edit'&&E&&E.id===id)lookOpen(id,true);
 document.querySelectorAll(`img[src*="/thumb/${id}?"]`).forEach(im=>{im.src=im.src.replace(/&r=\d+/,'')+'&r='+Date.now()})
 toast(q>0?t("已向右转 90°"):t("已向左转 90°"))}
document.addEventListener('keydown',e=>{
 if(!(e.ctrlKey||e.metaKey)||(e.key!=='['&&e.key!==']')||e.target.closest('input,textarea,select')||$('#m').classList.contains('on'))return;
 e.preventDefault();
 if(PAGE==='edit'&&E)rotate(e.key===']'?1:-1);
 else{const c=[...document.querySelectorAll('.card')][focusIdx];if(c)rotate(e.key===']'?1:-1,+c.dataset.id)}})
