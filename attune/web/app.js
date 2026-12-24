
{const t=new URLSearchParams(location.search).get('theme');if(['film','dark','light'].includes(t))localStorage.setItem('theme',t)}
document.documentElement.dataset.theme=localStorage.getItem('theme')||(matchMedia('(prefers-color-scheme: light)').matches?'light':'film');
const $=s=>document.querySelector(s); let P=null, filter='all', focusIdx=0;
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let LANG='zh', messages={}, languages={zh:'中文',en:'English'}, builtinStyles=new Set();
// Mac 上快捷键用 Command。⌘H 是系统的「隐藏窗口」，历史记录换成 ⌘Y，重做只用 ⌘Shift+Z
const MAC=/^Mac/.test(globalThis.navigator?.platform||'');
const keyNames=s=>MAC?s.replace(/(Ctrl\+Shift\+Z).{1,4}Ctrl\+Y/g,'$1').replace(/Ctrl\+H/g,'Ctrl+Y').replace(/Ctrl/g,'⌘'):s;
function t(key,values={}){
 const text=Object.hasOwn(messages,key)?messages[key]:key;
 if(typeof text!=='string')return text;
 return keyNames(text).replace(/\[s:(\w+)\]/g,(_,k)=>Number(values[k])===1?'':'s')
  .replace(/{(\w+)}/g,(token,k)=>Object.hasOwn(values,k)?String(values[k]):token)}
function applyLanguage(data){
 LANG=data.language||LANG;messages=data.messages||{};languages=data.languages||languages;if(document.body)document.body.dataset.drop=t("松开就导入这些照片");
 builtinStyles=new Set(data.builtin_styles||['本色']);
 document.documentElement.lang=LANG;
 document.title=t("同调 Attune Photo");winButtons();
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
 dialog.first=first;$('#mb .mx').hidden=first}
async function changeLanguage(button){
 const current=dialog;
 button.disabled=true;
 let data;
 try{data=await api('/api/language',{language:$(current.first?'#mb input:checked':'#language').value})}catch{}
 button.disabled=false;
 if(!data||data.error){if(dialog===current)$('#langError').textContent=data?.error||t("语言设置保存失败，请重试。");return}
 applyLanguage(data);
 const first=current.first;current.first=false;
 if(dialog===current)closeM();
 if(first)return startPage();
 redrawLanguage()}
function redrawLanguage(){
 if(PAGE==='home')return home();
 if(PAGE==='cull')return render();
 if(PAGE==='export'){
  const top=$('#xside').scrollTop;
  expPage();$('#xside').scrollTop=top;return}
 // 保留编辑对象、撤销栈、待保存计时器和未提交的输入，只重建控件。
 const scroll=$('.side').scrollTop;
 const images=[$('#eimg'),$('#oimg')],level=$('#lvmsg')?.textContent;
 edFrame();
 if(Z.W&&images[0].naturalWidth){
  for(const image of images)$('#'+image.id).replaceWith(image);
  if(Z.fit)zoomFit();else applyZ();
  hist(images[0])
 }else edLoad(true);
 setWbCursor();edPanel();edStrip();
 if(E.tool==='crop'&&(E.ai||level))refreshCropText(level);
 $('.side').scrollTop=scroll}
const jobStatus=s=>s.status||({'完成':'done','出错':'error'}[s.stage]||(s.error?'error':'running'));
const styleName=name=>builtinStyles.has(name)?t(name):name;
const versionName=v=>!v.user_named&&v.id==='v1'&&v.name==='本色'?t("本色"):v.name;
const slotName=name=>name==='默认'?t("默认"):name;

// 只对程序生成的文字反向匹配。文件名、项目名和用户起的风格名永远不查表。
function reasonText(text){
 // 以前的项目里存的是旧页名
 if(text.includes('\u8c03\u6574\u9875'))text=text.replace('\u8c03\u6574\u9875','\u4fee\u56fe\u9875');
 if(LANG==='zh')return text;
 const prefix='技术提示：',warning=text.startsWith(prefix);
 const body=warning?text.slice(prefix.length):text;
 const match=/^大面积过曝（(\d+(?:\.\d+)?%)）$/.exec(body);
 const translated=match?t("大面积过曝（{n}）",{n:match[1]}):t(body);
 return translated===body?text:(warning?t("技术提示："):'')+translated}
// short tag for a cull reason; the full sentence stays in the tooltip
let RTAGS=null;
function reasonTag(text){
 if(!RTAGS||RTAGS.lang!==LANG)RTAGS={lang:LANG,m:new Map([
  [t("这一组只有这一张"),t("单张")],[t("这组最后一张——你通常拍到满意才停手"),t("最后一张")],
  [t("这组里对焦最清晰"),t("最清晰")],[t("这组里最稳，没有抖动"),t("最稳")],[t("高光保留得最好"),t("高光最好")],
  [t("还没学到你的偏好，暂按清晰度和拍摄先后排第一，建议你看一眼"),t("暂按清晰度")],
  [t("最符合你以往的选片偏好"),t("合你口味")],[t("综合你的偏好排在这组第一，但和第二名差距不大，建议你看一眼"),t("略胜一筹")],
  [t("排名紧挨着入选线，看看要不要加回来"),t("差一点")],[t("地平线或竖线有点歪，修图页「裁剪」里可以一键拉直"),t("有点歪")],
  [t("整张都不清晰（可能跑焦）"),t("可能跑焦")],[t("可能有抖动或运动模糊"),t("可能抖动")],[t("大面积死黑"),t("死黑")],[t("文件读取失败"),t("读不出来")]])};
 const full=reasonText(text),prefix=t("技术提示："),warn=full.startsWith(prefix)||text.startsWith('技术提示');
 const body=full.startsWith(prefix)?full.slice(prefix.length):full;
 const over=/（(\d+(?:\.\d+)?%)）$/.exec(text);
 let tag=RTAGS.m.get(body);
 if(!tag&&over)tag=t("过曝 {n}",{n:over[1]});
 const bad=warn||[t("可能跑焦"),t("可能抖动"),t("死黑"),t("读不出来"),t("有点歪")].includes(tag)||!!over;
 return `<span class="rtag${bad?' warn':''}" title="${esc(full)}">${esc(tag||body)}</span>`}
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
// 选片页每组上面的时间：不写年和秒，窄窄一格也放得下；完整的在鼠标提示里
function shotShort(value){const m=/^(\d{4})[-:](\d\d)[-:](\d\d)[ T](\d\d:\d\d)/.exec(value||'');if(!m)return shotTime(value);
 return (LANG==='zh'?m[2]+'-'+m[3]:new Intl.DateTimeFormat(LANG,{month:'short',day:'numeric'}).format(new Date(+m[1],+m[2]-1,+m[3])))+' '+m[4]}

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
// 快捷键表：「按键|作用 · 按键|作用」排成两列
const kTable=s=>`<dl class="keys">${s.split(' · ').map(x=>x.split('|')).map(([k,d])=>`<dt>${esc(k)}</dt><dd>${esc(d)}</dd>`).join('')}</dl>`;
const HELP={
 versions:()=>`<h2>${t("调色版本")}</h2><p>${t("同一组照片可以调好几套颜色，例如一套「本色」给自己存档，一套「电影感」发朋友圈。每一套各自记住每张照片的调整，互不覆盖；导出时选导出哪一套。")}</p><p>${t("点名字切换；双击可以改名；点「＋」新建。")}</p>`,
 sync:()=>`<h2>${t("同步到勾选的照片")}</h2><p>${t("把这张的风格、强度和你的微调原样同步到你勾选的照片，同时用一句话告诉你这次调整做了什么（更亮、更暖……）。结果写进当前的调色版本，每张都还能单独再调。")}</p><p>${t("在下面的缩略图上打勾，或者按住 Ctrl 点几张、按住 Shift 选一段，Ctrl+A 全选。这里的勾只决定同步给谁，不影响「选片」和「导出」。")}</p><p>${t("<b>按每张适配（实验）</b>：不照抄数值，而是按每张照片自己的亮度和颜色重新计算调整量。我们用真实修图检验过：对大多数人的习惯，照搬反而更接近，所以默认关闭。")}</p><p>${t("全部在你的电脑上计算，照片不会上传。")}</p>`,
 status:()=>`<h2>${t("推荐、差一点入选、技术问题是什么意思？")}</h2>
 <p>${t("<b style=\"color:var(--pick)\">推荐</b>：同一组相似照片里，最符合你以往选片习惯的那一张。卡片下面会写出理由。")}</p>
 <p>${t("<b style=\"color:var(--near)\">差一点入选</b>：排名紧挨着入选线的照片。系统最拿不准的就是它们，你加回来或者不加，都能帮它更懂你。")}</p>
 <p>${t("<b style=\"color:var(--near)\">技术问题</b>：整张不清晰、明显抖动、大面积过曝等客观问题。这只是提醒，不代表照片不好——有时候你就是喜欢那种模糊。")}</p>
 <p>${t("点照片右上角的圆圈可以选中 / 取消。你每一次加回或去掉，都会被记下来，下次推荐会更像你。（不想要的话，可以在「设置」里关掉。）")}</p>
 <p class="mut">${t("我们不评判照片美不美，只学习你喜欢什么。")}</p>`,
 median:()=>`<h2>${t("去掉走动的人")}</h2><p>${t("站在同一个位置连拍几张（越多越好，隔几秒拍一张更好），每个地方取「大多数时候的样子」，走过的游客、车就消失了，只留下建筑和风景。")}</p><p>${t("一直站着不动的人去不掉；人多到某个地方一直有人挡着，也去不干净。手持可以，软件会对齐。")}</p>`,
 mean:()=>`<h2>${t("慢门效果")}</h2><p>${t("连拍几张叠在一起取平均，效果像长时间曝光：流水和海浪变成丝绸一样，云和人流变得柔和。不用带减光镜。")}</p><p>${t("张数越多越顺滑（十张以上比较明显）；快门本身太快、间隔太长时，会看出一张张叠加的痕迹。")}</p>`,
 stack:()=>`<h2>${t("景深合成")}</h2><p>${t("同一个画面，对焦在近处、中间、远处各拍一张（最好用三脚架），合成一张从前到后都清楚的照片。适合近处有花草石头的风光，和微距。")}</p><p>${t("会自动对齐（包括换对焦时画面轻微的缩放）、每个地方用最清楚的那张，再无缝地融合。结果是一张 16 位的新照片，加进这个项目，原片不动。")}</p><p>${t("合不好的情况：前后景交界处可能有一圈淡淡的虚边；风吹动的树叶、流水会有重影。")}</p>`,
 hdr:()=>`<h2>${t("合成 HDR")}</h2><p>${t("同一个画面拍暗、正常、亮几张（相机的「包围曝光」，每张差 1–2 档），合成一张天空不过曝、暗部也看得清的照片。")}</p><p>${t("会自动对齐（手持也行）、按每张曝光合适的地方合并、动了的东西只用正常那张，再把高光压回来、保留细节。结果是一张 16 位的新照片，加进这个项目，可以和别的照片一样调色、导出。原片不动。")}</p><p>${t("合不好的情况：大片移动的东西（人群、车流、海浪）可能有残影；几张之间换了位置或变了焦。")}</p>`,
 hdrpano:()=>`<h2>${t("HDR 全景")}</h2><p>${t("日出日落、室内带窗户的大场景：一张装不下宽度，也装不下明暗。每个位置用包围曝光拍一组（比如 -2、0、+2），拍完一个位置再转到下一个，相邻位置重叠三成左右。")}</p><p>${t("会先把每个位置合成一张 HDR，再拼成全景。每个位置的张数和档位要一样。比单独做 HDR、全景慢，照片多时每张会读小一点。")}</p>`,
 pano:()=>`<h2>${t("合成全景")}</h2><p>${t("站在同一个位置，转动相机拍几张，相邻两张重叠三成左右，就能拼成一张更宽（或更高）的照片。")}</p><p>${t("会自动对齐、拉直地平线、统一亮度、找不显眼的接缝，再裁掉四周的空白。结果是一张 16 位的新照片，加进这个项目，可以和别的照片一样调色、导出。原片不动。")}</p><p>${t("拼不好的情况：画面里有走动的人或车（会有重影、半截）；手持拍很近的东西（转动时前后景错位）；变了焦或换了位置。")}</p>`,
 keys:()=>`<h2>${t("快捷键")}</h2>${kTable(t("← →|移动 · 空格|选中 / 取消 · P|选中 · X 或 U|取消 · 1–5|打星，0 清除 · 加按 Shift|做完跳到下一张 · 回车|看大图 · C|对比当前组 · G|打开「修图」 · Ctrl+[ / Ctrl+]|向左 / 向右转 90° · ?|这个列表"))}<p>${t("「修图」页里还有更多快捷键，点那里的 ⌨ 查看。")}</p>`,
 migrate:()=>`<h2>${t("从老照片学习")}</h2><p>${t("你以前留下了哪些照片、怎么修的，本身就是最好的偏好数据。我们按拍摄时间把「原片」和「成片」一一对上：进了成片的就是你留下的，没进的就是你淘汰的。")}</p>
 <p>${t("学到的只是你自己的习惯，存在你的档案里；不会上传，也不会给别人用。之后你在界面里的每次增删还会继续更新它，新的不如旧的就不启用。")}</p>`,
 nine:()=>`<h2>${t("九图")}</h2><p>${t("从你已选的照片里挑出一组：优先你更可能喜欢的，同时避开太像的（同一组连拍最多一张）。分数最高的放在正中间，其余按冷暖排开。")}</p>
 <p>${t("<b>统一色调</b>：把每张的亮度和冷暖往这一组的中间值拉近一些，不会把夜景拉成白天。也可以给整组套同一个风格。")}</p>
 <p>${t("<b>配文</b>：根据拍摄时间和整体色调给几条朴素的建议，完全离线，不读位置。原图不会被改动。")}</p>`,
 profile:()=>`<h2>${t("档案是什么？")}</h2>
 <p>${t("<b>用户</b>：一台电脑可以有好几个人用，每个人一份档案，各学各的，互不影响。")}</p>
 <p>${t("<b>「本色」偏好档位</b>：导出以后，可以让「本色」学你的调色习惯。想换一种口味时点「重新开始」，会新建一个空档位；旧档位原样保留，随时可以切回去。")}</p>
 <p>${t("<b>分享</b>：单个风格用一串<b>分享码</b>，复制给朋友就行；整份档案（你的选片偏好、调色偏好和风格）用<b>文件</b>分享。导入别人的东西只会新增，不会覆盖你自己的任何东西；别人的档案导入后是只读的参考档案。")}</p>`,
 look:()=>`<h2>${t("「本色」和「风格」")}</h2>
 <p>${t("<b>本色</b>：还原你拍摄时看到的颜色和明暗，只修正过曝、欠曝和偏色，不额外加风格。它会根据你的习惯慢慢微调，越用越像你想要的样子。")}</p>
 <p>${t("它调了多少，会直接显示在下面的滑块上，你可以接着调。全部拉回 0 就是没调过的样子，双击回到本色的值。")}</p>
  <p>${t("JPG 已经由相机调过颜色，默认保持原样；想自动调整，点「明暗」旁边的「自动」。")}</p>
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
  $('#m').classList.add('on');$('#app').inert=true;titleBar()}
 const keep=focusBack(box);
  // 每个弹窗右上角一个 ✕（滚动时也停在顶上）；打开时焦点给第一个真正的控件，不给 ✕
 box.innerHTML=`<button class="mx" title="${t("关闭（Esc）")}" aria-label="${t("关闭")}" onclick="closeM()">${ICON.x}</button>`+html;dialogTitle();
 ((initial&&box.querySelector(initial))||keep?.()||dialogTabs().find(el=>!el.matches('.mx'))||dialogTabs()[0]||box).focus()}
function modal(html,back){showM(html,null,back)}
// 弹窗里再开一个：关掉就回到原来那个，里面填的东西都在
function nestM(html,initial){if(!dialog)return showM(html,initial);const box=$('#mb');
 dialog={parent:dialog,content:[...box.childNodes],back:focusBack(box)};renderM(html,initial)}
function helpM(key){
 if(!dialog)return modal(HELP[key]());
 nestM(HELP[key]())}
// 右键菜单：items 是 [文字, 要做的事, 能不能点]，'-' 是分隔线。Esc、Tab 或点别处关掉，上下键移动，关掉后焦点回到原处
let POPBACK=null;
// {stars, run} 是一排星星，点现在的星数就清除
function ctxMenu(e,items){e.preventDefault();e.stopPropagation();popClose();POPBACK=e.currentTarget||document.activeElement;
 const m=document.createElement('div');m.id='pmenu';m.setAttribute('role','menu');
 for(const it of items){if(it==='-'){m.appendChild(document.createElement('hr'));continue}
  if(it.run){const d=document.createElement('div');d.className='pstars';d.setAttribute('role','group');d.setAttribute('aria-label',t("星级"));
   for(let n=1;n<=5;n++){const b=document.createElement('button');b.setAttribute('role','menuitemradio');b.setAttribute('aria-checked',n===it.stars);b.textContent=n<=it.stars?'★':'☆';
    b.title=n===it.stars?t("清除星级"):t("{n} 星",{n});b.setAttribute('aria-label',b.title);b.onclick=()=>{popClose();it.run(n===it.stars?0:n)};d.appendChild(b)}
   m.appendChild(d);continue}
  const [n,f,ok=true]=it,b=document.createElement('button');b.setAttribute('role','menuitem');b.textContent=n;b.disabled=!ok;b.onclick=()=>{popClose();f()};m.appendChild(b)}
 document.body.appendChild(m);
 const r=POPBACK&&POPBACK.getBoundingClientRect?POPBACK.getBoundingClientRect():{left:0,bottom:0};
 const x=e.clientX||r.left,y=e.clientY||r.bottom;
 m.style.left=Math.max(4,Math.min(x,innerWidth-m.offsetWidth-4))+'px';m.style.top=Math.max(4,Math.min(y,innerHeight-m.offsetHeight-4))+'px';
 const live=()=>[...m.querySelectorAll('button:not(:disabled)')];
 m.onkeydown=ev=>{ev.stopPropagation();const l=live(),i=l.indexOf(document.activeElement);
  if(/^Arrow/.test(ev.key)){ev.preventDefault();l[(i+(/Down|Right/.test(ev.key)?1:-1)+l.length)%l.length].focus()}
  else if(ev.key==='Escape'||ev.key==='Tab'){ev.preventDefault();popClose(true)}};
 setTimeout(()=>document.addEventListener('pointerdown',popOut,true));(live()[0]||m).focus()}
function popOut(e){const m=$('#pmenu');if(m&&!m.contains(e.target))popClose()}
function popClose(back){const m=$('#pmenu');document.removeEventListener('pointerdown',popOut,true);if(!m)return;m.remove();if(back&&POPBACK&&POPBACK.isConnected)POPBACK.focus()}
function closeM(){
 // 第一次选语言还没选完，关掉就只剩空白页
 if(!dialog||AILOCK||dialog.first)return;
 const {back,parent,content}=dialog;
 dialog=parent||null;
 if(parent){
  $('#mb').replaceChildren(...content);dialogTitle();(back?.()||dialogTabs()[0]||$('#mb')).focus();return}
 MODAL++;$('#m').classList.remove('on');$('#app').inert=false;titleBar();
 focusEl(back?.()||pageFocus());
 if(HOMEOLD&&PAGE==='home')home()}
// 在用户面板里换了人：不管怎么关窗口，回到主页都要换成这个人的项目
let HOMEOLD=false;
// 输入法正在拼字：回车、Esc 是给输入法的（Safari 用 229 表示）
const ime=e=>e.isComposing||e.keyCode===229;
function dialogKey(e){
 if(e.key==='Escape'){e.preventDefault();if(!dialog.first)closeM()}
 if(e.key!=='Tab')return;
 const tabs=dialogTabs(),i=tabs.indexOf(document.activeElement);
 if(i<0||(e.shiftKey?i===0:i===tabs.length-1)){
  e.preventDefault();((e.shiftKey?tabs[tabs.length-1]:tabs[0])||$('#mb')).focus()}}
function modalCurrent(){const id=MODAL,p=P,page=PAGE;return ()=>MODAL===id&&P===p&&PAGE===page&&$('#m').classList.contains('on')}
function request(u,b){return fetch(u,b?{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(b)}:{})}
// 软件退出了、电脑刚从睡眠醒来：当成一条普通的错误交回去，界面不会停在「正在…」。任务进度多问几次再下结论
async function api(u,b){for(let k=0;;k++){try{return await (await request(u,b)).json()}catch{
 if(k<3&&u.startsWith('/api/import/status')){await new Promise(r=>setTimeout(r,700));continue}
 return {error:t("没有连上软件，请重试。")}}}}
// 风格列表：没拿到就说一声，返回 false
async function needStyles(){return window.STY?true:loadStyles()}
async function loadStyles(){const r=await api('/api/styles');
 if(!Array.isArray(r)){toast(r.error);return false}window.STY=r;return true}
function firstTime(key){const s=P&&P.settings||{}; if(s.experience==='expert')return; if(localStorage.getItem('seen_'+key))return; localStorage.setItem('seen_'+key,1); helpM(key)}
const THEMES=()=>[['film',t("胶片"),'#e8b46a'],['dark',t("暗色"),'#3a3d48'],['light',t("亮色"),'#efe6d6']];
function curTheme(){return localStorage.getItem('theme')||(matchMedia('(prefers-color-scheme: light)').matches?'light':'film')}
const SEGPOS={};
function segS(id,items,cur,label,click){const k=Math.max(0,items.findIndex(x=>x[0]===cur)),from=SEGPOS[id]??k;SEGPOS[id]=k;
 if(from!==k)setTimeout(()=>segMove(id,k),30);
 return `<span class="seg-s ${id}" id="${id}" role="radiogroup" aria-label="${label}">${items.map(([v,html],i)=>`<button role="radio" aria-checked="${i===k}" tabindex="${i===k?0:-1}" class="${i===from?'on':''}" onclick="${click}('${v}')">${html}</button>`).join('')}<span class="knob" aria-hidden="true" style="width:calc((100% - 6px)/${items.length});transform:translateX(${from*100}%)"></span></span>`}
function segMove(id,k){const el=document.getElementById(id);if(!el)return;SEGPOS[id]=k;el.querySelector('.knob').style.transform=`translateX(${k*100}%)`;
 el.querySelectorAll('button').forEach((b,i)=>{b.classList.toggle('on',i===k);b.setAttribute('aria-checked',i===k);b.tabIndex=i===k?0:-1})}
function setTheme(t){localStorage.setItem('theme',t);document.documentElement.dataset.theme=t;segMove('tnav',THEMES().findIndex(x=>x[0]===t));titleBar()}
// 桌面窗口的标题栏跟顶栏同色；弹窗打开、页面变暗时一起变暗
function titleBar(){const f=window.pywebview?.api?.title_color;if(!f)return;
 const c=getComputedStyle(document.documentElement),k=$('#m').classList.contains('on')?1/3:1;
 const hex=v=>'#'+[1,3,5].map(i=>Math.round(parseInt(c.getPropertyValue(v).trim().slice(i,i+2),16)*k).toString(16).padStart(2,'0')).join('');
 f(hex('--hd'),hex('--fg'))}
// 桌面窗口没有系统标题栏：右上角的最小化、最大化、关闭自己画。窗口程序说没去掉（旧系统），就不画，免得有两排
const FRAMED=new URLSearchParams(location.search).get('frame')==='1';
if(FRAMED)document.documentElement.classList.add('framed');
const winDo=act=>window.pywebview?.api?.win?.(act);
function winButtons(){if(!FRAMED)return;const max=document.documentElement.classList.contains('maxed');
 $('#win').innerHTML=[['min',t("最小化"),'<svg viewBox="0 0 12 12"><path d="M1 6.5h10"/></svg>'],['max',max?t("还原"):t("最大化"),'<svg class="r1" viewBox="0 0 12 12"><rect x="1.5" y="1.5" width="9" height="9" rx="1"/></svg><svg class="r2" viewBox="0 0 12 12"><rect x="1.5" y="3.5" width="7" height="7" rx="1"/><path d="M4 3.5v-1a1 1 0 0 1 1-1h4.500a1 1 0 0 1 1 1V7a1 1 0 0 1-1 1h-1"/></svg>'],['close',t("关闭"),'<svg viewBox="0 0 12 12"><path d="M1.500 1.500l9 9M10.500 1.500l-9 9"/></svg>']]
  .map(([k,n,i])=>`<button tabindex="-1" title="${n}" aria-label="${n}" onclick="winDo('${k}')">${i}</button>`).join('')}
async function winState(){if(!FRAMED)return;const s=await winDo('state');if(s===undefined)return;
 const c=document.documentElement.classList;c.toggle('framed',!!s);c.toggle('maxed',s==='max');winButtons()}
if(FRAMED){addEventListener('resize',winState);$('#wtop').addEventListener('pointerdown',e=>{if(e.button===0){e.preventDefault();winDo('top')}})}
addEventListener('pywebviewready',()=>{titleBar();winState()});
// 滚动的是顶栏下面那块，不是整个页面：没有点过里面的东西时，翻页键也要能用
addEventListener('keydown',e=>{const el=$('#app'),page=el.clientHeight*.9;
 if(e.defaultPrevented||dialog||document.activeElement!==document.body||e.ctrlKey||e.altKey||e.metaKey)return;
 const by={PageDown:page,PageUp:-page,Home:-1e7,End:1e7,...(PAGE==='home'?{ArrowDown:60,ArrowUp:-60}:{})}[e.key];
 if(by&&el.scrollHeight>el.clientHeight){e.preventDefault();el.scrollBy(0,by)}});
// 顶栏有一行的、两行的，窗口窄了还会换行：内容从它的实际高度下面开始
if(window.ResizeObserver&&window.MutationObserver){
 const size=new ResizeObserver(([x])=>setHead(x.target)),setHead=h=>document.documentElement.style.setProperty('--hh',h.offsetHeight+'px');
 new MutationObserver(()=>{const h=$('#app>header');size.disconnect();if(h){setHead(h);size.observe(h)}}).observe($('#app'),{childList:true})}
// 选片卡片正好排满一行，右边不留一大块空
if(window.ResizeObserver)new ResizeObserver(([x])=>{const w=x.contentRect.width-32,n=Math.max(1,Math.floor((w+10)/246)),cw=Math.min(320,Math.floor((w+10)/n)-26);
 document.documentElement.style.setProperty('--cw',cw+'px')}).observe($('#app'));
const themeBar=()=>segS('tnav',THEMES().map(([k,n,c])=>[k,`<i aria-hidden="true" style="background:${c}"></i>${n}`]),curTheme(),t("界面配色"),'setTheme');
// ---- 反馈：内容全部看得见、能改，由用户自己发出去 ----
const JSERR=[];
const hidePaths=s=>String(s).replace(/[A-Za-z]:[\\/][^\n"']*|\/(?:Users|home|Volumes)\/[^\n"']*/g,'…').slice(0,160);
addEventListener('error',e=>{JSERR.push(`page: ${hidePaths(e.message)} @ ${String(e.filename||'').split('/').pop().split('?')[0]}:${e.lineno}`);if(JSERR.length>8)JSERR.shift()});
addEventListener('unhandledrejection',e=>{JSERR.push('page: '+hidePaths(e.reason&&e.reason.message||e.reason));if(JSERR.length>8)JSERR.shift()});
let FB={};
async function feedbackOpen(){const back=dialogOpener();let r;r=await api('/api/feedback');if(r.error)r={info:'',github:'',email:''}
 FB=r;const kinds=[['bug',t("遇到问题")],['idea',t("想要的功能")],['taste',t("推荐或颜色不合心意")]],d=JSON.parse(localStorage.getItem('fb_draft')||'{}');
 showM(`<h2>${t("反馈")}</h2><p class="mut">${t("写好后由你自己发出去。程序不会联网，也不会自动发送任何东西。")}</p>
  <p class="fbk">${kinds.map(([k,n])=>`<label><input type="radio" name="fbk" value="${k}" ${(d.kind||'bug')===k?'checked':''} onchange="fbKeep()"> ${n}</label>`).join('')}</p>
  <p><textarea id="fbT" rows="6" maxlength="4000" aria-label="${t("反馈内容")}" placeholder="${t("当时在做什么？希望是什么样？实际是什么样？")}" oninput="fbKeep()">${esc(d.text)}</textarea></p>
  <p><label><input type="checkbox" id="fbO" checked onchange="$('#fbI').hidden=!this.checked"> ${t("附上诊断信息（下面就是全部内容，可以直接改）")}</label></p>
  <textarea id="fbI" class="mono" rows="6" aria-label="${t("诊断信息")}">${esc([r.info,...JSERR].filter(Boolean).join('\n'))}</textarea>
  <p class="mut small">${t("只有软件版本、系统和出错的代码位置，没有照片、文件名、文件夹路径和你的名字。")}</p>
  <p id="fbM" role="status" class="small"></p>
  <div class="mfoot">${r.github?`<button onclick="fbSend('github')">${t("到 GitHub 提交（公开）")}</button>`:''}${r.email?`<button onclick="fbSend('email')">${t("写邮件")}</button>`:''}<button onclick="fbSave()">${t("存成文件")}</button><button class="primary" onclick="fbCopy()">${t("复制全部")}</button></div>`,'#fbT',back)}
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
async function home(){PAGE='home';NJ=null;HOMEOLD=false;route('');
 const n=++OPENN,d=await api('/api/projects');if(PAGE!=='home'||n!==OPENN)return;
 if(d.error){toast(d.error);if(!HOME)return}else HOME=d;
 if(!HOME.experience){askExp();}else modelsAsk();
 renderHome()}
function renderHome(){
 const d=HOME;
 put($('#app'),`<header><h1><img class="logo" src="/web/icon.svg" alt="">${t("同调")} <span class="mut" lang="en" ${LANG==="zh"?"":"hidden"} style="font-size:.7em;font-weight:400">Attune Photo</span></h1>
 <input class="search" id="hq" placeholder="${t("搜索项目、日期、相机参数…")}" aria-label="${t("搜索项目")}" value="${esc(HQ)}" oninput="HQ=this.value;rolls()">
 <span class="grow"></span><button class="hic" onclick="feedbackOpen()" title="${t("反馈")}" aria-label="${t("反馈")}">${ICON.chat}</button><button class="hic" onclick="SETCAT='gen';SETTOP=0;SETHOLD=false;profOpen()" title="${t("设置")}" aria-label="${t("设置")}">${ICON.gear}</button><button class="hic" id="me" onclick="userOpen()" title="${esc(meName())}" aria-label="${t("用户：{n}",{n:esc(meName())})}">${face(d.user)}</button></header>
 <div class="home"><div class="drop">
  <svg width="34" height="34" viewBox="0 0 24 24" fill="none" stroke-width="1.8" aria-hidden="true"><path d="M12 15V3M7 8l5-5 5 5M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4"/></svg>
  <b style="font-size:16px">${t("放进新的一卷")}</b>
  <button class="primary" onclick="impOpen()">${t("＋ 导入照片")}</button></div>
 <div class="rolls" id="rolls"></div></div>`,pageFocus);
 rolls()}
const MONTHS=['一','二','三','四','五','六','七','八','九','十','十一','十二'];
function rolls(){const d=HOME,q=HQ.trim().toLowerCase();
 const broken=d.broken?`<p class="warnbar" role="status"><span class="wi" aria-hidden="true">!</span><span class="wt">${t("有 {n} 个项目的记录损坏了，打不开。其他项目和原片不受影响。",{n:d.broken})}</span><button onclick="feedbackOpen()">${t("反馈")}</button></p>`:'';
 const ps=d.projects.filter(p=>!q||[p.name,p.day,p.created,p.exif].join(' ').toLowerCase().includes(q));
 if(!d.projects.length){$('#rolls').innerHTML=broken+`<p class="mut">${t("还没有项目。点左边「导入照片」，选一个照片文件夹就开始。")}</p>
  <p class="mut small">${t("以前修过很多图？")}<a href="#" onclick="event.preventDefault();migOpen()">${t("从老照片学习我的习惯")}</a>${t("，一次就能学会你的选片和调色偏好（以后也可以在「设置」里找到）。")}</p>`;return}
 if(!ps.length){$('#rolls').innerHTML=`<p class="mut">${t("没有找到和「{HQ}」有关的项目。",{HQ:esc(HQ)})}</p>`;return}
 let h=broken,last='';
 for(const p of ps){const day=p.day||p.created.slice(0,10);const m=day.slice(0,7);
  if(m!==last){h+=`<div class="month">${t("{n} · {m}月",{n:day.slice(0,4),m:LANG==='zh'?MONTHS[+day.slice(5,7)-1]:new Intl.DateTimeFormat(LANG,{month:'long'}).format(new Date(2000,+day.slice(5,7)-1,1))})}</div>`;last=m}
  const status=p.exported?t("已导出 · 已选 {selected}",{selected:p.selected}):t("已选 {selected} · 推荐 {picks}",{selected:p.selected,picks:p.picks});
  h+=`<div class="roll" onclick="openP('${esc(p.id)}')" oncontextmenu="rollMenu(event,${esc(JSON.stringify(p.id))})"><div class="meta" ${action(t("打开项目：{name}，{n} 张，{status}",{name:p.name,n:p.n,status}))} data-focus="roll-${esc(p.id)}"><b>${esc(p.name)}</b><div>${t("{n} 张 · {status}",{n:p.n,status})}</div><div>${esc(p.exif)}</div></div>
  <div class="stripw"><div class="strip">${p.thumbs.map(t=>`<img hidden loading="lazy" src="/thumb/${t}?s=200" alt="">`).join('')}</div></div>
  <button class="rmore" aria-haspopup="menu" title="${t("更多操作")}" aria-label="${t("更多操作：{n}",{n:esc(p.name)})}" onclick="rollMenu(event,${esc(JSON.stringify(p.id))})">${ICON.more}</button></div>`}
 $('#rolls').innerHTML=h;stripFit();
 if(window.ResizeObserver){STRIPS?.disconnect();STRIPS=new ResizeObserver(stripFit);STRIPS.observe($('#rolls'))}}
// 点项目就打开；改名、删除在右键和「⋯」里
function rollMenu(e,id){const p=HOME.projects.find(p=>p.id===id),c=e.currentTarget;
 ctxMenu(e,[[t("打开"),()=>openP(id)],[t("重命名"),()=>ren(id,p.name)],'-',[t("删除"),()=>delP(id,p.name)]]);
 if(c.matches('.roll'))POPBACK=c.querySelector('.meta')}
// 主页的照片条：窗口多宽就放几张，照片大小不变。先放头尾，再往最大的空档里补，这样变宽只会插进新的，已经在的不动
let STRIPS=null;
function stripOrder(n){const out=n>1?[0,n-1]:n?[0]:[];
 while(out.length<n){const s=[...out].sort((a,b)=>a-b);let at=0,gap=0;for(let i=1;i<s.length;i++)if(s[i]-s[i-1]>gap){gap=s[i]-s[i-1];at=s[i-1]}out.push(at+(gap>>1))}
 return out}
function stripFit(){const all=[...document.querySelectorAll('.stripw')].map(w=>[w,w.clientWidth]);
 for(const [w,width] of all){const imgs=[...w.querySelectorAll('img')],k=Math.max(2,Math.floor((width-14+5)/97));
  stripOrder(imgs.length).forEach((i,rank)=>{imgs[i].hidden=rank>=k})}}
// Drag and drop: the desktop window (pywebview) passes full paths of dropped files/folders to attuneDrop; a plain browser can't see paths
// 放下以后弹窗已经关了或换了，就不再理会这次拖放
window.attuneDrop=paths=>{if(!paths||!paths.length)return;document.body.classList.remove('dropping');
 if('at' in DROP&&DROP.at!==dialog)return;
 if(dialog)return DROP.id&&dzTake(DROP.id,paths,DROP.dirs);impOpen(PAGE==='cull'&&P?P.id:'',paths)};
const _hasFiles=e=>e.dataTransfer&&[...e.dataTransfer.types].includes('Files');
// 弹窗开着时只能放进弹窗里的框：放在哪个框上就给哪个，没对准就给第一个还空着的；都放好了就不动
const dzAt=el=>{const all=[...$('#mb').querySelectorAll('[data-dz]')];return el?.closest?.('[data-dz]')||all.find(z=>!DZ[z.dataset.dz].path)||(all.length===1?all[0]:null)};
const dzOver=z=>document.querySelectorAll('.frame.over').forEach(x=>x!==z&&x.classList.remove('over'))||z?.classList.add('over');
let DROP={};
addEventListener('dragover',e=>{if(!_hasFiles(e))return;e.preventDefault();
 if(!dialog)return document.body.classList.add('dropping');const z=dzAt(e.target);dzOver(z);e.dataTransfer.dropEffect=z?'copy':'none'});
addEventListener('dragleave',e=>{if(!e.relatedTarget){document.body.classList.remove('dropping');dzOver()}});
addEventListener('drop',e=>{document.body.classList.remove('dropping');dzOver();if(!_hasFiles(e))return;e.preventDefault();
 const dirs=[...e.dataTransfer.items].filter(i=>i.kind==='file').map(i=>i.webkitGetAsEntry?.()?.isDirectory);
 DROP={at:dialog,id:dialog?dzAt(e.target)?.dataset.dz:'',dirs:dirs.every(d=>typeof d==='boolean')?dirs:[]};
 if(!window.pywebview)toast(t("在浏览器里打开时没法拖入，请点按钮选择"))});
// 放文件夹或文件的框（胶片格）：拖进来，或者点按钮选。o：path 现在的路径，hint 空着时的提示，file 要文件，on 选好以后做什么，take 自己接收全部路径
const DZ={};
function dz(id,o){DZ[id]=o;return `<div class="reel"><div class="frame" id="dz-${id}" data-dz="${id}">${dzIn(id)}</div></div>`}
function dzIn(id){const z=DZ[id],p=z.path;
 return `${UPICON}<div class="what" title="${esc(p||'')}">${p?`<b>${esc(impBase(p)||p)}</b>`:z.hint}</div><button onclick="dzPick('${id}')">${p?t("换一个…"):z.file?t("选择文件…"):t("选择文件夹…")}</button>`}
function dzSet(id,path){const z=DZ[id];if(z.keep!==false)z.path=path;$('#dz-'+id).innerHTML=dzIn(id);z.on?.(path)}
function dzTake(id,paths,dirs=[]){const z=DZ[id];if(!z||!$(`[data-dz="${id}"]`))return;if(z.take)return z.take(paths);
 const i=dirs.indexOf(!z.file);if(dirs.length&&i<0)return toast(z.file?t("这里要放一个文件"):t("这里要放一个文件夹"));dzSet(id,paths[Math.max(0,i)]||paths[0])}
async function dzPick(id){const z=DZ[id],b=$(`#dz-${id} button`),current=modalCurrent();b.disabled=true;
 const r=await api('/api/pickdir',{start:z.file?'':z.path||'',purpose:z.purpose||''});if(DZ[id]!==z||!current()||!$('#dz-'+id))return;b.disabled=false;
 if(r.error)return toast(r.error);if(r.path)dzSet(id,r.path)}
// ---- 后台任务：进度弹窗和取消 ----
const stopIn=s=>s.cancelling?t("正在取消…"):t("取消");
const stopBtn=(job,s={})=>`<button class="stop" ${s.cancelling?'disabled':''} onclick="jobStop('${job}',this)">${stopIn(s)}</button>`;
function jobStop(job,b){b.disabled=true;b.textContent=t("正在取消…");api('/api/job/cancel',{job})}
// 每次轮询只改文字和进度条，不重画按钮：重画会让正按下的那一下点不上
function progM(job,title,s,note='',bg=false){const k=`#mb [data-job="${job}"]`;
 const line=`${esc(s.stage_label||t(s.stage))}${s.total?t("：{done} / {total}",{done:s.done,total:s.total}):''}`,pct=s.total?Math.min(100,100*(s.done+(s.part||0))/s.total):0;
 if(!$(k))renderM(`<div class="dlg" data-job="${job}"><h2>${title}</h2><p class="pgl"></p><div class="bar"><i style="width:0"></i></div>${note?`<p class="mut small">${note}</p>`:''}<div class="mfoot">${bg?`<button class="ghost" onclick="closeM()">${t("放到后台")}</button>`:''}${stopBtn(job,s)}</div></div>`,'.mfoot button');
 const box=$(k);if(!box)return;box.querySelector('.pgl').innerHTML=line;box.querySelector('.bar i').style.width=pct+'%';
 const b=box.querySelector('.stop');b.disabled=!!s.cancelling;b.textContent=stopIn(s)}
// 导入、学习放到后台以后：做完说一声
async function jobBg(job,done){const s=await api('/api/import/status?job='+job),st=jobStatus(s);
 if(st==='running')return setTimeout(()=>jobBg(job,done),1500);
 if(st==='cancelled')return toast(t("已取消"));
 if(st==='error')return toast(t("没有完成：{error}",{error:s.error}));
 toast(done);
 // 正在修图或准备导出：新合成的那张也收进来，手上的调整不动
 if((PAGE==='edit'||PAGE==='export')&&P&&P.id===s.project){const q=P,{edits,vedits,versions,active_version,edited,...rest}=await api('/api/project?id='+encodeURIComponent(q.id));
  if(P!==q||rest.error)return;Object.assign(P,rest);if(PAGE==='edit'&&E)edStrip();else if(PAGE==='export'&&!dialog){xGrid();xSide()}return}
 if(dialog)return;
 if(PAGE==='home')home();else if(PAGE==='cull'&&P&&P.id===s.project){const p=await api('/api/project?id='+encodeURIComponent(P.id));if(!dialog&&PAGE==='cull'&&P.id===p.id){P=p;render()}}}
// ---- 统一样式的「填个名字」和「确认一下」 ----
function askText(title,value,ok,fn,{max=80,ph=''}={}){nestM(`<div class="dlg"><h2>${title}</h2><input id="aT" class="fi" maxlength="${max}" value="${esc(value)}" placeholder="${esc(ph)}" aria-label="${title}">
 <div class="mfoot"><button class="ghost" onclick="closeM()">${t("取消")}</button><button id="aO" class="primary">${ok}</button></div></div>`,'#aT');
 const go=()=>{const v=$('#aT').value.trim();if(!v)return $('#aT').focus();closeM();fn(v)};
 $('#aO').onclick=go;$('#aT').onkeydown=e=>{if(e.key==='Enter'&&!ime(e)){e.preventDefault();go()}};$('#aT').select?.()}
function askSure(title,text,ok,fn,kind='danger'){nestM(`<div class="dlg"><h2>${title}</h2><p class="mut">${text}</p>
 <div class="mfoot"><button class="ghost" onclick="closeM()">${t("取消")}</button><button id="aO" class="${kind}">${ok}</button></div></div>`,'.ghost');
 $('#aO').onclick=()=>{closeM();fn()}}
let IMPI=null,IMPF='';   // full paths of dropped files / folders; the folder chosen with the picker
const todayName=()=>{const d=new Date(),y=d.getFullYear(),m=d.getMonth()+1;   // same format as the server's default project name
 return LANG==='en'?`${['January','February','March','April','May','June','July','August','September','October','November','December'][m-1]} ${d.getDate()}, ${y}`:t("{y}年{m}月{d}日",{y,m,d:d.getDate()})};
const UPICON=`<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 15V4M7 9l5-5 5 5M5 15v3a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-3"/></svg>`;
const impBase=s=>s.replace(/[\\/]+$/,'').split(/[\\/]/).pop();
function impFrame(){const what=IMPI?(IMPI.length===1?esc(impBase(IMPI[0])):t("{name} 等 {n} 项",{name:esc(impBase(IMPI[0])),n:IMPI.length})):IMPF?esc(impBase(IMPF)):'';
 return `${UPICON}<div class="what">${what?`<b>${what}</b>`:t("把照片或文件夹拖到这里")}</div>${IMPI?'':`<button id="impPick" onclick="impPick()">${IMPF?t("换一个…"):t("选择文件夹…")}</button>`}`}
// 放进来以后马上看一眼格式：RAW 和 JPG 都有才问要哪种，只有一种就什么都不显示
let IMPQ=null,IMPM=null;
function impCheck(){IMPM=null;$('#impK').innerHTML='';if(!IMPI&&!IMPF){IMPQ=null;return}
 const q=IMPQ=api('/api/import/check',IMPI?{items:IMPI}:{folder:IMPF}).then(r=>{if(IMPQ!==q)return;IMPQ=null;if(r.error||!r.raw||!r.jpg||!$('#impK'))return;IMPM=r;
  const row=(v,n,s)=>`<label><input type="radio" name="impk" value="${v}" ${v?'':'checked'}><span class="ot"><b>${n}</b><small>${s}</small></span></label>`,k=n=>t("{n} 张",{n});
  $('#impK').innerHTML=`<span class="fl">${t("里面有 RAW，也有 JPG，要导入哪些？")}</span><div class="opt" role="radiogroup" aria-label="${t("导入哪些格式")}">${row('',t("都导入"),r.all<r.raw+r.jpg?t("{n} 张，同名的 RAW 和 JPG 算一张",{n:r.all}):k(r.all))}${row('raw',t("只导入 RAW"),k(r.raw))}${row('jpg',r.other?t("只导入 JPG 等图片"):t("只导入 JPG"),k(r.jpg))}</div>`})}
async function impOpen(into,items){const back=dialogOpener(),was=MODAL,page=PAGE,r=await api('/api/projects');if(MODAL!==was||PAGE!==page)return;if(r.error)return toast(r.error);const list=r.projects;IMPI=items&&items.length?items:null;IMPF='';
 IMPQ=IMPM=null;
 DZ.imp={take:paths=>{IMPI=paths;IMPF='';$('#impF').innerHTML=impFrame();impCheck()}};
 showM(`<div class="dlg"><h2>${t("放进新的一卷")}</h2>
 <div class="reel"><div class="frame" id="impF" data-dz="imp">${impFrame()}</div></div>
  <div id="impK"></div>
 <div class="g2"><label><span class="fl">${t("导入到")}</span><select id="impI" class="fi" onchange="$('#impNp').hidden=!!this.value"><option value="">${t("新项目")}</option>${list.map(p=>`<option value="${esc(p.id)}" ${p.id===into?'selected':''}>${esc(p.name)}${t("（{n} 张）",{n:p.n})}</option>`).join('')}</select></label>
 <label id="impNp" ${into?'hidden':''}><span class="fl">${t("项目名")}</span><input id="impN" class="fi" maxlength="80" placeholder="${esc(todayName())}"></label></div>
 <p id="impMsg" class="mut small"></p>
 <div class="mfoot"><button class="ghost" onclick="closeM()">${t("取消")}</button><button id="impB" class="primary" onclick="impGo()">${t("开始导入")}</button></div></div>`,IMPI?'#impN':'#impPick',back);if(IMPI)impCheck()}
async function impPick(){const b=$('#impPick'),current=modalCurrent();b.disabled=true;
 const r=await api('/api/pickdir',{start:IMPF,purpose:'import'});if(!current())return;$('#impMsg').textContent='';
 if(r.error){b.disabled=false;$('#impMsg').textContent=r.error;return}if(r.path)IMPF=r.path;$('#impF').innerHTML=impFrame();if(r.path)impCheck()}
async function impGo(){const current=modalCurrent(),into=$('#impI').value,name=into?'':(($('#impN')||{}).value||'').trim();
 if(!IMPI&&!IMPF){$('#impMsg').textContent=t("先选一个照片文件夹");return}
 const b=$('#impB');if(b.disabled)return;b.disabled=true;
 // 还没看完格式就点了开始：等一下，两种都有就停下来让用户选
 if(IMPQ){$('#impMsg').textContent=t("正在看里面有哪些格式…");while(IMPQ){await IMPQ;if(!current())return}$('#impMsg').textContent='';if(IMPM){b.disabled=false;$('#impK input').focus();return}}
 const kind=IMPM?document.querySelector('#impK input:checked').value:'',body=IMPI?{items:IMPI}:{folder:IMPF};if(kind)body.kind=kind;
 const r=await api('/api/import',Object.assign(body,{into,name}));
 if(!current())return r.job&&jobBg(r.job,t("导入完成"));
 if(r.error){b.disabled=false;$('#impMsg').textContent=r.error;return}
 const bg=()=>jobBg(r.job,t("导入完成"));
 const poll=async()=>{if(!current())return bg();const s=await api('/api/import/status?job='+r.job);
  if(!current())return bg();
  if(jobStatus(s)==='cancelled'){closeM();return toast(t("已取消导入，原片没有改动。"))}
  if(jobStatus(s)==='done'){
   if(into&&!s.skipped_total){renderM(`<h2>${t("导入完成")}</h2><p>${s.added?t("新加了 {n} 张，项目里现在一共 {m} 张。新照片里推荐的已经选上。",{n:s.added,m:s.n}):t("这些照片已经都在项目里了，没有新加。")}</p><p><button id="impDone" class="primary">${t("打开项目")}</button></p>`);$('#impDone').onclick=()=>{openP(s.project,current)};return}
   if(!s.skipped_total){openP(s.project,current);return}
   renderM(`<h2>${t("导入完成")}</h2><details class="mut"><summary>${t("有 {n} 个文件没法读，已跳过",{n:s.skipped_total})}</summary>
    <ul>${s.skipped.map(x=>`<li>${t("{file}：{why}",{file:esc(x.file),why:esc(x.why)})}</li>`).join('')}</ul>
    ${s.skipped_total>s.skipped.length?`<p>${t("这里只列出前 {n} 个文件。",{n:s.skipped.length})}</p>`:''}</details>
    <p><button id="impDone" class="primary">${t("打开项目")}</button></p>`);
   $('#impDone').onclick=()=>{openP(s.project,current)};return}
  if(jobStatus(s)==='error'){renderM(`<h2>${t("导入没有完成")}</h2><p>${esc(s.error)}</p><p><button onclick="feedbackOpen()">${t("反馈这个问题")}</button> <button onclick="closeM()">${t("知道了")}</button></p>`);return}
  progM(r.job,t("正在导入…"),s,t("第一次分析每张照片要一点时间，之后会很快。"),true);setTimeout(poll,800)};poll()}
function migOpen(){showM(`<h2>${t("从老照片学习")} <span class="q" ${action(t("从老照片学习说明"))} onclick="event.stopPropagation();helpM('migrate')">?</span></h2>
 <p>${t("如果你以前就有「相机原片」和「修好的成片」，指给我这两个文件夹，就能直接学到你的选片和调色习惯，不用从零做题。")}</p>
 <div class="fld"><span class="fl">${t("原片文件夹（存储卡备份，RAW 或 JPG）")}</span>${dz('mgC',{hint:t("把文件夹拖到这里"),purpose:'import'})}</div>
 <div class="fld"><span class="fl">${t("成片文件夹（你导出的成片）")}</span>${dz('mgF',{hint:t("把文件夹拖到这里"),purpose:'import'})}</div>
 <p><label><input type="checkbox" id="mgB" checked> ${t("同时学习「本色」调色偏好（需要 RAW 原片，多花 10–20 分钟）")}</label></p>
 <p class="mut small">${t("只分析这两个文件夹，原图不会被改动。照片越多学得越准；时间主要花在第一次分析画面上（大约每分钟 300–400 张）。")}</p>
 <p id="mgMsg" class="mut"></p><p><button onclick="closeM()">${t("取消")}</button><button id="mgG" class="primary" onclick="migGo()">${t("开始")}</button></p>`,'#dz-mgC button')}
async function migGo(){const cards=DZ.mgC.path,finals=DZ.mgF.path;if(!cards||!finals){$('#mgMsg').textContent=t("两个文件夹都要选。");return}
 const b=$('#mgG');if(b.disabled)return;b.disabled=true;
 const current=modalCurrent(),r=await api('/api/migrate',{cards,finals,color:$('#mgB').checked});
 if(!current())return r.job&&jobBg(r.job,t("从老照片学好了"));
 if(r.error){b.disabled=false;$('#mgMsg').textContent=r.error;return}
 const bg=()=>jobBg(r.job,t("从老照片学好了"));
 const poll=async()=>{if(!current())return bg();const s=await api('/api/import/status?job='+r.job);
  if(!current())return bg();
  if(jobStatus(s)==='cancelled'){if(!s.head){closeM();return toast(t("已取消，偏好没有改动。"))}
   renderM(`<h2>${t("已取消")}</h2><p>${esc(s.head)}</p><p class="mut">${t("取消时还没学完「本色」偏好，那部分没有改动。")}</p><p><button onclick="closeM()">${t("好")}</button></p>`);return}
  if(jobStatus(s)==='done'){const x=s.result;renderM(`<h2>${t("学好了")}</h2><p>${t("原片 {cards} 张，成片 {finals} 张，其中 {matched} 张原片找到了对应的成片。",{cards:x.cards,finals:x.finals,matched:x.matched})}</p>
   <p>${esc(x.head)}</p>${x.color?`<p>${esc(x.color)}</p>`:''}<p class="mut">${t("以后导入新照片时会自动用上。你在界面里的每次增删也会继续让它更懂你。")}</p><p><button onclick="closeM();home()">${t("好")}</button></p>`);return}
  if(jobStatus(s)==='error'){renderM(`<h2>${t("没有完成")}</h2><p>${esc(s.error)}</p><p><button onclick="feedbackOpen()">${t("反馈这个问题")}</button> <button onclick="closeM()">${t("知道了")}</button></p>`);return}
  progM(r.job,t("正在学习…"),s,t("可以先去做别的，关掉这个窗口也会在后台继续（不要关闭程序）。"),true);setTimeout(poll,1000)};poll()}
async function reviewOpen(){const back=dialogOpener(),p=P,was=MODAL,r=await api('/api/review?project='+encodeURIComponent(p.id));if(P!==p||PAGE!=='cull'||MODAL!==was)return;if(r.error)return toast(r.error);
 modal(`<h2>${t("拍摄复盘 · {name}",{name:esc(P.name)})}</h2>${r.sections.map(s=>`<p><b>${esc(s.title)}</b></p>${s.lines.map(l=>`<p class="mut" style="margin:.2em 0 .2em 1em">${esc(l)}</p>`).join('')}`).join('')}
 <p class="mut" style="margin-top:1em">${t("只说事实，不评判照片好不好看。")}</p>`,back)}
let NJ=null;
async function nineOpen(){const p=P,back=dialogOpener();if(!(await needStyles())||P!==p||PAGE!=='cull')return;
 NJ=null;
 showM(`<h2>${t("九图")} <span class="q" ${action(t("九图说明"))} onclick="event.stopPropagation();helpM('nine')">?</span></h2>
 <p class="mut">${t("从已选的照片里挑一组：既多样，又像同一组。")}</p>
 ${setRow(t("照片张数"),`<select id="nN" aria-label="${t("照片张数")}">${[9,6,4,3].map(n=>`<option>${n}</option>`).join('')}</select>`)}
 ${setRow(t("整组套用的风格"),`<select id="nS" aria-label="${t("整组套用的风格")}">${styOpts()}</select>`)}
 ${setRow(t("强度"),`<input type="range" id="nT" aria-label="${t("强度")}" min="0" max="1.5" step="0.05" value="1">`)}
 ${setRow(t("统一色调"),`<input type="checkbox" role="switch" class="sw" id="nU" aria-label="${t("统一色调")}" checked>`,t("把亮度和冷暖往这一组的中间拉近一些"))}
 <p><button onclick="nineGo()">${t("生成预览")}</button> <button onclick="closeM()">${t("取消")}</button></p><div id="nOut"></div>`,'#nN',back);firstTime('nine')}
async function nineGo(){MODAL++;NJ=null;DZ.nine=null;const out=$('#nOut');const p=P,current=modalCurrent();
 const r=await api('/api/nine',{project:p.id,n:+$('#nN').value,unify:$('#nU').checked,style:$('#nS').value,strength:+$('#nT').value});
 if(!current())return r.job&&jobGone(r.job);
 if(r.error){out.textContent=r.error;return}
 const poll=async()=>{if(!current())return jobGone(r.job);const s=await api('/api/import/status?job='+r.job);if(!current())return jobGone(r.job);
  if(jobStatus(s)==='cancelled'){out.textContent=t("已取消");return}
  if(jobStatus(s)==='done'){NJ={project:p,job:r.job,modal:MODAL};out.innerHTML=`<p><img src="/nine/${r.job}" alt="${t("九图拼图预览")}" style="max-width:min(80vw,560px);max-height:60vh;border-radius:6px"></p>
   <p class="mut">${t("配文建议（只用拍摄时间和整体色调，不读位置；点一下复制）：")}</p>${s.captions.map(c=>`<p><span class="tab" ${action(t("复制配文：{c}",{c}))} onclick="navigator.clipboard&&navigator.clipboard.writeText(this.textContent);this.classList.add('on')">${esc(c)}</span></p>`).join('')}
   <div class="fld"><span class="fl">${t("导出到哪里")}</span><div id="nD"></div></div>
   <p><button id="nX" class="primary" onclick="nineExp()">${t("导出这组（01–{n}）",{n:String(s.ids.length).padStart(2,'0')})}</button></p><p id="nMsg" class="mut"></p>`;nineDest(current);return}
  if(jobStatus(s)==='error'){out.innerHTML=`<p>${esc(s.error)}</p>`;return}
  jobLine(out,r.job,`${esc(s.stage_label||t(s.stage))}… ${s.done} / ${s.total}`,s);setTimeout(poll,700)};poll()}
// 一行进度加一个取消按钮，同样只改文字
function jobLine(el,job,line,s){if(!el.querySelector(`[data-job="${job}"]`))el.innerHTML=`<p class="prow mut" data-job="${job}"><span class="pgl"></span>${stopBtn(job,s)}</p>`;
 const p=el.querySelector(`[data-job="${job}"]`),b=p.querySelector('.stop');p.querySelector('.pgl').innerHTML=line;b.disabled=!!s.cancelling;b.textContent=stopIn(s)}
// 窗口关了，结果没处放，就不用再算
const jobGone=job=>{api('/api/job/cancel',{job})};
// 九图默认放进「下载」，在里面新建一个文件夹
let ND={};
const nineFolder=()=>joinDir(DZ.nine.path,ND.sep,safeName(ND.name));
async function nineDest(current){const d=await api('/api/export/plans');if(!current())return;if(d.error)return toast(d.error);ND={sep:d.path_sep,name:P.name+' '+t("九图")};
 $('#nD').innerHTML=dz('nine',{path:d.downloads,on:()=>{$('#nP').textContent=nineFolder()}})+`<p class="mut small" id="nP" style="word-break:break-all">${esc(nineFolder())}</p>`}
async function nineExp(){if(!NJ||NJ.project!==P||NJ.modal!==MODAL)return;if(!DZ.nine)return nineDest(modalCurrent());
 const nx=$('#nX');if(nx.disabled)return;nx.disabled=true;
 const msg=$('#nMsg'),preview=NJ,current=modalCurrent(),r=await api('/api/export',{project:preview.project.id,folder:nineFolder(),xmp:false,nine:preview.job});
 if(!current())return;
 if(r.error){nx.disabled=false;msg.textContent=r.error;return}
 const poll=async()=>{if(!current())return;const s=await api('/api/import/status?job='+r.job);if(!current())return;
  if(jobStatus(s)!=='running')$('#nX').disabled=false;
  if(jobStatus(s)==='done'){msg.textContent=t("已导出 {done} 张到 {folder}",{done:s.saved??s.done,folder:s.folder});return}
  if(jobStatus(s)==='cancelled'){msg.textContent=t("已取消，已经导出的 {n} 张保留着。",{n:s.saved||0});return}
  if(jobStatus(s)==='error'){msg.textContent=s.error;return}
  jobLine(msg,r.job,t("正在导出… {done} / {total}",{done:s.done,total:s.total}),s);setTimeout(poll,800)};poll()}
const inp=(id,ph)=>`<input id="${id}" class="fi" placeholder="${esc(ph)}" aria-label="${esc(ph)}">`;
const field=(label,html)=>`<label class="fld"><span class="fl">${label}</span>${html}</label>`;
// 设置里的一行：左边名称对齐，右边是控件
const psRow=(name,body)=>`<div class="psr"><span>${name}</span><div>${body}</div></div>`;
// 头像：有就显示照片，没有就显示默认的小人
const face=u=>u?.avatar?`<img class="face" src="/avatar?name=${encodeURIComponent(u.name)}&v=${u.avatar}" alt="">`:`<span class="face">${ICON.user}</span>`;
const meName=()=>HOME?.user?.label||HOME?.profile||'';
function meShow(d){const u=d.users?.find(x=>x.name===d.current);if(!u||!HOME)return;HOME.user=u;const el=$('#me');
 if(el){el.innerHTML=face(u);el.title=u.label;el.setAttribute('aria-label',t("用户：{n}",{n:u.label}))}}
async function userOpen(msg){const back=dialogOpener(),current=dialog,d=await api('/api/profile');if(current&&dialog!==current)return;if(d.error)return toast(d.error);
 const me=d.users.find(u=>u.name===d.current),ro=d.settings.read_only,others=d.users.filter(u=>u!==me);meShow(d);
 showM(`<div class="dlg"><h2>${t("用户")}</h2>
 <div class="me">${ro?face(me):`<button class="mepic" onclick="$('#avF').click()" title="${t("更换头像")}" aria-label="${t("更换头像")}">${face(me)}<span class="cam" aria-hidden="true">${ICON.cam}</span></button><input type="file" id="avF" accept="image/*,.heic,.heif" hidden onchange="avatarSet(this.files[0])">`}
  <div class="mein">${ro?`<b>${esc(me.label)}</b>`:`<form onsubmit="event.preventDefault();profAct('rename',{name:$('#meN').value})"><input id="meN" class="fi" maxlength="30" value="${esc(me.label)}" aria-label="${t("名字")}" oninput="$('#meS').hidden=!this.value.trim()||this.value.trim()===this.defaultValue"><button id="meS" class="primary" hidden>${t("保存")}</button></form>`}
   ${me.avatar&&!ro?`<button class="lnk" onclick="avatarSet()">${t("去掉头像")}</button>`:''}</div></div>
 ${ro?`<p class="mut">${t("这是别人分享给你的参考档案：可以用它选片、调色，但不会学习，也不会改变你自己的档案。")}</p>`:''}
 <p role="alert" class="warnt" id="meE" ${msg?'':'hidden'}>${esc(msg)}</p>
 <section class="ps"><h3>${t("切换用户")}</h3>
  ${others.map(u=>`<button class="urow" onclick="profAct('switch',{name:${esc(JSON.stringify(u.name))}})" aria-label="${t("切换用户：{n}",{n:esc(u.label)})}">${face(u)}<span>${esc(u.label)}</span></button>`).join('')}
  <button class="urow" id="nuB" onclick="this.hidden=true;$('#nuF').hidden=false;$('#pfN').focus()"><span class="face">${ICON.plus}</span><span>${t("新建用户")}</span></button>
  <form class="prow" id="nuF" hidden onsubmit="event.preventDefault();$('#pfN').value.trim()&&profAct('create',{name:$('#pfN').value})">${inp('pfN',t("名字"))}<button class="primary">${t("新建")}</button></form></section></div>`,null,back)}
function avatarSet(file){if(!file)return profAct('avatar',{});
 const fail=()=>{const el=$('#meE');if(el){el.hidden=false;el.textContent=t("这个文件不是能打开的图片，换一张试试。")}};
 if(file.size>4e7)return fail();
 const current=dialog,r=new FileReader();r.onerror=fail;r.onload=()=>{if(dialog===current)profAct('avatar',{data:r.result})};r.readAsDataURL(file)}
// 设置：左边分类，右边一行一项，改了马上生效
// 设置是一整列，左边点哪个就滚到哪一块。SETTOP 记住滚到哪了，改完一项重画时不跳回顶上
let SETCAT='gen',SETTOP=0,SETHOLD=false;
const setRow=(name,ctl,note='')=>`<div class="srow"><div><b>${name}</b>${note?`<small>${note}</small>`:''}</div><div class="sctl">${ctl}</div></div>`;
const setSwitch=(name,on,off,change)=>`<input type="checkbox" role="switch" class="sw" aria-label="${name}" ${on?'checked':''} ${off?'disabled':''} onchange="${change}">`;
function setMark(k){SETCAT=k;document.querySelectorAll('.pcat button').forEach(b=>{const on=b.dataset.cat===k;b.classList.toggle('on',on);b.setAttribute('aria-pressed',on)});}
// 点过之后先停在点的那一项：最后一块可能不够长，滚不到最顶上
function setCat(k){setMark(k);SETHOLD=true;const c=$('.pcon'),x=c.querySelector(`section[data-cat="${k}"]`);
 c.scrollTo({top:x.offsetTop,behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'})}
function setSpy(c){SETTOP=c.scrollTop;if(SETHOLD)return;const l=[...c.querySelectorAll('section[data-cat]')],end=c.scrollTop>0&&c.scrollTop+c.clientHeight>=c.scrollHeight-2;
 const x=end?l[l.length-1]:l.filter(x=>x.offsetTop<=c.scrollTop+80).pop()||l[0];if(x&&x.dataset.cat!==SETCAT)setMark(x.dataset.cat)}
async function setLang(el){const current=dialog;await changeLanguage(el);if(dialog!==current)profOpen()}
let SLOTS={list:[],label:{},on:''};
const slotLabel=n=>SLOTS.label[n]||slotName(n);
const slotMenu=n=>[[t("重命名"),()=>askText(t("档位名称"),slotLabel(n),t("保存"),v=>profAct('rename_slot',{name:n,label:v}),{max:30})],
 [t("删除"),()=>slotDel(n),SLOTS.list.length>1]];
function slotDel(n){const rest=SLOTS.list.filter(x=>x!==n),next=rest.includes('默认')?'默认':rest[0];
 askSure(t("删除档位「{name}」？",{name:esc(slotLabel(n))}),t("这个档位学到的调色偏好会一起删掉，不能恢复。")+(n===SLOTS.on?t("之后改用「{name}」。",{name:esc(slotLabel(next))}):''),t("删除"),()=>profAct('delete_slot',{name:n}))}
function slotNew(){askSure(t("重新开始？"),t("会新建一个空的档位，「本色」从头学你的口味。现在的档位会保留，随时可以切回来。"),t("重新开始"),()=>profAct('new_slot',{}),'primary')}
async function profOpen(msg){const back=dialogOpener(),current=dialog;if(!(await needStyles()))return;const d=await api('/api/profile');if(current&&dialog!==current)return;if(d.error)return toast(d.error);const s=d.settings,ro=s.read_only;
 SLOTS={list:d.slots,label:s.slot_labels||{},on:d.active_slot};
 const cats=[['gen',t("通用")],['model',t("模型")],['learn',t("学习")],['style',t("风格与分享")]],sec=(k,h)=>`<section data-cat="${k}"><h3>${cats.find(c=>c[0]===k)[1]}</h3>${h}</section>`;
 showM(`<div class="pset"><h2>${t("设置")} <span class="q" ${action(t("档案说明"))} onclick="event.stopPropagation();helpM('profile')">?</span></h2>
  ${msg?`<p class="warnt" role="alert">${esc(msg)}</p>`:''}
  ${d.damaged?.length?`<p class="warnt">${t("{list}的记录损坏了，读不出来，现在按默认的来。照片和调整都不受影响，继续用会重新学。",{list:esc(d.damaged.join(t("、")))})}</p>`:''}
  <div class="pcols"><nav class="pcat" aria-label="${t("设置")}">${cats.map(([k,n])=>`<button data-cat="${k}" class="${k===SETCAT?'on':''}" ${pressed(k===SETCAT)} onclick="setCat('${k}')">${n}</button>`).join('')}</nav><div class="pcon" onscroll="setSpy(this)" onwheel="SETHOLD=false" onpointerdown="SETHOLD=false" onkeydown="SETHOLD=false">
  ${sec('gen',setRow(t("界面语言"),languageMenu().replace('<select','<select onchange="setLang(this)"'))+`<p role="alert" id="langError" class="warnt"></p>`
   +setRow(t("界面配色"),themeBar())
   +`<div id="clRow" hidden>${setRow(t("关闭窗口时"),`<select onchange="pywebview.api.close_mode(this.value)" aria-label="${t("关闭窗口时")}"><option value="ask">${t("每次问我")}</option>${MAC?'':`<option value="min">${t("最小化")}</option>`}<option value="quit">${t("退出")}</option></select>`)}</div>`
   +setRow(t("缓存"),`<span class="mut" id="cacheN"></span><button onclick="cacheOpen()">${t("清除缓存…")}</button>`)
   +(d.channel!=='release'?setRow(t("显示实验功能"),setSwitch(t("显示实验功能"),s.experimental,ro,'setExperimental(this.checked)'),t("去污点、内容填充、全景、HDR、景深合成、去掉走动的人、慢门效果。还不太稳定。")):'')
   +setRow(t("版本"),`<button onclick="window.open('https://github.com/${d.github}/releases','_blank','noopener')">GitHub</button><button onclick="upCheck(this)">${t("检查更新")}</button>`,`<span>${d.version}${d.channel==='beta'?' '+t("测试版"):''}</span> <span id="upN" role="status"></span>`))}
  ${sec('model',mdSection())}
  ${sec('learn',setRow(t("自动学习我的选择"),setSwitch(t("自动学习我的选择"),s.learning,ro,"profAct('learning',{on:this.checked})"),t("关掉后不再记录任何操作，已学到的偏好保持不变。"))
   +(ro?'':setRow(t("从老照片学习"),`<button onclick="migOpen()">${t("开始…")}</button>`,t("用你以前的原片和成片，直接学会你的选片和调色偏好")))
   +`<h4>${t("「本色」偏好档位")}</h4><div class="slots">${d.slots.map(n=>{const j=esc(JSON.stringify(n)),l=esc(slotLabel(n)),on=n===d.active_slot;return `<div class="slot ${on?'on':''}" ${ro?'':`oncontextmenu="ctxMenu(event,slotMenu(${j}))"`}><button class="sn" ${pressed(on)} aria-label="${t("切换偏好档位：{n}",{n:l})}" onclick="${on?'':`profAct('use_slot',{name:${j}})`}"><span class="sk" aria-hidden="true">${on?ICON.check:''}</span><span>${l}</span></button>${ro?'':`<button class="sm" aria-haspopup="menu" title="${t("更多操作")}" aria-label="${t("更多操作：{n}",{n:l})}" onclick="ctxMenu(event,slotMenu(${j}))">${ICON.more}</button>`}</div>`}).join('')}
    ${ro?'':`<div class="slot"><button class="sn" onclick="slotNew()"><span class="sk" aria-hidden="true">${ICON.plus}</span><span>${t("重新开始…")}</span></button></div>`}</div>`)}
  ${sec('style',setRow(t("已导入的风格"),d.styles.map(x=>`<span class="chipt" title="${esc(styleNote(x.note))}">${esc(x.name)}</span>`).join('')||`<span class="mut">${t("还没有导入过风格")}</span>`)
   +setRow(t("分享风格"),`<select id="pfS" onchange="$('#pfC').textContent=''" aria-label="${t("要分享的风格")}">${styOpts((window.STY||[]).filter(s=>s.name!=='本色'))}</select><button onclick="profCode()">${t("生成分享码")}</button>`)+`<p id="pfC" class="mut small"></p>`
   +setRow(t("导出整份档案"),`<button onclick="location.href='/api/profile/export'">${t("导出…")}</button>`,t("学到的偏好和你的风格，不含照片和操作记录。想把「本色」分享给朋友，用这个。"))
   +`<h4>${ro?t("导入别人的档案"):t("导入风格或档案")}</h4>${dz('style',{file:true,keep:false,purpose:'style',hint:ro?t("把 .paprofile 档案文件拖到这里"):t("把 .cube、.xmp 预设、参考照片或 .paprofile 档案拖到这里"),on:v=>profImport({v})})}
   ${ro?'':`<p class="prow">${inp('pfI',t("或者粘贴分享码（PA1-…）"))}<button onclick="profImport()">${t("导入")}</button></p>`}`)}
  </div></div></div>`,current?null:'.pcat .on',back);const pc=$('.pcon');if(pc)pc.scrollTop=SETTOP;
 if(window.pywebview?.api?.close_mode)pywebview.api.close_mode('').then(m=>{const el=$('#clRow');if(el){el.hidden=false;el.querySelector('select').value=m}});
 mdRows(true);
 api('/api/cache').then(c=>{const el=$('#cacheN');if(el)el.textContent=mb(c.thumbs+c.ai)})}
// 检查更新：点了才联网问一次 GitHub；下载和安装都由用户自己来
async function upCheck(b){const current=dialog,said=x=>{$('#upN').textContent=x?'· '+x:''};b.disabled=true;said(t("正在检查…"));
 const r=await api('/api/update/check',{});if(dialog!==current)return;b.disabled=false;
 if(r.error)return said(t("连不上 GitHub，请稍后再试"));
 if(!r.newer.length)return said(t("已是最新版本"));
 said('');const many=r.newer.length>1;
 showM(`<div class="dlg"><h2>${t("有新版本 {v}",{v:esc(r.newer[0].version)})}</h2><p class="mut">${t("现在用的是 {v}",{v:esc(r.current)})}</p>
  <div class="upl">${r.newer.map(x=>(many?`<h4>${esc(x.version)}</h4>`:'')+(x.notes.length?`<ul>${x.notes.map(n=>`<li>${esc(n)}</li>`).join('')}</ul>`:'')).join('')}</div>
  <div class="mfoot"><button class="ghost" onclick="profOpen()">${t("取消")}</button><button class="primary" onclick="window.open('${esc(r.newer[0].url)}','_blank','noopener')">${t("去下载")}</button></div></div>`,'.primary')}
const mb=n=>n>=2**30?(n/2**30).toFixed(1)+' GB':n>=2**20?Math.round(n/2**20)+' MB':n?'< 1 MB':'0 MB';
async function cacheOpen(){const c=await api('/api/cache');showM(`<div class="dlg"><h2>${t("清除缓存")}</h2><p class="opt">
 <label><input type="checkbox" id="ccT" checked> <span class="ot"><b>${t("缩略图")} · ${mb(c.thumbs)}</b><small>${t("用到时会重新生成。原片所在的硬盘没插上时，会暂时看不到缩略图。")}</small></span></label>
 <label><input type="checkbox" id="ccA"> <span class="ot"><b>${t("AI 降噪结果")} · ${mb(c.ai)}</b><small>${t("用过 AI 降噪的照片，要重新算一次才能看到效果。")}</small></span></label></p>
 <p class="mut small">${t("照片、选片、调整和学到的偏好都不受影响。")}</p>
 <div class="mfoot"><button class="ghost" onclick="profOpen()">${t("取消")}</button><button class="primary" onclick="cacheGo()">${t("清除")}</button></div></div>`,'.primary')}
async function cacheGo(){const kinds=[['thumbs','#ccT'],['ai','#ccA']].filter(x=>$(x[1]).checked).map(x=>x[0]);if(!kinds.length)return;
 const current=dialog,r=await api('/api/cache/clear',{kinds});if(kinds.includes('ai'))for(const k in AIS)delete AIS[k];
 if(dialog===current)profOpen();toast(r.error||t("已清除 {n}",{n:mb(r.freed)}))}
async function profAct(act,body){if(act==='switch'||act==='create')delete (P||{}).settings;const current=dialog,r=await api('/api/profile/'+act,body);if(!r.error){window.STY=null;if(act==='switch'||act==='create'){xReset();HOMEOLD=true}}if(dialog===current)(['switch','create','rename','avatar'].includes(act)?userOpen:profOpen)(r.error)}
// importing a style whose name is already taken: save under another name, or replace the user's own one
function impClash(v,r){IMPV=v;const name=field(t("新风格的名字"),`<input id="icN" class="fi" maxlength="40" value="${esc(r.suggest)}">`);
 showM(`<div class="dlg"><h2>${t("已经有一个叫「{name}」的风格",{name:esc(r.conflict)})}</h2>
 ${r.can_overwrite?`<p class="opt"><label><input type="radio" name="icK" value="new" checked onchange="$('#icNp').hidden=false"> ${t("另存为新风格")}</label></p>
 <div id="icNp" style="margin-left:22px">${name}</div>
 <p class="opt"><label><input type="radio" name="icK" value="over" onchange="$('#icNp').hidden=true"> ${t("替换我原来的「{name}」",{name:esc(r.conflict)})}</label>
  <span class="mut small" style="display:block;margin:2px 0 0 22px">${t("已经用了这个风格的照片，颜色也会跟着变。")}</span></p>`
 :`<p class="mut">${t("「{name}」是内置风格，不能替换，只能另起一个名字。",{name:esc(r.conflict)})}</p>${name}`}
 <div class="mfoot"><button class="ghost" onclick="profOpen()">${t("取消")}</button><button class="primary" onclick="impClashGo(${esc(JSON.stringify(r.conflict))})">${t("导入")}</button></div></div>`,'#icN')}
let IMPV='';
function impClashGo(old){const over=document.querySelector('[name=icK]:checked')?.value==='over';
 profImport(over?{v:IMPV,name:old,overwrite:true}:{v:IMPV,name:$('#icN').value.trim()||old})}
async function profCode(){const name=$('#pfS').value,current=modalCurrent(),r=await api('/api/style/code',{name});if(current()&&$('#pfS').value===name)$('#pfC').textContent=r.code||r.error}
async function profImport(extra){const current=dialog,v=extra?extra.v:$('#pfI').value.trim();if(!v)return;
 const body=Object.assign(v.startsWith('PA1-')?{code:v}:{path:v},extra||{});delete body.v;
 const r=await api(v.startsWith('PA1-')?'/api/style/import_code':'/api/style/import_file',body);
 if(!r.error&&!r.conflict)window.STY=null;if(dialog!==current)return;if(r.error)return profOpen(r.error);
 if(r.conflict)return impClash(v,r);
 profOpen(r.profile?t("已导入参考档案「{name}」，点主页右上角的头像切换过去就能用。",{name:r.name}):t("已导入为新风格「{name}」。",{name:r.name}))}
// 实验功能：还在打磨、效果不稳定的功能，默认不显示（正式版里根本没有这个开关）
const EXP=()=>!!(P&&P.settings&&P.settings.experimental);
// 去污点算实验功能，收在「更多工具」里；已经去过污点的照片，关着开关也能进去改
const canHeal=()=>EXP()||!!(E&&(E.d.length||E.tool==='heal'));
const moreTools=()=>[[t("去污点（Q）"),()=>{if(E&&E.tool!=='heal')setTool('heal')}]];
async function setExperimental(on){const r=await api('/api/settings',{experimental:on});if(P&&P.settings)P.settings.experimental=!!(r&&r.experimental)}
function askExp(){showM(`<h2>${t("你以前修过图吗？")}</h2><p class="mut">${t("我们会按你的经验决定要不要主动弹出说明。")}</p>
 <p><button onclick="setExp('beginner')">${t("完全新手")}</button> <button onclick="setExp('app')">${t("用过手机修图 App")}</button> <button onclick="setExp('expert')">${t("有经验（Lightroom 等）")}</button></p>`)}
async function setExp(v){const current=dialog,r=await api('/api/settings',{experience:v});if(r.error)return toast(r.error);if(dialog===current){closeM();if(PAGE==='home')modelsAsk()}}
function ren(id,old){askText(t("项目名称"),old,t("保存"),async name=>{await api('/api/rename',{id,name});home()})}
function delP(id,name){askSure(t("删除项目「{name}」？",{name:esc(name)}),t("里面的选片和调整会一起删掉。原片和已经导出的照片不受影响。"),t("删除"),async()=>{
 const r=await api('/api/project/delete',{id});if(r.error)return toast(r.error);await home();
 toast(t("已删除「{name}」",{name}),[t("撤销"),async()=>{const x=await api('/api/project/restore',{id});if(x.error)return toast(x.error);if(PAGE==='home')home()}])})}
const firstFilter=p=>p.items.some(i=>i.status==='pick')?'pick':'all';
// 连点两个项目，或者打开到一半回了主页：只认最后一次
let OPENN=0;
async function openP(id,current){if(current&&!current())return;
 // 正在修图时打开项目（刚导入完，也可能就是这个项目）：先把手上的调整和裁剪存好，再读
 const n=++OPENN;let p;
 do{if(PAGE==='edit'&&E&&(E.dirty||E.logPending||E.tool==='crop')&&(!(await edLeave())||n!==OPENN||current&&!current()))return;
  p=await api('/api/project?id='+encodeURIComponent(id));if(n!==OPENN||current&&!current())return}while(!p.error&&PAGE==='edit'&&E&&E.dirty);
 HI.length=0;
 // 导入以后，只有 JPG 的照片可能补上了 RAW：镜头校正、AI 降噪重新问
 for(const seen of [AIS,LENS])for(const k in seen)delete seen[k];
 if(current)closeM();
 if(p.error){toast(t("打不开这个项目：它可能已经被删除，或者记录损坏了。"));return PAGE==='home'?home():undefined}
 // 刚打开项目先看推荐的；还没有推荐就看全部。在项目里刷新时保留正在看的
 if(P?.id!==p.id){MS.clear();MSA=null}
 if(PAGE==='home'||P?.id!==p.id)filter=firstFilter(p);
 P=p;NJ=null;render();if(P.auto_cull!==false)firstTime('status')}
function groups(){const g=new Map();for(const it of P.items){if(!g.has(it.group))g.set(it.group,[]);g.get(it.group).push(it)}return [...g.values()]}
function visible(it){return filter==='all'||it.status===filter||(filter==='sel'&&P.selected.includes(it.id))||(filter==='star'&&it.stars>0)}
const starText=n=>n?'★'.repeat(n):'';
// 打星：0–5，0 清除。打星的同时算已选
async function setStars(id,n){const p=P,it=p.items.find(i=>i.id===id);if(!it)return;const r=await api('/api/stars',{project:p.id,id,n});
 if(P!==p)return;if(r.error)return modal('<p>'+esc(r.error)+'</p>');
 it.stars=r.stars;if(n)picked(p,id,true);
 if(PAGE==='cull')render();else if(PAGE==='export')xGrid(),xSide();else if(PAGE==='edit'&&E){edBar();toast(n?t("{n} 星",{n}):t("已清除星级"))}}
function render(){
 PAGE='cull';route('cull/'+P.id);
 const sel=new Set(P.selected),G=groups();
 const cnt=k=>P.items.filter(i=>i.status===k).length;
 let h=`<header><button onclick="home()">${t("← 项目")}</button><h1>${esc(P.name)}</h1>${pagesNav('cull')}<div class="hrow">
 <span class="fseg" role="radiogroup" aria-label="${t("筛选")}">
 <button role="radio" class="${filter==='all'?'on':''}" data-filter="${filter==='all'}" aria-checked="${filter==='all'}" ${action(t("全部 {n} 张",{n:P.items.length}))} onclick="setF('all')">${t("全部")}<b>${P.items.length}</b></button>
 <button role="radio" class="${filter==='pick'?'on':''}" data-filter="${filter==='pick'}" aria-checked="${filter==='pick'}" ${action(t("推荐 {n} 张",{n:cnt('pick')}))} onclick="setF('pick')">${t("推荐")}<b>${cnt('pick')}</b></button>
 <button role="radio" class="${filter==='near'?'on':''}" data-filter="${filter==='near'}" aria-checked="${filter==='near'}" ${action(t("差一点入选 {n} 张",{n:cnt('near')}))} onclick="setF('near')">${t("差一点入选")}<b>${cnt('near')}</b></button>
 <button role="radio" class="${filter==='reject'?'on':''}" data-filter="${filter==='reject'}" aria-checked="${filter==='reject'}" ${action(t("技术问题 {n} 张",{n:cnt('reject')}))} onclick="setF('reject')">${t("技术问题")}<b>${cnt('reject')}</b></button>
 <button role="radio" class="${filter==='star'?'on':''}" data-filter="${filter==='star'}" aria-checked="${filter==='star'}" ${action(t("有星级的 {n} 张",{n:P.items.filter(i=>i.stars>0).length}))} onclick="setF('star')">★<b>${P.items.filter(i=>i.stars>0).length}</b></button>
 <button role="radio" class="${filter==='sel'?'on':''}" data-filter="${filter==='sel'}" aria-checked="${filter==='sel'}" ${action(t("已选 {size} 张",{size:sel.size}))} onclick="setF('sel')">${t("已选")}<b>${sel.size}</b></button></span>
 <span class="grow"></span>${verBtn()}
 <button class="ghost" onclick="impOpen(P.id)" title="${t("把更多照片放进这个项目，例如同一次出门的另一张卡")}">${t("＋ 导入")}</button><button class="ghost" aria-haspopup="menu" onclick="cullTools(this)">${t("工具")} ▾</button></div></header>`;
 if(P.auto_cull===false)h+=`<p class="warnbar" role="status"><span class="wi" aria-hidden="true">!</span><span class="wt"><b>${t("还没有自动推荐")}</b> <span class="mut">· ${t("需要先下载画面分析模型。")}</span></span><button onclick="visionOpen()">${t("开始自动推荐")}</button></p>`;
 if(P.missing)h+=`<p class="warnbar" role="status"><span class="wi" aria-hidden="true">!</span><span class="wt"><b>${t("{n} 张找不到原片",{n:P.missing})}</b> <span class="mut">· ${t("移动硬盘可能没插上。能看能选，修图和导出要等原片回来。")}</span></span><button onclick="relink()" title="${t("硬盘换了盘符？自动找回")}">${t("自动找回")}</button></p>`;
 let k=0;h+='<div class="groups">';
 for(const g of G){const vis=g.filter(visible); if(!vis.length)continue;
  h+=`<div class="group"><div class="ghead"><span class="gt" title="${t("第 {n} 组 · {m} 张 · {k}",{n:g[0].group+1,m:g.length,k:esc(shotTime(g[0].time))})}">${g.length>1?t("{k} · {n} 张",{k:esc(shotShort(g[0].time)),n:g.length}):esc(shotShort(g[0].time))}</span>
  ${g.length>1?`<button onclick="cmp(${g[0].group})" title="${t("把这一组并排放在一起看（C）")}">${t("对比这一组")}</button>`:''}</div><div class="row">`;
  for(const it of vis){const b={pick:t("推荐"),near:t("差一点入选"),reject:t("技术问题")}[it.status];
   h+=`<div class="card ${sel.has(it.id)?'sel':''}" data-k="${k++}" data-id="${it.id}" oncontextmenu="cardMenu(event,${it.id})" title="${esc(it.name)}">
   <img loading="lazy" src="/thumb/${it.id}?s=440" alt="${esc(it.name)}" ${action([t("看大图：{name}",{name:it.name}),b].filter(Boolean).join(t("，")))} data-focus="card-${it.id}" onclick="bigOpen(${it.id})">${b?`<span class="badge b-${it.status}">${b}</span>`:''}${pickBtn(it)}${it.stars?`<span class="stars" aria-label="${t("{n} 星",{n:it.stars})}">${starText(it.stars)}</span>`:''}<span class="oa"><span class="lk oi${P.edited.includes(it.id)?' on':''}" title="${t("{n}（G）",{n:P.edited.includes(it.id)?t("这组调色里已调过"):t("打开「修图」")})}" ${action(t("修图：{name}{m}",{name:it.name,m:P.edited.includes(it.id)? t("，已调整"):""}))} data-focus="adjust-${it.id}" onclick="event.stopPropagation();lookOpen(${it.id})">${ICON.tone}</span><button class="oi" title="${t("看大图")}" aria-label="${esc(t("看大图：{name}",{name:it.name}))}" onclick="bigOpen(${it.id})">${ICON.zoom}</button>${moreBtn(it.name,`cardMenu(event,${it.id})`)}</span>
   <div class="info"><span class="fn">${esc(it.name)}${it.raw?' <span class="raw">RAW</span>':''}</span><span class="ex">${esc(exifShort(it.exif))}</span><div class="why">${(it.reasons||[]).map(reasonTag).join('')}</div></div></div>`}
  h+='</div></div>'}
 if(!k)h+=`<p class="mut none">${filter==='star'?t("还没有打星的照片。"):t("这一类没有照片。")}</p>`;
 h+='</div>';localStorage.setItem('cullf',P.id+' '+filter);
 put($('#app'),h,()=>$('#app [data-filter="true"]')||pageFocus()); mark()}
function setF(f){filter=f;render()}
// 照片角上的「⋯」：和右键是同一个菜单，不知道有右键的人也找得到
const moreBtn=(name,run)=>`<button class="oi" aria-haspopup="menu" title="${t("更多操作")}" aria-label="${t("更多操作：{n}",{n:esc(name)})}" onclick="${run}">${ICON.more}</button>`;
async function shotReveal(id){const r=await api('/api/shot/reveal',{project:P.id,id});if(r.error)toast(r.error)}
// 选片页的照片上点右键：只管点到的这一张
function cardMenu(e,id){const it=P.items.find(i=>i.id===id);if(!it)return;const b=e.currentTarget,c=b.closest('.card');
 focusIdx=+c.dataset.k;mark();
 ctxMenu(e,[[P.selected.includes(id)?t("取消选中"):t("选中"),()=>tog(id)],{stars:it.stars||0,run:n=>setStars(id,n)},'-',
  [t("看大图"),()=>bigOpen(id)],[t("打开「修图」"),()=>lookOpen(id)],...(P.items.filter(i=>i.group===it.group).length>1?[[t("对比这一组"),()=>cmp(it.group)]]:[]),
  [t("在文件夹中显示"),()=>shotReveal(id)],'-',
  [t("从项目里删除…"),()=>shotDel(it)]]);
 if(b===c)POPBACK=c.querySelector('img')}
function shotDel(it){askSure(t("从这个项目里删除「{name}」？",{name:esc(it.name)}),t("只从这个项目里拿掉，原片还在原来的文件夹里。"),t("删除"),async()=>{
 const p=P,send=async url=>{const r=await api(url,{project:p.id,id:it.id});if(r.error){toast(r.error);return false}
  MS.delete(it.id);X.off.delete(it.id);
  const n=await api('/api/project?id='+encodeURIComponent(p.id));if(!n.error&&P&&P.id===p.id){Object.assign(P,n);if(PAGE==='cull')render();else if(PAGE==='export'){xGrid();xSide()}else if(PAGE==='edit')edStrip()}
  return true};
 if(await send('/api/shot/remove'))toast(t("已从项目里删除「{name}」",{name:it.name}),[t("撤销"),()=>send('/api/shot/restore')])})}
const exifShort=s=>String(s||'').split(' ').filter(x=>x&&!x.includes('?')).join(' ');
// version picker: one button + menu (F2 renames the current version)
const verBtn=()=>{const v=P.versions.find(x=>x.id===P.active_version)||P.versions[0];
 return `<button class="vbtn" aria-haspopup="menu" title="${t("同一个项目可以有好几组调色，互不覆盖")}" ${action(t("调色版本：{name}，按 F2 改名",{name:versionName(v)}))} aria-keyshortcuts="F2" data-focus="version-${esc(v.id)}" onclick="verMenu(this)" ondblclick="verRen('${v.id}',${esc(JSON.stringify(v.name))})"><span class="mut">${t("调色版本")}</span> <b>${esc(versionName(v))}</b> ▾</button>`};
function verMenu(btn){const cur=P.versions.find(x=>x.id===P.active_version)||P.versions[0];
 popMenu(btn,[...P.versions.map(v=>({label:versionName(v),on:v.id===P.active_version,run:()=>verAct('switch',{id:v.id})})),'-',
  {label:t("＋ 新建调色版本"),run:verNew},{label:t("给「{name}」改名…",{name:versionName(cur)}),run:()=>verRen(cur.id,cur.name)},...(P.versions.length>1?[{label:t("删除「{name}」…",{name:versionName(cur)}),run:()=>verDel(cur)}]:[]),'-',
  {label:t("调色版本是什么？"),run:()=>helpM('versions')}])}
function cullTools(btn){popMenu(btn,[
 ...(EXP()?[{label:t("合成…"),run:mergeMenu}]:[]),{label:t("拍摄复盘"),run:reviewOpen},{label:t("九图"),run:nineOpen},{label:t("构图小测"),run:quizStart},
 '-',{label:t("选片标签说明"),run:()=>helpM('status')},{label:t("选片快捷键"),run:()=>helpM('keys')}])}
// small dropdown menu under a button; Esc / click outside closes it
function popMenu(btn,items){document.querySelector('.pmenu')?.remove();
 const m=document.createElement('div');m.className='pmenu';m.setAttribute('role','menu');
 items.forEach(it=>{if(it==='-'){m.appendChild(Object.assign(document.createElement('hr'),{}));return}
  const b=document.createElement('button');b.setAttribute('role','menuitem');b.className=it.on?'on':'';b.textContent=(it.on?'✓ ':'')+it.label;
  b.onclick=e=>{e.stopPropagation();close();it.run()};m.appendChild(b)});
 document.body.appendChild(m);const r=btn.getBoundingClientRect();
 m.style.top=Math.round(r.bottom+4)+'px';m.style.left=Math.round(Math.min(r.left,innerWidth-m.offsetWidth-8))+'px';
 const list=()=>[...m.querySelectorAll('button')];
 function close(){m.remove();removeEventListener('pointerdown',out,true);btn.focus()}
 function out(e){if(!m.contains(e.target)&&e.target!==btn){m.remove();removeEventListener('pointerdown',out,true)}}
 addEventListener('pointerdown',out,true);
 m.addEventListener('keydown',e=>{e.stopPropagation();const l=list(),i=l.indexOf(document.activeElement);
  if(e.key==='Escape'){e.preventDefault();e.stopPropagation();close()}
  else if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();e.stopPropagation();l[(i+(e.key==='ArrowDown'?1:-1)+l.length)%l.length].focus()}
  else if(e.key==='Tab'){close()}});
 (list().find(b=>b.classList.contains('on'))||list()[0]).focus()}
async function verAct(act,body){if(PAGE==='edit'&&!(await edLeave()))return;const p=P,before=PAGE==='edit'&&E?[E,snap()]:null,r=await api('/api/version/'+act,Object.assign({project:p.id},body));if(P!==p)return;if(r.error)return modal(`<p>${esc(r.error)}</p>`);
 const fresh=await api('/api/project?id='+p.id);if(P!==p)return;if(fresh.error)return toast(fresh.error);
 P=fresh;if(PAGE==='edit'&&E){const id=E.id,again=before&&(before[0]===E?lateEdit(before[1]):E.dirty&&lateEdit(E.hist[0]));await lookOpen(id,true);if(again&&P===fresh&&E&&E.id===id)again()}else if(PAGE==='cull')render();else if(PAGE==='export')expPage()}
function verNew(){modal(`<h2>${t("新建调色版本")}</h2><p class="mut">${t("在同一组照片上再调一套颜色，例如一套「本色」、一套「电影感」。现在这组不会被覆盖，导出时可以选导出哪一组。")}</p>
 ${field(t("名字"),inp('vN',t("例如 电影感")))}<p><label><input type="checkbox" id="vC"> ${t("在现在这组的基础上改（复制每张已做的调整）")}</label></p>
 <p><button onclick="closeM()">${t("取消")}</button><button class="primary" onclick="verAct('create',{name:$('#vN').value,copy_from:$('#vC').checked?P.active_version:null});closeM()">${t("新建")}</button></p>`)}
function verRen(id,old){const label=versionName(P.versions.find(v=>v.id===id)||{id,name:old});
 askText(t("调色版本名称"),label,t("保存"),name=>{if(name!==label)verAct('rename',{id,name})},{max:20})}
function verDel(v){askSure(t("删除调色版本「{name}」？",{name:esc(versionName(v))}),t("这一组里每张照片的调整会一起删掉。照片本身和其他版本不受影响。"),t("删除"),()=>verAct('delete',{id:v.id}))}
// 连点几张时回来的先后不一定，所以只改这一张，不拿整份名单去盖
// 按拍摄先后排，和导出的序号一致
function picked(p,id,on){const s=new Set(p.selected);on?s.add(id):s.delete(id);
 const at=new Map(p.items.map((i,k)=>[i.id,k])),tm=i=>p.items[at.get(i)]?.time||'';
 p.selected=[...s].sort((a,b)=>tm(a)<tm(b)?-1:tm(a)>tm(b)?1:at.get(a)-at.get(b))}
async function tog(id){const p=P,on=!p.selected.includes(id),r=await api('/api/toggle',{project:p.id,id,on});
 if(P!==p)return;
 if(r.error)return modal('<p>'+esc(r.error)+'</p>');
 picked(p,id,on);if(!on)X.off.delete(id);if(PAGE==='cull')render();else if(PAGE==='export'){xGrid();xSide()}else if(PAGE==='edit')edStrip()}
// 照片右上角的圆圈：选中 / 取消
const pickBtn=it=>{const on=P.selected.includes(it.id);return `<button class="chk" title="${t("选中 / 取消（空格）")}" aria-label="${esc(t("选中照片：{name}",{name:it.name}))}" ${pressed(on)} data-focus="pick-${it.id}" onclick="pickTog(${it.id})">${on?ICON.check:''}</button>`};
async function pickTog(id){await tog(id);cmpMarks();bigBar()}
const badgeOf=it=>({pick:t("推荐"),near:t("差一点入选"),reject:t("技术问题")}[it.status]);
// 对比这一组：整张并排，大小按窗口算，尽量一屏放下；点一张看大图
let CMP=[];
function cmp(g){const its=P.items.filter(i=>i.group===g);if(its.length<2)return its[0]&&bigOpen(its[0].id);CMP=its.map(i=>i.id);
 modal(`<h2>${t("对比这一组")}</h2><div class="gcmp">`+its.map(i=>{const b=badgeOf(i);
  return `<div class="gc ${P.selected.includes(i.id)?'sel':''}" data-cmp="${i.id}"><img src="/thumb/${i.id}?s=1200" alt="${esc(i.name)}" ${action([t("看大图：{name}",{name:i.name}),b].filter(Boolean).join(t("，")))} data-focus="cmp-${i.id}" onload="cmpFit()" onclick="bigOpen(${i.id},CMP)">${pickBtn(i)}<div><span class="fn">${esc(i.name)}</span>${b?`<span class="mut">${b}</span>`:''}</div></div>`}).join('')+'</div>');cmpFit()}
function cmpFit(){const el=$('.gcmp');if(!el)return;const W=el.clientWidth-2,H=innerHeight*.92-96;
 const r=[...el.children].map(c=>{const i=c.querySelector('img');return i.naturalWidth?i.naturalWidth/i.naturalHeight:1.5});
 const fits=h=>{let rows=1,x=0;for(const a of r){const w=a*h+4;if(w>W)return false;if(x&&x+w>W){rows++;x=0}x+=w+10}return rows*(h+40)<=H};
 let h=Math.floor(H-40);while(h>200&&!fits(h))h-=4;
 // 一行排得下、又没有小太多，就排一行：左右挨着最好比
 const one=Math.floor((W-14*r.length)/r.reduce((s,a)=>s+a,0));if(one<h&&one>h*.8)h=one;el.style.setProperty('--h',h+'px')}
// 从对比里点开大图时，对比那一页收在 dialog.content 里，也要跟着改
function cmpMarks(){for(const root of [$('#mb'),...(dialog?.content||[])])for(const c of root.querySelectorAll?.('[data-cmp]')||[]){
 const id=+c.dataset.cmp,on=P.selected.includes(id),b=c.querySelector('.chk');c.classList.toggle('sel',on);b.setAttribute('aria-pressed',on);b.innerHTML=on?ICON.check:''}}
// 看大图：左右翻，空格选中，点一下看 100%。翻到下一张时放大的位置不变，方便比同一处的对焦
let BG=null;
const bigOn=()=>BG&&dialog&&$('#mb .big');
function bigOpen(id,ids){BG={ids:ids||[...document.querySelectorAll('.card')].map(c=>+c.dataset.id),id,zoom:false,x:.5,y:.5,long:0,pre:new Map(),full:new Map()};
 const html=`<div class="big"><div class="bhead"><h2 id="bgn"></h2><span class="mut" id="bgi"></span></div>
  <div class="bstage" id="bgst" tabindex="0" role="group" aria-label="${t("大图")}" onpointerdown="bigDown(event)"></div>
  <button class="bnav bl" id="bgl" aria-label="${t("上一张")}" title="${t("上一张（←）")}" onclick="bigStep(-1,event)">${ICON.left}</button><button class="bnav br" id="bgr" aria-label="${t("下一张")}" title="${t("下一张（→）")}" onclick="bigStep(1,event)">${ICON.right}</button>
  <div class="bfoot" id="bgf"></div></div>`;
 if(ids)nestM(html,'#bgst');
 else showM(html,'#bgst',()=>{const c=document.querySelector(`.card[data-id="${BG.id}"]`);if(!c)return pageFocus();focusIdx=+c.dataset.k;mark();c.scrollIntoView({block:'nearest'});return c.querySelector('img')});
 bigShow()}
function bigBar(){if(!bigOn())return;const it=P.items.find(i=>i.id===BG.id);if(!it)return closeM();
 const on=P.selected.includes(it.id),k=BG.ids.indexOf(it.id),b=badgeOf(it);
 $('#bgn').textContent=it.name;$('#bgi').textContent=[`${k+1} / ${BG.ids.length}`,b,exifShort(it.exif),starText(it.stars)].filter(Boolean).join(' · ');
 $('#bgl').disabled=k<=0;$('#bgr').disabled=k>=BG.ids.length-1;
 put($('#bgf'),`<button id="bgz" ${pressed(BG.zoom)} title="${t("点照片也可以（Z）")}" onclick="bigZoom()">${BG.zoom?t("适应窗口"):t("放大到 100%")}</button><button id="bge" title="${t("打开「修图」（G）")}" onclick="bigEdit()">${t("修图")}</button><button id="bgs" class="${on?'':'primary'}" ${pressed(on)} title="${t("选中 / 取消（空格）")}" onclick="pickTog(${it.id})">${on?t("✓ 已选中"):t("选中")}</button>`)}
function bigShow(){const id=BG.id,o=BG;bigBar();
 const pre=o.pre.get(id),full=o.zoom&&o.full.get(id);
 if(full||pre)bigPut(full||pre);
 else{const s=new Image();s.src=`/thumb/${id}?s=440`;s.onload=()=>{if(BG===o&&o.id===id)bigPaint()};bigPut(s);bigGet(o,'pre',id,`/thumb/${id}?s=2000`)}
 if(o.zoom&&!full)bigGet(o,'full',id,`/full/${id}`);
 const n=o.ids[o.ids.indexOf(id)+1];if(n!=null&&!o.pre.has(n))bigGet(o,'pre',n,`/thumb/${n}?s=2000`)}
// 取好的留几张：来回翻不用再等；原始大小的占内存，只留三张
function bigGet(o,kind,id,u){const im=new Image();im.onload=()=>{const m=o[kind];m.set(id,im);while(m.size>(kind==='full'?3:12))m.delete(m.keys().next().value);
  if(kind==='full')o.long=Math.max(im.naturalWidth,im.naturalHeight);
  if(BG===o&&o.id===id&&bigOn()&&(kind==='full'?o.zoom:!(o.zoom&&o.full.has(id))))bigPut(im)};
 im.onerror=()=>{if(kind==='full'&&BG===o&&o.id===id&&o.zoom&&bigOn()){o.zoom=false;bigBar();bigPaint();toast(t("原片找不到了（移动硬盘没插上，或者文件被移走了）"))}};
 im.src=u}
function bigPut(im){const st=$('#bgst');if(!st)return;im.alt=P.items.find(i=>i.id===BG.id)?.name||'';im.draggable=false;st.replaceChildren(im);bigPaint()}
// 现在这张应该多大：适应窗口，或者照片的真实像素（照片本身很小时至少比适应窗口大一半）
function bigSize(im){const st=$('#bgst'),W=st.clientWidth,H=st.clientHeight,nw=im.naturalWidth||3,nh=im.naturalHeight||2,fit=Math.min(W/nw,H/nh);
 const real=BG.full.get(BG.id)===im?1:BG.long/Math.max(nw,nh),k=BG.zoom&&real?Math.max(real/(devicePixelRatio||1),fit*1.5):fit;
 return {W,H,w:nw*k,h:nh*k,big:!!(BG.zoom&&real)}}
function bigPaint(){const st=$('#bgst'),im=st?.querySelector('img');if(!im||!BG)return;const {W,H,w,h,big}=bigSize(im);
 const at=(room,len,c)=>len<=room?(room-len)/2:Math.min(0,Math.max(room-len,room/2-c*len));
 Object.assign(im.style,{width:w+'px',height:h+'px',left:at(W,w,BG.x)+'px',top:at(H,h,BG.y)+'px'});
 st.classList.toggle('in',big);st.classList.toggle('wait',BG.zoom&&!BG.full.has(BG.id))}
function bigZoom(x=.5,y=.5){if(!bigOn())return;BG.zoom=!BG.zoom;if(BG.zoom){BG.x=x;BG.y=y}bigShow()}
function bigStep(d,e){if(!bigOn())return;const n=BG.ids[BG.ids.indexOf(BG.id)+d];if(n==null)return;BG.id=n;bigShow();
 // 用鼠标点的箭头：焦点还给照片，接着按空格是选中，不是再翻一张
 if(e&&e.detail)focusEl($('#bgst'))}
function bigEdit(){const id=BG.id;closeM();if(dialog)closeM();lookOpen(id)}
function bigDown(e){const st=$('#bgst'),im=st.querySelector('img');if(e.button!==0||!im)return;e.preventDefault();focusEl(st);
 const x0=e.clientX,y0=e.clientY,s=bigSize(im),r=im.getBoundingClientRect(),in01=v=>Math.min(1,Math.max(0,v));let moved=false;
 // 从现在真正显示的中心开始拖：靠边时记着的位置可能在画面外
 const c=[(s.W/2-parseFloat(im.style.left))/s.w,(s.H/2-parseFloat(im.style.top))/s.h];
 const mv=ev=>{const dx=ev.clientX-x0,dy=ev.clientY-y0;if(!moved&&Math.hypot(dx,dy)<5)return;moved=true;if(!s.big)return;
  st.classList.add('drag');BG.x=in01(c[0]-dx/s.w);BG.y=in01(c[1]-dy/s.h);bigPaint()};
 const end=ev=>{st.classList.remove('drag');removeEventListener('pointermove',mv);removeEventListener('pointerup',end);removeEventListener('pointercancel',end);
  if(ev.type==='pointerup'&&!moved&&bigOn())bigZoom(in01((x0-r.left)/r.width),in01((y0-r.top)/r.height))};
 addEventListener('pointermove',mv);addEventListener('pointerup',end);addEventListener('pointercancel',end)}
function bigKey(e){if(!bigOn()||e.ctrlKey||e.metaKey||e.altKey)return false;
 const k=e.key.toLowerCase(),id=BG.id,on=P.selected.includes(id),btn=e.target.matches?.('button');let job;
 if(k==='arrowleft')bigStep(-1);else if(k==='arrowright')bigStep(1);
 else if(k==='z'||k==='enter'&&!btn){if(!e.repeat)bigZoom()}
 else if(k==='g'){if(!e.repeat)bigEdit()}
 else if(k===' '&&!btn)job=e.repeat?null:pickTog(id);
 else if(k==='p')job=on?null:pickTog(id);else if(k==='x'||k==='u')job=on?pickTog(id):null;
 else if(/^(Digit|Numpad)[0-5]$/.test(e.code))job=setStars(id,+e.code.slice(-1)).then(()=>{cmpMarks();bigBar()});
 else return false;
 e.preventDefault();
 if(job!==undefined&&e.shiftKey)Promise.resolve(job).then(()=>{if(BG?.id===id)bigStep(1)});
 return true}
addEventListener('resize',()=>{if(!dialog)return;cmpFit();if(bigOn())bigPaint()});
// 导出以后：选片偏好自己在后台更新，变准了才说一声；「本色」要读原片、花几分钟，先问
async function afterExport(s){
 if(s.color&&!dialog)learnAsk(s.color);
 if(!s.learn)return;
 const poll=async()=>{const r=await api('/api/import/status?job='+s.learn),st=jobStatus(r);
  if(st==='running')return setTimeout(poll,1500);if(st==='done'&&r.updated)toast(t("选片偏好已更新"))};poll()}
function learnAsk(c){showM(`<div class="dlg"><h2>${t("要学习你这次的调色吗？")}</h2>
 <p>${t("学好以后，新照片的「本色」会更接近你的习惯。已经调过的照片不变。")}</p>
 <p class="mut">${t("要在后台分析 {n} 张原片，大约 {m} 分钟，电脑可能会慢一点。学完之前请不要退出同调，可以最小化。",{n:c.n,m:c.minutes})}</p>
 <div class="mfoot"><button class="ghost" onclick="closeM()">${t("这次不学")}</button><button class="primary" onclick="learnGo()">${t("开始学习")}</button></div></div>`,'.primary')}
async function learnGo(){const current=modalCurrent(),r=await api('/api/learn/color',{});
 if(r.error){if(current())closeM();return toast(r.error)}
 const poll=async()=>{const s=await api('/api/import/status?job='+r.job),st=jobStatus(s);
  if(st==='running'){if(current())progM(r.job,t("正在学习你的调色…"),s,t("请不要退出同调，可以最小化。"),true);return setTimeout(poll,1000)}
  if(current())closeM();
  toast(st==='done'?s.message:st==='cancelled'?t("已取消，偏好没有改动。"):t("没有完成：{error}",{error:s.error}))};poll()}
// 桌面窗口点了关闭：由窗口程序来问（见 launcher.py）。返回 true 表示页面接手了
window.attuneClose=busy=>{(dialog?.first?nestM:showM)(`<div class="dlg"><h2>${t("关闭同调？")}</h2>
 ${busy?`<p>${t("还有任务在进行。最小化会让它继续做完，退出会取消它。")}</p>`:''}
 <p class="opt"><label><input type="checkbox" id="clR"> <span class="ot">${t("记住我的选择")}</span></label></p>
 <div class="mfoot"><button class="ghost" onclick="closeM()">${t("取消")}</button><button onclick="closeGo('quit')">${t("退出")}</button><button class="primary" onclick="closeGo('min')">${t("最小化")}</button></div></div>`,'.primary');return true};
async function closeGo(how){const keep=$('#clR').checked;closeM();
 if(how==='quit'&&PAGE==='edit'&&E&&!(await edLeave()))return;
 window.pywebview.api.close_choice(how,keep)}
// 记住了「直接退出」时，窗口程序先来问一声有没有没存的。返回 true：页面存完会自己退出。存不上又点一次，就不再拦着
let QUITAT=0;
window.attuneSave=()=>{if(PAGE!=='edit'||!E||!E.dirty&&E.tool!=='crop'||Date.now()-QUITAT<15000)return false;
 QUITAT=Date.now();edLeave().then(ok=>{if(ok)window.pywebview.api.close_choice('quit',false)});return true};
// 刷新或关掉浏览器标签页时，刚拖完还没来得及自动保存的那一下也存上
addEventListener('pagehide',()=>{if(PAGE!=='edit'||!E||!E.dirty||E.turning)return;
 try{fetch('/api/look/choose',{method:'POST',keepalive:true,headers:{'content-type':'application/json'},body:JSON.stringify({project:P.id,version:P.active_version,shot:E.id,...saveBody(snap()),log:false})})}catch{}});
// ================= 第 2 步「修图」：左边照片（可缩放拖动），右边一竖栏功能 =================
let PAGE='home',E=null;const Z={s:1,x:0,y:0,W:0,H:0,nat:0,hi:false,fit:true};
const enc=encodeURIComponent;
Object.assign(HELP,{
 crop:()=>`<h2>${t("裁剪与拉直")}</h2><p>${t("拖动框的边和角调整裁剪；选一个比例后框会锁定比例。角度滑块用来拉直，转动后框会自动缩小，保证四角没有空白。")}</p><p>${t("在框外拖动可以移动照片，滚轮缩放。")}</p><p>${t("原图不会被改动：裁剪只在预览和导出时生效，随时可以回来改。Enter 完成，Esc 取消。")}</p>`,
 aicrop:()=>`<h2>${t("按你的习惯裁剪")}</h2><p>${t("先试着自动拉直（找楼边、柱子这类竖直线共同的「消失点」，仰拍造成的梯形不会被当成歪；把握不够就不转，交给你手动拉），再按<b>你自己</b>的构图习惯给出几种裁法：比如你喜欢主体更紧、放在三分线、地平线偏低……")}</p><p>${t("这些习惯来自你的构图小测，不是别人的审美。还没学到的时候，它只帮你拉直，不替你决定怎么裁。全部在你的电脑上计算。")}</p>`,
 heal:()=>`<h2>${t("去污点")}</h2><p>${t("适合传感器灰尘、小杂物、细电线。软件会在附近找一块干净、相似的地方搬过来，再把亮度和颜色对齐，只用照片里本来就有的内容。")}</p><p>${t("「内容填充」用来去掉大一点的东西（草地上的路人、海边的垃圾桶）：用很多小块按四周的纹理重新拼出来，不是 AI 生成。草地、天空、水面、树叶效果好；楼、栏杆、台阶这类直线接不上。")}</p>
  <p>${t("大面积的人和物体盖不干净：那需要凭空编出背后的画面，我们不做。")}</p>
  <p>${t("Q 打开或关闭 · [ ] 大小 · V 看清污点 · 按住空格拖动照片 · Delete 删除选中的一处")}</p>`,
 mask:()=>`<h2>${t("蒙版：只调一部分")}</h2><p>${t("先选一块地方，再拖滑块，只有选中的地方会变。红色表示选中，拖滑块时会自动隐藏，按 O 再显示。")}</p>
  <p>${t("<b>加入、减去、相交</b>：一个蒙版可以由几部分拼成。例如「天空」减去「画笔」涂过的塔尖；「天空」和「线性渐变」相交，就只压暗天空的上半部分。")}</p>
  <p>${t("<b>几个蒙版</b>从上到下依次生效，重叠的地方效果会叠加。同步到其他照片时，天空、主体这类选区会重新识别。")}</p>
  <p>${t("M 打开或关闭 · O 显示选区 · Shift+O 换选区颜色 · [ ] 画笔大小 · X 涂抹 / 擦除 · 按住 Alt 临时擦除 · 按住空格拖动照片 · Delete 删除这部分")}</p><p class="mut small">${t("蒙版只在同调里和导出的照片上生效，不会写进给 Lightroom 用的 XMP。")}</p>`,
 editkeys:()=>`<h2>${t("修图页快捷键")}</h2><h3>${t("通用")}</h3>${kTable(t("← →|上一张 / 下一张 · Ctrl 或 Shift + 点缩略图|勾选要同步的照片 · Ctrl+A|全部勾选 · 1–5|打星，0 清除 · Esc|回到选片 · ?|这个列表"))}<h3>${t("看照片")}</h3>${kTable(t("按住 \\|看原片 · Y|左右对比 · J|过曝提示 · F|对焦峰值 · Z|适应 / 100% · + / - 或滚轮|缩放 · 按住拖动|移动照片"))}<h3>${t("编辑")}</h3>${kTable(t("Ctrl+Z|撤销 · Ctrl+Shift+Z 或 Ctrl+Y|重做 · Ctrl+H|历史记录 · Ctrl+Shift+C|复制调整 · Ctrl+Shift+V|粘贴调整 · Ctrl+[ / Ctrl+]|向左 / 向右转 90° · 双击滑块名字，或 Delete|复位 · F2|给调色版本改名"))}<h3>${t("工具")}</h3>${kTable(t("R|裁剪 · M|蒙版")+(canHeal()?t(" · Q|去污点"):'')+t(" · 再按一次，或 Esc|回到调色"))}<h3>${t("蒙版")}</h3>${kTable(KEYFOOT.mask())}${canHeal()?`<h3>${t("去污点")}</h3>${kTable(KEYFOOT.heal())}`:''}<h3>${t("裁剪与拉直")}</h3>${kTable(KEYFOOT.crop())}`,
 outsharp:()=>`<h2>${t("输出锐化")}</h2><p>${t("照片缩小以后会显得有点软，导出时补一点锐化可以抵消。")}</p><p>${t("<b>屏幕</b>：发网上、在手机电脑上看。<b>打印</b>：纸张会吃掉细节，所以锐化更多一些，屏幕上看会稍微偏硬，这是正常的。")}</p><p>${t("修图页里的「锐化」是修图本身的一部分，这里的是针对输出用途额外加的，两者可以同时用。")}</p>`,
 origcopy:()=>`<h2>${t("复制原片")}</h2><p>${t("把这些照片的原始文件（RAW，或相机直出的 JPG）复制一份到导出文件夹，方便之后用别的修图软件重新修。")}</p><p>${t("原片旁边如果已经有 .xmp（别的软件的修图记录），会一起复制。复制完会核对文件大小；原来的文件不会被移动或修改。")}</p><p>${t("同时导出成片和原片时，会分成「成片」「原片」两个文件夹。")}</p>`,
 wb:()=>`<h2>${t("白平衡吸管")}</h2><p>${t("点「白平衡吸管」，再点照片里<b>本来应该是白色或灰色</b>的地方（白墙、灰色路面、云），色温和色调会自动调到让那里变成中性。")}</p><p>${t("点到有颜色的东西上会整张偏色；不满意可以撤销（Ctrl+Z）或者再点一处。")}</p>`,
 curve:()=>`<h2>${t("曲线")}</h2><p>${t("横轴是原来的亮度（左暗右亮），纵轴是调整后的亮度。曲线往上拱，那一段变亮；往下压，变暗。")}</p><p>${t("常用：轻微的 S 形（暗部往下、亮部往上）加对比；把左下角的点往上提，暗部发灰、有胶片感。")}</p><p>${t("红 / 绿 / 蓝 曲线分别调一个颜色通道，可以用来做偏色效果。背景是当前照片的直方图。")}</p>`,
 hsl:()=>`<h2>${t("分色调整（HSL）")}</h2><p>${t("单独调某一种颜色：比如只让天空的蓝更深、只让树叶的绿更柔和，其他颜色不动。")}</p><p>${t("先在上面选「色相 / 饱和度 / 明度」，再拖对应颜色的滑块。色相是把这种颜色往相邻颜色推（比如绿往黄推）。")}</p>`,
 grade:()=>`<h2>${t("三区着色")}</h2><p>${t("给阴影、中间调、高光分别加一点颜色。常见的用法：阴影偏青蓝、高光偏橙，就是电影里常见的冷暖对比。")}</p><p>${t("色相选颜色，浓度决定加多少；「平衡」决定阴影和高光的分界偏向哪边。")}</p>`});
function pagesNav(cur){return segS('pnav',[['cull',t("选片")],['edit',t("修图")],['export',t("导出")]],cur,t("步骤"),'goPage')}
async function goPage(k){if(PAGE==='edit'&&!(await edLeave()))return;
 if(k==='cull'){render();return}
 if(k==='export'){expPage();return}
 const its=lookList(),it=(E&&its.find(i=>i.id===E.id))||its[0];
 if(it)lookOpen(it.id);else toast(P.items.length?t("先在「选片」里勾上要调的照片。"):t("这个项目里还没有照片。"))}
async function goHome(){if(PAGE==='edit'&&!(await edLeave()))return;home()}
const ICON={
 tone:'<svg viewBox="0 0 24 24"><path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/></svg>',
 crop:'<svg viewBox="0 0 24 24"><path d="M6 2v16h16M2 6h16v16"/></svg>',
 heal:'<svg viewBox="0 0 24 24"><circle cx="8.5" cy="15" r="5"/><circle cx="17" cy="7.5" r="3.5" stroke-dasharray="2.2 1.5"/><path d="M12.3 11.6l2-1.8"/></svg>',
 mask:'<svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="1"/><circle cx="12" cy="12" r="4.5" stroke-dasharray="2.4 1.6"/></svg>',
 hold:'<svg viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="14" rx="1"/><rect x="3" y="5" width="9" height="14" fill="currentColor" opacity=".45" stroke="none"/><path d="M12 5v14"/></svg>',
 cmp:'<svg viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="14" rx="1"/><rect x="7.5" y="9" width="9" height="6"/></svg>',
 ai:'<svg viewBox="0 0 24 24"><path d="M6 2v16h16M2 6h16v16"/><path d="M15 1.5l1.1 2.4 2.4 1.1-2.4 1.1L15 8.5l-1.1-2.4L11.5 5l2.4-1.1z" fill="currentColor" stroke="none"/></svg>',
 undo:'<svg viewBox="0 0 24 24"><path d="M9 14L4 9l5-5"/><path d="M4 9h10a6 6 0 0 1 0 12h-3"/></svg>',
 drop:'<svg viewBox="0 0 24 24"><g transform="translate(-1 1)"><path d="M14.5 4.5l5 5M13 6l5 5-8.5 8.5H4.5v-5z"/><path d="M16.5 2.5a2.1 2.1 0 0 1 3 0l2 2a2.1 2.1 0 0 1 0 3l-2 2-5-5z" fill="currentColor" stroke="none"/></g></svg>',
 tat:'<svg viewBox="0 0 24 24"><circle cx="12" cy="8.5" r="4"/><circle cx="12" cy="8.5" r="1.2" fill="currentColor" stroke="none"/><path d="M4 18h16M7 15l-3 3 3 3M17 15l3 3-3 3"/></svg>',
 reset:'<svg viewBox="0 0 24 24"><path d="M19.500 12a7.500 7.500 0 1 1-2.200-5.300L19.500 9"/><path d="M19.500 4v5h-5"/></svg>',
 x:'<svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg>',
 user:'<svg viewBox="0 0 24 24"><circle cx="12" cy="8.5" r="3.8"/><path d="M4.800 19.500c.8-3.700 3.700-5.700 7.200-5.700s6.400 2 7.200 5.700"/></svg>',
 chat:'<svg viewBox="0 0 24 24"><path d="M5.500 4.500h13a2 2 0 0 1 2 2v8.500a2 2 0 0 1-2 2H12l-4.500 3.500V17h-2a2 2 0 0 1-2-2V6.500a2 2 0 0 1 2-2z"/><path d="M8 9h8M8 12.500h5"/></svg>',
 cam:'<svg viewBox="0 0 24 24"><path d="M4 8h3.500L9 5.500h6L16.500 8H20v11H4z"/><circle cx="12" cy="13" r="3.300"/></svg>',
 more:'<svg viewBox="0 0 24 24"><path d="M6 12h.01M12 12h.01M18 12h.01" stroke-width="2.6"/></svg>',
 plus:'<svg viewBox="0 0 24 24"><path d="M12 5.5v13M5.500 12h13"/></svg>',
 gear:'<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="3"/><path d="M10.300 3h3.400l.5 2.600 1.900 1.100 2.500-.9 1.700 2.900-2 1.700v2.300l2 1.700-1.700 2.900-2.500-.9-1.900 1.100-.5 2.600h-3.400l-.5-2.600-1.900-1.100-2.500.9-1.700-2.900 2-1.700v-2.300l-2-1.700 1.700-2.900 2.500.9 1.900-1.100z"/></svg>',
 keys:'<svg viewBox="0 0 24 24"><rect x="3" y="6" width="18" height="12" rx="2"/><path d="M7 10h.01M10.3 10h.01M13.7 10h.01M17 10h.01M8 14h8"/></svg>',
 hist:'<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/></svg>',
 zoom:'<svg viewBox="0 0 24 24"><circle cx="10.5" cy="10.5" r="6"/><path d="M15 15l5 5M10.5 8v5M8 10.5h5"/></svg>',
 left:'<svg viewBox="0 0 24 24"><path d="M14.5 5.5L8 12l6.5 6.5"/></svg>',
 right:'<svg viewBox="0 0 24 24"><path d="M9.5 5.5L16 12l-6.5 6.5"/></svg>',
 check:'<svg viewBox="0 0 24 24"><path d="M5.5 12.5l4.2 4.2 8.8-9.2"/></svg>'};
// 修图页只列打了勾的照片，和选片页正在看哪一类无关；正在看的这张总在（可能是从选片页直接点进来的，或刚取消勾选）
function lookList(){const on=new Set(P.selected);return P.items.filter(i=>on.has(i.id)||(PAGE==='edit'&&E&&i.id===E.id))}
// 离开导出页时，没取完的小图不要了：不然修图页的大图得排在它们后面等好几秒
const xDrop=()=>document.querySelectorAll('#xgrid img').forEach(i=>i.removeAttribute('src'));
let LOOKN=0;
// 前后几张和刚同步过的：趁空闲把调好的预览先算出来，点开直接就是调好的颜色，不用先看一眼相机原图
const FIN=new Map();let FINQ=[],FINB=0,FINT=0;
function finURL(id){const e=(P.edits||{})[id]||P.version_default||{},m=e.masks||[],d=e.heal||[],t=e.tweak||{};
 return `/look/${id}?bg=1&style=${enc(e.style||'本色')}&s=${e.strength??1}${rv(id)}`+(AIV[id]?'&av='+AIV[id]:'')+(MDV?'&mv='+MDV:'')+(Object.keys(t).length?'&t='+enc(JSON.stringify(t)):'')+(e.crop?'&c='+enc(JSON.stringify(e.crop)):'')
  +(m.length||d.length?`&p=${P.id}&ver=${P.active_version}&k=${strHash(JSON.stringify([m,d]))}`:'')+'&w=1400'}
function finPut(ids){const key=i=>P.id+' '+i,add=ids.map(key);FINQ=[...add,...FINQ.filter(x=>!add.includes(x))].slice(0,80);finRun()}
function finNear(id){const L=lookList(),i=L.findIndex(x=>x.id===id),d=E.dir||1;finPut([i+d,i-d,i+2*d,i+3*d].map(k=>L[k]?.id).filter(Boolean))}
// 正在导出时不在后台算这些，内存和处理器留给导出
const xBusy=()=>!!X.job&&jobStatus(X.job.state)==='running';
// 一次只算一张；正在看的这张要用电脑时先让它
function finRun(){clearTimeout(FINT);if(FINB||!FINQ.length||PAGE!=='edit'||!E)return;
 if(xBusy()){FINT=setTimeout(finRun,2000);return}
 if(LD.busy||LD.live||Z.midB||Z.hiBusy||WARMB||PRE||Z.pw){FINT=setTimeout(finRun,400);return}
 const [pid,id]=FINQ.shift().split(' '),ok=P&&P.id===pid,u=ok&&finURL(+id);if(!ok||+id===E.id||FIN.has(u))return finRun();
 const im=new Image(),end=()=>{FINB=0;FINT=setTimeout(finRun,50)};FINB=1;
 im.onload=()=>{FIN.set(u,im);while(FIN.size>80)FIN.delete(FIN.keys().next().value);end()};im.onerror=end;im.src=u}
function finShow(im){const ei=$('#eimg'),oi=$('#oimg');if(!ei)return;Z.W=Z.nat=im.naturalWidth;Z.H=im.naturalHeight;Z.hi=Z.mid=false;
 for(const x of [ei,oi]){x.style.width=Z.W+'px';x.style.height=Z.H+'px'}ei.src=im.src;ei.style.visibility='';oi.style.visibility='hidden';zoomFit()}
async function lookOpen(id,rebuild){const n=++LOOKN,p=P,page=PAGE,turn=rebuild==='turn';if(PAGE==='export')xDrop();
 if(PAGE==='edit'&&E){if(E.id===id&&!rebuild)return;if(E.id!==id&&!(await edLeave()))return}
 const ok=await needStyles();if(n!==LOOKN||P!==p||PAGE!==page)return;if(!ok){if(PAGE==='export')xGrid();return}
 const e=(P.edits||{})[id]||P.version_default||{};const was=(PAGE==='edit'&&E)?E:null;
 E={id,style:e.style||'本色',s:e.strength??1,t:JSON.parse(JSON.stringify(e.tweak||{})),crop:e.crop?Object.assign({},e.crop):null,
  d:JSON.parse(JSON.stringify(e.heal||[])),ds:'',dust:false,hmsg:'',m:JSON.parse(JSON.stringify(e.masks||[])),mk:'',mp:'',mt:'',mj:'',madd:'',mdraw:'',ov:true,mc:{},so:{lmk:true},tw:'',
  said:[],unk:[],hist:[],redo:[],dirty:false,tool:was&&LOCAL_TOOLS.includes(was.tool)&&(was.tool!=='heal'||EXP())?was.tool:'tone',cmp:was?was.cmp:'single',sx:was?was.sx:.5,ratio:'orig',hint:[]};
 E.hist=[snap()];
 if(TURN&&TURN.id!==id)turnEnd();
 if(PAGE!=='edit'||rebuild&&!turn){PAGE='edit';edFrame()}route('edit/'+P.id+'/'+id);
 const fin=!turn&&E.tool!=='crop'&&FIN.get(finURL(id));
 if(was&&!turn){const L=lookList(),a=L.findIndex(x=>x.id===was.id),b=L.findIndex(x=>x.id===id);E.dir=b<a?-1:1;
  const ei=$('#eimg');if(ei){if(!fin)ei.src=origURL(false);$('#oimg').style.visibility='hidden';$('#mov').style.display='none'}}
 const bz=$('#busy');if(bz&&!turn)bz.textContent=fin?'':t("正在加载「{name}」",{name:styleName(E.style)});
 E.wbPoint=[.5,.5];setWbCursor();edPanel();edStrip();Z.W=0;if(fin)finShow(fin);edLoad(true);firstTime('look');
 api('/api/style_hint?id='+id).then(h=>{if(E&&E.id===id&&Array.isArray(h)){E.hint=h;if(E.tool==='tone')edPanel()}});
 api('/api/denoise_hint?id='+id).then(h=>{if(E&&E.id===id&&h&&h.value){E.dn=h;if(E.tool==='tone')edPanel()}})}
function dnHint(){const h=E.tool==='tone'&&E.dn;if(!h||Math.abs((OPS().denoise||0)-h.value)<.005)return '';
 return `<p class="small mut">${t("ISO {iso} 的照片，你通常降噪 {v}%（{n} 张）。",{iso:h.iso,v:Math.round(h.value*100),n:h.n})} <a href="#" onclick="setT('denoise',${h.value});return false">${t("用这个值")}</a></p>`}
const cropHandles=()=>[["nw",t("左上角")],["n",t("上边")],["ne",t("右上角")],["e",t("右边")],["se",t("右下角")],["s",t("下边")],["sw",t("左下角")],["w",t("左边")]];
function edFrame(){TURN=null;
 put($('#app'),`<div class="ed"><header><button onclick="goHome()">${t("← 项目")}</button><h1>${esc(P.name)}</h1>${pagesNav('edit')}${verBtn()}<span class="q" title="${t("快捷键")}" ${action(t("修图页快捷键"))} onclick="event.stopPropagation();helpM('editkeys')">${ICON.keys}</span></header>
 <div class="edmain"><div class="left">
  <div class="stage" id="stage" role="group" tabindex="0" aria-label="${t("照片预览，方向键移动，加号和减号缩放")}"><div class="view" id="view"><img id="eimg" alt="${t("调整后的照片")}" draggable="false" style="visibility:hidden"><canvas id="clip" aria-hidden="true"></canvas><canvas id="peak" aria-hidden="true"></canvas><img id="oimg" alt="${t("原片")}" draggable="false"><div id="mov"></div><canvas id="mcan"></canvas><svg id="msvg"></svg><div id="cbox" class="cbox" role="group" tabindex="0" aria-label="${t("裁剪框，方向键移动")}" style="display:none">${cropHandles().map(([h,n])=>`<b data-h="${h}" role="group" tabindex="0" aria-label="${t("裁剪框{n}，方向键调整",{n})}"></b>`).join('')}</div></div>
   <div class="split" id="split" role="slider" tabindex="0" aria-label="${t("原片在左侧的比例")}" aria-valuemin="2" aria-valuemax="98" aria-valuenow="50"><span>${t("原片")}</span><span>${t("调整后")}</span></div><div class="olabel">${t("原片（相机直出）")}</div><svg id="lvl" aria-hidden="true"></svg><div id="mcur"></div><div class="busy" id="busy"></div><span id="wbmark" hidden aria-hidden="true"></span></div><span class="sr-only" id="edstatus" role="status"></span>
  <div class="sbar"><button onclick="zoomFit()" title="${t("整张放进窗口（Z 键切换）")}">${t("适应")}</button><button onclick="zoom100()" title="${t("按实际像素看细节（Z 键切换）")}">100%</button><span class="zp" id="zp"></span>
   <span class="grow"></span><span id="ename" class="mut"></span><span class="grow"></span>
   <button onclick="edReset()" title="${t("重置这张：回到这一组的默认调整（可以撤销）")}">${t("重置")}</button><button class="ico" title="${t("撤销（Ctrl+Z）")}" aria-label="${t("撤销")}" onclick="undo()">${ICON.undo}</button><button class="ico" title="${t("历史记录（Ctrl+H）")}" aria-label="${t("历史记录")}" onclick="histOpen()">${ICON.hist}</button>
   <button class="ico" id="bcmp" title="${t("对比视图：左边原片、右边调整后，拖中间的线（Y）")}" aria-label="${t("左右对比")}" onclick="cmpToggle()">${ICON.cmp}</button>
   <button class="ico" id="bhold" title="${t("按住看原片（相机直出），松开回到调整后；也可以按住 \\ 键")}" aria-label="${t("按住看原片")}" onpointerdown="hold(true)" onpointerup="hold(false)" onpointercancel="hold(false)" onpointerleave="hold(false)" onblur="hold(false)">${ICON.hold}</button></div>
  <div class="fs" id="fs" role="group" aria-label="${t("胶片条：点一张换过去，也可以按 ← →")}"></div></div>
  <aside class="side"><div class="histo"><canvas id="hist" width="300" height="84" aria-label="${t("直方图")}" title="${t("点一下或按 J：在照片上标出过曝（红）和死黑（蓝）的地方")}" style="cursor:pointer" onclick="clipToggle()"></canvas><div class="ex" id="hex"></div></div><div id="panel"></div></aside>
  <nav class="rail" aria-label="${t("工具")}"><button id="r_tone" title="${t("调色")}" aria-label="${t("调色")}" onclick="setTool('tone')">${ICON.tone}<span>${t("调色")}</span></button><button id="r_crop" title="${t("裁剪与拉直（R）")}" aria-label="${t("裁剪与拉直")}" onclick="setTool('crop')">${ICON.crop}<span>${t("裁剪")}</span></button><button id="r_mask" title="${t("蒙版：只调一部分（M）")}" aria-label="${t("蒙版")}" onclick="setTool('mask')">${ICON.mask}<span>${t("蒙版")}</span></button><button id="r_more" ${canHeal()?'':'hidden'} aria-haspopup="menu" title="${t("更多工具")}" aria-label="${t("更多工具")}" onclick="ctxMenu(event,moreTools())">${ICON.more}<span>${t("更多")}</span></button></nav></div></div>`,pageFocus);
 const st=$('#stage');
 st.addEventListener('wheel',e=>{e.preventDefault();const r=st.getBoundingClientRect();zoomAt(Math.exp(-e.deltaY*.0015),e.clientX-r.left,e.clientY-r.top)},{passive:false});
 stripWheel($('#fs'));
 st.addEventListener('pointerdown',panStart);
 st.addEventListener('pointermove',maskCursor);st.addEventListener('pointerleave',()=>$('#mcur').style.display='none');
 st.addEventListener('dblclick',e=>{if(E.tool==='crop'||E.tool==='heal'||E.tool==='mask'&&curP())return;const r=st.getBoundingClientRect();Z.fit?zoom100(e.clientX-r.left,e.clientY-r.top):zoomFit()});
 $('#split').addEventListener('pointerdown',splitDrag);
 $('#lvl').addEventListener('pointerdown',lineDown);
 $('#cbox').addEventListener('pointerdown',e=>cropDrag(e,e.target.dataset.h||'move'))}
// ---- 缩放、拖动 ----
function applyZ(){const v=$('#view');if(!v)return;v.style.width=Z.W+'px';v.style.height=Z.H+'px';
 v.style.transform=`translate(${Z.x}px,${Z.y}px) scale(${Z.s})`;v.style.setProperty('--inv',1/Z.s);
 const zp=$('#zp');if(zp)zp.textContent=Z.W&&Z.nat?Math.round(Z.s*Z.W/Z.nat*100)+'%':'';splitPos()}
function fitS(){const r=$('#stage').getBoundingClientRect();return Math.max(.01,Math.min((r.width-32)/Z.W,(r.height-32)/Z.H))}
function zoomFit(){if(!Z.W)return;const r=$('#stage').getBoundingClientRect();Z.s=fitS();Z.x=(r.width-Z.W*Z.s)/2;Z.y=(r.height-Z.H*Z.s)/2;Z.fit=true;Z.cb=null;applyZ()}
function zoomAt(f,mx,my){if(!Z.W)return;const lo=fitS()*.5,hi=Math.max(fitS()*1.5,4*Math.max(3200,Z.hi?Z.nat:0)/Math.max(Z.W,Z.H));
 const s=Math.max(lo,Math.min(hi,Z.s*f));Z.x=mx-(mx-Z.x)*s/Z.s;Z.y=my-(my-Z.y)*s/Z.s;Z.s=s;Z.fit=false;Z.cb=null;applyZ();clearTimeout(Z.t);Z.t=setTimeout(maybeHi,250)}
function zoom100(mx,my){if(!Z.W)return;const r=$('#stage').getBoundingClientRect();if(mx===undefined){mx=r.width/2;my=r.height/2}
 const go=()=>zoomAt((Z.nat/Z.W)/Z.s,mx,my);if(Z.hi)go();else{go();loadHi(go)}}
// 先用 1400 的图很快显示出来，屏幕上放得下更多像素（按屏幕缩放算）就自动换成 2780 的；放大，或者裁得很小时才要原尺寸
const MID=2780;
function maybeHi(){if(!E||!Z.W||Z.hi)return;const k=Z.s*Z.W*(window.devicePixelRatio||1)/Z.nat;
 if(!Z.fit){if(k>1.1)loadHi()}else if(k>1.05&&!Z.mid)loadMid();else if(k>1.25)loadHi()}
// 停在这张上了：把原尺寸的也先取好，放大时直接就是清晰的。排在下一张的预读后面；一动滑块、一翻页就不等它了
let PRE=null,WARMB=0;
function preDrop(){clearTimeout(Z.p);Z.pw=false;if(PRE){PRE.im.onload=PRE.im.onerror=null;PRE.im.src='';PRE=null}}
function preHi(k=0){clearTimeout(Z.p);const id=E.id;Z.p=setTimeout(()=>{Z.pw=false;if(!E||E.id!==id||PAGE!=='edit'||Z.hi||Z.hiBusy||TURN||E.tool==='crop'||xBusy())return;
 // 前后几张的预览先算几秒，之后轮到这张的原尺寸，再接着算
 if(LD.busy||Z.midB||WARMB||FINB){Z.pw=k>6&&k<60;return k<60&&preHi(k+1)}
 const u=edURL(true);if(hiGet(u)||PRE?.u===u)return;preDrop();const im=new Image(),p=PRE={u,im},end=()=>{if(PRE===p)PRE=null};
 im.onload=()=>{end();if(E&&E.id===id)hiKeep(u,im)};im.onerror=end;im.src=u},k?500:1200)}
function loadMid(){if(Z.midB===E.id)return;const id=Z.midB=E.id,u=edURL(MID),gk=geoK(),im=new Image(),end=()=>{if(Z.midB===id)Z.midB=0};
 im.onload=()=>{end();if(!E||E.id!==id||PAGE!=='edit'||!$('#eimg')||Z.hi)return;
  // 等的时候又调过：这张是旧的，等画面定下来再取
  if(u!==edURL(MID)||TURN||LD.busy||Z.k!==gk||gk!==geoK()){clearTimeout(Z.t);Z.t=setTimeout(maybeHi,300);return}
  Z.mid=true;Z.midK=gk;Z.nat=im.naturalWidth;$('#eimg').src=u;$('#oimg').src=origURL(MID);applyZ();maybeHi();preHi()};
 im.onerror=end;im.src=u}
// 等原尺寸图时又缩放、拖动过，就按最后那次的来（Z.cb），不跳回去
// 放大时看过的几张清晰画面先留着：开关降噪、撤销以后回到看过的样子，直接换上，不用再从模糊等到清晰
const HI=[],hiGet=u=>HI.find(x=>x[0]===u)?.[1];
function noAi(){const o=Object.assign({},E.t);delete o.ai_denoise;return edURL(true,o)}
function hiKeep(u,im){const i=HI.findIndex(x=>x[0]===u);if(i>=0)HI.splice(i,1);HI.push([u,im]);if(HI.length>3){const off=noAi();HI.splice(HI.findIndex(x=>x[0]!==off),1)}}
// 开着 AI 降噪放大看：趁空闲把没降噪的那张也准备好，取消时马上换回去
function hiWarm(){const id=E.id;if(!E.t.ai_denoise)return;clearTimeout(LD.w);LD.w=setTimeout(()=>{if(!E||E.id!==id||!Z.hi||!E.t.ai_denoise||LD.busy||Z.hiBusy)return;const u=noAi();if(hiGet(u))return;const im=new Image();im.onload=()=>{if(E&&E.id===id)hiKeep(u,im)};im.src=u},500)}
function loadHi(cb){if(Z.hi||!E)return;if(cb)Z.cb=cb;if(Z.hiBusy===E.id)return;const id=Z.hiBusy=E.id,key=snap()+E.tool,gk=geoK(),u=edURL(true),had=hiGet(u),pre=!had&&PRE?.u===u,im=had||(pre?PRE.im:new Image());if(pre)PRE=null;if(!had)$('#busy').classList.add('on');
 const end=()=>{if(Z.hiBusy===id){Z.hiBusy=0;$('#busy')?.classList.remove('on')}};
 im.onload=()=>{end();if(!E||E.id!==id||!$('#eimg'))return;
  // 等的时候又调过：旧的不能用，画面定下来以后按现在的参数再取
  if(snap()+E.tool!==key||TURN||gk!==geoK()){clearTimeout(Z.t);Z.t=setTimeout(maybeHi,300);return}
  // 等的时候自动补光算好了：这张是旧的，重新取
  if(u!==edURL(true))return loadHi();
  hiKeep(u,im);hiWarm();Z.hi=true;Z.nat=im.naturalWidth;$('#eimg').src=u;$('#oimg').src=origURL(true);const f=Z.cb;Z.cb=null;applyZ();f&&f()};
 im.onerror=end;if(had)im.onload();else if(!pre)im.src=u}
function panStart(e){if(e.button!==0||e.target.closest('#cbox')||e.target.closest('#split'))return;
 if(E.tool==='mask'&&maskDown(e)||E.tool==='heal'&&healDown(e))return;
 if(E.pick&&E.tool!=='crop'){e.preventDefault();return wbAt(e)}
 if(TAT&&E.tool==='tone'&&tatDown(e))return;
 const st=$('#stage');st.classList.add('drag');const x0=e.clientX-Z.x,y0=e.clientY-Z.y;
 const mv=ev=>{Z.x=ev.clientX-x0;Z.y=ev.clientY-y0;Z.fit=false;if(Z.cb)Z.cb=()=>zoom100();applyZ()};
 const up=()=>{st.classList.remove('drag');removeEventListener('pointermove',mv);removeEventListener('pointerup',up);maybeHi()};
 addEventListener('pointermove',mv);addEventListener('pointerup',up)}
addEventListener('resize',()=>{if(PAGE==='edit'&&Z.fit)zoomFit();else if(PAGE==='edit')applyZ()});
// ---- 出图 ----
// 预览的大小由哪张、转了几次、怎么裁决定：对不上就是旧的预览，不能拿来算裁剪框
const geoK=()=>E.id+rv(E.id)+geoQ();
function geoQ(){return E.tool!=='crop'&&E.crop?'&c='+enc(JSON.stringify(E.crop)):''}
function edURL(hi,ops=E.t){return `/look/${E.id}?style=${enc(E.style)}&s=${E.s}${rv(E.id)}`+(AIV[E.id]?'&av='+AIV[E.id]:'')+(MDV?'&mv='+MDV:'')+(Object.keys(ops).length?'&t='+enc(JSON.stringify(ops)):'')+((E.m.length||E.d.length)&&E.mt?'&m='+E.mt:'')+(E.tool==='heal'&&E.dust&&hi!==true?'&v=dust':'')+(E.smv&&hi!==true?'&v=sharp':'')+(E.au&&E.au.fill?'&fl=1':'')+geoQ()+`&nw=1&w=${hi===true?'full':hi||1400}`}
function origURL(hi){return `/orig/${E.id}?w=${hi===true?'full':hi||1400}`+rv(E.id)+geoQ()}
// live：正在拖滑块，先要小一点的画面，跟得上手；手一停（60 毫秒没有新的数值）就换回清晰的。放大看细节时一直用清晰的
const LD={busy:0,pend:0,live:false,t:0};
function edLoad(refit,live){if(!E)return;clearTimeout(LD.t);preDrop();LD.live=!!live&&!refit&&Z.fit&&!TURN&&E.tool!=='crop';if(LD.swap){LD.swap.onload=LD.swap.onerror=null;LD.swap=null;LD.busy=0}if(LD.busy){LD.pend=Math.max(LD.pend,refit?2:1);return}
 LD.busy=1;$('#busy')&&$('#busy').classList.add('on');
 if((E.m.length||E.d.length)&&draftOf(E)!==E.mj)maskSync().then(()=>edFetch(refit));else edFetch(refit)}
// 已经在看清晰的画面：新的清晰画面好了再换，中间不退回模糊的。等的时候又改了别的，就不等它了
function edSwap(u){const id=E.id,gk=geoK(),old=hiGet(u),im=old||new Image(),end=()=>{LD.busy=0;LD.swap=null;$('#busy')&&$('#busy').classList.remove('on')};
 const show=()=>{end();if(!E||E.id!==id||gk!==geoK()||TURN||!$('#eimg'))return;hiKeep(u,im);hiWarm();Z.hi=true;Z.nat=im.naturalWidth;$('#eimg').src=u;hist(im);clipDraw(im);peakDraw(im);applyZ();maskAfter();styleSheet()};
 if(old)return show();LD.swap=im;im.onload=show;im.onerror=()=>{end();if(E&&E.id===id)edLoad(false)};im.src=u}
function edFetch(refit){if(!E||!$('#eimg')){LD.busy=0;return}const sharp=LD.sharp;LD.sharp=false;
 if(!refit&&Z.hi&&!Z.fit&&!TURN&&E.tool!=='crop'&&!E.smv&&Z.k===geoK()){const u=edURL(true);if(sharp||hiGet(u))return edSwap(u)}
 const id=E.id,live=LD.live&&!refit,gk=geoK(),mid=!refit&&!live&&!TURN&&E.tool!=='crop'&&Z.midK===gk&&Z.k===gk,u=edURL(mid&&MID)+(live?'&live=1':''),im=new Image();
 // 又动了滑块就不等这张了，见 edLoad
 if(mid)LD.swap=im;
 const next=()=>{LD.busy=0;if(LD.swap===im)LD.swap=null;$('#busy')&&$('#busy').classList.remove('on');if(LD.pend){const r=LD.pend===2;LD.pend=0;edLoad(r,LD.live)}else if(live){clearTimeout(LD.t);LD.t=setTimeout(()=>{if(E&&E.id===id&&!LD.busy)edLoad(false)},60)}};
 im.onload=async()=>{
  // 正在转：等动画走完、新图解码好再换上，中间不留空；后面还有没转完的，这张就不用了
  if(TURN){if(TURN.id===id){await turnRest();await im.decode().catch(()=>{})}if(TURN&&E&&(TURN.left||gk!==geoK()))return next()}
  const ei=$('#eimg');
  if(E&&E.id===id&&ei){const turned=turnEnd();$('#edmiss')?.remove();$('#busy')&&($('#busy').textContent='');for(const x of [ei,$('#oimg')])if(x)x.style.visibility='';
   if(refit||turned||!Z.W||Z.k!==gk||Math.abs(im.naturalWidth/im.naturalHeight-Z.W/Z.H)>.01){Z.W=im.naturalWidth;Z.H=im.naturalHeight;Z.k=gk;
    for(const x of [ei,$('#oimg')]){x.style.width=Z.W+'px';x.style.height=Z.H+'px'}const oi=$('#oimg');if(turned){oi.style.visibility='hidden';oi.addEventListener('load',()=>{if(E&&E.id===id)oi.style.visibility=''},{once:true})}oi.src=origURL(false);zoomFit()}
   if(E.tool==='crop'&&!E.cz&&gk===geoK()){cropReady();edPanel()}
   ei.src=u;autoLoad(id);Z.nat=live?Z.W:im.naturalWidth;Z.hi=false;Z.mid=mid;if(refit)Z.midK='';setTimeout(()=>{if(E&&E.id===id&&PAGE==='edit'){peopleAsk(id);warmNext(id);finNear(id)}},700);hist(im);clipDraw(im);peakDraw(im);cropDraw();applyZ();maskAfter();styleSheet();clearTimeout(Z.t);Z.t=setTimeout(maybeHi,Z.fit?300:600);if(!live)preHi()}
  next()};
 im.onerror=async()=>{if(E)E.mj='';next();if(!E||E.id!==id)return;
  let r={};try{r=await (await fetch(u)).json()}catch{}
  if(!E||E.id!==id||!r.error)return;
  // 这张已经显示出来了就只提示一句，别把画面清掉
  if(r.missing||!$('#eimg')?.src?.includes(`/look/${id}?`))edMissing(r.error,r.missing);else toast(r.error)};im.src=u}
// 「本色」给这张调了多少：滑块显示的是它加上你自己调的，存的仍然只是你自己调的
// 逆光的人补多少光要先认人（一秒多）：照片先显示出来，认完需要补再更新
async function fillLoad(e){const was=e.au,r=await api('/api/auto?all=1&id='+e.id);if(r.error||E!==e||e.au!==was||!r.fill)return;
 e.au=r;if(PAGE==='edit'){if(e.tool==='tone')edPanel();edLoad()}}
async function autoLoad(id){if(!E||E.id!==id||E.au)return;const e=E,wait=e.au={};
 const r=await api('/api/auto?id='+id);if(e.au!==wait)return;if(r.error||E!==e){e.au=null;return}
 e.au=r;const later=r.later;delete r.later;if(later)fillLoad(e);
 // 已经认过人的：显示出来的这张可能是认完以前取的，换成补过光的
 else if(r.fill&&PAGE==='edit'&&!($('#eimg')?.src||'').includes('&fl=1'))edLoad();
 if(e.tool==='mask')return;
 if(r.fill&&e.tool==='tone'&&!$('#r_fill'))edPanel();
 for(const s of SL())for(const [p,,,,st,sc] of s[1])if(r[p]){const v=lim0(p,((getP(p)||0)+r[p])/sc),el=$('#r_'+p),o=$('#o_'+p);if(el)el.value=v;if(o)o.textContent=fmt(v,st)}}
// JPG 默认保持原样；点「自动」才把建议的数值填进滑块，可以撤销，也可以接着调
const AUTOK=['exposure','contrast','highlights','shadows','temp','tint','saturation'];
async function autoTone(b){const current=editCurrent();b.disabled=true;const r=await api('/api/auto?suggest=1&id='+E.id);
 if(!current()||E.tool==='mask')return;b.disabled=false;if(r.error)return toast(r.error);
 for(const k of AUTOK)setPv(k,r[k]||0);
 commit();edPanel();changed();if(!Object.keys(r).length)toast(t("这张不需要自动调整。"))}
const autoBtn=()=>E.tool!=='mask'&&(P.items.find(i=>i.id===E.id)||{}).plain?`<button class="hend" title="${t("JPG 默认保持原样，点一下自动调整明暗和颜色")}" onclick="event.stopPropagation();autoTone(this)">${t("自动")}</button>`:'';
// 只能是 0–100 的两项：从别的照片粘贴来的加上自动的可能超出，按实际生效的显示
const lim0=(p,v)=>p==='fill'||p==='denoise_color'?Math.max(0,Math.min(100,v)):v;
const autoV=p=>E.tool!=='mask'&&E.au&&E.au[p]||0;
function slIn(p,el,st,sc){const a=autoV(p),lim=+el.max*sc,want=el.value*sc-a,v=Math.max(-lim,Math.min(lim,want));
 if(a&&v!==want)el.value=(v+a)/sc;setT(p,v,1,st,sc)}
async function relink(){const id=PAGE==='edit'&&E&&E.id,pid=P.id,r=await api('/api/relink',{project:pid});
 if(r.error)return toast(r.error);
 const moved=id&&(PAGE!=='edit'||!E||E.id!==id);
 // 硬盘插回了原来的位置：路径都对，重新读一次就行
 if(!r.fixed&&!r.still){if(P?.id!==pid||moved)return;return id?edLoad(true):PAGE==='cull'?openP(pid):undefined}
 toast(r.fixed?t("找回了 {n} 张",{n:r.fixed})+(r.still?t("，还有 {n} 张没找到",{n:r.still}):''):t("别的盘符下也没有找到。插上硬盘后再试，或者照片被挪到了别的文件夹。"));
 if(moved||P?.id!==pid)return;
 if(r.fixed){await openP(pid);if(id)lookOpen(id)}else if(PAGE==='cull'&&P.id===pid)openP(pid)}
// 原片读不到：画面清空、说清楚，别让上一张的画面留着（会以为在调这一张）
function edMissing(msg,lost){const st=$('#stage');if(!st)return;turnEnd();for(const x of [$('#eimg'),$('#oimg')])if(x){x.removeAttribute('src');x.style.visibility='hidden'}
 let m=$('#edmiss');if(!m){m=document.createElement('div');m.id='edmiss';m.setAttribute('role','status');st.appendChild(m)}
 m.innerHTML=`<p>${esc(msg)}</p>`+(lost?`<p><button onclick="relink()" title="${t("移动硬盘每次插上的盘符可能不一样（上次 I:，这次 J:）。在别的盘符下找同样路径、同样大小的文件，找到就改回来。")}">${t("硬盘换了盘符？自动找回")}</button></p>`:'');
 const p=$('#panel');if(p){p.style.removeProperty('--sheet');p.dataset.sheet=''}
 const hc=$('#hist');if(hc&&hc.getContext)hc.getContext('2d').clearRect(0,0,hc.width,hc.height)}
// 缩略图读不到（原片不在、也没有缓存）：换成占位图，不显示破图标
const MISS_IMG='data:image/svg+xml,'+encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 90 60" fill="none" stroke="#8d867b" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><rect x="35" y="21" width="20" height="16" rx="2.500"/><path d="M36 34l6-6 5 5 3-3 5 4M33 41l24-24"/></svg>');
document.addEventListener('error',e=>{const im=e.target;if(im.tagName==='IMG'&&/\/thumb\//.test(im.src)&&!im.dataset.miss){
 if(im.closest('.strip')&&im.parentNode.children.length>1){im.remove();stripFit();return}
 im.dataset.miss=1;im.src=MISS_IMG;im.title=t("原片找不到了（移动硬盘没插上，或者文件被移走了）")}},true);
// 风格按钮上的小图：大图出来以后再取，换照片、改裁剪、增减风格时更新
function styleSheet(){const p=$('#panel');if(!p||!E||!window.STY)return;
 const id=E.id,u=`/styles/${id}?n=${STY.length}-${enc(STY[STY.length-1].name)}${rv(id)}`+(E.crop?'&c='+enc(JSON.stringify(E.crop)):'')+(E.t.protect_off?'&po=1':'')+(MDV?'&mv='+MDV:'');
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
// ---- AI 模型：不在安装包里。第一次打开时问一次；以后在「设置」里下载、删除、换位置。都要点了才下载 ----
const MDK=['cull','people','denoise'];
const mdText=()=>({cull:[t("自动选片"),t("分组、推荐好照片，学你的选片口味")],people:[t("天空和人物识别"),t("天空蒙版选得更准，蒙版里一键选中人物，套风格时保护人物")],denoise:[t("AI 降噪"),t("去掉高感光度 RAW 的噪点")]});
// MD：上次问到的情况；MDW：正在下载的任务；MDV：模型每变一次加一，修图页的图要重新取
let MD=null,MDW=null,MDV=0;
async function modelsAsk(){if(localStorage.getItem('models_asked'))return;const s=await api('/api/models');if(s.error||dialog||s.items.every(x=>x.ready))return;
 localStorage.setItem('models_asked','1');mdShow(s)}
async function modelsOpen(keys,after){if(MDW)return mdProgress();const s=await api('/api/models');if(s.error)return toast(s.error);mdShow(s,keys,after)}
let MDAFTER=null;
function mdShow(s,keys,after){MD=s;MDAFTER=after||null;if(s.job)return mdWatch(s.job,true);showM(mdBody(keys||MDK),'.primary');mdSum()}
function mdBody(keys){const T=mdText();
 return `<div class="dlg mdd"><h2>${t("下载 AI 模型")}</h2><p class="lead">${t("一共 {n} 个，下载后全部功能都能用。照片只在你的电脑上处理。",{n:MD.items.length})}</p>
  <div class="mdl">${MD.items.map(m=>{const x=`<span><b>${T[m.key][0]}</b><small>${T[m.key][1]}</small></span>`;
   return m.ready?`<div class="mr">${x}<span class="ok">✓ ${t("已下载")}</span></div>`:`<label><input type="checkbox" data-k="${m.key}" ${keys.includes(m.key)?'checked':''} onchange="mdSum()">${x}<span class="sz">${mb(m.size)}</span></label>`}).join('')}</div>
  <div class="mloc"><span class="mut">${t("存到")}</span><div class="pt"><span title="${esc(MD.dir)}">${esc(MD.dir)}</span><small>${mdFree()}</small></div><button onclick="mdPick(this)">${t("更改…")}</button></div>
  <p class="mut small">${t("不下载也能导入、手动选片和调色。以后随时可以在「设置」里下载。")}</p>
  <div class="mfoot"><button class="ghost" onclick="closeM()">${t("以后再说")}</button><button class="primary" onclick="mdGo(this)"></button></div></div>`}
const mdFree=()=>MD.free==null?t("现在找不到这个位置"):t("剩余 {size}",{size:mb(MD.free)});
const mdTicked=()=>[...document.querySelectorAll('.mdl [data-k]')].filter(x=>x.checked).map(x=>x.dataset.k);
function mdSum(){const b=$('.mdd .primary'),k=mdTicked();if(!b)return;b.disabled=!k.length;b.textContent=k.length?t("下载（{size}）",{size:mb(MD.items.filter(m=>k.includes(m.key)).reduce((a,m)=>a+m.size,0))}):t("下载")}
async function mdGo(b){const keys=mdTicked(),after=MDAFTER,current=modalCurrent();b.disabled=true;const r=await api('/api/models/start',{keys});if(r.error){b.disabled=false;return toast(r.error)}MDAFTER=after;mdWatch(r.job,current())}
// 换位置：已经下载的一起搬过去
async function mdPick(b){const current=modalCurrent(),old=b.textContent,keys=mdTicked(),win=!!$('#mb .mdd');b.disabled=true;
 let r=await api('/api/pickdir',{start:MD.dir,purpose:'models'});
 if(r.path){b.textContent=MD.items.some(m=>m.own)?t("正在移动…"):old;r=await api('/api/models/dir',{dir:r.path})}
 if(r.error)toast(r.error);else if(r.items)MD=r;
 if(!current())return;b.disabled=false;b.textContent=old;
 if(!r.items)return;if(win){renderM(mdBody(keys),'.primary');mdSum()}else mdRows()}
// 下载时窗口可以关掉，在后台继续；窗口和设置里的进度一起更新
function mdProgress(){showM(mdProgBody(),'.primary');mdPaint()}
function mdProgBody(){const T=mdText(),s=MDW.st;return `<div class="dlg mdp"><h2>${t("正在下载")}</h2><p class="lead"></p>
  <div class="mdl">${Object.keys(s.items||{}).map(k=>`<div class="mr" data-p="${k}"><span><b>${T[k][0]}</b><i class="pb"><i></i></i></span><span class="sz"></span></div>`).join('')}</div>
  <div class="mfoot"><button class="ghost" onclick="mdStop(this)">${t("取消下载")}</button><button class="primary" onclick="closeM()">${t("后台下载")}</button></div></div>`}
function mdLeft(s){return s.eta==null?'':t("，")+(s.eta>=90?t("还剩约 {n} 分钟",{n:Math.round(s.eta/60)}):t("还剩约 {s} 秒",{s:Math.max(1,Math.round(s.eta))}))}
function mdState(k,s){const v=s.items[k];return s.failed.includes(k)?t("没有成功"):v>=1?'✓ '+t("已完成"):v>0?Math.floor(v*100)+'%':t("等待中")}
function mdPaint(){const s=MDW&&MDW.st,box=$('#mb .mdp');if(!s||!s.items)return;
 if(box){const down=Object.keys(s.items).some(k=>s.items[k]<1&&!s.failed.includes(k));box.querySelector('h2').textContent=down?t("正在下载"):t("正在准备…");
  box.querySelector('.lead').textContent=down?`${mb(s.done)} / ${mb(s.total)}${mdLeft(s)}`:`${s.stage_label}${s.total>1?t("：{done} / {total}",{done:s.done,total:s.total}):''}`;
  box.querySelectorAll('[data-p]').forEach(r=>{const k=r.dataset.p,v=s.items[k],e=r.querySelector('.sz');e.textContent=mdState(k,s);e.classList.toggle('ok',v>=1);r.querySelector('.pb i').style.width=v*100+'%';r.querySelector('.pb').hidden=v>=1})}
 mdRows()}
function mdStop(b){if(!MDW)return;b.disabled=true;b.textContent=t("正在取消…");MDW.stop=true;api('/api/job/cancel',{job:MDW.job}).then(r=>{if(r.error){b.disabled=false;b.textContent=t("取消下载");if(MDW)MDW.stop=false}})}
async function mdWatch(job,show){if(MDW)return show&&mdProgress();const w=MDW={job,st:{items:Object.fromEntries((show?mdTicked():[]).map(k=>[k,0])),failed:[],done:0,total:0}},d0=dialog;
 let first=true,st;
 for(;;){st=await api('/api/import/status?job='+job);if(jobStatus(st)!=='running')break;w.st=st;
  if(first&&show&&dialog===d0){renderM(mdProgBody(),'.primary');first=false}
  mdPaint();await new Promise(r=>setTimeout(r,400))}
 MDW=null;mdDone(st)}
function mdFresh(){MDV++;for(const o of [PEO,AIS])for(const k in o)delete o[k];KINDS_OK=null;if(E)E.au=null;if(PAGE==='edit'&&E){edPanel();LD.sharp=true;edLoad(false)}}
async function mdDone(st){const how=jobStatus(st),shown=!!(dialog&&$('#mb .mdp')),after=MDAFTER,T=mdText(),bad=(st.failed||[]).map(k=>T[k][0]);MDAFTER=null;if(shown)closeM();mdFresh();
 toast(how==='cancelled'?t("已取消下载。"):bad.length?(st.full?t("磁盘空间不够了，{list}没有下载成功。",{list:bad.join(t("、"))}):t("{list}没有下载成功，请检查网络后再试。",{list:bad.join(t("、"))})):how!=='done'?(st.error||t("没有成功，请稍后再试。")):st.projects?t("模型已就绪，已为 {n} 个项目补上推荐。",{n:st.projects}):t("模型已下载。"));
 mdRows(true);if(st.projects)await visionFresh();
 if(shown&&how==='done'&&after)after()}
// 设置里的「模型」：一行一个
function mdSection(){const T=mdText();return MDK.map(k=>setRow(T[k][0],`<span id="md-${k}" class="mdc"></span>`,T[k][1])).join('')+setRow(t("存放位置"),`<button id="mdB" onclick="mdPick(this)">${t("更改…")}</button>`,`<span id="mdD" class="mdd2"></span>`)}
async function mdRows(ask){if(!$('#md-cull'))return;if(ask||!MD){const s=await api('/api/models');if(s.error||!$('#md-cull'))return;MD=s;if(s.job&&!MDW)return void mdWatch(s.job)}
 const w=MDW&&MDW.st;
 for(const m of MD.items){const el=$('#md-'+m.key),on=w&&w.items&&m.key in w.items&&!w.failed.includes(m.key),n=mdText()[m.key][0];
  const h=on?`<span class="mut">${mdState(m.key,w)}</span><button ${MDW.stop?'disabled':''} onclick="mdStop(this)">${t("取消")}</button>`:
   m.ready?`<span class="mut">${mb(m.size)}</span>${m.own?`<button ${MDW?'disabled':''} aria-label="${t("删除「{n}」模型",{n})}" onclick="mdDel('${m.key}')">${t("删除")}</button>`:''}`:
   `<button ${MDW?'disabled':''} aria-label="${t("下载「{n}」模型",{n})}" onclick="mdOne('${m.key}',this)">${t("下载 {size}",{size:mb(m.size)})}</button>`;
  if(el.dataset.h!==h){el.dataset.h=h;el.innerHTML=h}}
 $('#mdD').textContent=`${MD.dir} · ${mdFree()}`;$('#mdB').disabled=!!MDW}
async function mdOne(k,b){b.disabled=true;const r=await api('/api/models/start',{keys:[k]});if(r.error){b.disabled=false;return toast(r.error)}mdWatch(r.job)}
function mdDel(k){askSure(t("删除「{n}」模型？",{n:mdText()[k][0]}),t("以后需要时可以重新下载。照片和调整都不受影响。"),t("删除"),async()=>{const r=await api('/api/models/delete',{key:k});if(r.error)return toast(r.error);MD=r;mdFresh();mdRows()})}
async function visionOpen(){const v=await api('/api/vision');if(v.error)return toast(v.error);if(v.ready)return visionStart();modelsOpen(['cull'])}
async function visionStart(){const r=await api('/api/vision/start',{});if(r.error)return toast(r.error);
 if(!dialog)showM('');
 const st=await aiWatch(r.job,s=>s.stage_label||t("正在准备…"));closeM();
 if(st.status==='cancelled')return toast(t("已取消。下次可以在选片页接着做。"));
 if(st.status!=='done')return toast(st.error||t("没有成功，请稍后再试。"));
 toast(st.projects?t("模型已就绪，已为 {n} 个项目补上推荐。",{n:st.projects}):t("模型已就绪，以后导入的照片会自动推荐。"));
 visionFresh()}
async function visionFresh(){if(dialog)return;if(PAGE==='cull'&&P){const p=P,f=await api('/api/project?id='+encodeURIComponent(p.id));if(P!==p||PAGE!=='cull')return;if(f.error)return toast(f.error);P=f;render()}else if(PAGE==='home')home()}
// ---- 保护人物：照片里有人、又套了风格时才出现，默认开。认人要一秒左右，照片显示出来以后先认好 ----
const PEO={};
function peopleAsk(id){if(id in PEO)return;PEO[id]=null;api('/api/people?id='+id).then(r=>{if(!r||r.error){delete PEO[id];return}PEO[id]=!!r.people;if(r.people&&E&&E.id===id&&E.tool==='tone')edPanel()})}
function peopleRow(){if(PEO[E.id]===undefined)peopleAsk(E.id);
 return PEO[E.id]?`<div class="aigrp"><label title="${t("人跟着风格变得少一点，不会和背景一样暗、一样偏色。")}"><input type="checkbox" ${E.t.protect_off?'':'checked'} onchange="if(this.checked)delete E.t.protect_off;else E.t.protect_off=1;commit();changed()"> ${t("保护人物")}</label></div>`:''}
// ---- AI 降噪：面板里一个可选的块；第一次点开始算（随时可以取消），算好以后点一下开、再点一下关 ----
const AIS={},AIV={};let AILOCK=false,AIJOB=null;
function aiRow(){if(!E)return '';const id=E.id,s=AIS[id];
 if(s===undefined){AIS[id]=null;api('/api/aidn?id='+id).then(r=>{if(r?.error){delete AIS[id];return}AIS[id]=r||{};if(E&&E.id===id&&E.tool==='tone')edPanel()});return ''}
 if(!s||!s.raw)return '';
 if(!s.supported)return `<p class="mut small">${s.why?esc(s.why):t("这台相机的 RAW 排列特殊（例如富士 X-Trans），AI 降噪暂不支持，请用上面的降噪。")}</p>`;
 // 从别的照片粘贴、同步过来的：开着，只是还没算过
 const on=!!OPS().ai_denoise;
 return `<div class="aigrp"><label><input type="checkbox" ${on?'checked':''} onclick="event.preventDefault();aiClick()"> ${t("AI 降噪")}</label>${on?slRow(['ai_denoise',t("强度"),0,100,1,.01]):''}${on&&!s.done?`<p class="mut small">${t("还没计算，导出时会自动算好。")} <button onclick="AIK=OPS().ai_denoise||AIK;aiOpen()">${t("现在计算")}</button></p>`:''}</div>`}
let AIK=.7;
function aiClick(){if(!E)return;const s=AIS[E.id]||{};
 if(OPS().ai_denoise){AIK=OPS().ai_denoise;return aiOff()}
 if(s.done){OPS().ai_denoise=AIK;commit();edPanel();LD.sharp=true;changed();return}
 aiOpen()}
function aiBody(){return `<h2>${t("AI 降噪")}</h2>
 <p class="mut">${t("每张照片算一次，过程中随时可以取消。")}</p>
 <p><button onclick="closeM()">${t("取消")}</button> <button class="primary" onclick="aiRun()">${t("开始降噪")}</button></p>`}
async function aiOpen(){if(!E)return;const id=E.id,s=await api('/api/aidn?id='+id);if(!E||E.id!==id||PAGE!=='edit')return;if(s.error)return toast(s.error);AIS[id]=s;
 if(!s.supported)return toast(s.why||t("AI 降噪只支持 RAW 照片。"));
 if(!s.model)return modelsOpen(['denoise'],()=>{if(E&&E.id===id&&PAGE==='edit')aiOpen()});
 showM(aiBody(),'.primary')}
function aiProgress(title,st){if(typeof title==='function')title=title(st);const pct=st.total?Math.round(st.done/st.total*100):0;
 const left=st.eta!=null?t("还剩约 {s} 秒",{s:Math.max(1,Math.round(st.eta))}):t("正在估计剩余时间…");
 if(!$('#mb .aip'))renderM(`<div class="aip" style="min-width:min(360px,80vw)"><h2></h2><progress max="100" value="0" style="width:100%"></progress><p class="mut small"></p><p><button onclick="aiCancel(this)">${t("取消")}</button></p></div>`,'.mut + p button');
 $('#mb h2').textContent=title;$('#mb progress').value=pct;$('#mb .aip .small').textContent=`${pct}% · ${left}`;
 $('#mb .mx').hidden=true}
async function aiWatch(job,title){AIJOB=job;AILOCK=true;aiProgress(title,{done:0,total:1});
 try{for(;;){await new Promise(r=>setTimeout(r,400));const st=await api('/api/import/status?job='+job);
  if(st.status==='running'){aiProgress(title,st);continue}
  return st}}finally{AILOCK=false;AIJOB=null}}
async function aiRun(){const id=E.id,k=AIK,current=modalCurrent();
 if(!AIS[id]||!AIS[id].done){const r=await api('/api/aidn/run',{id});if(r.error)return toast(r.error);
  // 还没开始算就关了窗口：不做了
  if(!current())return void api('/api/job/cancel',{job:r.job});
  const st=await aiWatch(r.job,t("正在 AI 降噪"));
  if(st.status!=='done'){closeM();return toast(st.status==='cancelled'?t("已取消，照片没有改动。"):(st.error||t("AI 降噪没有成功。")))}
  AIS[id]={...AIS[id],done:true};AIV[id]=(AIV[id]||0)+1}
 closeM();if(!E||E.id!==id)return;
 OPS().ai_denoise=k;commit();edPanel();LD.sharp=true;changed();toast(t("AI 降噪已开启。"))}
// 看完一张，趁空闲把胶片条里下一张（按你翻的方向）的 RAW 先解出来；只这一张，换页或离开就不再做
function warmNext(id,k=0){if(!E||E.id!==id||PAGE!=='edit')return;if(LD.busy||Z.midB===id){if(k<20)setTimeout(()=>warmNext(id,k+1),500);return}const L=lookList(),i=L.findIndex(x=>x.id===id),n=L[i+(E.dir||1)];
 if(n&&!WARM.has(n.id)){WARM.add(n.id);WARMB++;fetch('/look/'+n.id+'?v=warm&w=1400').then(()=>{if(E&&E.id===id&&Z.midK)return fetch('/look/'+n.id+'?v=warm&w='+MID)}).catch(()=>{}).finally(()=>WARMB--)}}
const WARM=new Set();
function aiOff(){delete OPS().ai_denoise;commit();closeM();edPanel();LD.sharp=true;changed()}
function aiCancel(b){if(b){b.disabled=true;b.textContent=t("正在取消…")}if(AIJOB)api('/api/job/cancel',{job:AIJOB}).then(r=>{if(r.error&&b){b.disabled=false;b.textContent=t("取消")}})}
const LENS={};
function lensTag(id){const v=LENS[id];
 if(v===undefined){LENS[id]=null;api('/api/lens?id='+id).then(r=>{if(r?.error){delete LENS[id];return}LENS[id]=r?.state||'';if(PAGE==='edit'&&E&&E.id===id)edBar()});return ''}
 const m={ok:[t("✓ 镜头校正"),t("畸变、暗角、色差已按这支镜头自己的参数校正")],
  none:[t("未做镜头校正"),t("这张 RAW 里读不到镜头的校正参数（多见于较老的相机、手动或转接镜头），畸变和暗角保持原样")],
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
 $('#ename').textContent=`${it.name} · ${k+1} / ${its.length}`+(it.stars?' · '+starText(it.stars):'');
 $('#eimg').alt=it.name+t("（调整后）");$('#oimg').alt=it.name+t("（原片）");
 $('#hex').innerHTML=esc(exifShort(it.exif)).split(' ').filter(Boolean).map(s=>`<span>${s}</span>`).join('')+lensTag(E.id);
 $('#bcmp').classList.toggle('on',E.cmp==='split');$('#bcmp').setAttribute('aria-pressed',E.cmp==='split');
 ['tone','crop','mask'].forEach(t=>{const b=$('#r_'+t);b.classList.toggle('on',E.tool===t);b.setAttribute('aria-pressed',E.tool===t)});
  const more=$('#r_more');more.hidden=!canHeal();more.classList.toggle('on',E.tool==='heal');
 for(const b of document.querySelectorAll('.sbar .ico'))b.disabled=E.tool==='crop';
 const st=$('#stage');st.classList.toggle('cmp',E.cmp==='split'&&E.tool!=='crop');st.classList.toggle('cropping',E.tool==='crop')}
// 修图页里的勾：只决定「同步」给谁，不改「选片」里留下了哪些。换项目就清空
const MS=new Set();let MSA=null;
const syncIds=()=>lookList().map(i=>i.id).filter(i=>MS.has(i)&&i!==E.id);
function msDraw(){for(const el of document.querySelectorAll('#fs .ft')){const on=MS.has(+el.dataset.id);el.classList.toggle('on',on);el.querySelector('.chk').setAttribute('aria-pressed',on)}
 if(E.tool==='tone')edPanel()}
function msTick(id){MS.has(id)?MS.delete(id):MS.add(id);MSA=id;msDraw()}
function msAll(on){MS.clear();if(on)lookList().forEach(i=>MS.add(i.id));msDraw()}
function fsClick(e,id){
 if(e.ctrlKey||e.metaKey){if(id!==E.id)msTick(id);return}
 if(e.shiftKey){const L=lookList().map(i=>i.id),b=L.indexOf(id);let a=L.indexOf(MSA??E.id);if(a<0)a=L.indexOf(E.id);
  L.slice(Math.min(a,b),Math.max(a,b)+1).forEach(i=>MS.add(i));msDraw();return}
 MSA=id;lookOpen(id)}
// 缩略图上点右键。复制、粘贴、重置先切到那张，看得见改的是哪张
function fsMenu(e,id){const it=P.items.find(i=>i.id===id),c=e.currentTarget;if(!it||!E)return;
 const at=f=>async()=>{if(E.id!==id)await lookOpen(id);if(PAGE==='edit'&&E&&E.id===id)f()};
 ctxMenu(e,[{stars:it.stars||0,run:n=>setStars(id,n)},...(id===E.id?[]:[[MS.has(id)?t("取消勾选"):t("勾选，准备同步"),()=>msTick(id)]]),'-',
  [t("复制调整"),at(clipOpen)],...(localStorage.getItem('clip')?[[t("粘贴调整"),at(clipPaste)]]:[]),[t("重置这张"),at(edReset)]]);
 POPBACK=c.querySelector('img')}
function edStrip(){const its=lookList();put($('#fs'),its.map(i=>`<span class="ft${i.id===E.id?' cur':''}${MS.has(i.id)?' on':''}" data-id="${i.id}" oncontextmenu="fsMenu(event,${i.id})"><img loading="lazy" src="/thumb/${i.id}?s=200" title="${esc(i.name)}" alt="${esc(i.name)}" ${action(t("查看照片：{name}",{name:i.name}))} aria-current="${i.id===E.id}" data-focus="strip-${i.id}" onclick="fsClick(event,${i.id})"><b class="chk" ${action(t("同步给这张：{name}",{name:i.name}))} ${pressed(MS.has(i.id))} title="${t("同步给这张（Ctrl+点）")}" onclick="msTick(${i.id})">${ICON.check}</b></span>`).join(''),()=>$('#fs .cur img'));
 const c=$('#fs .cur');c&&c.scrollIntoView({block:'nearest',inline:'center'})}
// 鼠标停在缩略图条上，上下滚就左右滑；触控板本来就能横着滑，不用管
function stripWheel(el){let to=0,run=0;
 const go=()=>{const d=to-el.scrollLeft;if(Math.abs(d)<1.5||!el.isConnected){el.scrollLeft=to;run=0;return}
  const was=el.scrollLeft;el.scrollLeft=was+(Math.abs(d)<5?Math.sign(d):d*.25);run=el.scrollLeft===was?0:requestAnimationFrame(go)};
 el.addEventListener('wheel',e=>{if(e.ctrlKey||Math.abs(e.deltaX)>Math.abs(e.deltaY))return;
  const max=el.scrollWidth-el.clientWidth;if(max<=0)return;e.preventDefault();
  const step=e.deltaY*(e.deltaMode===1?40:e.deltaMode===2?el.clientWidth:2);
  to=Math.max(0,Math.min(max,(run?to:el.scrollLeft)+step));if(!run)run=requestAnimationFrame(go)},{passive:false});
 // 点了某一张、按了键：以它为准，停下没滑完的
 for(const k of ['pointerdown','keydown'])el.addEventListener(k,()=>{cancelAnimationFrame(run);run=0})}
async function lookStep(d){const its=lookList(),i=its.findIndex(it=>it.id===E.id),next=its[i+d];if(!next)return;
 const fromStrip=$('#fs').contains(document.activeElement);await lookOpen(next.id);
 if(fromStrip&&$('#fs')?.contains(document.activeElement))focusEl($('#fs .cur img'))}
const SATG='linear-gradient(90deg,#888,#e84c4c,#e8c23a,#4cc96b,#4c8de8)';
const HUEG='linear-gradient(90deg,#e84c4c,#e8c23a,#4cc96b,#4cc9c9,#4c6de8,#b04ce8,#e84c4c)';
// [路径, 名字, 最小, 最大, 步长, 显示值 × sc = 存的值, 轨道颜色]
// 照片里有人才出现；背景很亮、人很暗时自动给一个值
const hasFill=()=>!!E&&E.tool!=='mask'&&!!(PEO[E.id]||E.t.fill||E.au&&E.au.fill);
const SL=()=>[['明暗',[['exposure',t("曝光"),-2,2,.05,1],['contrast',t("对比度"),-100,100,1,.01],['highlights',t("高光"),-100,100,1,.01],['shadows',t("阴影"),-100,100,1,.01],['whites',t("白色"),-100,100,1,.02],['black',t("黑色"),-100,100,1,.02],...(hasFill()?[['fill',t("人物补光"),0,100,1,.02]]:[])]],
 ['白平衡与色彩',[['temp',t("色温"),-100,100,1,.05,'linear-gradient(90deg,#3d6bd8,#bbb,#e8c23a)'],['tint',t("色调"),-100,100,1,.04,'linear-gradient(90deg,#3cae4a,#bbb,#c94fc9)'],['vibrance',t("自然饱和度"),-100,100,1,.01,SATG],['saturation',t("饱和度"),-100,100,1,.01,SATG]]],
 ['质感',[['texture',t("纹理"),-100,100,1,.01],['clarity',t("清晰度"),-100,100,1,.01],['dehaze',t("去除薄雾"),-100,100,1,.01],...(EXP()?[['skyglow',t("去光污染（星空，实验）"),0,100,1,.01]]:[])]],
 ['锐化与降噪',[['sharpen',t("锐化"),0,100,1,.01],['sharpen_mask',t("锐化蒙版"),0,100,1,.01],['denoise',t("降噪"),0,100,1,.01],['denoise_color',t("颜色噪点"),0,100,1,.01],['defringe',t("去紫边"),0,100,1,.01],['defringe_green',t("去绿边"),0,100,1,.01]]],
 ['效果',[['vignette',t("暗角"),-100,100,1,.01],['grain',t("颗粒"),0,100,1,.01],['fade',t("褪色"),0,100,1,.002]]]];
const BANDS=()=>[['Red',t("红"),'#e84c4c'],['Orange',t("橙"),'#e8913a'],['Yellow',t("黄"),'#e8d23a'],['Green',t("绿"),'#4cc96b'],['Aqua',t("青"),'#4cc9c9'],['Blue',t("蓝"),'#4c6de8'],['Purple',t("紫"),'#9a4ce8'],['Magenta',t("品红"),'#e84cc0']];
const HSLM=()=>[[t("色相"),0,.3],[t("饱和度"),1,.01],[t("明度"),2,.01]];
const ZONES=()=>[['shadow',t("阴影"),210],['mid',t("中间调"),35],['high',t("高光"),45]];
const SHUT=JSON.parse(localStorage.getItem('shut')||'{"曲线":1,"分色":1,"三区着色":1,"锐化与降噪":1}');
// ---- 通用：按路径读写调整值（hsl.Red.1、grade.shadow.0 这样的路径） ----
// 浓度还是 0 时选的色相没有效果，不存进调整里，但要记着：等加了浓度就用它
const HUES=new WeakMap();
function hues(){const o=OPS();if(!HUES.has(o))HUES.set(o,{});return HUES.get(o)}
function getP(p){const k=p.split('.');let o=OPS();for(const x of k){if(o==null)break;o=o[x]}
 return o===undefined&&k[0]==='grade'&&k[2]==='0'?hues()[k[1]]:o}
function setPv(p,v){const k=p.split('.');
 if(k.length===1){if(Math.abs(v)<1e-6)delete OPS()[k[0]];else OPS()[k[0]]=+(+v).toFixed(4);return}
 if(k[0]==='hsl'){const h=OPS().hsl=OPS().hsl||{},b=h[k[1]]=h[k[1]]||[0,0,0];b[+k[2]]=+(+v).toFixed(4);if(b.every(x=>!x))delete h[k[1]];if(!Object.keys(h).length)delete OPS().hsl;return}
 if(k[0]==='grade'){const g=OPS().grade=OPS().grade||{};
  if(k[1]==='balance'){if(Math.abs(v)<1e-6)delete g.balance;else g.balance=+(+v).toFixed(3)}
  else{const h=hues(),z=g[k[1]]=g[k[1]]||[h[k[1]]??ZONES().find(t=>t[0]===k[1])[2],0];z[+k[2]]=+(+v).toFixed(3);h[k[1]]=z[0];if(!z[1])delete g[k[1]]}
  if(!['shadow','mid','high'].some(z=>g[z]))delete OPS().grade}}
const fmt=(v,st)=>st<1?(v>0?'+':'')+(+v).toFixed(2):(v>0?'+':'')+Math.round(v);
const pid=p=>p.replace(/\./g,'_');
// 拖「锐化蒙版」时画面换成黑白：白的地方才锐化（Lightroom 要按住 Alt 才看得到）
function smv(on){if(!E||!!E.smv===!!on)return;E.smv=!!on;changed()}
addEventListener('pointerup',()=>smv(0));
function slRow([p,label,mn,mx,st,sc,tr],def){const raw=getP(p),v=lim0(p,((raw??def??0)+autoV(p))/sc),on=raw!=null&&raw!==(def??0)&&raw!==0,sm=p==='sharpen_mask';
 return `<div class="sl ${on?'changed':''}" id="sl_${pid(p)}"><label title="${sm?t("0 是全都锐化；越大越只锐化明显的边缘，天空、墙面这类平滑的地方和上面的噪点不锐化。拖动时画面显示黑白：白的地方才锐化。双击复位"):t("双击复位")}" ondblclick="setT('${p}',${def??0})">${label}</label><output id="o_${pid(p)}">${fmt(v,st)}</output>
 <input type="range" id="r_${pid(p)}" aria-keyshortcuts="Delete" min="${mn}" max="${mx}" step="${st}" value="${v}" aria-label="${label}" ${tr?`style="--track:${tr}"`:''} ${sm?'onpointerdown="smv(1)" onkeydown="smv(1)" onkeyup="smv(0)" ':''}oninput="slIn('${p}',this,${st},${sc})" onchange="commit()" ondblclick="setT('${p}',${def??0})"></div>`}
function setT(p,v,live,st,sc){setPv(p,+v);
 if(st!==undefined){const o=$('#o_'+pid(p));if(o)o.textContent=fmt(lim0(p,(+v+autoV(p))/sc),st);const el=$('#sl_'+pid(p));if(el)el.classList.toggle('changed',!!+v)}
 if(!live){commit();edPanel()}else if(E.tool==='mask'&&E.ov){E.ov=false;maskOverlay()}changed(live&&!FINE.test(p))}
function sec(key,title,body,extra=''){return `<section class="${SHUT[key]?'shut':''}"><h3 onclick="toggleSection(this,'${key}')"><span ${action(title)} data-focus="section-${key}" aria-expanded="${!SHUT[key]}"><span class="car" aria-hidden="true">▼</span>${title}</span>${extra}</h3><div class="body">${body}</div></section>`}
function toggleSection(heading,key){
 SHUT[key]=!SHUT[key];localStorage.setItem('shut',JSON.stringify(SHUT));
 heading.parentNode.classList.toggle('shut');
 heading.firstElementChild.setAttribute('aria-expanded',!SHUT[key]);
 if(!SHUT[key]&&key==='曲线')curveDraw()}
// 蒙版、去污点、裁剪的快捷键：列在 ⌨ 里
const KEYFOOT={mask:()=>t("[ ]|笔刷大小 · X|涂抹 / 擦除 · 按住 Alt|临时擦除 · 按住空格|拖动照片 · O|显示选区 · Shift+O|换显示方式 · Delete|删掉选中的部分 · 右键蒙版名字|更多操作 · Esc 或 M|退出"),heal:()=>t("[ ]|圆圈大小 · V|看清灰尘 · Delete|删掉选中的污点 · 按住空格|拖动照片 · Esc 或 Q|退出"),crop:()=>t("Enter 或 R|完成 · Esc|取消 · 方向键|移动裁剪框，加 Shift 更细")};
function edPanel(){const p=$('#panel');if(!p)return;const ci=$('#eimg');if(ci&&ci.complete&&ci.naturalWidth)clipDraw(ci);edBar();put(p,(E.tool==='crop'?cropPanel():E.tool==='mask'?maskPanel():E.tool==='heal'?healPanel():tonePanel()),()=>$('#r_'+(E.tool==='heal'?'more':E.tool)));cropDraw();maskHandles();if(E.tool!=='crop')curveDraw()}
const rows=t=>SL().find(s=>s[0]===t)[1].map(r=>slRow(r)).join('');
const helpLabels=()=>({look:t("本色和风格"),wb:t("白平衡吸管"),curve:t("曲线"),hsl:t("分色调整"),grade:t("三区着色"),sync:t("同步到勾选的照片"),outsharp:t("输出锐化"),origcopy:t("复制原片")});
const QH=h=>` <span class="q" ${action(helpLabels()[h]+t("说明"))} onclick="event.stopPropagation();helpM('${h}')">?</span>`;
let HSLMODE=0,CCH='curve';
// 专门给某种场景的风格收在折叠的分组里；收起时，正在用的那个写在标题上
const STYOPEN=new Set(JSON.parse(localStorage.getItem('sty_open')||'[]'));
function styGroups(cell){const L=STY.map((s,i)=>[s,cell(s,i)]),of=g=>L.filter(([s])=>(s.group||'')===g).map(x=>x[1]).join('');
 return `<div class="styles">${of('')}</div>`+[...new Set(STY.map(s=>s.group).filter(Boolean))].map(g=>{const on=STYOPEN.has(g),cur=on?null:STY.find(s=>s.group===g&&s.name===E.style);
  return `<div class="styg${on?'':' shut'}"><h4 onclick="styGroup('${g}')"><span ${action(t(g))} data-focus="styg-${g}" aria-expanded="${on}"><span class="car" aria-hidden="true">▼</span>${t(g)}</span>${cur?`<span class="cur">${esc(styleName(cur.name))}</span>`:''}</h4>${on?`<div class="styles">${of(g)}</div>`:''}</div>`}).join('')}
function styGroup(g){STYOPEN.has(g)?STYOPEN.delete(g):STYOPEN.add(g);localStorage.setItem('sty_open',JSON.stringify([...STYOPEN]));edPanel()}
const styOpts=(L=STY)=>{const o=g=>L.filter(s=>(s.group||'')===g).map(s=>`<option value="${esc(s.name)}">${esc(styleName(s.name))}</option>`).join('');
 return o('')+[...new Set(L.map(s=>s.group).filter(Boolean))].map(g=>`<optgroup label="${t(g)}">${o(g)}</optgroup>`).join('')};
function tonePanel(){const others=syncIds().length;
 return sec('风格',t("风格"),`${styGroups((s,i)=>`<span class="stw" ${s.mine?`oncontextmenu="styMenu(event,${esc(JSON.stringify(s.name))})"`:''}><button class="sty ${s.name===E.style?'on':''}" title="${esc(styleNote(s.note))}" ${pressed(s.name===E.style)} onclick="setStyle(${esc(JSON.stringify(s.name))})"><i class="th" style="background-size:100% ${STY.length*100}%;background-position:0 ${i/Math.max(1,STY.length-1)*100}%"></i>${esc(styleName(s.name))}</button>${s.mine?moreBtn(s.name,`styMenu(event,${esc(JSON.stringify(s.name))})`):''}</span>`)}
  ${E.style!=='本色'?`<div class="sl" style="margin-top:8px"><label>${t("强度")}</label><output id="o_str">${Math.round(E.s*100)}%</output><input type="range" min="0" max="150" value="${Math.round(E.s*100)}" aria-label="${t("风格强度")}" oninput="E.s=this.value/100;$('#o_str').textContent=this.value+'%';changed(1)" onchange="commit()"></div>${peopleRow()}`:''}
  ${E.hint&&E.hint.length?`<p class="mut small">${t("类似的画面你常用：{n}",{n:E.hint.slice(0,2).map(h=>`<a href="#" onclick="E.style=${esc(JSON.stringify(h.style))};E.s=${h.strength.toFixed(2)};commit();edPanel();changed();return false">${t("{style}（{m}%）",{style:esc(styleName(h.style)),m:Math.round(h.share*100)})}</a>`).join(t("、"))})}</p>`:''}
  <p><button onclick="recOpen()">${t("推荐风格")}</button> <button onclick="ownOpen()" ${E.style==='本色'&&!Object.keys(E.t).length?'disabled':''} title="${t("把现在的风格、强度和滑块存成一个新风格")}">${t("存成我的风格")}</button></p>`,QH('look'))
 +sec('一句话',t("一句话微调"),`<div class="ltw"><input id="ltw" aria-label="${t("一句话微调")}" placeholder="${t("例如：再暖一点、天空更蓝、别那么灰")}" value="${esc(E.tw)}" oninput="E.tw=this.value" onkeydown="if(event.key==='Enter'&&!ime(event))lookTweak()"><button title="${t("听懂的话会直接改下面的滑块。")}" onclick="lookTweak()">${t("试试")}</button></div>
  ${E.said.length||E.unk.length?`<p class="mut small">${E.said.length?t("已调整：")+esc(E.said.map(tweakText).join(t("、"))):''}${E.unk.length?t("　没听懂：{n}（可以换个说法，比如「更亮」「更冷」）",{n:esc(E.unk.join(t("、")))}):''}</p>`:''}`)
 +toneSections()
 +sec('效果',t("效果"),rows('效果'))
 +sec('同步',t("同步"),`<div class="syncb"><button onclick="lookSync()" ${others?'':'disabled'} title="${t("把这张的风格、强度和所有滑块同步到勾选的照片（裁剪不同步）")}">${others?t("同步到勾选的 {others} 张",{others}):t("在下方勾选要同步的照片")}</button>
  <button onclick="clipOpen()" title="${keyNames('Ctrl+Shift+C')}">${t("复制调整")}</button> <button onclick="clipPaste()" title="${keyNames('Ctrl+Shift+V')}">${t("粘贴")}</button></div>
  <p><label class="mut small" title="${t("实验功能：按每张照片自己的亮度和颜色重新计算调整量")}"><input type="checkbox" id="lad" ${E.so.lad?'checked':''} onchange="E.so.lad=this.checked"> ${t("按每张适配（实验）")}</label></p><p><label class="mut small" title="${t("不勾选时，每张保留自己的降噪。AI 降噪要给每张各算一次，张数多时要等一会儿")}"><input type="checkbox" id="ldn" ${localStorage.getItem('sync_dn')==='1'?'checked':''} onchange="localStorage.setItem('sync_dn',this.checked?'1':'0')"> ${t("连同降噪（包括 AI 降噪）")}</label></p>${E.m.length?`<p><label class="mut small" title="${t("天空、主体等会在每张照片上重新识别；画笔和渐变按同样的位置复制")}"><input type="checkbox" id="lmk" ${E.so.lmk?'checked':''} onchange="E.so.lmk=this.checked"> ${t("连同蒙版（{n} 个）",{n:E.m.length})}</label></p>`:''}${E.d.length?`<p><label class="mut small" title="${t("污点位置一样，干净的来源在每张照片上重新找")}"><input type="checkbox" id="lhl" ${E.so.lhl?'checked':''} onchange="E.so.lhl=this.checked"> ${t("连同去污点（{n} 处）",{n:E.d.length})}</label></p>`:''}`,QH('sync')+(lookList().length>1?`<button class="hend" onclick="event.stopPropagation();msAll(${!others})">${others?t("清除"):t("全选")}</button>`:''))}
function toneSections(){return sec('明暗',t("明暗"),rows('明暗'),autoBtn())
 +sec('白平衡与色彩',t("白平衡与色彩"),rows('白平衡与色彩'),(E.tool==='mask'?'':`<button id="wbp" class="hico${E.pick?' on':''}" ${pressed(!!E.pick)} aria-label="${t("白平衡吸管")}" title="${t("白平衡吸管：点一下，再点照片里本该是白色或灰色的地方（白墙、灰色路面、云）")}" onclick="event.stopPropagation();wbPick(event.detail===0)">${ICON.drop}</button>`)+QH('wb'))
 +sec('曲线',t("曲线"),`<div class="seg" style="margin-bottom:6px">${[['curve',t("亮度")],['curve_r',t("红")],['curve_g',t("绿")],['curve_b',t("蓝")]].map(([k,label])=>`<button class="${CCH===k?'on':''}" ${pressed(CCH===k)} aria-label="${t("{label}曲线",{label})}" onclick="CCH='${k}';edPanel()">${label}${OPS()[k]?' ·':''}</button>`).join('')}</div>
  <canvas id="crv" width="300" height="300" style="width:100%;aspect-ratio:1;background:#111;border-radius:6px;touch-action:none;cursor:crosshair" role="group" tabindex="0" aria-label="${t("曲线，方向键移动控制点，向上翻页和向下翻页切换点，回车加点，删除键删点")}"></canvas>
  <p class="small mut" style="display:flex;justify-content:space-between"><span>${t("点一下加点，拖动调整，双击删点")}</span><a href="#" onclick="delete OPS()[CCH];commit();edPanel();changed();return false">${t("重置")}</a></p>`,QH('curve'))
 +sec('分色',t("分色调整（HSL）"),`<div class="seg" style="margin-bottom:6px">${HSLM().map(([t],i)=>`<button class="${HSLMODE===i?'on':''}" ${pressed(HSLMODE===i)} onclick="HSLMODE=${i};edPanel()">${t}</button>`).join('')}</div>
  ${BANDS().map(([b,n,c])=>slRow([`hsl.${b}.${HSLMODE}`,n,-100,100,1,HSLM()[HSLMODE][2],HSLMODE===0?`linear-gradient(90deg,${c}88,${c},${c}88)`:HSLMODE===1?`linear-gradient(90deg,#888,${c})`:`linear-gradient(90deg,#222,${c},#eee)`])).join('')}`,`<button class="hico${TAT?' on':''}" ${pressed(TAT)} aria-label="${t("在照片上拖")}" title="${t("在照片上拖：按住要调的颜色，往右拖加、往左拖减（Esc 结束）")}" onclick="event.stopPropagation();tatToggle()">${ICON.tat}</button>`+QH('hsl'))
 +sec('三区着色',t("三区着色"),ZONES().map(([z,n,h])=>`<p class="small" style="margin:6px 0 0"><b>${n}</b></p>`+slRow([`grade.${z}.0`,t("色相"),0,360,1,1,HUEG],h)+slRow([`grade.${z}.1`,t("浓度"),0,100,1,.01])).join('')
  +slRow(['grade.balance',t("平衡（偏阴影 ↔ 偏高光）"),-100,100,1,.01]),QH('grade'))
 +sec('质感',t("质感"),rows('质感'))
 +sec('锐化与降噪',t("锐化与降噪"),rows('锐化与降噪')+dnHint()+aiRow()+`<p class="mut small">${t("噪点多少由照片自己测出来，没有噪点的照片几乎不变。放大到 100% 看效果更准。")}</p>`)}
// 一句话的轻提示：几秒后自己消失，读屏软件也会念出来
function toast(msg,act){let el=$('#toast');if(!el){el=document.createElement('div');el.id='toast';el.setAttribute('role','status');document.body.appendChild(el)}
 el.textContent=msg;el.classList[act?'add':'remove']('act');
 if(act){const b=document.createElement('button');b.textContent=act[0];b.onclick=()=>{el.classList.remove('on','act');act[1]()};el.appendChild(b)}
 el.classList.add('on');clearTimeout(el.tm);el.tm=setTimeout(()=>el.classList.remove('on','act'),act?8000:2600)}
// ---- 复制 / 粘贴调整（像 Lightroom：可以只挑几项） ----
const CLIPK={style:['protect_off'],light:['exposure','contrast','highlights','shadows','whites','black','fill'],detail:['texture','clarity','dehaze','sharpen','sharpen_mask','denoise','denoise_color','ai_denoise','defringe','defringe_green'],effects:['vignette','grain','fade','skyglow']};
const clipGroups=()=>[['style',t("风格和强度")],['light',t("明暗")],['color',t("颜色（白平衡、饱和度、曲线、HSL、三区着色）")],['detail',t("质感、锐化与降噪")],['effects',t("效果")],['masks',t("蒙版")],['heal',t("去污点")],['crop',t("裁剪与拉直")]];
const CLIPDEF={style:1,light:1,color:1,detail:1,effects:1,masks:1,heal:0,crop:0};
function clipGroup(k){for(const g in CLIPK)if(CLIPK[g].includes(k))return g;return 'color'}
function clipCount(){const c={style:E.style!=='本色'||E.s!==1,masks:E.m.length,heal:E.d.length,crop:!!E.crop};for(const k in E.t){c[clipGroup(k)]=1}return c}
function clipOpen(){if(!E)return;const has=clipCount(),pick=JSON.parse(localStorage.getItem('clipPick')||'null')||CLIPDEF;
 showM(`<h2>${t("复制调整")}</h2><p class="mut small">${t("勾选要复制的部分，然后在别的照片上按 Ctrl+Shift+V 粘贴。没调过的部分是灰的。")}</p>
  ${clipGroups().filter(([k])=>k!=='heal'||canHeal()).map(([k,n])=>`<p><label class="${has[k]?'':'mut'}"><input type="checkbox" data-clip="${k}" ${pick[k]?'checked':''}> ${n}</label></p>`).join('')}
  <p><button class="primary" onclick="clipCopy()">${t("复制")}</button> <button onclick="closeM()">${t("取消")}</button></p>`)}
function clipCopy(){const pick={};document.querySelectorAll('[data-clip]').forEach(x=>pick[x.dataset.clip]=x.checked);localStorage.setItem('clipPick',JSON.stringify(pick));
 const c={pick,t:{}};if(pick.style){c.style=E.style;c.s=E.s}
 for(const k in E.t)if(pick[clipGroup(k)])c.t[k]=E.t[k];
 if(pick.masks)c.m=E.m;if(pick.heal)c.d=E.d.map(({dx,dy,...s})=>s);if(pick.crop)c.crop=E.crop;
 localStorage.setItem('clip',JSON.stringify(c));closeM();toast(t("已复制。到别的照片上按 Ctrl+Shift+V 粘贴。"))}
function clipPaste(){const c=JSON.parse(localStorage.getItem('clip')||'null');if(!E)return;if(!c)return toast(t("还没有复制调整：先在调好的照片上按 Ctrl+Shift+C。"));
 if(E.tool==='crop')cropDone();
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
 E.pick=!E.pick;setWbCursor();edPanel();if(E.pick&&!keyboard)toast(t("点照片里本该是白色或灰色的地方"));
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
// ---- 分色：在照片上按住要调的颜色左右拖 ----
// 按下的地方是什么颜色，就按分色的权重（每段色相 ±45° 线性过渡）同时动相关的几段；往右拖加，往左拖减
let TAT=false;
const HCEN={Red:0,Orange:30,Yellow:60,Green:120,Aqua:180,Blue:225,Purple:270,Magenta:315};
function tatToggle(on){TAT=on??!TAT;$('#stage')?.classList.toggle('picking',TAT);edPanel();if(TAT)toast(t("在照片上按住要调的颜色，左右拖动（Esc 结束）"))}
function tatHue(p){const im=$('#eimg');if(!im||!im.naturalWidth)return null;const c=tatHue.c||(tatHue.c=document.createElement('canvas'));c.width=c.height=5;
 const g=c.getContext('2d',{willReadFrequently:true}),x=Math.round(p.x*im.naturalWidth),y=Math.round(p.y*im.naturalHeight);g.drawImage(im,x-2,y-2,5,5,0,0,5,5);
 const d=g.getImageData(0,0,5,5).data;let r=0,gr=0,b=0;for(let i=0;i<d.length;i+=4){r+=d[i];gr+=d[i+1];b+=d[i+2]}r/=6375;gr/=6375;b/=6375;
 const mx=Math.max(r,gr,b),mn=Math.min(r,gr,b);if(mx-mn<.04)return {grey:true};
 const h=mx===r?((gr-b)/(mx-mn)+6)%6:mx===gr?(b-r)/(mx-mn)+2:(r-gr)/(mx-mn)+4;return {h:h*60}}
function tatWeights(h){const w={};let s=0;for(const [b,c] of Object.entries(HCEN)){const v=Math.max(0,1-Math.abs((h-c+540)%360-180)/45);if(v>0){w[b]=v;s+=v}}for(const b in w)w[b]/=s;return w}
function tatDown(e){const p=npt(e);if(p.x<0||p.y<0||p.x>1||p.y>1)return false;e.preventDefault();const c=tatHue(p);if(!c)return true;
 if(c.grey){toast(t("这里几乎没有颜色，分色调不动它。换个有颜色的地方。"));return true}
 const w=tatWeights(c.h),sc=HSLM()[HSLMODE][2],start={};for(const b in w)start[b]=getP(`hsl.${b}.${HSLMODE}`)||0;
 toast(HSLM()[HSLMODE][0]+'：'+Object.entries(w).sort((a,b)=>b[1]-a[1]).map(([b,v])=>`${BANDS().find(x=>x[0]===b)[1]} ${Math.round(v*100)}%`).join(' · '));
 const main=Object.entries(w).sort((a,b)=>b[1]-a[1])[0][0],x0=e.clientX,y0=e.clientY,st=$('#stage');
 const hud=document.createElement('div');hud.className='tathud';hud.style.left=x0+18+'px';hud.style.top=y0-16+'px';
 const pt=document.createElement('div');pt.className='tatpt';pt.style.left=x0+'px';pt.style.top=y0+'px';document.body.append(hud,pt);
 const show=()=>{const v=Math.round(getP(`hsl.${main}.${HSLMODE}`)/sc||0);
  hud.innerHTML=`<span>${BANDS().find(x=>x[0]===main)[1]} · ${HSLM()[HSLMODE][0]}</span><i><b style="left:${(v+100)/2}%"></b></i><output>${v>0?'+':''}${v}</output>`};
 show();
 // 按住后鼠标停在按下的地方（隐藏、不动），只看左右移动了多少：往右加、往左减，和面板里的滑块同一个方向
 try{const r=st.requestPointerLock?.({unadjustedMovement:true});r?.catch?.(()=>st.requestPointerLock?.()?.catch?.(()=>{}))}catch(_){}
 let dx=0;
 const mv=ev=>{dx=document.pointerLockElement?dx+ev.movementX:ev.clientX-x0;const du=dx*100/220;
  for(const b in w){const k=`hsl.${b}.${HSLMODE}`,v=Math.max(-100,Math.min(100,start[b]/sc+du*w[b]));setPv(k,v*sc);
   const r=$('#r_'+pid(k)),o=$('#o_'+pid(k));if(r)r.value=v;if(o)o.textContent=fmt(v,1)}
  show();changed(1)};
 const up=()=>{document.removeEventListener('pointermove',mv);document.removeEventListener('pointerup',up);
  if(document.pointerLockElement)document.exitPointerLock();hud.remove();pt.remove();commit();edPanel()};
 document.addEventListener('pointermove',mv);document.addEventListener('pointerup',up);return true}
async function wbSample(p){E.pick=false;setWbCursor();if(p.x<0||p.y<0||p.x>1||p.y>1){edPanel();return}
 const current=editCurrent(),r=await api(`/api/wb?id=${E.id}&style=${enc(E.style)}&s=${E.s}${E.t.protect_off?'&po=1':''}`+geoQ()+`&x=${p.x}&y=${p.y}`);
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
// 拖着曲线换了照片：这次拖动到此为止，不带到下一张
function curveSet(pts){const id=pts.length===2&&pts.every(([a,b])=>Math.abs(a-b)<1e-3);if(id)delete OPS()[CCH];else OPS()[CCH]=pts.map(([a,b])=>[+a.toFixed(4),+b.toFixed(4)]);curveDraw();changed(1)}
function curveDown(e){e.preventDefault();const [px,py]=cxy(e);let pts=curvePts().sort((a,b)=>a[0]-b[0]);
 let k=pts.findIndex(([a,b])=>Math.hypot(a-px,b-py)<.04);
 if(k<0){if(pts.length>=12)return;const f=curveFn(pts);pts.push([px,f(px)]);pts.sort((a,b)=>a[0]-b[0]);k=pts.findIndex(p=>p[0]===px)}
 const me=E,ch=CCH,off=()=>{removeEventListener('pointermove',mv);removeEventListener('pointerup',up)},gone=()=>(E!==me||CCH!==ch||PAGE!=='edit')&&(off(),true);
 const mv=ev=>{if(gone())return;curveMove(pts,k,...cxy(ev));curveSet(pts)};
 const up=()=>{if(gone())return;off();commit();edPanel()};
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
 else if(key==='Delete'||MAC&&key==='Backspace'){if(i>0&&i<pts.length-1){pts.splice(i,1);i--;change=true}}
 else if(dx||dy){curveMove(pts,i,pts[i][0]+dx*step,pts[i][1]-dy*step);change=true}
 else return false;
 E.curvePoint=i;
 if(change){curveSet(pts);commit()}else curveDraw();
 const [x,y]=pts[i];$('#edstatus').textContent=t("第 {n} 个控制点，共 {m} 个，输入 {k}%，输出 {extra}%",{n:i+1,m:pts.length,k:Math.round(x*100),extra:Math.round(y*100)});
 return true}
// ---- 推荐风格：看几张小样，挑一个，用在这张、这一组或已选的照片上 ----
let REC=null;
function ownOpen(){showM(`<h2>${t("存成我的风格")}</h2><p>${t("包含现在的风格、强度和所有滑块，不包含裁剪和蒙版。以后可以用在别的照片上，也可以在「设置」里生成分享码发给朋友。")}</p>
 ${field(t("名字"),inp('ownN',t("给它起个名字")))}<p id="ownM" role="alert" class="mut"></p><p><button onclick="closeM()">${t("取消")}</button><button class="primary" onclick="ownSave()">${t("保存")}</button></p>`,'#ownN')}
async function ownSave(){const msg=$('#ownM');if(msg.dataset.busy)return;msg.dataset.busy=1;const e=E,open=modalCurrent(),r=await api('/api/style/save',{name:$('#ownN').value,style:e.style,strength:e.s,tweak:e.t,shot:e.id});
 if(r.error){delete msg.dataset.busy;if(open())msg.textContent=r.error;return}
 // 风格已经存下，只是列表没刷新成功：关掉窗口，别让人再存一遍
 const ok=await loadStyles();if(!open()||E!==e)return;if(!ok)return closeM();
 // 换成新风格后画面不变：原来的强度和滑块已经在它里面
 const own=e.t;e.style=r.name;e.s=1;e.t={};
 for(const k of ['protect_off','fill'])if(own[k])e.t[k]=own[k];
 if(own.denoise_color<0)e.t.denoise_color=own.denoise_color;
 commit();closeM();edPanel();changed()}
function styMenu(e,n){ctxMenu(e,[[t("删除这个风格"),()=>ownDel(n)]])}
function ownDel(n){showM(`<h2>${t("删除「{name}」？",{name:esc(n)})}</h2><p>${t("它会从列表里消失。已经用了它的照片不受影响。")}</p><p><button class="primary" onclick="ownDelGo(${esc(JSON.stringify(n))})">${t("删除")}</button> <button onclick="closeM()">${t("取消")}</button></p>`)}
async function ownDelGo(n){const r=await api('/api/style/delete',{name:n});if(r.error)return modal(`<p>${esc(r.error)}</p>`);if(!(await loadStyles()))return;closeM();if(E&&PAGE==='edit')edPanel()}
async function recOpen(skip=[],ids){const back=dialogOpener(),edit=editCurrent();if(!skip.length&&(!(await edSave(false))||!edit()))return;
 const it=P.items.find(i=>i.id===E.id),group=it&&it.group!=null?P.items.filter(i=>i.group===it.group&&i.status!=='reject').map(i=>i.id):[E.id];
 if(!group.includes(E.id))group.push(E.id);ids=ids||group;
 showM(`<h2>${t("推荐风格")}</h2><p class="mut">${t("正在看这组照片…")}</p>`,null,back);const open=modalCurrent();
 let r;try{r=await api('/api/recommend',{project:P.id,ids,skip})}catch{r={error:t("没有连上软件，请重试。")}}
 if(!open()||!edit())return;if(r.error)return modal(`<p>${esc(r.error)}</p>`);
 REC={r,ids,group,skip,pick:null};recDraw()}
const recURL=p=>`/look/${E.id}?style=${enc(p.style)}&s=${p.strength}${rv(E.id)}`+geoQ()+'&w=520';
function recDraw(){const {r,group,skip}=REC,cur=[{style:'本色',strength:1,why:t("默认的自然效果")},...r.picks],sel=[E.id,...syncIds()];
 renderM(`<h2>${t("推荐风格")}</h2><p class="mut small">${r.learned?t("按你过去给相似画面选的风格来推荐。"):t("还没学到你的口味，先给这种画面的常见搭配。你选得越多，推荐越像你。")}${r.mixed?t("这几张照片的光线差别比较大，建议分开选。"):''}</p>
  <div class="recs">${cur.map((p,i)=>`<button class="rec ${REC.pick===i?'on':''}" ${pressed(REC.pick===i)} data-focus="rec-${i}" onclick="REC.pick=${i};recDraw()"><img src="${esc(recURL(p))}" alt=""><b>${esc(styleName(p.style))}</b><span class="mut small">${esc(p.why)}</span></button>`).join('')}</div>
  <p class="row">${REC.pick==null?`<span class="mut">${t("点一张小样选中它")}</span>`:`<button class="primary" onclick="recApply([E.id])">${t("用在这张")}</button>${group.length>1?`<button onclick="recApply(REC.group)">${t("用在这一组（{n} 张）",{n:group.length})}</button>`:''}${sel.length>1?`<button onclick="recApply([${sel}])">${t("用在这张和勾选的（{n} 张）",{n:sel.length})}</button>`:''}`}
  <span class="sp"></span>${r.more||skip.length?`<button onclick="recOpen(${r.more?`[...REC.skip,...REC.r.picks.map(p=>p.style)]`:'[]'},REC.ids)">${r.more?t("换一批"):t("回到第一批")}</button>`:''}<button onclick="closeM()">${t("取消")}</button></p>`,null)}
async function recSend(url,body){const p=P,version=p.active_version,id=E.id,open=modalCurrent(),edit=editCurrent(),was=snap();
 let r;try{r=await api(url,{project:p.id,version,...body})}catch{r={error:t("没有连上软件，请重试。")}}
 // 窗口关了、换了照片，后台也已经写进去了：照样把结果收进来，不然下一次保存会用旧的盖掉
 if(P!==p||p.active_version!==version||r.error&&!open())return null;if(r.error){modal(`<p>${esc(r.error)}</p>`);return null}
 const fresh=await api('/api/project?id='+encodeURIComponent(p.id));if(P!==p||fresh.active_version!==version&&!fresh.error)return null;
 if(!open()||!edit()){if(fresh.error)return null;Object.assign(P,fresh);const ids=body.ids||[];
  if(PAGE==='edit'&&E&&E.tool!=='crop'&&(E.id===id||ids.includes(E.id))){const me=E.id,again=lateEdit(edit()?was:E.hist[0]);await lookOpen(me,true);if(again&&P===p&&E&&E.id===me)again()}return null}
 // 后台已经改了，却拿不到新的样子：回主页，不然接着拖滑块会把旧的存回去
 if(fresh.error){closeM();home();toast(fresh.error);return null}
 Object.assign(P,fresh);E.dirty=false;E.logPending=false;await lookOpen(id,true);return r}
async function recApply(ids){const p=REC.pick===0?{style:'本色',strength:1}:REC.r.picks[REC.pick-1];
 if(ids.length===1&&ids[0]===E.id){E.style=p.style;E.s=p.strength;commit();edPanel();changed();closeM();return}
 const r=await recSend('/api/recommend/apply',{ids,style:p.style,strength:p.strength});if(!r)return;REC.before=r.before;REC.logged=r.logged;REC.applied=[p.style,p.strength];finPut(ids.filter(i=>i!==E.id));
 showM(`<h2>${t("已用在 {n} 张照片上",{n:r.n})}</h2><p class="mut">${t("只换了风格，每张自己的滑块和裁剪都没动。")}</p><p class="row"><button onclick="recUndo()">${t("撤销")}</button><span class="sp"></span><button class="primary" onclick="closeM()">${t("好")}</button></p>`)}
async function recUndo(){const r=await recSend('/api/recommend/restore',{before:REC.before,logged:REC.logged,applied:REC.applied});if(!r)return;closeM();if(r.kept)toast(t("有 {n} 张后来又改过，保留了新的调整。",{n:r.kept}))}
function setStyle(n){E.style=n;if(n!=='本色'&&!E.s)E.s=1;commit();edPanel();changed()}
// ---- 撤销、保存 ----
// 等后台回话时又拖过的滑块：记下动过哪几项，换上新内容以后接着用
function lateEdit(before){const a=JSON.parse(before),b=JSON.parse(snap()),diff=(x,y)=>JSON.stringify(x)!==JSON.stringify(y),
  ks=[...new Set([...Object.keys(a.t),...Object.keys(b.t)])].filter(k=>diff(a.t[k],b.t[k])),st=a.style!==b.style||a.s!==b.s;
 return ks.length||st?()=>{if(st){E.style=b.style;E.s=b.s}for(const k of ks)if(b.t[k]===undefined)delete E.t[k];else E.t[k]=b.t[k];commit();edPanel();changed()}:null}
// 三方合并：没动过的换成新来的，动过的留着；分色这种一层套一层的，逐个颜色、逐个数看
function merge3(cur,base,next){const same=(x,y)=>JSON.stringify(x)===JSON.stringify(y),obj=x=>x&&typeof x==='object'&&!Array.isArray(x);
 if(same(cur,base))return next===undefined?undefined:JSON.parse(JSON.stringify(next));
 if(obj(cur)&&obj(next)){const o={};for(const k of new Set([...Object.keys(cur),...Object.keys(next)])){const v=merge3(cur[k],obj(base)?base[k]:undefined,next[k]);if(v!==undefined)o[k]=v}return o}
 return cur}
// 同步写进了正在修的这张：打开以后没动过的换成同步来的，动过的留着
function rebase(n){const a=JSON.parse(E.hist[0]),same=(x,y)=>JSON.stringify(x)===JSON.stringify(y),copy=x=>JSON.parse(JSON.stringify(x));
 if(E.style===a.style&&E.s===a.s){E.style=n.style;E.s=n.strength??1}
 for(const k of new Set([...Object.keys(E.t),...Object.keys(n.tweak||{})])){const v=merge3(E.t[k],a.t[k],n.tweak?.[k]);if(v===undefined)delete E.t[k];else E.t[k]=v}
 if(same(E.m,a.m))E.m=copy(n.masks||[]);if(same(E.d,a.d))E.d=copy(n.heal||[]);
 commit();edPanel();changed()}
// 裁剪没点「完成」以前都算试着看，存的是进裁剪之前的样子
const snap=()=>JSON.stringify({style:E.style,s:E.s,t:E.t,crop:E.tool==='crop'?E.c0:E.crop,m:E.m,d:E.d});
function saveBody(state){const {style,s,t:tweak,crop,m,d}=JSON.parse(state),ed={style,strength:s,tweak,crop:crop||null};if(m&&m.length)ed.masks=m;if(d&&d.length)ed.heal=d;return ed}
// 锐化、降噪、纹理、颗粒要看细节，拖的时候也用清晰的画面
const FINE=/^(sharpen|texture|denoise|ai_denoise|defringe|grain)/;
function changed(live){E.dirty=true;edLoad(false,live);saveSoon()}
function commit(){const s=snap();if(E.hist[E.hist.length-1]!==s){E.hist.push(s);if(E.hist.length>80)E.hist.shift();E.redo=[]}}
// 历史记录：每一步写成一句话（「曝光 0.30」「蒙版」），点哪一步就回到哪一步；之后的步骤还能重做
function histLabel(a,b){if(!a)return t("打开时");const A=JSON.parse(a),B=JSON.parse(b),N={};SL().forEach(([,rs])=>rs.forEach(r=>N[r[0]]=[r[1],r[5]]));
 if(A.style!==B.style)return t("风格：{name}",{name:styleName(B.style)});if(A.s!==B.s)return t("风格浓度 {n}",{n:Math.round(B.s*100)});
 const ks=[...new Set([...Object.keys(A.t||{}),...Object.keys(B.t||{})])].filter(k=>JSON.stringify((A.t||{})[k])!==JSON.stringify((B.t||{})[k]));
 if(ks.length===1&&N[ks[0]]){const [n,sc]=N[ks[0]],v=lim0(ks[0],(((B.t||{})[ks[0]]||0)+(E&&E.au&&E.au[ks[0]]||0))/sc)*sc;return `${n} ${ks[0]==='exposure'?v.toFixed(2):Math.round(v/sc)}`}
 if(ks.length===1&&ks[0]==='protect_off')return t("保护人物");if(ks.length===1&&ks[0]==='hsl')return t("分色调整（HSL）");if(ks.length===1&&ks[0]==='grade')return t("三区着色");if(ks.length===1&&ks[0].startsWith('curve'))return t("曲线");
 if(ks.length)return t("调整 {n} 项",{n:ks.length});
 if(JSON.stringify(A.crop)!==JSON.stringify(B.crop))return t("裁剪");if(JSON.stringify(A.m)!==JSON.stringify(B.m))return t("蒙版");if(JSON.stringify(A.d)!==JSON.stringify(B.d))return t("去污点");return t("一处调整")}
function histOpen(){if(!E||E.tool==='crop')return;const L=E.hist.map((s,i)=>histLabel(E.hist[i-1],s)),R=[...E.redo].reverse().map((s,i,a)=>histLabel(i?a[i-1]:E.hist[E.hist.length-1],s)),cur=E.hist.length-1;
 modal(`<h2>${t("历史记录")}</h2><p class="small mut">${t("点一步回到那时候。回去之后再改，后面的步骤会清掉；不改的话还能重做回来。")}</p><ol class="histl">${[...L.map((l,i)=>`<li><button class="${i===cur?'on':''}" ${pressed(i===cur)} onclick="histGo(${i})">${esc(l)}</button></li>`),...R.map((l,i)=>`<li class="mut"><button onclick="histGo(${cur+1+i})">${esc(l)}</button></li>`)].join('')}</ol>`)}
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
 const state=snap(),body=saveBody(state),ed={...body};if(!ed.crop)delete ed.crop;
 e.saving=(async()=>{
  let msg='';
  try{
   const r=await request('/api/look/choose',{project:p.id,version,shot:id,...body,log});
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
  if(current()){e.dirty=true;modal(`<p>${t("保存失败。{n}你的调整还在，请重试。",{n:msg?esc(msg.replace(/[。.]$/,''))+t("。"):''})}</p><button onclick="closeM();edSave(${log})">${t("重试保存")}</button>`)}
  return false;
 })();
 try{return await e.saving}finally{e.saving=null}}
async function edLeave(){if(!E)return true;HI.length=0;
 // 点了比例，图还没载入：等一下，按那个比例裁好再走
 if(E.tool==='crop'&&E.rq){const e=E;for(let i=0;i<50&&E===e&&e.tool==='crop'&&!e.cz;i++)await new Promise(r=>setTimeout(r,100));if(E!==e)return false}
 if(E.tool==='crop')cropDone(true);
 return !(E.dirty||E.logPending)||(await edSave(true)&&!E.dirty)}
function edReset(){const d=P.version_default||{},g=!!E.crop;if(E.tool==='crop')E.tool='tone';E.style=d.style||'本色';E.s=d.strength??1;E.t={};E.crop=null;E.m=[];E.mk='';E.mp='';E.d=[];E.ds='';E.said=[];E.unk=[];commit();edPanel();changed();if(g)edLoad(true)}
async function lookTweak(){const v=$('#ltw').value.trim();if(!v)return;const current=editCurrent(),sent=JSON.parse(JSON.stringify(E.t)),r=await api('/api/tweak',{text:v,ops:E.t,shot:E.id});
 if(!current())return;
 if(r.error)return modal(`<p>${esc(r.error)}</p>`);
 // 只改这句话动到的那几项：等回话时又拖过的滑块不动
 for(const k of new Set([...Object.keys(sent),...Object.keys(r.ops)]))if(JSON.stringify(sent[k])!==JSON.stringify(r.ops[k])&&JSON.stringify(sent[k])===JSON.stringify(E.t[k])){if(r.ops[k]===undefined)delete E.t[k];else E.t[k]=r.ops[k]}
 E.tw='';E.said=E.said.concat(r.understood);E.unk=r.unknown;commit();edPanel();changed()}
async function lookSync(){const back=dialogOpener(),tg=syncIds();if(!tg.length)return;
 const masks=!!($('#lmk')&&$('#lmk').checked),heal=!!($('#lhl')&&$('#lhl').checked),adapt=!!($('#lad')&&$('#lad').checked),denoise=!!($('#ldn')&&$('#ldn').checked),ai=denoise&&!!E.t.ai_denoise,project=P.id,src=E.id,version=P.active_version,edit=editCurrent(),m=MODAL;
 if(!(await edSave(true))||!edit()||E.dirty||MODAL!==m)return;
 showM(`<h2>${t("同步中…")}</h2>`,null,back);
 const current=modalCurrent(),same=()=>P&&P.id===project&&P.active_version===version;
 const r=await api('/api/sync',{project,src,targets:tg,adapt,masks,heal,denoise,version});
 if(r.error)return current()?modal(`<p>${esc(r.error)}</p>`):toast(r.error);
 // 窗口关了同步还在继续，做完要把结果收进来：不然再改那几张时，会用旧的盖掉刚同步的
 const take=(p,s)=>{Object.assign(P,p);if(PAGE!=='edit'||!E||E.id===src||!s.wrote?.[E.id])return;
  if(!E.dirty&&E.tool!=='crop'&&snap()===E.hist[0])return lookOpen(E.id,true);
  const from=P.edits[src]||{};rebase({...P.edits[E.id],...s.wrote[E.id],...(masks?{masks:from.masks}:{}),...(heal?{heal:(from.heal||[]).map(({dx,dy,...x})=>x)}:{})})};
 // AI 降噪要算一阵子，调整在那之前就写好了：先收进来，这期间改别的照片不会盖掉。算好以后再把正开着的那张换成降噪后的
 let took=false;const early=async s=>{if(took||!s.wrote)return;const p=await api('/api/project?id='+encodeURIComponent(project));if(p.error||took||!same()||p.active_version!==version)return;took=true;take(p,s)};
 const fresh=s=>{setTimeout(()=>{if(same()&&PAGE==='edit')finPut(tg)});for(const id of s.ai_ids||[]){delete AIS[id];AIV[id]=(AIV[id]||0)+1;if(PAGE==='edit'&&E&&E.id===id){edPanel();LD.sharp=true;edLoad(false)}}};
 const late=(p,s)=>{if(p.error||!same()||p.active_version!==version)return;if(!took)take(p,s);fresh(s);if(PAGE==='export'&&!dialog){xGrid();xSide()}toast(t("同步好了"))};
 const poll=async()=>{const s=await api('/api/import/status?job='+r.job);
  if(!current()){if(jobStatus(s)==='running'){await early(s);return setTimeout(poll,600)}
   if(!same()||jobStatus(s)==='cancelled')return;if(jobStatus(s)==='error')return toast(t("没有完成：{error}",{error:s.error}));
   return late(await api('/api/project?id='+encodeURIComponent(project)),s)}
  const said=s.said&&s.said.length?`<p>${t("我理解你想要：")}<b>${esc(s.said.join(t("、")))}</b></p>`:'';
  if(jobStatus(s)==='done'){const p=await api('/api/project?id='+encodeURIComponent(project));if(!current())return late(p,s);
   if(p.error)return modal(`<p>${t("同步完成，刷新项目失败。{error}",{error:esc(p.error)})}</p>`);
   if(p.active_version!==version)return modal(`<p>${t("同步完成，当前调色版本已变更，请重新打开项目查看结果。")}</p>`);
   if(!took)take(p,s);fresh(s);renderM(`<h2>${t("同步好了")}</h2>${said}<p>${t("{done} 张已同步（裁剪不同步，每张保留自己的）。每张都可以再单独微调。",{done:s.done})}</p>${s.ai_left?`<p>${t("{n} 张的 AI 降噪还没算，导出时会自动算好。",{n:s.ai_left})}</p>`:''}${s.ai_no?`<p class="mut">${t("{n} 张不支持 AI 降噪（JPG 或特殊排列的 RAW），画面不会变。",{n:s.ai_no})}</p>`:''}<p><button onclick="closeM()">${t("好")}</button></p>`);return}
  if(jobStatus(s)==='error'){renderM(`<h2>${t("没有完成")}</h2><p>${esc(s.error)}</p><p><button onclick="feedbackOpen()">${t("反馈这个问题")}</button> <button onclick="closeM()">${t("知道了")}</button></p>`);return}
  if(jobStatus(s)==='cancelled'){closeM();return toast(t("已取消，没有同步任何照片。"))}
  await early(s);if(!current())return setTimeout(poll,600);
  progM(r.job,t("同步中…"),s,'',ai);setTimeout(poll,600)};poll()}
// ---- 看原片、左右对比 ----
function hold(on){if(!E||on&&E.tool==='crop')return;const st=$('#stage');if(!st)return;st.classList.toggle('hold',on);$('#bhold').classList.toggle('on',on)}
function cmpToggle(){if(!E||E.tool==='crop')return;E.cmp=E.cmp==='split'?'single':'split';edBar();splitPos()}
function splitPos(){const st=$('#stage');if(!st||!E)return;const r=st.getBoundingClientRect(),sx=E.sx*r.width;$('#split').style.left=sx+'px';$('#split').setAttribute('aria-valuenow',Math.round(E.sx*100));
 $('#oimg').style.clipPath=E.cmp==='split'?`inset(0 ${Math.max(0,Z.W-(sx-Z.x)/Z.s)}px 0 0)`:''}
function splitDrag(e){e.preventDefault();e.stopPropagation();const r=$('#stage').getBoundingClientRect();
 const mv=ev=>{E.sx=Math.min(.98,Math.max(.02,(ev.clientX-r.left)/r.width));splitPos()};
 const up=()=>{removeEventListener('pointermove',mv);removeEventListener('pointerup',up)};addEventListener('pointermove',mv);addEventListener('pointerup',up)}
// ---- 裁剪与拉直 ----
const RAT=()=>[['orig',t("原比例")],['free',t("自由")],['1:1','1:1'],['5:4','5:4'],['4:3','4:3'],['3:2','3:2'],['16:9','16:9']];
// 比例只有一个名字，横竖另外选：竖着的 4:3 存成 3:4。原比例也能横竖对调
const flipR=k=>/:/.test(k)?k.split(':').reverse().join(':'):k;
const ratioOf=k=>{const [a,b]=k.split(':').map(Number);return a/b};
const vert=()=>{const [a,b]=E.ratio.split(':').map(Number);return b&&a!==b?a<b:E.vert??Z.H>Z.W};
const canTurn=()=>E.cz&&E.ratio!=='free'&&E.ratio!=='1:1';
function turnRatio(v){if(!E.cz||vert()===v)return;E.vert=v;setRatio(flipR(E.ratio))}
const cp=o=>Object.assign({},o);
function setTool(t){if(!E||t==='heal'&&!canHeal())return;if(TAT)tatToggle(false);if(E.tool==='crop'){cropDone();if(E.tool==='crop')return;if(!LOCAL_TOOLS.includes(t))return}
 if(LOCAL_TOOLS.includes(t)||LOCAL_TOOLS.includes(E.tool)){const dust=E.tool==='heal'&&E.dust;E.pick=false;setWbCursor();E.tool=E.tool===t?'tone':t==='crop'?'tone':t;E.dust=false;edPanel();maskAfter();maskOverlay();if(dust)edLoad(false);if(LOCAL_TOOLS.includes(E.tool))firstTime(E.tool);if(t!=='crop')return}
 if(t==='crop'){E.pick=false;setWbCursor();E.c0=E.crop?cp(E.crop):null;E.crop=E.crop?cp(E.crop):{x:0,y:0,w:1,h:1,angle:0};E.cbase=cp(E.crop);E.cz=E.rd=E.line=false;E.rq='';E.vert=undefined;E.tool='crop';E.ai=null;E.cauto=E.crop.w>.999&&E.crop.h>.999;hold(false);if(Z.W&&(!Z.k||Z.k===geoK()))cropReady();edPanel();edLoad(true);firstTime('crop')}}
// 整张图载入以后才知道尺寸：这时才能画框，并认出已有的框是什么比例。之前点的比例先记着
function cropReady(){E.cz=true;if(!cvalid(E.crop)){E.crop=cfit(E.crop);E.cbase=cp(E.crop)}const c=E.crop,o=Z.W/Z.H,r=c.w*Z.W/(c.h*Z.H),is=x=>Math.abs(r/x-1)<.01,k=RAT().map(x=>x[0]).filter(x=>/:/.test(x));
 E.ratio=is(o)?'orig':k.find(x=>is(ratioOf(x)))||k.map(flipR).find(x=>is(ratioOf(x)))||'free';
 if(E.ratio==='free')E.cauto=false;
 const q=E.rq;E.rq='';if(q)setRatio(vert()?flipR(q):q);
 if(E.rd){E.rd=false;cropDone()}}
function cropDone(silent){
 // 点了比例，图还没载入就点完成：等载入后按那个比例裁好再完成
 if(!silent&&!E.cz&&E.rq){E.rd=true;return}
 const c=E.crop;if(c&&Math.abs(c.angle)<.01&&c.w>.999&&c.h>.999&&!hasPersp(c))E.crop=null;E.tool='tone';
 if(JSON.stringify(E.crop)!==JSON.stringify(E.c0)){commit();E.dirty=true;saveSoon()}if(!silent){edPanel();edLoad(true)}else cropDraw()}
function cropCancel(){E.crop=E.c0;E.tool='tone';edPanel();edLoad(true)}
function cropFull(){E.cauto=true;E.ratio='orig';E.vert=undefined;E.rq='';E.crop={x:0,y:0,w:1,h:1,angle:0};E.cbase=cp(E.crop);E.ai=null;edPanel()}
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
function setPersp(patch){if(!E.cz)return;const o=E.crop,c=Object.assign({},E.cbase||o,{angle:o.angle,pv:o.pv||0,ph:o.ph||0},patch);for(const k of ['pv','ph'])if(!c[k])delete c[k];
 E.crop=E.cauto?cbest(Object.assign(c,{x:0,y:0},cfull())):cfit(c);cropDraw();const p=$('#pvv');if(p){p.textContent=Math.round(c.pv||0);$('#phv').textContent=Math.round(c.ph||0)}}
async function cropUpright(){if(!E.cz)return;const m=$('#upmsg'),e=E,id=E.id,c0=E.crop;m.textContent=t("正在找竖直的线…");const r=await api('/api/crop/upright',{shot:id});
 if(E!==e||E.tool!=='crop')return;if(E.crop!==c0){$('#upmsg').textContent='';return}const ok=!r.error&&r.angle!=null,flat=ok&&!r.angle&&!r.pv;
 if(ok&&!flat)setPersp({angle:r.angle,pv:r.pv});edPanel();
 $('#upmsg').textContent=flat?t("看起来已经是正的。"):ok?t("已经扶正。觉得上面太重，可以把「竖直」往 0 拖回一点。"):r.error||t("这张照片上不可用（{n}）。",{n:r.why})}
function cropDraw(){const b=$('#cbox');if(!b||!E)return;const on=E.tool==='crop'&&!!E.crop&&E.cz&&!TURN;b.style.display=on?'block':'none';$('#lvl').style.display=on&&E.line?'block':'none';
 const rot=TURN?TURN.css:!on?'':hasPersp(E.crop)?persp(E.crop,Z.W,Z.H).css():E.crop.angle?`rotate(${-E.crop.angle}deg)`:'';$('#eimg').style.transform=rot;$('#oimg').style.transform=rot;
 if(!on)return;const c=E.crop;Object.assign(b.style,{left:c.x*100+'%',top:c.y*100+'%',width:c.w*100+'%',height:c.h*100+'%'});
 const a=$('#angv');if(a)a.textContent=(c.angle>0?'+':'')+(+c.angle).toFixed(1)+'°'}
function cvalid(c){const W=Z.W,H=Z.H,g=persp(c,W,H);
 if(c.x<-1e-6||c.y<-1e-6||c.x+c.w>1+1e-6||c.y+c.h>1+1e-6)return false;
 for(const [px,py] of [[c.x,c.y],[c.x+c.w,c.y],[c.x,c.y+c.h],[c.x+c.w,c.y+c.h]]){const [x,y]=g.src((px-.5)*W,(py-.5)*H);
  if(!(Math.abs(x)<=W/2+.5&&Math.abs(y)<=H/2+.5))return false}return true}
function cfit(c){if(cvalid(c))return c;for(const center of [0,1]){const cx=center?.5:c.x+c.w/2,cy=center?.5:c.y+c.h/2;let lo=0,hi=1;
 for(let i=0;i<30;i++){const m=(lo+hi)/2;if(cvalid(Object.assign({},c,{w:c.w*m,h:c.h*m,x:cx-c.w*m/2,y:cy-c.h*m/2})))lo=m;else hi=m}
 if(lo>.05)return Object.assign({},c,{w:c.w*lo,h:c.h*lo,x:cx-c.w*lo/2,y:cy-c.h*lo/2})}return Object.assign({},c,{x:.25,y:.25,w:.5,h:.5})}
function ratioPx(){const k=E.ratio;if(k==='free')return 0;if(k==='orig'){const r=Z.W/Z.H;return vert()===(r<1)?r:1/r}const [a,b]=k.split(':').map(Number);return a/b}
function ratioN(){const r=ratioPx();return r?r*Z.H/Z.W:0}
function setRatio(k){if(!E.cz){E.rq=ratioOf(k)<1?flipR(k):k;edPanel();return}
 if(E.ai?.crops?.length)E.ai=null;
 if(!/:/.test(k)||k==='1:1')E.vert=vert();E.ratio=k;E.cauto=true;const rn=ratioN();if(hasPersp(E.crop)){setPersp({});E.cbase=cp(E.crop)}else if(rn){const c=E.crop,w=rn>=1?1:rn,h=rn>=1?1/rn:1,cx=c.x+c.w/2,cy=c.y+c.h/2;
  E.crop=cfit(Object.assign({},c,{w,h,x:Math.min(Math.max(cx-w/2,0),1-w),y:Math.min(Math.max(cy-h/2,0),1-h)}));E.cbase=cp(E.crop)}
 edPanel()}
function setAngle(v){if(!E.cz)return;v=Math.max(-15,Math.min(15,+v||0));if(hasPersp(E.crop))return setPersp({angle:v});const c=Object.assign({},E.cbase||E.crop,{angle:v});delete c.pv;delete c.ph;E.crop=cfit(c);cropDraw()}
// 画线拉直：沿着地平线或楼边拖一条线，转到它水平（或竖直）为止。有透视时角度和画面不是简单的旋转关系，逐步逼近
function lineAngle(a,b){const W=Z.W,H=Z.H,c=cp(E.crop),px=p=>[(p.x-.5)*W,(p.y-.5)*H],g0=persp(c,W,H),A=g0.src(...px(a)),B=g0.src(...px(b)),flat=Math.abs((b.x-a.x)*W)>=Math.abs((b.y-a.y)*H);c.angle=c.angle||0;
 for(let i=0;i<30;i++){const g=persp(c,W,H),[x0,y0]=g.out(...A),[x1,y1]=g.out(...B),dx=x1-x0,dy=y1-y0,d=(flat?Math.atan(dy/dx):-Math.atan(dx/dy))*180/Math.PI;c.angle+=d;if(!(Math.abs(d)>.001))break}
 return c.angle}
function lineToggle(on=!E.line){if(!E.cz)return;E.line=on;edPanel()}
function lineDown(e){if(e.button!==0||!E||!E.line)return;e.preventDefault();e.stopPropagation();const s=$('#lvl'),r=s.getBoundingClientRect(),e0=E,p0=npt(e),x0=e.clientX,y0=e.clientY;
 const mv=ev=>{const at=`x1="${x0-r.left}" y1="${y0-r.top}" x2="${ev.clientX-r.left}" y2="${ev.clientY-r.top}"`;s.innerHTML=`<line class="o" ${at}/><line ${at}/>`};
 const end=ev=>{removeEventListener('pointermove',mv);removeEventListener('pointerup',end);removeEventListener('pointercancel',end);s.innerHTML='';
  // 太短的线定不准方向，当作误点
  if(ev.type==='pointercancel'||E!==e0||E.tool!=='crop'||!E.line||Math.hypot(ev.clientX-x0,ev.clientY-y0)<24)return;
  const a=lineAngle(p0,npt(ev));if(!(Math.abs(a)<=15)){$('#lvmsg').textContent=t("这条线太斜了，最多只能转 15°。");return}
  E.line=false;setAngle(+a.toFixed(2));edPanel()};
 addEventListener('pointermove',mv);addEventListener('pointerup',end);addEventListener('pointercancel',end)}
function npt(e){const r=$('#stage').getBoundingClientRect();return {x:(e.clientX-r.left-Z.x)/Z.s/Z.W,y:(e.clientY-r.top-Z.y)/Z.s/Z.H}}
function cropDrag(e,h){if(e.button!==0)return;e.preventDefault();e.stopPropagation();const p0=npt(e),b0=cp(E.crop);
 const e0=E,on=()=>E===e0&&E.tool==='crop';
 const mv=ev=>{if(!on())return;const p=npt(ev);cropMove(h,b0,p.x-p0.x,p.y-p0.y)};
 const up=()=>{removeEventListener('pointermove',mv);removeEventListener('pointerup',up);if(on())E.cbase=cp(E.crop)};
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
 <section><h3>${t("方向")}</h3><div class="seg"><button onclick="rotate(-1)" title="${t("向左转 90°（Ctrl+[）")}">${t("↺ 向左转")}</button><button onclick="rotate(1)" title="${t("向右转 90°（Ctrl+]）")}">${t("↻ 向右转")}</button></div></section>
  <section><h3>${t("比例")}<span class="grow"></span><span class="seg" role="group" aria-label="${t("横或竖")}">${[[false,t("横")],[true,t("竖")]].map(([v,n])=>{const on=canTurn()&&vert()===v;return `<button class="${on?'on':''}" ${pressed(on)} ${canTurn()?'':'disabled'} onclick="turnRatio(${v})">${n}</button>`}).join('')}</span></h3><div class="seg ratio">${RAT().map(([k,n])=>{const on=E.cz?E.ratio===k||E.ratio===flipR(k):E.rq===k;return `<button class="${on?'on':''}" ${pressed(on)} onclick="setRatio('${k}'==='1:1'||!vert()?'${k}':flipR('${k}'))">${n}</button>`}).join('')}</div></section>
 <section><h3>${t("角度")}<span class="grow"></span><button onclick="cropLevel()">${t("自动拉直")}</button><button class="${E.line?'on':''}" ${pressed(!!E.line)} onclick="lineToggle()">${t("画线拉直")}</button><output id="angv" class="small"></output><button class="hico" title="${t("角度归零")}" aria-label="${t("角度归零")}" onclick="setAngle(0);edPanel()">${ICON.reset}</button></h3>
  <div class="sl"><input type="range" aria-keyshortcuts="Delete" min="-15" max="15" step="0.1" value="${c.angle}" aria-label="${t("拉直角度")}" style="--track:linear-gradient(90deg,var(--line),var(--line))" oninput="setAngle(this.value)" ondblclick="setAngle(0);this.value=0"></div>
  <p class="mut small" id="lvmsg">${E.line?t("沿着地平线或楼边拖一条线。"):''}</p></section>
 <section><h3>${t("透视")}<span class="grow"></span><button title="${t("楼房往后倒时用。只补正拍摄角度，不改内容。")}" onclick="cropUpright()">${t("扶正竖线")}</button><button class="hico" title="${t("透视归零")}" aria-label="${t("透视归零")}" onclick="setPersp({pv:0,ph:0});edPanel()">${ICON.reset}</button></h3>${[['pv',t("竖直")],['ph',t("水平")]].map(([k,n])=>`<div class="sl"><label>${n}</label><output id="${k}v">${Math.round(c[k]||0)}</output><input type="range" min="-100" max="100" step="1" value="${c[k]||0}" aria-label="${t("透视")} ${n}" oninput="setPersp({${k}:+this.value})" ondblclick="this.value=0;setPersp({${k}:0})"></div>`).join('')}
  <p class="mut small" id="upmsg" role="status"></p></section>
 <section><p><button onclick="cropFull()">${t("重置裁剪")}</button></p><p style="display:flex;gap:8px"><button class="primary" style="flex:1" title="${t("完成（Enter）")}" onclick="cropDone()">${t("完成")}</button><button title="${t("取消（Esc）")}" onclick="cropCancel()">${t("取消")}</button></p></section>`}
function lvText(a,why){return a?t("按{n}，建议转 {m}{k}°（已经转好，不对就点角度右边的重置箭头）。",{n:why||t("竖直的线"),m:a>0?'+':'',k:a.toFixed(1)}):(a===0?t("看起来已经是正的。"):t("这张照片上自动拉直不可用（{n}），可以试试「画线拉直」。",{n:why||t("把握不够")}))}
function aiBox(a){if(a.loading)return `<p class="mut small">${t("正在看这张照片…")}</p>`;
 const lv=a.angle?lvText(a.angle,a.why):'';
 if(!a.learned)return `${lv?`<p class="small">${lv}</p>`:''}<p class="mut small">${t("还没学到你的构图习惯。做一次构图小测（约 1 分钟），以后这里会按你的习惯给出裁法。")}</p><p><button onclick="quizStart()">${t("去做构图小测")}</button></p>`;
 return `<p class="small">${t("{n}按你的习惯给了 {m} 种裁法：",{n:lv,m:a.crops.length})}</p><div class="seg">${a.crops.map((c,i)=>`<button class="${a.k===i?'on':''}" ${pressed(a.k===i)} aria-label="${t("裁法 {n}",{n:'ABCDE'[i]})}" onclick="aiPick(${i})">${'ABCDE'[i]}</button>`).join('')}</div>
 <p class="mut small">${a.describe.map(esc).join(t("；"))}</p>`}
async function cropAI(){firstTime('aicrop');if(!E.cz)return;const rp=ratioPx(),id=E.id,c0=E.crop,ai=E.ai={loading:true};edPanel();
 const r=await api(`/api/crop/suggest?id=${id}`+((E.ratio!=='orig'||vert()!==Z.H>Z.W)&&rp?`&aspect=${rp}`:''));
 if(!E||E.ai!==ai)return;
 if(r.error||E.crop!==c0||E.tool!=='crop'){E.ai=null;if(E.tool==='crop')edPanel();if(r.error)toast(r.error);return}
 E.ai=r;
 if(r.learned&&r.crops.length){aiPick(0);return}
 if(r.angle)setAngle(r.angle);edPanel()}
async function refreshCropText(level){
 // 只取新语言的说明，不重新套用建议，也不改变正在拖动的裁剪框。
 const current=editCurrent(),ai=E.ai,lang=LANG;
 const r=await api('/api/crop/suggest?id='+E.id);
 if(!current()||E.tool!=='crop'||ai!==E.ai||lang!==LANG||r.error)return;
 if(ai&&!ai.loading){ai.why=r.why;ai.describe=r.describe;edPanel()}
 if(level)$('#lvmsg').textContent=lvText(r.angle,r.why)}
function aiPick(i){const c=cp(E.ai.crops[i]);delete c.label;E.crop=c;E.cauto=false;E.cbase=cp(c);E.ai.k=i;edPanel()}
async function cropLevel(){if(!E.cz)return;$('#lvmsg').textContent=t("正在找竖直的线…");const id=E.id,c0=E.crop,r=await api(`/api/crop/suggest?id=${id}`);if(!E||E.id!==id||E.tool!=='crop')return;
 if(r.error||E.crop!==c0){$('#lvmsg').textContent=r.error||'';return}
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
// Mac 窗口会先拿走 ⌘Z、⌘A 这些键，由 attune_mac.py 转到这里：在打字就按文字处理，否则当成按在页面上
window.attuneCmd=(key,shift)=>{const el=document.activeElement||document.body,text=el.matches('textarea,[contenteditable],input:not([type=range],[type=checkbox],[type=radio],[type=color])');
 if(text){const c={z:shift?'redo':'undo',a:'selectAll'}[key];if(c)document.execCommand(c);return}
 el.dispatchEvent(new KeyboardEvent('keydown',{key,metaKey:true,shiftKey:shift,bubbles:true,cancelable:true}))};
function edKey(e){const t=e.target,tag=t.tagName,typing=(tag==='INPUT'&&t.type!=='range'&&t.type!=='checkbox'&&t.type!=='radio')||tag==='TEXTAREA'||tag==='SELECT';if(typing)return;
 const k=e.key;
 if(TAT&&k==='Escape'){tatToggle(false);return}
 if((e.ctrlKey||e.metaKey)&&!e.shiftKey&&(k==='a'||k==='A')){e.preventDefault();msAll(true);return}
 if((e.ctrlKey||e.metaKey)&&(k==='z'||k==='Z')){e.preventDefault();e.shiftKey?redo():undo();return}
 if((e.ctrlKey||e.metaKey)&&(k==='h'||k==='H')||MAC&&e.metaKey&&(k==='y'||k==='Y')){e.preventDefault();histOpen();return}
 if((e.ctrlKey||e.metaKey)&&(k==='y'||k==='Y')){e.preventDefault();redo();return}
 if((e.ctrlKey||e.metaKey)&&e.shiftKey&&(k==='c'||k==='C')){e.preventDefault();clipOpen();return}
 if((e.ctrlKey||e.metaKey)&&e.shiftKey&&(k==='v'||k==='V')){e.preventDefault();clipPaste();return}
 if(e.ctrlKey||e.metaKey||e.altKey)return;
 if(E.tool==='crop'){if(k==='Enter'){e.preventDefault();cropDone()}else if(k==='Escape')E.line?lineToggle(false):cropCancel();else if(k==='r'||k==='R')cropDone();return}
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
 else if(/^[0-5]$/.test(k)){e.preventDefault();setStars(E.id,+k)}
 else if(k==='Escape')goPage('cull');
 else if(k==='?')modal(HELP.editkeys())}
document.addEventListener('keyup',e=>{if(PAGE==='edit'&&(e.key==='\\'||(e.target.id==='bhold'&&(e.key===' '||e.key==='Enter'))))hold(false)});
// ================= 第 3 步「导出」 =================
const XDEF={fmt:'jpeg',size:3000,quality:95,naming:'stem',prefix:'',originals:'none',xmp:true,artist:'',copyright:'',sharpen:'none',base:'',sub:true};
const X=Object.assign({version:null,job:null,custom:2400,pid:null,asked:false,plan:'',off:new Set(),from:null},XDEF);
// 这次导出哪几张：默认是「选片」里勾的全部，可以在导出页去掉一些；去掉的只是这次不导，仍然算留下
const xIds=()=>P.selected.filter(i=>!X.off.has(i));
let XP=null,xGeneration=0;
// 换了用户：导出页的方案、文件夹、作者都属于上一个人，全部清掉（T10 H14）
function xReset(){xGeneration++;XP=null;Object.assign(X,{version:null,job:null,custom:2400,pid:null,asked:false,plan:'',off:new Set(),from:null},XDEF)}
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
 return joinDir(b,sep,safeName(P.name))}
const joinDir=(b,sep,name)=>b+(b.endsWith(sep)||(sep==='\\'&&b.endsWith('/'))?'':sep)+name;
const xPlan=()=>Object.fromEntries(Object.keys(XDEF).map(k=>[k,X[k]]));
function xPlanText(p){const f=XP.formats.find(x=>x[0]===p.fmt);
 return [p.fmt==='none'?t("只导出原片"):(f?t(f[1]):p.fmt),p.fmt!=='none'?(p.size?t("长边 {size}",{size:p.size}):t("原尺寸")):'',p.originals!=='none'?(p.originals==='raw'?t("+ 复制 RAW"):t("+ 复制 RAW 和 JPG")):'',
  p.artist?t("作者：")+p.artist:'',p.base?t("到 ")+p.base:''].filter(Boolean).join(' · ')}
async function expPage(){
 if(!XP){
  const p=P,page=PAGE,generation=xGeneration,r=await api('/api/export/plans');
  if(P!==p||PAGE!==page||generation!==xGeneration)return;
  if(r.error)return modal('<p>'+esc(r.error)+'</p>');
  XP=r;
  // 等的时候又动了滑块：先存好
  if(PAGE==='edit'&&(!(await edLeave())||P!==p||PAGE!=='edit'))return}
 PAGE='export';route('export/'+P.id);if(X.pid!==P.id){X.pid=P.id;X.job=null;X.version=null;X.off.clear();X.from=null}for(const i of X.off)if(!P.selected.includes(i))X.off.delete(i);if(!X.version||!(P.vedits||{})[X.version])X.version=P.active_version;
 put($('#app'),`<div class="ed"><header><button onclick="goHome()">${t("← 项目")}</button><h1>${esc(P.name)}</h1>${pagesNav('export')}</header>
 <div class="edmain"><div class="left"><div class="xbar" id="xbar"></div><div class="xgrid" id="xgrid"></div></div><aside class="side" id="xside" style="width:380px"></aside></div></div>`,pageFocus);
 xGrid();xSide()}
async function xEdit(id){
 if(X.version&&X.version!==P.active_version){const p=P,r=await api('/api/version/switch',{project:p.id,id:X.version});if(P!==p||PAGE!=='export')return;
  const fresh=r.error?r:await api('/api/project?id='+p.id);if(P!==p||PAGE!=='export')return;if(fresh.error)return toast(fresh.error);P=fresh}
 lookOpen(id)}
function lookURLof(id,w){const v=vOf(),e=v.edits[id]||Object.assign({tweak:{}},v.default);
 return `/look/${id}?style=${enc(e.style||'本色')}&s=${e.strength??1}${rv(id)}`+(e.tweak&&Object.keys(e.tweak).length?'&t='+enc(JSON.stringify(e.tweak)):'')+(e.crop?'&c='+enc(JSON.stringify(e.crop)):'')
  +(e.masks?.length||e.heal?.length?`&p=${P.id}&ver=${X.version}&k=${strHash(JSON.stringify([e.masks,e.heal]))}`:'')+`&w=${w}`}
// 蒙版和污点太长放不进地址，由后台从项目里读；k 只是让改过以后地址跟着变，浏览器才会重新取图
const strHash=s=>{let h=5381;for(let i=0;i<s.length;i++)h=(h*33^s.charCodeAt(i))>>>0;return h.toString(36)};
function xMenu(e,id){const c=e.currentTarget;
 ctxMenu(e,[[X.off.has(id)?t("导出这张"):t("不导出这张"),()=>xTick({},id)],[t("打开「修图」"),()=>xEdit(id)],[t("在文件夹中显示"),()=>shotReveal(id)]]);
 if(c.matches('.xc'))POPBACK=c.querySelector('img')}
function xGrid(){const ids=P.selected,v=vOf();xBar();if(!ids.length){$('#xgrid').innerHTML=`<p class="mut">${t("还没有选中照片。回到「选片」点照片选中，再来导出。")}</p>`;return}
 $('#xgrid').innerHTML=ids.map(id=>{const it=P.items.find(i=>i.id===id)||{name:id},e=v.edits[id],on=!X.off.has(id);
  return `<div class="xc${on?' on':''}" data-id="${id}" oncontextmenu="xMenu(event,${id})"><img loading="lazy" src="${lookURLof(id,440)}" onerror="this.onerror=null;this.src='/thumb/${id}'" alt="${esc(it.name)}" ${action(t("导出这张：{name}",{name:it.name}))} ${pressed(on)} onclick="xTick(event,${id})"><span class="chk" aria-hidden="true">${ICON.check}</span><span class="oa"><button class="xed oi" aria-label="${esc(t("修图：{name}",{name:it.name}))}" title="${t("打开「修图」")}" onclick="xEdit(${id})">${ICON.tone}</button>${moreBtn(it.name,`xMenu(event,${id})`)}</span><div><span>${esc(it.name)}</span>${e?`<span class="pill">${t("已调整")}</span>`:''}${e&&e.crop?`<span class="pill">${t("已裁剪")}</span>`:''}${it.status==='reject'?`<span class="pill warn">${t("技术问题")}</span>`:''}</div></div>`}).join('')}
function xBar(){const el=$('#xbar'),n=xIds().length,m=P.selected.length;if(!el)return;el.hidden=!m;
 put(el,`<span>${t("导出 {n} / {m} 张",{n,m})}</span><button data-focus="xall" onclick="xAll(true)" ${n===m?'disabled':''}>${t("全选")}</button><button data-focus="xnone" onclick="xAll(false)" ${n?'':'disabled'}>${t("全不选")}</button>`)}
function xMarks(){for(const el of document.querySelectorAll('#xgrid .xc')){const on=!X.off.has(+el.dataset.id);el.classList.toggle('on',on);el.querySelector('img').setAttribute('aria-pressed',on)}
 // 上一批已经导完，又改了勾选：换回「导出」按钮，可以直接导下一批
 if(X.job&&jobStatus(X.job.state)!=='running')X.job=null;xBar();xSide()}
function xAll(on){X.off=new Set(on?[]:P.selected);X.from=null;xMarks()}
function xTick(e,id){const L=P.selected,a=L.indexOf(X.from);
 if(e.shiftKey&&a>=0){const off=X.off.has(X.from),b=L.indexOf(id);L.slice(Math.min(a,b),Math.max(a,b)+1).forEach(i=>off?X.off.add(i):X.off.delete(i))}
 else{X.off.has(id)?X.off.delete(id):X.off.add(id);X.from=id}
 xMarks()}
function xUse(p){Object.assign(X,XDEF,p);X.asked=true;if(p.size&&!SIZES().some(z=>z[0]===p.size))X.custom=p.size;xSide()}
function xPlanSave(){askText(t("给这个导出方案起个名字"),X.plan||'',t("保存"),xPlanSaveAs,{max:40,ph:t("例如：发小红书、给客户、印刷")})}
async function xPlanSaveAs(n){const plans=XP,r=await api('/api/export/plans',{action:'save',name:n,plan:xPlan()});
 if(XP!==plans)return;
 if(r.error)return modal(`<p>${esc(r.error)}</p>`);XP=Object.assign(XP,r);X.plan=n;xSide()}
function xPlanMenu(e){ctxMenu(e,[[t("删除这个方案"),xPlanDel]])}
function xPlanDel(){if(X.plan)askSure(t("删除方案「{plan}」？",{plan:esc(X.plan)}),t("只删这个设置，不影响任何照片。"),t("删除"),xPlanDelGo)}
async function xPlanDelGo(){const plans=XP,r=await api('/api/export/plans',{action:'delete',name:X.plan});
 if(XP!==plans)return;
 if(r.error)return modal('<p>'+esc(r.error)+'</p>');
 XP=Object.assign(XP,r);X.plan='';xSide()}
// 点「导出」以后才问放到哪里：用统一的对话框样式，确认后开始导出
function xAsk(){if(!xHasOutput()||!xIds().length)return;const plans=XP;
 showM(`<div class="dlg"><h2>${t("导出到哪里")}</h2>
 ${dz('x',{path:X.base||XP.downloads,on:p=>{if(XP!==plans)return;X.base=p;X.plan='';xAsk()}})}
 <p><label class="small"><input type="checkbox" ${X.sub?'checked':''} onchange="X.sub=this.checked;X.plan='';xDest()"> ${t("在里面新建一个「{n}」文件夹",{n:esc(safeName(P.name))})}</label></p>
 <p class="mut small" id="xdest"></p>
 ${X.base&&X.base!==XP.downloads?`<p class="small"><a href="#" onclick="X.base='';X.plan='';xAsk();return false">${t("改回「下载」文件夹")}</a></p>`:''}
 <p class="mfoot"><button onclick="closeM()">${t("取消")}</button><button class="primary" onclick="closeM();xGo()">${t("导出 {n} 张",{n:xIds().length})}</button></p></div>`,'.mfoot .primary');
 xDest()}
function xDest(){const el=$('#xdest');if(el)el.innerHTML=`<span style="word-break:break-all">${esc(xFolder())}</span>`}
const radio=(name,list,cur,set)=>`<div class="opt">${list.map(([v,t,d])=>`<label><input type="radio" name="${name}" ${cur===v?'checked':''} onchange="${set}('${v}')"> <span class="ot"><b>${t}</b>${d?`<small>${d}</small>`:''}</span></label>`).join('')}</div>`;
function xSet(k,v){X[k]=v;X.plan='';xSide()}
// 打字改设置时不重画整栏（会丢光标），只把方案那一行换成「没选方案」
function xOwn(){X.plan='';const s=$('#xplan'),b=$('#xpdel');if(s)s.value='';if(b)b.hidden=true}
const xHasOutput=()=>X.fmt!=='none'||X.originals!=='none';
function xSize(input){const n=Number(input.value);
 X.custom=X.size=input.value!==''&&Number.isFinite(n)?Math.max(320,Math.min(12000,Math.trunc(n))):2400;
 input.value=X.size;xOwn()}
function xSide(){if(X.fmt==='none'&&X.originals==='none')X.originals='raw';const ids=xIds(),v=vOf(),E2=v.edits,item=i=>P.items.find(t=>t.id===i)||{};
 const edited=ids.filter(i=>E2[i]).length,cropped=ids.filter(i=>E2[i]&&E2[i].crop).length,
  tight=ids.filter(i=>{const c=E2[i]&&E2[i].crop;return c&&c.w*c.h<.3}).length,rej=ids.filter(i=>item(i).status==='reject').length,raw=ids.some(i=>item(i).raw),noraw=ids.filter(i=>!item(i).raw).length;
 const fin=X.fmt!=='none',both=fin&&X.originals!=='none',folder=xFolder(),first=item(ids[0]).name||'DSC_0001',ext=fin?({jpeg:'.jpg',tiff16:'.tif',tiff8:'.tif',png:'.png',webp:'.webp',avif:'.avif'})[X.fmt]:'';
 const chk=[ids.length?['ok','✓',t("{n} 张已选{m}",{n:ids.length,m:!xHasOutput()?'':ids.length===P.selected.length?t("，全部导出"):t("，一共 {n} 张",{n:P.selected.length})})]:['bad','✗',t("还没有选中照片")],
  ...(!xHasOutput()?[['bad','✗',t("请选择成片格式或复制原片")]]:[]),
  ...(fin?[['ok','✓',t("{edited} 张按你的调整导出{m}",{edited,m:ids.length-edited?t("；其余 {n} 张按这组的默认「{m}」",{n:ids.length-edited,m:esc(styleName((v.default||{}).style||'本色'))}):''})],
   ...(cropped?[['ok','✓',t("{cropped} 张带裁剪 / 拉直",{cropped})]]:[]),
   ...(tight?[['warn','!',t("{tight} 张裁得比较紧（保留不到三成画面），导出后会小于所选尺寸",{tight})]]:[])]:[]),
  ...(X.originals==='raw'&&noraw?[['ok','✓',t("{noraw} 张没有 RAW，会复制相机 JPG",{noraw})]]:[]),
  ...(both?[['ok','✓',t("成片放进「成片」文件夹，原片放进「原片」文件夹")]]:[]),
  ...(rej?[['warn','!',t("{rej} 张被标为「技术问题」（例如模糊），确认一下是不是故意留下的",{rej})]]:[]),
  ...(X.originals!=='none'?[['warn','!',t("原片副本和原文件一模一样：如果相机在原片里记了位置，副本里也会有")]]:[]),
  ['ok','✓',fin?t("成片不带位置信息，原图不会被改动"):t("原图不会被改动")]];
 const preset=SIZES().some(z=>z[0]===X.size&&z[0]>=0),lossy=['jpeg','webp','avif'].includes(X.fmt);
 const ask=!X.asked&&XP.last?`<section class="ask"><p><b>${t("按上次的方案导出？")}</b></p><p class="small mut">${esc(xPlanText(XP.last))}</p><p style="display:flex;gap:8px"><button class="primary" onclick="xUse(XP.last)">${t("按上次的来")}</button><button onclick="X.asked=true;xSide()">${t("重新设置")}</button></p></section>`:'';
 put($('#xside'),ask+`<section><h3>${t("导出方案")}</h3><div style="display:flex;gap:6px"><select id="xplan" aria-label="${t("导出方案")}" style="flex:1" onchange="if(this.value){X.plan=this.value;xUse(XP.saved.find(s=>s.name===this.value).plan);X.plan=this.value;xSide()}">
   <option value="">${XP.saved.length?t("选一个存过的方案…"):t("还没有存过方案")}</option>${XP.saved.map(s=>`<option ${s.name===X.plan?'selected':''}>${esc(s.name)}</option>`).join('')}</select>
   <button onclick="xPlanSave()" title="${t("把下面的设置存成一个方案，下次一键用")}">${t("存成方案")}</button>${X.plan?`<button id="xpdel" aria-haspopup="menu" onclick="xPlanMenu(event)" title="${t("更多操作")}" aria-label="${t("更多操作：{n}",{n:esc(X.plan)})}">${ICON.more}</button>`:''}</div></section>
 ${P.versions.length>1?`<section><h3>${t("调色版本")}</h3><div class="seg">${P.versions.map(x=>`<button class="${x.id===X.version?'on':''}" onclick="X.version='${x.id}';xGrid();xSide()">${esc(versionName(x))}</button>`).join('')}</div></section>`:''}
 <section><h3>${t("成片格式")}</h3>${fmtList()}</section>
 ${fin?`<section><h3>${t("尺寸")}</h3><div class="opt">${SIZES().map(([s,t,d])=>`<label><input type="radio" name="xs" ${(s>=0?X.size===s:!preset)?'checked':''} onchange="xSet('size',${s<0?'X.custom':s})"> <span class="ot"><b>${t}</b>${d?`<small>${d}</small>`:''}</span></label>`).join('')}
   ${!preset?`<label>${t("长边")} <input type="number" min="320" max="12000" step="1" value="${X.size}" style="width:90px;padding:2px 6px" onchange="xSize(this)"> ${t("像素")}</label>`:''}
  ${X.size===0&&raw?`<span class="mut">${t("RAW 会完整解码，比较慢（每张几秒）。")}</span>`:''}</div></section>
 ${lossy?`<section><h3>${t("画质")}</h3><div class="seg">${[[95,t("高")],[90,t("标准")],[80,t("小文件")]].map(([q,label])=>`<button class="${X.quality===q?'on':''}" onclick="xSet('quality',${q})">${t("{label}（{q}）",{label,q})}</button>`).join('')}</div></section>`:''}
 <section><h3>${t("输出锐化{n}",{n:QH('outsharp')})}</h3><div class="seg">${SHARP().map(([k,t])=>`<button class="${X.sharpen===k?'on':''}" onclick="xSet('sharpen','${k}')">${t}</button>`).join('')}</div></section>`:''}
 <section><h3>${t("原片{n}",{n:QH('origcopy')})}</h3>${radio('xo',fin?ORIG():ORIG().filter(o=>o[0]!=='none'),X.originals,'xSetOrig')}</section>
 ${fin?`<section><h3>${t("文件名")}</h3><div class="opt">${NAMES().map(([k,t])=>`<label><input type="radio" name="xn" ${X.naming===k?'checked':''} onchange="xSet('naming','${k}')"> ${t}</label>`).join('')}</div>
  ${X.naming==='custom'?`<p><input value="${esc(X.prefix)}" placeholder="${esc(P.name)}" aria-label="${t("文件名前面的文字")}" oninput="X.prefix=this.value;xOwn();$('#xeg').textContent=xEg()"></p>`:''}
  <p class="mut small">${t("例如：")}<span id="xeg">${esc(xEg())}</span></p></section>`:''}
 <section><h3>${t("作者与版权")} <span class="mut small">${t("（可以不填）")}</span></h3>
  <p><input value="${esc(X.artist)}" placeholder="${t("作者，例如：张三 / Zhang San")}" aria-label="${t("作者")}" oninput="X.artist=this.value;xOwn()"></p>
  <p><input value="${esc(X.copyright)}" placeholder="${t("版权，例如：© 2026 张三")}" aria-label="${t("版权")}" oninput="X.copyright=this.value;xOwn()"></p>
  <p class="mut small">${t("写进照片信息里，不会印在照片上。")}</p></section>
 <section><h3>${t("星级")}</h3><p><label class="small"><input type="checkbox" ${X.xmp?'checked':''} onchange="X.xmp=this.checked;xOwn()"> ${t("同时写 .xmp 星级文件（Lightroom、Bridge 可以直接读）")}</label></p></section>
 <section><h3>${t("导出前检查")}</h3><ul class="chk2">${chk.map(([c,i,t])=>`<li><span class="i ${c}">${i}</span><span>${t}</span></li>`).join('')}</ul></section>
 <section id="xrun">${xRun()}</section>`,()=>$('#xside select'))}
// 不导出成片时只剩复制原片这一件事，原片里就不能再选「不复制」：自动换成「复制 RAW」
function xSetFmt(v){if(v==='none'&&X.originals==='none')X.originals='raw';xSet('fmt',v)}
// 成片格式：平时只列最常用的 JPEG、TIFF 16 位，其余收在「更多格式」里；选中的是收起的那几种时自动展开
const FMT_MAIN=['jpeg','tiff16'];let XMORE=false;
function fmtList(){const all=XP.formats.map(([key,label,note])=>[key,t(label),t(note)]),main=all.filter(x=>FMT_MAIN.includes(x[0])),more=all.filter(x=>!FMT_MAIN.includes(x[0]));
 const open=XMORE||more.some(x=>x[0]===X.fmt),list=[...main,...(open?more:[]),['none',t("不导出成片"),t("只复制原片")]];
 return radio('xfmt',list,X.fmt,'xSetFmt')+(more.length&&!more.some(x=>x[0]===X.fmt)?`<button class="omore" aria-expanded="${open}" onclick="XMORE=!XMORE;xSide()">${open?t("收起"):t("更多格式（{n}）",{n:more.length})} <span aria-hidden="true">${open?'▴':'▾'}</span></button>`:'')}
function xSetOrig(v){xSet('originals',v)}
function xEg(){const it=P.items.find(t=>t.id===xIds()[0])||{},n=it.name||'DSC_0001',ext=({jpeg:'.jpg',tiff16:'.tif',tiff8:'.tif',png:'.png',webp:'.webp',avif:'.avif'})[X.fmt]||'';
 const d=(it.time||'').slice(0,10).replace(/[-:]/g,'');
 return ({stem:safeName(n),date:safeName(d?d+'_'+n:n),seq:safeName(P.name)+'_001',custom:safeName(X.prefix||P.name)+'_001'})[X.naming]+ext}
function xRun(){const j=X.job;
 if(j&&j.state){const s=j.state;
  if(jobStatus(s)==='done'){const ls=s.long_side;return `<p><b>${t("导出完成")}</b>${t("：{done} 张{m}{k}",{done:s.saved??s.done-(s.failed_total||0),m:ls?t("，长边 {n} 像素",{n:ls[0]===ls[1]?ls[0]:ls.join('–')}):'',k:s.copied?t("；复制了 {copied} 个原片文件",{copied:s.copied}):''})}</p><p class="mut small">${esc(s.folder)}</p>${s.failed_total?`<p class="small warnt">${(l=>s.left?t("自动重试过，还有 {n} 张照片没能导出：{list}",l):t("有 {n} 张照片没能导出，已跳过：{list}",l))({n:s.failed_total,list:esc(s.failed.join(t("、")))+(s.failed_total>s.failed.length?'…':'')})}${s.low_memory?' '+t("内存不够了，关掉一些别的程序再试。"):''}${s.webp_wide?' '+t("WebP 的长边最多 16383 像素。换成 JPEG，或者选小一点的尺寸。"):''}</p>`:''}${s.mask_lost_total?`<p class="small warnt">${t("有 {n} 张照片的蒙版没识别到要选的东西，那部分没有调整：{list}",{n:s.mask_lost_total,list:esc(s.mask_lost.join(t("、")))+(s.mask_lost_total>s.mask_lost.length?'…':'')})}</p>`:''}${s.noisy_total?`<p class="small warnt">${t("有 {n} 张照片没能做 AI 降噪，导出的是没降噪的：{list}",{n:s.noisy_total,list:esc(s.noisy.join(t("、")))+(s.noisy_total>s.noisy.length?'…':'')})}</p>`:''}<p style="display:flex;gap:8px">${s.left?xAgain(s.left):''}<button class="${s.left?'':'primary'}" onclick="api('/api/reveal',{job:X.job.id})">${t("打开文件夹")}</button><button onclick="X.job=null;xSide()">${s.left?t("好"):t("再导出一次")}</button></p>`}
  if(jobStatus(s)==='error')return `<p style="color:var(--rej)">${t("没有完成：{error}",{error:esc(s.error)})}</p><p>${s.left?xAgain(s.left)+' ':''}<button onclick="feedbackOpen()">${t("反馈这个问题")}</button> <button onclick="X.job=null;xSide()">${t("知道了")}</button></p>`;
  if(jobStatus(s)==='cancelled')return `<p><b>${t("已取消")}</b>${s.saved?t("，已经导出的 {n} 张保留着。",{n:s.saved}):''}</p><p style="display:flex;gap:8px">${s.saved?`<button onclick="api('/api/reveal',{job:X.job.id})">${t("打开文件夹")}</button>`:''}<button onclick="X.job=null;xSide()">${t("好")}</button></p>`;
  return `<div class="prow" data-job="${j.id}"><span class="grow pgl">${xProg(s)}</span>${j.id?stopBtn(j.id,s):''}</div><div class="bar" style="margin-top:8px"><i style="width:${s.total?100*s.done/s.total:0}%"></i></div>`}
 return `<button class="primary full" style="padding:9px" ${xIds().length&&xHasOutput()?'':'disabled'} onclick="xAsk()">${t("导出 {n} 张",{n:xIds().length})}</button><p class="mut small" id="xmsg"></p>`}
const xAgain=n=>`<button class="primary" onclick="xRetry()">${t("重新导出这 {n} 张",{n})}</button>`;
const xProg=s=>s.retry?t("正在重试没成功的照片… {done} / {m}",{done:s.done,m:s.total}):t("正在导出… {done} / {m}",{done:s.done,m:s.total||xIds().length});
function xRunShow(){const el=$('#xrun'),j=X.job,s=j?.state;if(!el)return;if(!j||!j.id||jobStatus(s)!=='running'||!el.querySelector(`[data-job="${j.id}"]`))return void(el.innerHTML=xRun());
 el.querySelector('.pgl').textContent=xProg(s);el.querySelector('.bar i').style.width=(s.total?100*s.done/s.total:0)+'%';const b=el.querySelector('.stop');b.disabled=!!s.cancelling;b.textContent=stopIn(s)}
async function xGo(){const ids=xIds();if(!xHasOutput()||!ids.length||X.job&&jobStatus(X.job.state)==='running')return;const p=xPlan();
 // 先占住，连点两下也只导一次
 const j=X.job={id:'',state:{stage:'排队中',done:0,total:ids.length}};xRunShow();
 const r=await api('/api/export',{project:P.id,ids,folder:xFolder(),xmp:X.xmp,version:X.version,size:X.size,quality:X.quality,naming:X.naming,
  fmt:X.fmt,originals:X.originals,artist:X.artist,copyright:X.copyright,sharpen:X.sharpen,prefix:X.prefix,plan:p});
 if(X.job!==j)return;
 if(r.error){X.job=null;xRunShow();const m=$('#xmsg');if(m)m.textContent=r.error;else toast(r.error);return}
 XP.last=p;X.asked=true;
 xWatch(j,r.job)}
async function xRetry(){const was=X.job;if(!was||jobStatus(was.state)==='running')return;
 const j=X.job={id:'',state:{stage:'排队中',done:0,total:was.state.left}};xRunShow();
 const r=await api('/api/export/retry',{job:was.id});if(X.job!==j)return;
 if(r.error){X.job=was;xRunShow();return toast(r.error)}xWatch(j,r.job)}
function xWatch(j,id){j.id=id;xRunShow();
 const poll=async()=>{const s=await api('/api/import/status?job='+id);if(!X.job||X.job.id!==id)return;X.job.state=s;if(PAGE==='export')xRunShow();
  if(jobStatus(s)==='running')return setTimeout(poll,700);if(jobStatus(s)==='done')afterExport(s)};poll()}
let Q=null;
function quizStart(){modal(`<h2>${t("构图小测")}</h2><p>${t("每题是同一张照片的三种裁法，选你最喜欢的一张。拿不准就点「差不多」，都不喜欢就点「都不好」——没有对错，我们只是想知道你的习惯。")}</p>
 <p><button onclick="quizGo(5)">${t("快速 · 约 1 分钟")}</button> <button onclick="quizGo(12)">${t("标准 · 约 3 分钟")}</button> <button onclick="quizGo(30)">${t("深入 · 8–10 分钟")}</button></p>`)}
async function quizGo(n){const current=dialog;showM(`<p>${t("正在准备题目…")}</p>`);
 const qs=await api(`/api/quiz?project=${P.id}&n=${n}`);if(dialog!==current)return;
 if(!qs.length)return renderM(`<p>${esc(qs.error||t("这个项目里没有能出题的照片。"))}</p><p><button onclick="closeM()">${t("知道了")}</button></p>`);
 Q={qs,i:0,ans:[]};quizShow()}
function quizShow(){const q=Q.qs[Q.i];if(!q)return quizEnd();
 const name=P.items.find(it=>it.id===q.shot)?.name;
 showM(`<h2>${t("第 {n} / {m} 题",{n:Q.i+1,m:Q.qs.length})}</h2><div class="cmp">`+q.options.map((o,k)=>`<div ${action(t("裁法 ")+ 'ABC'[k])} onclick="quizAns(${k})" style="cursor:pointer"><img class="qimg" alt="${esc(name?name+t("（裁法 ")+'ABC'[k]+t("）"):t("裁法 ")+'ABC'[k])}" src="/qcrop/${q.shot}?x=${o.crop.x}&y=${o.crop.y}&w=${o.crop.w}&h=${o.crop.h}"><span>${'ABC'[k]}</span></div>`).join('')+
 `</div><p><button onclick="quizAns(null)">${t("差不多")}</button> <button onclick="quizAns(-1)">${t("都不好")}</button> <span class="mut">${t("都不好的题不会用来学习，但会提醒我们换一种出题方式")}</span></p>`,'.cmp [role="button"]')}
function quizAns(k){const q=Q.qs[Q.i];Q.ans.push({options:q.options.map(o=>o.feats),chosen:(k===null||k<0)?null:k,chosen_key:(k===null||k<0)?null:q.options[k].key,repeat_of:q.repeat_of??null});Q.i++;quizShow()}
async function quizEnd(){if(!Q.ans.some(a=>a.chosen!==null))return renderM(`<p>${t("这次没有选出喜欢的裁法，原来学到的构图习惯没有变。")}</p><p><button onclick="closeM()">${t("知道了")}</button></p>`);
 const current=dialog,r=await api('/api/quiz',{answers:Q.ans});if(dialog!==current)return;
 if(r.error)return modal('<p>'+esc(r.error)+'</p>');
 modal(`<h2>${t("你的构图习惯")}</h2><ul>${r.describe.map(s=>`<li>${s}</li>`).join('')}</ul><p class="mut">${t("有效回答 {n} 题{m}。这只描述你的习惯，不代表好坏；以后裁切建议会参考它，你可以随时重测。",{n:r.n,m:r.consistency!=null?t("，重复题一致率 {n}%",{n:Math.round(r.consistency*100)}):''})}</p>`)}
// 保留卡片空白处的鼠标操作，键盘焦点落在有名字的控件上。
$('#app').addEventListener('click',e=>{
 if(e.target.closest('button,a,[role="button"]'))return;
 const card=e.target.closest('.card,.roll');
 card?.querySelector('[role="button"]').click()});
function mark(){const cs=document.querySelectorAll('.card');if(cs.length)focusIdx=Math.min(focusIdx,cs.length-1);cs.forEach(c=>c.classList.toggle('focus',+c.dataset.k===focusIdx))}
function controlKey(e){
 if(e.ctrlKey||e.metaKey||e.altKey)return false;
 const t=e.target,k=e.key,radio=t.closest('.seg-s [role="radio"]');
 if(radio&&['ArrowLeft','ArrowRight','Home','End'].includes(k)){
  const buttons=[...radio.parentNode.querySelectorAll('[role="radio"]')],i=buttons.indexOf(radio);
  const next=buttons[k==='Home'?0:k==='End'?buttons.length-1:(i+(k==='ArrowLeft'?-1:1)+buttons.length)%buttons.length];
  e.preventDefault();focusEl(next);if(next!==radio)next.click();return true}
 if((k==='F2'&&t.matches('[aria-keyshortcuts="F2"]'))||
    ((k==='Delete'||MAC&&k==='Backspace')&&t.matches('input[type="range"][ondblclick]'))){
  e.preventDefault();if(!e.repeat)t.dispatchEvent(new MouseEvent('dblclick',{bubbles:true}));return true}
 if(k!=='Enter'&&k!==' ')return false;
 if(t.matches('#bhold')){
  e.preventDefault();hold(true);return true}
 // 选片页的照片：空格是选中（由页面处理），回车才是看大图
 if(k===' '&&t.matches('.card img'))return false;
 if(t.matches('[role="button"]:not(button):not(input):not(a)')){
  e.preventDefault();if(!e.repeat)t.click();return true}
 return t.matches('button, a[href], input:not([type="range"]), select, textarea, summary, [contenteditable="true"]')}
document.addEventListener('keydown',e=>{
 if(e.defaultPrevented||ime(e))return;
 if(dialog){
  if(bigKey(e))return;dialogKey(e);if(!e.defaultPrevented)controlKey(e);return}
 if(PAGE==='edit'&&editorControlKey(e))return;
 if(controlKey(e)||!P)return;
 if(PAGE==='edit')return edKey(e);if(PAGE!=='cull')return;
 if(e.target.matches('input,select,textarea,[contenteditable="true"]'))return;
 const cs=[...document.querySelectorAll('.card')];if(e.key==='ArrowRight'){focusIdx=Math.min(cs.length-1,focusIdx+1)}else if(e.key==='ArrowLeft'){focusIdx=Math.max(0,focusIdx-1)}
 else if(e.key===' '||/^[pPxXuU]$/.test(e.key)||/^(Digit|Numpad)[0-5]$/.test(e.code)){
  // P 选中、X / U 取消、数字打星（和 Lightroom 一样）；按住 Shift 做完自动跳到下一张，连续选片不用再按方向键
  e.preventDefault();const c=cs[focusIdx];if(!c)return;const id=+c.dataset.id,k=e.key.toLowerCase(),on=P.selected.includes(id);
  const job=k===' '?tog(id):k==='p'?(on?null:tog(id)):(k==='x'||k==='u')?(on?tog(id):null):setStars(id,+e.code.slice(-1));
  if(!e.shiftKey)return;Promise.resolve(job).then(()=>{const cs2=[...document.querySelectorAll('.card')];
   // 正看着「已选」之类的分类时，这张可能已经从列表里消失，原来的位置上就是下一张
   focusIdx=Math.max(0,Math.min(cs2.length-1,focusIdx+(+cs2[focusIdx]?.dataset.id===id?1:0)));mark();
   if(e.target.closest('.card'))focusEl(cs2[focusIdx]?.querySelector('img'));cs2[focusIdx]&&cs2[focusIdx].scrollIntoView({block:'nearest'})});return}
 else if(e.key==='c'||e.key==='C'){const c=cs[focusIdx];if(c){const it=P.items.find(i=>i.id==c.dataset.id);cmp(it.group)}return}
 else if(e.key==='Enter'){const c=cs[focusIdx];if(c&&!e.repeat){e.preventDefault();bigOpen(+c.dataset.id)}return}
 else if(e.key==='g'||e.key==='G'){const c=cs[focusIdx];if(c)lookOpen(+c.dataset.id);return}
 else if(e.key==='?'){modal(HELP.keys());return}else return;
 if(e.target.closest('.card'))focusEl(cs[focusIdx]?.querySelector('img'));
 mark();cs[focusIdx]&&cs[focusIdx].scrollIntoView({block:'nearest'})});
document.addEventListener('focusin',e=>{
 const card=e.target.closest('.card');if(card)focusIdx=+card.dataset.k});
function route(h){if(location.hash.slice(1)!==h)history.replaceState(null,'','#'+h)}
async function startPage(){const m=location.hash.slice(1).split('/');
 if(m.length>=2&&['cull','edit','export'].includes(m[0])){try{P=await api('/api/project?id='+encodeURIComponent(m[1]));if(P.error)throw 0;
   const [pid,f]=(localStorage.getItem('cullf')||'').split(' ');filter=pid===P.id&&f?f:firstFilter(P);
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
 const strip=ids=>ids.map(i=>`<img src="/thumb/${i}?s=200" alt="" style="height:56px;border-radius:6px">`).join(' ');
 renderM(`${head}
  ${runs.length?`<p>${K.found}</p>${runs.map((r,n)=>`<p class="pano-run">${strip(r)} <button class="primary" onclick="panoGo(${esc(JSON.stringify(r))},'${kind}')">${t("合成这 {n} 张",{n:r.length})}</button></p>`).join('')}`:`<p class="mut">${K.none}</p>`}
  <p>${t("自己挑（当前照片前后几张，按拍摄时间排）：")}</p>
  <div class="pano-pick">${near.map(i=>`<label title="${esc(i.name)}"><input type="checkbox" value="${i.id}" ${pre.has(i.id)?'checked':''}><img src="/thumb/${i.id}?s=200" alt="${esc(i.name)}"></label>`).join('')}</div>
  ${kind==='pano'||kind==='hdrpano'?`<p><label title="${t("拼完后四周常有弯弯的空白。不勾：裁成最大的完整矩形；勾上：少裁一些，剩下零碎的角用照片里别处的纹理补上（天空、草地、树林效果好，楼房、栏杆这种规整的东西会接不上）。")}"><input type="checkbox" id="panoFill" ${localStorage.getItem('panofill')==='1'?'checked':''} onchange="localStorage.setItem('panofill',this.checked?'1':'0')"> ${t("少裁一些，四周的空角用内容填充补上")}</label></p>`:''}
  <p id="panoMsg" class="mut" role="status"></p>
  <p><button onclick="panoGo([...document.querySelectorAll('.pano-pick input:checked')].map(x=>+x.value),'${kind}')">${t("合成勾选的照片")}</button> <button onclick="closeM()">${t("取消")}</button></p>`,'.pano-pick input')}
async function panoGo(ids,kind='pano'){const K=MERGE(kind),msg=$('#panoMsg');
 if(ids.length<2){msg.textContent=t("至少勾两张");return}
 if(msg.dataset.busy)return;msg.dataset.busy=1;
 const cur=modalCurrent(),r=await api(K.api,{project:P.id,ids,fill:(kind==='pano'||kind==='hdrpano')&&localStorage.getItem('panofill')==='1'}),bg=()=>jobBg(r.job,K.done);
 if(!cur()){if(r.job)bg();return}
 if(r.error){delete msg.dataset.busy;msg.textContent=r.error;return}
 const poll=async()=>{if(!cur())return bg();const s=await api('/api/import/status?job='+r.job);if(!cur())return bg();
  if(jobStatus(s)==='error'){renderM(`<h2>${K.fail}</h2><p>${esc(s.error)}</p><p><button onclick="panoOpen('${kind}')">${t("换几张再试")}</button> <button onclick="closeM()">${t("知道了")}</button></p>`);return}
  if(jobStatus(s)==='done'){const p=P,pid=P.id;
   // 合成的这张先收进项目：不管怎么关窗口，去导出时它都在
   api('/api/project?id='+encodeURIComponent(pid)).then(f=>{if(f.error||P!==p)return;Object.assign(P,f);if(PAGE==='cull')render()});
   renderM(`<h2>${K.done}</h2><p><img src="/thumb/${s.shot}?s=600" alt="" style="max-width:100%;max-height:50vh;border-radius:6px"></p>
    <p>${kind==='hdrpano'&&s.used===s.n?t("{w} × {h} 像素，{n} 个位置都拼上了。已经加进这个项目并选上。",{w:s.width,h:s.height,n:s.n}):kind!=='pano'&&kind!=='hdrpano'&&s.used===s.n?t("{w} × {h} 像素，{n} 张合成。已经加进这个项目并选上。",{w:s.width,h:s.height,n:s.n}):t("{w} × {h} 像素，用上了 {used} / {n} 张。已经加进这个项目并选上。",{w:s.width,h:s.height,used:s.used,n:s.n})}</p>
    ${s.used<s.n?`<p class="mut">${t("有几张和其他照片对不上，没用上。")}</p>`:''}
    <p><button class="primary" id="panoEdit">${t("去修图")}</button> <button id="panoStay">${t("留在选片")}</button></p>`);
   $('#panoEdit').onclick=async()=>{closeM();await openP(pid);lookOpen(s.shot)};
   $('#panoStay').onclick=async()=>{closeM();await openP(pid)};return}
  if(jobStatus(s)==='cancelled'){closeM();return toast(t("已取消，没有生成照片。"))}
  progM(r.job,K.busy,s,t("原尺寸拼接要一两分钟，可以先做别的。"),true);setTimeout(poll,900)};poll()}

// ---- 转 90° ----
// 方向是照片本身的（和相机记的方向标记一样），所有版本一起转；后台把蒙版、去污点、裁剪一起换算
// 转过的照片地址带上次数，浏览器才会重新取图
const ROTV={},rv=id=>ROTV[id]?'&rv='+ROTV[id]:'';
// 连按两次要一次一次来：第二次得接着第一次转好的裁剪、蒙版算
let ROTQ=null;
// 旋转动画：点下去马上把眼前这张（连同蒙版）转过去，转好的新图到了再原位换上。
// left 是还没转完的次数，连点时从当前的位置接着转
let TURN=null;
const turnMs=()=>matchMedia('(prefers-reduced-motion: reduce)').matches?0:300,TURNE='cubic-bezier(.3,0,.2,1)';
function turnView(q){const v=$('#view'),ei=$('#eimg');
 if(!TURN){if(!v?.animate||!Z.W||!ei.src||ei.style.visibility==='hidden')return;
  TURN={id:E.id,W:Z.W,H:Z.H,css:ei.style.transform,left:0,to:{x:Z.x+Z.W*Z.s/2,y:Z.y+Z.H*Z.s/2,a:0,s:Z.s}};$('#oimg').style.visibility='hidden'}
 const T=TURN,k=T.anim?T.anim.effect.getComputedTiming().progress??1:1,f=T.from||T.to,g=T.to,now={};for(const i in g)now[i]=f[i]+(g[i]-f[i])*k;
 const r=$('#stage').getBoundingClientRect(),a=g.a+90*q,side=Math.round(a/90)%2!==0,w=side?T.H:T.W,h=side?T.W:T.H;
 T.from=now;T.to={x:r.width/2,y:r.height/2,a,s:Math.max(.01,Math.min((r.width-32)/w,(r.height-32)/h))};
 const css=p=>({transform:`translate(${p.x}px,${p.y}px) rotate(${p.a}deg) scale(${p.s}) translate(${-T.W/2}px,${-T.H/2}px)`}),old=T.anim;
 T.anim=v.animate([css(T.from),css(T.to)],{duration:turnMs(),easing:TURNE,fill:'both'});old?.cancel()}
async function turnRest(){const T=TURN;while(T&&TURN===T&&T.anim.playState!=='finished')await T.anim.finished.catch(()=>{})}
function turnEnd(){const T=TURN;TURN=null;T?.anim.cancel();return !!T}
// 选片页的卡片也一样：先转眼前这张，新的缩略图读好了再换
const CTURN=new WeakMap();
function turnCard(im,q){if(!im.animate||!im.naturalWidth||getComputedStyle(im).objectFit!=='contain')return;
 const c=CTURN.get(im)||{a:0,left:0},W=im.clientWidth,H=im.clientHeight,k=Math.min(W/im.naturalWidth,H/im.naturalHeight),w=im.naturalWidth*k,h=im.naturalHeight*k,from=c.anim?getComputedStyle(im).transform:'none';
 c.a+=90*q;const old=c.anim,side=Math.round(c.a/90)%2!==0;
 c.anim=im.animate([{transform:from},{transform:`rotate(${c.a}deg) scale(${side?Math.min(W/h,H/w):1})`}],{duration:turnMs(),easing:TURNE,fill:'both'});old?.cancel();CTURN.set(im,c)}
const thumbsOf=id=>[...document.querySelectorAll(`img[src*="/thumb/${id}?"]`)];
async function turnThumb(im){const u=im.src.replace(/&r=\d+/,'')+'&r='+Date.now(),c=CTURN.get(im);
 if(!im.animate){im.src=u;return}
 const n=new Image();n.src=u;await n.decode().catch(()=>{});if(c){if(c.left)return;await c.anim.finished.catch(()=>{});if(c.left)return;CTURN.delete(im)}
 im.src=u;c?.anim.cancel()}
function turnStart(q,id){if(PAGE==='edit'){if(E&&E.id===id){turnView(q);if(TURN)TURN.left++}}
 else for(const im of thumbsOf(id)){turnCard(im,q);const c=CTURN.get(im);if(c)c.left++}}
function turnDone(q,id,ok){const T=TURN;if(T&&T.id===id){T.left--;if(!ok)turnView(-q);if(!T.left&&!LD.busy)edLoad(true)}
 for(const im of thumbsOf(id)){const c=CTURN.get(im);if(c){c.left--;if(!ok)turnCard(im,-q)}if(ok||c)turnThumb(im)}}
function rotate(q,id){const p0=P;if(PAGE==='edit'&&E)id=E.id;
 turnStart(q,id);
 const run=()=>rotateOne(q,id,p0).then(ok=>turnDone(q,id,ok),e=>{turnDone(q,id,false);throw e}),p=ROTQ?ROTQ.then(run,run):run(),end=()=>{if(ROTQ===p)ROTQ=null};ROTQ=p;p.then(end,end);return p}
// here：还停在这张上。连按两次就切走的，第二次照样转第一张
async function rotateOne(q,id,p0){const here=PAGE==='edit'&&E&&E.id===id&&P===p0;
 // 正在裁剪：先把画好的框收下来，转完再回到裁剪
 const crop=here&&E.tool==='crop';if(crop)cropDone(true);
 // 存的时候又拖过滑块：接着存，转完再补上
 const old=here&&snap();
 if(here)for(let i=0;E.dirty&&i<3;i++)if(!(await edSave(false)))return;
 if(!id)return;
 const e=here?E:null,pid=p0.id,before=e&&(e.dirty?old:snap());
 // 转的时候自动保存先等着：没转过的蒙版、裁剪存回去就对不上了
 // 转好以后先换上转过的裁剪、蒙版，等着的自动保存才接着存
 const turning=api('/api/rotate',{id,q,project:pid}).then(r=>{if(e&&!r.error){const n=JSON.parse(JSON.stringify(r.project.edits[id]||{}));e.crop=n.crop||null;e.m=n.masks||[];e.d=n.heal||[]}return r});
 if(e){e.turning=true;e.saving=turning.then(()=>true)}
 const r=await turning,fresh=r.error?r:r.project;if(e){e.saving=null;e.turning=false}
 if(fresh.error){toast(fresh.error);return}
 ROTV[id]=(ROTV[id]||0)+1;
 if(P.id!==pid)return;
 Object.assign(P,fresh);if(e&&E===e&&PAGE==='edit'){
  const again=lateEdit(before);await lookOpen(id,'turn');
  if(again&&E&&E.id===id)again()
  if(crop&&E&&E.id===id)setTool('crop')}
 toast(q>0?t("已向右转 90°"):t("已向左转 90°"));return true}
document.addEventListener('keydown',e=>{
 if(!(e.ctrlKey||e.metaKey)||(e.key!=='['&&e.key!==']')||e.target.closest('input,textarea,select')||$('#m').classList.contains('on'))return;
 e.preventDefault();
 if(PAGE==='edit'&&E)rotate(e.key===']'?1:-1);
 else{const c=[...document.querySelectorAll('.card')][focusIdx];if(c)rotate(e.key===']'?1:-1,+c.dataset.id)}})
