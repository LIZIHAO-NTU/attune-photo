// 沿用 retest3 的假页面，按需模拟模型窗口、图片加载和网络回包。
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const assert = require('node:assert/strict');
const read = file => fs.readFileSync(path.join(__dirname, '../attune', file), 'utf8');
const html = read('web/index.html');
const files = [...html.matchAll(/<script src="\/web\/(\w+\.js)"/g)].map(m => m[1]);
const sources = files.map(f => read('web/' + f));
const en = JSON.parse(read('web/i18n/en.json'));

function page() {
  const nodes = new Map(), storage = new Map(), timers = new Map(), requests = [];
  const events = {}, win = {}, images = [];
  function el(key) {
    if (!nodes.has(key)) {
      const classes = new Set(), listeners = {};
      nodes.set(key, {
        id: key.startsWith('#') ? key.slice(1) : '', tagName: 'DIV', style: {removeProperty() {}, setProperty() {}},
        value: '', dataset: {}, textContent: '', innerHTML: '', children: [], tabIndex: 0,
        classList: {contains: x => classes.has(x), add: x => classes.add(x), remove: x => classes.delete(x),
          toggle(x, on = !classes.has(x)) {if (on) classes.add(x); else classes.delete(x);}},
        focus() {doc.activeElement = this;}, scrollIntoView() {}, contains: () => false,
        closest: () => null, matches: () => false, getClientRects: () => [{}],
        getBoundingClientRect: () => ({left: 0, top: 0, bottom: 600, width: 900, height: 600}),
        getContext: () => ({beginPath() {}, moveTo() {}, lineTo() {}, stroke() {}, drawImage() {},
          getImageData: () => ({data:[80,90,100,255]}), fillRect() {}, closePath() {}, fill() {}}),
        setAttribute(k, v) {this[k] = v;}, removeAttribute(k) {delete this[k];},
        remove() {}, appendChild(c) {this.children.push(c);},
        addEventListener(k, fn) {listeners[k] = fn;}, listeners,
        querySelector: el, querySelectorAll(q) {return q === 'button' ? this.children.filter(c => c.tagName === 'BUTTON') : [];},
      });
    }
    return nodes.get(key);
  }
  const doc = {body: el('body'), documentElement: el('html'), querySelector: el, querySelectorAll: () => [],
    createElement(tag) {return Object.assign(el(tag + nodes.size), {tagName: tag.toUpperCase()});},
    addEventListener(k, f, capture) {(events[k] ??= [])[capture ? 'unshift' : 'push'](f);}, removeEventListener() {}};
  const ctx = vm.createContext({
    en, navigator: {language: 'zh-CN'}, assert, requests, timers, images, events, win, document: doc, innerWidth: 1200,
    URLSearchParams, location: {hash: '', search: ''}, history: {replaceState() {}}, matchMedia: () => ({matches: false}),
    localStorage: {getItem: k => storage.get(k) ?? null, setItem: (k, v) => storage.set(k, String(v))},
    addEventListener(k, f) {(win[k] ??= new Set()).add(f);}, removeEventListener(k, f) {win[k]?.delete(f);},
    setTimeout(f, ms) {timers.set(f, ms); return f;}, clearTimeout(f) {timers.delete(f);},
    Image: class {constructor() {images.push(this);}},
    tick: () => new Promise(setImmediate),
    fetch(url, o = {}) {
      return new Promise((resolve, reject) => requests.push({url, keepalive: o.keepalive, body: o.body && JSON.parse(o.body),
        offline() {reject(new TypeError('断网'));},
        reply(data, status = 200) {resolve({ok: status < 400, status, json: async () => {
          if (data === undefined) throw new SyntaxError('不是 JSON');
          return data;
        }});}}));
    },
  });
  ctx.window = ctx;
  sources.forEach((s, i) => vm.runInContext(s, ctx, {filename: files[i]}));
  ctx.boot = requests.shift();
  // 关闭弹窗只隐藏容器，重新渲染才替换里面的控件。嵌套确认框会暂存父窗口。
  const box = el('#mb');
  let markup = '', checks = [], rows = [];
  Object.defineProperties(box, {
    childNodes: {get: () => [markup]},
    innerHTML: {get: () => markup, set(v) {
      markup = v;
      checks = [...v.matchAll(/data-k="(\w+)"( checked)?/g)].map(m => ({dataset:{k:m[1]},checked:!!m[2]}));
      rows = [...v.matchAll(/data-p="(\w+)"/g)].map(m => {
        const row = el('进度' + m[1]);
        row.dataset.p = m[1]; row.querySelector = q => el(m[1]+q);
        return row;
      });
      for (const k of ['#md-cull','#md-people','#md-denoise','.mdd .primary','#impB']) nodes.delete(k);
    }},
  });
  box.replaceChildren = v => {box.innerHTML=v;};
  doc.querySelector = s => {
    if (s.startsWith('#md-') && !markup.includes('id="md-cull"')) return null;
    if (/^#mb \.(aip|mdp|mdd)$/.test(s) && !markup.includes(s.slice(5)+'"')) return null;
    if (s==='#mb .mdp') el(s).querySelectorAll = q => q==='[data-p]' ? rows : [];
    return el(s);
  };
  doc.querySelectorAll = s => s==='.mdl [data-k]' ? checks : [];
  el('#xrun').querySelector = s => s.startsWith('[data-job=') && !el('#xrun').innerHTML.includes(s.slice(1,-1)) ? null : el(s);
  return vm.runInContext('(' + cases.toString() + ')()', ctx);
}

function cases() {
  function take(url) {
    const i = requests.findIndex(r => r.url === url);
    assert.ok(i >= 0, '缺少请求 ' + url);
    return requests.splice(i, 1)[0];
  }
  function project(id = 'A', n = 3) {
    const selected = Array.from({length: n}, (_, i) => i + 1);
    return {id, name: id, selected, items: selected.map(id => ({id, name: 'IMG_' + id, group: id, status: 'pick'})),
      settings: {experience: 'expert'}, edited: [], edits: {}, active_version: 'v1',
      versions: [{id: 'v1', name: '本色'}, {id: 'v2', name: 'Film'}], vedits: {v1: {edits: {}}, v2: {edits: {}}}};
  }
  const models = () => ({dir:'/m',free:9e9,job:null,items:[{key:'cull',size:448182243,ready:false,own:false},{key:'people',size:119552900,ready:false,own:false},{key:'denoise',size:108762386,ready:true,own:true}]});
  const plans = () => ({formats: [['jpeg', 'JPEG']], saved: [], downloads: '/out', path_sep: '/'});
  const styles = [{name: '本色', builtin: true}];
  async function edit() {
    P = project(); PAGE = 'cull'; window.STY = styles;
    await lookOpen(1);
    Object.assign(Z, {W: 900, H: 600, s: 1, x: 0, y: 0});
  }
  const saveUrl = '/api/look/choose';
  async function saved(fn) {
    const done = fn();
    await tick();
    const r = take(saveUrl);
    r.reply({ok: true});
    await done;
    await tick();
    return r.body;
  }
  function key(key, props = {}, type = 'keydown') {
    const e = {key, target: document.body, preventDefault() {this.defaultPrevented = true;},
      stopImmediatePropagation() {this.stopped = true;}, ...props};
    for (const f of events[type]) {f(e); if (e.stopped) break;}
    return e;
  }
  function pointer(type, x, y) {
    const e = {target: $('#eimg'), button: 0, altKey: false, clientX: x, clientY: y, preventDefault() {}};
    if (type === 'pointerdown') $('#stage').listeners.pointerdown(e);
    else for (const f of win[type] || []) f(e);
  }
  function runTimer(f) {assert.ok(timers.delete(f), '缺少计时器'); return f();}
  const lang = language => ({language, languages: {zh:'中文', en:'English'}, messages: language === 'en' ? en : {}});
  const profile = name => ({current:name, profiles:['甲','乙'], users:['甲','乙'].map(n=>({name:n,label:n,avatar:''})), slots:['默认'], settings:{}, styles:[]});
  const notice = () => $('#toast').textContent + (dialog ? $('#mb').innerHTML : '');
  function pagehide() {for (const fn of win.pagehide) fn({persisted:false});}
  async function advance(ms) {
    const timer = [...timers].find(([,delay]) => delay === ms);
    assert.ok(timer, '没有 ' + ms + ' 毫秒的定时器');
    runTimer(timer[0]); await tick();
  }
  function fullProject(id, tweak, extra = {}) {
    const p = project();
    p.edits[id] = {style:'本色', strength:1, tweak, ...extra};
    p.edited = [id]; p.vedits.v1.edits[id] = p.edits[id];
    return p;
  }
  const status = id => take('/api/import/status?job=' + id);
  async function portrait() {
    await edit();
    STY.push({name:'暖色',builtin:true});
    setStyle('暖色');
    take('/api/people?id=1').reply({people:true}); await tick();
    const handler = $('#panel').innerHTML.match(/onchange="([^"]*protect_off[^"]*)"/);
    assert.ok(handler, '没找到保护人物');
    Function(handler[1]).call({checked:false});
    assert.equal(E.t.protect_off, 1);
  }
  async function loaded(im,w=900,h=600) {
    Object.assign(im,{naturalWidth:w,naturalHeight:h,decode:async()=>{}});
    await im.onload(); await tick();
  }
  async function drop(items) {
    attuneDrop(items); take('/api/projects').reply({projects:[]}); await tick();
    assert.ok(dialog);
  }
  const raw = model => ({raw:true,supported:true,model,done:false});
  const running = k => ({status:'running',items:{[k]:.25},failed:[],done:1e7,total:4e7,eta:4});
  async function startDownload(k) {
    const p=mdGo($('.mdd .primary')), r=take('/api/models/start');
    assert.equal(r.body.keys.join(),k);
    r.reply({job:'m'}); await p;
    status('m').reply(running(k)); await tick();
    assert.ok($('#mb .mdp')); assert.match($('#mb').innerHTML,/后台下载/);
  }
  async function settings(s=models()) {
    window.STY=styles; applyLanguage(lang('zh'));
    const p=profOpen(); await tick();
    take('/api/profile').reply({...profile('甲'),version:'0.2.6',channel:'beta'}); await p;
    take('/api/cache').reply({thumbs:0,ai:0}); take('/api/models').reply(s); await tick();
  }
  async function finishModel(result) {
    await advance(400); status('m').reply(result); await tick();
  }
  function preview(id,full=false) {
    const im=images.findLast(x=>x.src?.startsWith('/look/'+id+'?') && x.src.includes(full?'w=full':'w=1400'));
    assert.ok(im,'没有第 '+id+' 张的'+(full?'原尺寸':'预览')+'请求');
    return im;
  }
  async function ready() {
    await edit(); await loaded(preview(1));
    assert.ok(Z.W && !LD.busy);
  }
  async function personMask() {
    setTool('mask'); maskNew('person');
    const d=take('/api/mask/draft'); assert.equal(d.body.shot,1);
    d.reply({token:'one'}); await tick(); await loaded(preview(1));
    assert.equal(E.mt,'one');
  }
  function animation() {
    const log={};
    $('#view').animate=frames=>{
      let finish;
      const finished=new Promise(resolve=>{finish=resolve;});
      return log.last={finished,playState:'running',to:frames[1].transform,
        effect:{getComputedTiming:()=>({progress:.5})},
        finish(){this.playState='finished';finish();},
        cancel(){this.cancelled=true;this.finish();}};
    };
    return log;
  }
  function startLine() {
    lineToggle(true);
    $('#lvl').listeners.pointerdown({button:0,clientX:180,clientY:200,preventDefault(){},stopPropagation(){}});
  }
  function copyGroups(...groups) {
    key('c',{ctrlKey:true,shiftKey:true});
    const inputs=[...$('#mb').innerHTML.matchAll(/data-clip="(\w+)"/g)].map(m=>({
      dataset:{clip:m[1]}, checked:groups.includes(m[1])}));
    assert.equal(inputs.filter(x=>x.checked).length,groups.length);
    const original=document.querySelectorAll;
    document.querySelectorAll=q=>q==='[data-clip]'?inputs:original(q);
    clipCopy(); document.querySelectorAll=original;
  }
  async function retrySave(data={ok:true}) {
    const fn=$('#mb').innerHTML.match(/onclick="(closeM\(\);edSave\(\w+\))"/);
    assert.ok(fn,'缺少重试按钮'); Function(fn[1])();
    const r=take(saveUrl); r.reply(data,data.error?500:200); await tick();
    return r.body;
  }
  async function versionReply(p,fresh) {
    const r=take('/api/version/switch'); assert.equal(r.body.id,fresh.active_version);
    r.reply({active:fresh.active_version}); await tick();
    take('/api/project?id=A').reply(fresh); await p;
  }
  async function startSync(masks) {
    msTick(2); $('#lmk').checked=masks;
    const p=lookSync(); const src=take(saveUrl);
    assert.equal(src.body.tweak.protect_off,1); src.reply({ok:true}); await tick();
    const r=take('/api/sync'); assert.equal(r.body.targets.join(),'2');
    assert.deepEqual([r.body.src,r.body.version,r.body.masks],[1,'v1',masks]);
    r.reply({job:'s'}); await p;
    return P.edits[1];
  }
  async function finishSync(src) {
    // 同步回包只含风格和滑块，裁剪、人物蒙版从刷新后的项目读取。
    const {style,strength,tweak}=src, wrote={2:{style,strength,tweak}};
    status('s').reply({status:'done',done:1,wrote}); await tick();
    const fresh=JSON.parse(JSON.stringify(P));
    fresh.edits[2]=fresh.vedits.v1.edits[2]={...src,crop:{x:.1,y:.1,w:.8,h:.8,angle:0,pv:5}};
    fresh.edited.push(2); take('/api/project?id=A').reply(fresh); await tick();
  }
  async function grid() {
    // 从真实卡片的标记建立可切换的节点，核对勾、数量和提交的照片。
    const original=document.querySelectorAll;
    let cards=[], html='';
    Object.defineProperty($('#xgrid'),'innerHTML',{get:()=>html,set(v){
      html=v;
      cards=[...v.matchAll(/class="xc( on)?" data-id="(\d+)"[^>]*><img [^>]*aria-pressed="(true|false)"/g)].map(m=>{
        const card=document.createElement('div'), img=document.createElement('img');
        card.dataset.id=m[2]; card.classList.toggle('on',!!m[1]);
        img.setAttribute('aria-pressed',m[3]); card.querySelector=()=>img;
        return card;
      });
    }});
    document.querySelectorAll=q=>q==='#xgrid .xc'?cards:original(q);
    P=project('A',5); XP=plans(); window.STY=styles; await expPage(); checkGrid('1,2,3,4,5');
  }
  function checkGrid(ids) {
    const cards=document.querySelectorAll('#xgrid .xc');
    assert.equal(cards.length,P.selected.length);
    const selected=cards.filter(c=>c.classList.contains('on'));
    assert.equal(selected.map(c=>c.dataset.id).join(),ids);
    for(const c of cards) assert.equal(String(c.querySelector('img')['aria-pressed']),String(c.classList.contains('on')));
    assert.ok($('#xbar').innerHTML.includes('导出 '+selected.length+' / '+cards.length+' 张'));
    assert.equal(xIds().join(),ids);
  }
  async function sendExport(ids,version) {
    xAsk(); assert.ok($('#mb').innerHTML.includes('导出 '+ids.split(',').length+' 张'));
    closeM(); const p=xGo(), r=take('/api/export');
    assert.equal(r.body.ids.join(),ids); assert.equal(r.body.version,version); assert.equal(r.body.project,P.id);
    r.reply({job:'x'}); await p;
    status('x').reply({status:'done',saved:r.body.ids.length,folder:'/out'}); await tick();
  }
  return {
    async 粘贴降噪到未计算的原片再取消() {
      await ready(); take('/api/aidn?id=1').reply({...raw(true),done:true}); await tick();
      aiClick(); assert.equal(E.t.ai_denoise,.7); copyGroups('detail');
      await saved(()=>lookOpen(2)); take('/api/aidn?id=2').reply(raw(true)); await tick();
      clipPaste();
      const displayed=aiRow();
      if(!displayed.includes('checked')){
        aiClick(); take('/api/aidn?id=2').reply(raw(true)); await tick();
        assert.match($('#mb').innerHTML,/开始降噪/);
        const job=aiRun(); take('/api/aidn/run').reply({job:'n'}); await tick();
        aiCancel($('取消')); take('/api/job/cancel').reply({ok:true}); await advance(400);
        status('n').reply({status:'cancelled'}); await job;
      }
      XP=plans(); const b=await saved(()=>goPage('export'));
      assert.equal(b.shot,2);
      assert.ok(displayed.includes('checked') || !b.tweak.ai_denoise,
        '第二张未勾选降噪，任务也已取消，导出前仍保存强度 '+b.tweak.ai_denoise);
    },
    async 对比旋转后上张原片晚到() {
      await ready(); key('y'); const anim=animation(); const a=rotate(1);
      anim.last.finish(); take('/api/rotate').reply({ok:true,project:project()}); await a;
      await loaded(preview(1),600,900);
      const old=$('#oimg'), src=old.src;
      assert.match(src,/^\/orig\/1\?/); assert.ok(old.listeners.load);
      await lookOpen(2); assert.match($('#eimg').src,/^\/orig\/2\?/);
      assert.equal(old.style.visibility,'hidden');
      // 第一张的原片还在路上，未换地址才会继续触发该次加载。
      if(old.src===src) old.listeners.load();
      const stale=$('#stage').classList.contains('cmp') && old.src===src && old.style.visibility!=='hidden';
      await loaded(preview(2)); assert.match(old.src,/^\/orig\/2\?/);
      assert.ok(!stale,'对比层重新显示了第一张的原片');
    },
    async 对比切片时取消正在替换的高清图() {
      await ready(); take('/api/aidn?id=1').reply({...raw(true),done:true}); await tick();
      zoom100(); await loaded(preview(1,true),5400,3600);
      key('y'); aiClick(); const pending=preview(1,true);
      assert.ok(LD.swap===pending);
      await saved(()=>lookOpen(2)); assert.equal(LD.swap,null);
      await loaded(preview(2)); if(pending.onload) await loaded(pending,5400,3600);
      assert.equal(E.id,2); assert.equal(E.cmp,'split'); assert.ok(!Z.hi);
      assert.match($('#eimg').src,/^\/look\/2\?/); assert.match($('#oimg').src,/^\/orig\/2\?/);
    },
    async 对比拖分隔线时切片松开() {
      await ready(); key('y');
      $('#split').listeners.pointerdown({preventDefault(){},stopPropagation(){}});
      pointer('pointermove',270,120); assert.equal(E.sx,.3);
      key('ArrowRight'); await tick();
      pointer('pointerup',270,120); await loaded(preview(2));
      assert.deepEqual([E.id,E.cmp,E.sx],[2,'split',.3]);
      assert.match($('#oimg').src,/^\/orig\/2\?/);
      assert.equal($('#split').style.left,'270px');
    },
    async 对比照片切换时松开原片键() {
      await ready(); key('\\'); key('ArrowRight'); await tick();
      key('\\',{},'keyup'); await loaded(preview(2));
      assert.ok(!$('#stage').classList.contains('hold'));
      assert.match($('#eimg').src,/^\/look\/2\?/); assert.match($('#oimg').src,/^\/orig\/2\?/);
    },
    async 导出单选连选与全选() {
      await grid();
      xAll(false); checkGrid(''); assert.match(xRun(),/disabled/); await xGo();
      assert.ok(!requests.some(x=>x.url==='/api/export'));
      xTick({},4); xTick({shiftKey:true},2); checkGrid('2,3,4');
      xTick({},3); checkGrid('2,4');
      assert.equal(P.selected.join(),'1,2,3,4,5'); xAll(true); checkGrid('1,2,3,4,5');
      xTick({},2); xTick({shiftKey:true},4); checkGrid('1,5');
      await sendExport('1,5','v1');
    },
    async 导出切版本和修图往返() {
      await grid(); xTick({},1); xTick({},3);
      const edit={style:'暖色',strength:.8,tweak:{protect_off:1},masks:[{id:'a',parts:[],ops:{}}]};
      P.vedits.v2.edits[2]=edit;
      const act=$('#xside').innerHTML.match(/onclick="(X.version='v2'[^"]*)"/);
      Function(act[1])(); checkGrid('2,4,5');
      assert.match(decodeURIComponent(lookURLof(2,440)),/protect_off.*ver=v2/);
      const opening=xEdit(2);
      const fresh=JSON.parse(JSON.stringify(P));
      fresh.active_version='v2'; fresh.edits=fresh.vedits.v2.edits;
      await versionReply(opening,fresh); await tick();
      assert.equal(E.id,2); assert.equal(E.t.protect_off,1);
      setT('contrast',.3);
      const b=await saved(()=>goPage('export')); assert.equal(b.version,'v2');
      assert.equal(b.tweak.protect_off,1); checkGrid('2,4,5');
      await sendExport('2,4,5','v2');
    },
    async 导出选择和同步勾选各自独立() {
      await grid(); xAll(false); xTick({},2);
      await xEdit(1); await tick(); msTick(4); msTick(5);
      assert.equal(syncIds().join(),'4,5');
      await goPage('export'); checkGrid('2');
      await goPage('cull'); const p=tog(3); take('/api/toggle').reply({ok:true}); await p;
      await goPage('export'); checkGrid('2');
      await sendExport('2','v1');
    },
    async 导出失败重选和下一批() {
      await grid(); xAll(false); xTick({},3); const first=xGo(); await xGo();
      const req=take('/api/export'); assert.equal(req.body.ids.join(),'3');
      assert.ok(!requests.some(r=>r.url==='/api/export'));
      req.reply({error:'写入失败'}); await first;
      checkGrid('3'); xTick({},1);
      await sendExport('1,3','v1'); assert.match(xRun(),/导出完成/);
      xTick({},1); checkGrid('3'); assert.match(xRun(),/导出 1 张/);
      await sendExport('3','v1');
    },
    async 导出换项目不会继承勾选() {
      await grid(); xAll(false); xTick({},4);
      const p=openP('B'); take('/api/project?id=B').reply(project('B',5)); await p;
      await goPage('export'); checkGrid('1,2,3,4,5');
      xAll(false); xTick({},1); await sendExport('1','v1');
    },
    async 导出等待方案时最后一次调整() {
      await portrait(); const b=await saved(()=>goPage('export'));
      assert.equal(b.tweak.protect_off,1);
      setT('contrast',.45); take('/api/export/plans').reply(plans()); await tick();
      const last=take(saveUrl); assert.equal(last.body.tweak.protect_off,1);
      assert.equal(last.body.tweak.contrast,.45); last.reply({ok:true}); await tick();
      assert.equal(PAGE,'export'); assert.match(decodeURIComponent(lookURLof(1,440)),/contrast.*0.45/);
    },
    async 复制人物开关蒙版和透视并撤销() {
      await portrait(); key('r'); setPersp({pv:10}); key('Enter');
      setTool('mask'); maskNew('person'); setT('exposure',.3); setTool('tone');
      copyGroups('style','masks','crop');
      await saved(()=>lookOpen(2)); assert.ok(!E.t.protect_off && !E.crop);
      key('v',{ctrlKey:true,shiftKey:true});
      assert.deepEqual([E.style,E.t.protect_off,E.crop.pv,E.m[0].parts[0].kind],['暖色',1,10,'person']);
      undo(); assert.ok(!E.t.protect_off && !E.crop && !E.m.length);
      redo(); assert.equal(E.m[0].ops.exposure,.3);
      const b=await saved(()=>lookOpen(1)); assert.equal(b.shot,2); assert.equal(b.tweak.protect_off,1);
      assert.equal(b.crop.pv,10); assert.equal(b.masks[0].ops.exposure,.3);
    },
    async 复制仅明暗不覆盖开关() {
      await portrait(); setT('exposure',.5); copyGroups('light');
      await saved(()=>lookOpen(2)); clipPaste();
      assert.equal(E.t.exposure,.5); assert.ok(!E.t.protect_off); assert.equal(E.style,'本色');
      setStyle('暖色'); copyGroups('style'); await saved(()=>lookOpen(1));
      assert.equal(E.t.protect_off,1); clipPaste(); assert.ok(!E.t.protect_off);
      assert.equal(E.t.exposure,.5);
    },
    async 同步保护开关和人物蒙版() {
      await portrait(); setTool('mask'); maskNew('person'); setT('exposure',.5); setTool('tone');
      const s=await startSync(true);
      assert.equal(s.masks[0].parts[0].kind,'person');
      await finishSync(s); closeM(); await lookOpen(2);
      assert.equal(E.t.protect_off,1); assert.equal(E.m[0].ops.exposure,.5);
      assert.equal(E.crop.pv,5); assert.equal(E.style,'暖色');
      setT('contrast',.3); const b=await saved(()=>lookOpen(3));
      assert.equal(b.tweak.protect_off,1); assert.equal(b.masks[0].parts[0].kind,'person');
      assert.ok(!E.t.protect_off && !E.m.length);
    },
    async 同步后台完成合并目标片新调整() {
      await portrait(); const s=await startSync(false); closeM();
      await lookOpen(2); setT('exposure',.35); await finishSync(s);
      const b=await saved(()=>lookOpen(3));
      assert.deepEqual([b.shot,b.tweak.exposure,b.tweak.protect_off,b.style],[2,.35,1,'暖色']);
    },
    async 同步源片保存失败不启动任务() {
      await portrait(); msTick(2); const p=lookSync();
      take(saveUrl).reply({error:'空间不足'},500); await p;
      assert.ok(E.dirty && !requests.some(r=>r.url==='/api/sync'));
      const r=await retrySave(); assert.equal(r.tweak.protect_off,1);
      assert.ok(!E.dirty);
    },
    async 版本切换分别保存开关和蒙版() {
      await portrait(); setTool('mask'); maskNew('person'); setTool('tone');
      const p=verAct('switch',{id:'v2'});
      const first=take(saveUrl); assert.equal(first.body.version,'v1');
      assert.equal(first.body.tweak.protect_off,1); assert.equal(first.body.masks.length,1);
      first.reply({ok:true}); await tick();
      const old=JSON.parse(JSON.stringify(P));
      const second=project(); second.active_version='v2';
      second.vedits.v1=old.vedits.v1;
      second.edits[1]=second.vedits.v2.edits[1]={style:'暖色',strength:1,tweak:{exposure:.3}};
      await versionReply(p,second); assert.ok(!E.t.protect_off && !E.m.length);
      assert.equal(E.t.exposure,.3); setT('contrast',.4);
      const q=verAct('switch',{id:'v1'}); const last=take(saveUrl);
      assert.equal(last.body.version,'v2'); assert.ok(!last.body.tweak.protect_off);
      last.reply({ok:true}); await tick(); await versionReply(q,old);
      assert.equal(E.t.protect_off,1); assert.equal(E.m[0].parts[0].kind,'person');
      assert.equal(E.t.contrast,undefined);
    },
    async 保存失败重复重试并切片() {
      await portrait(); setT('exposure',.75); const p=lookOpen(2);
      take(saveUrl).offline(); await p; assert.equal(E.id,1);
      const r=await retrySave({error:'磁盘已满'}); assert.ok(E.dirty);
      assert.equal(r.shot,1); assert.match(notice(),/磁盘已满/);
      const b=await retrySave(); assert.equal(b.tweak.exposure,.75);
      assert.equal(b.tweak.protect_off,1); assert.equal(b.version,'v1');
      await lookOpen(2); assert.equal(E.id,2); await lookOpen(1);
      assert.equal(E.t.exposure,.75); assert.equal(E.t.protect_off,1);
    },
    async 旋转时切走再回包() {
      await ready(); const anim=animation(); const turn=rotate(1);
      assert.equal(TURN.id,1); assert.match(anim.last.to,/rotate\(90deg\)/);
      const r=take('/api/rotate'); assert.equal(r.body.id,1);
      await lookOpen(2); assert.equal(TURN,null); assert.ok(anim.last.cancelled);
      await loaded(preview(2)); const src=$('#eimg').src;
      r.reply({ok:true,project:project()}); await turn;
      assert.equal(E.id,2); assert.equal($('#eimg').src,src);
      assert.equal($('#eimg').style.transform,''); assert.ok(!TURN);
    },
    async 旋转连按两次切走() {
      await ready(); const anim=animation();
      const a=rotate(1), b=rotate(1); assert.match(anim.last.to,/rotate\(180deg\)/);
      const first=take('/api/rotate'); await lookOpen(2);
      first.reply({ok:true,project:project()}); await tick();
      const next=requests.find(r=>r.url==='/api/rotate');
      if(next) next.reply({ok:true,project:project()});
      await Promise.all([a,b]); assert.ok(E.id===2 && !TURN);
      assert.equal(next?.body.id,1,'原图应收到两次旋转');
    },
    async 旋转等动画结束时切片() {
      await ready(); const anim=animation();
      const a=rotate(1); take('/api/rotate').reply({ok:true,project:project()}); await a;
      const wait=loaded(preview(1),600,900); await tick();
      assert.ok(TURN); await lookOpen(2); await wait;
      assert.ok(anim.last.cancelled && !TURN);
      await loaded(preview(2)); assert.match($('#eimg').src,/^\/look\/2\?/);
      assert.equal(Z.W,900); assert.equal(Z.H,600);
    },
    async 旋转期间改曝光再切片() {
      await ready(); const anim=animation(); const a=rotate(1);
      setT('exposure',.6); const next=lookOpen(2);
      const r=take('/api/rotate'); r.reply({ok:true,project:project()});
      await tick(); anim.last.finish();
      const write=requests.find(r=>r.url===saveUrl); if(write) write.reply({ok:true});
      await Promise.all([a,next]); assert.ok(E.id===1 ? E.t.exposure===.6 :
        E.t.exposure===undefined && write?.body.shot===1 && write.body.tweak.exposure===.6);
    },
    async 拉直画线与透视保存后切片() {
      await ready(); key('r'); setPersp({pv:8,ph:-4});
      startLine(); pointer('pointermove',680,260); pointer('pointerup',680,260);
      assert.ok(!E.line && Math.abs(E.crop.angle)>1 && Math.abs(E.crop.angle)<15);
      const angle=E.crop.angle; key('Enter');
      const b=await saved(()=>lookOpen(2));
      assert.deepEqual([b.shot,b.crop.pv,b.crop.ph,b.crop.angle],[1,8,-4,angle]);
      assert.equal(E.crop,null); assert.equal($('#eimg').style.transform,'');
      await lookOpen(1); assert.equal(E.crop.angle,angle); assert.equal(E.crop.pv,8);
    },
    async 拉直画线一半切片() {
      await ready(); key('r'); startLine(); pointer('pointermove',550,245);
      await lookOpen(2); pointer('pointerup',600,260);
      assert.ok(E.id===2 && !E.dirty && !E.crop);
      assert.equal($('#lvl').innerHTML,''); assert.equal($('#eimg').style.transform,'');
    },
    async 拉直和透视自动建议晚到() {
      await ready(); key('r'); const a=cropUpright(), b=cropLevel();
      await lookOpen(2); await loaded(preview(1)); await loaded(preview(2));
      key('r'); setPersp({pv:7,ph:3});
      take('/api/crop/upright').reply({angle:6,pv:40});
      take('/api/crop/suggest?id=1').reply({angle:-3});
      await Promise.all([a,b]);
      assert.deepEqual([E.id,E.crop.angle,E.crop.pv,E.crop.ph],[2,0,7,3]);
    },
    async 蒙版人物切片时旧选区应消失() {
      await ready(); await personMask();
      const overlay=images.find(i=>i.src.startsWith('/mask/1?'));
      await loaded(overlay); assert.equal($('#mov').style.display,'block');
      await saved(()=>lookOpen(2));
      assert.match($('#eimg').src,/^\/orig\/2\?/);
      assert.equal(E.m.length,0);
      const visible=$('#mov').style.display==='block' && $('#mov').style.maskImage.includes('/mask/1?');
      await loaded(preview(2)); assert.equal($('#mov').style.display,'none');
      assert.ok(!visible,'第二张的原片占位图上仍显示第一张的人物选区');
    },
    async 蒙版人物选区和检测延迟回包() {
      await ready(); await personMask();
      const check=take('/api/mask/check'), overlay=images.find(i=>i.src.startsWith('/mask/1?'));
      const b=await saved(()=>lookOpen(2)); assert.equal(b.masks[0].parts[0].kind,'person');
      await loaded(preview(2)); check.reply({parts:[{part:'旧人物',ok:true}]});
      await loaded(overlay);
      assert.ok(!E.m.length && !E.mc['旧人物']); assert.equal($('#mov').style.display,'none');
    },
    async 蒙版画笔半途按方向键切片() {
      await ready(); setTool('mask'); maskNew('brush');
      pointer('pointerdown',120,110); pointer('pointermove',140,150); pointer('pointerup',140,150);
      assert.equal(curP().strokes.length,1);
      pointer('pointerdown',200,200); pointer('pointermove',300,220);
      assert.ok(MDRAG); key('ArrowRight'); await tick();
      const r=take(saveUrl); assert.equal(r.body.shot,1);
      assert.equal(r.body.masks[0].parts[0].strokes.length,1);
      r.reply({ok:true}); await tick(); assert.equal(E.id,2);
      pointer('pointermove',350,250); pointer('pointerup',390,280);
      take('/api/mask/draft').reply({token:'old'}); await tick();
      assert.ok(!MDRAG && !E.m.length && !E.mt && !E.dirty);
      await lookOpen(1); assert.equal(E.m[0].parts[0].strokes.length,1);
    },
    async 蒙版人物加画笔半途切片() {
      await ready(); await personMask(); maskAdd('brush');
      pointer('pointerdown',300,200); pointer('pointermove',350,280);
      const b=await saved(()=>lookOpen(2)); pointer('pointerup',420,360);
      assert.equal(b.masks[0].parts[0].kind,'person');
      assert.equal(b.masks[0].parts[1].strokes.length,0);
      assert.ok(!E.m.length && !E.dirty && !MDRAG);
    },
    async 蒙版半途切片松手后再完成保存() {
      await ready(); setTool('mask'); maskNew('brush');
      pointer('pointerdown',200,200); pointer('pointermove',300,220);
      key('ArrowRight'); await tick(); const r=take(saveUrl);
      pointer('pointerup',310,220); r.reply({ok:true}); await tick();
      assert.ok(E.id===1 && E.dirty && curP().strokes.length===1);
      const b=await saved(()=>lookOpen(2)); assert.equal(b.masks[0].parts[0].strokes.length,1);
      assert.ok(!E.m.length && !E.dirty);
    },
    async 蒙版渐变半途切片() {
      await ready(); setTool('mask'); maskNew('linear');
      pointer('pointerdown',230,130); pointer('pointermove',350,400);
      const b=await saved(()=>lookOpen(2)); pointer('pointermove',440,480); pointer('pointerup',550,520);
      assert.equal(b.masks[0].parts[0].kind,'linear');
      assert.ok(E.id===2 && !MDRAG && !E.m.length && !E.dirty);
    },
    async 快切原片和左右对比() {
      await ready(); key('y'); key('\\');
      assert.ok($('#stage').classList.contains('hold'));
      setT('exposure',.5);
      const slow = preview(1);
      await saved(()=>lookOpen(2)); await lookOpen(3);
      await loaded(slow);
      assert.equal(E.id,3); assert.match($('#eimg').src,/^\/orig\/3\?/);
      assert.equal($('#oimg').style.visibility,'hidden');
      await loaded(preview(3)); key('\\',{},'keyup');
      assert.ok(!$('#stage').classList.contains('hold'));
      assert.ok($('#stage').classList.contains('cmp'));
      assert.match($('#eimg').src,/^\/look\/3\?/); assert.match($('#oimg').src,/^\/orig\/3\?/);
      assert.match($('#oimg').style.clipPath,/inset/);
      key('y'); assert.equal($('#oimg').style.clipPath,'');
    },
    async 快切高清加载后下一张双击放大() {
      await ready(); zoom100(); const first=preview(1,true);
      await lookOpen(2); await loaded(preview(2));
      zoom100(); await loaded(first,5400,3600);
      assert.match($('#eimg').src,/^\/look\/2\?/);
      // 跑掉预览完成后自动检查是否需要清晰图的计时器。
      await advance(250);
      const next=preview(2,true); await loaded(next,6000,4000);
      assert.equal(Z.nat,6000); assert.equal(Z.s*Z.W,6000);
    },
    async 快切降噪预热不串图() {
      await ready(); take('/api/aidn?id=1').reply({...raw(true),done:true}); await tick();
      zoom100(); await loaded(preview(1,true),5400,3600);
      const scale=Z.s; aiClick(); await loaded(preview(1,true),5400,3600);
      assert.ok(E.t.ai_denoise); assert.equal(Z.s,scale); assert.equal(HI.length,2);
      aiClick(); assert.equal(E.t.ai_denoise,undefined); assert.equal($('#eimg').src,noAi());
      aiClick(); assert.equal($('#eimg').src,edURL(true)); assert.equal(Z.s,scale);
      await saved(()=>lookOpen(2)); await loaded(preview(2)); await advance(500);
      assert.equal(HI.length,0); assert.equal(E.t.ai_denoise,undefined);
      assert.match($('#eimg').src,/^\/look\/2\?/);
    },
    async 快切取消降噪后重开() {
      await ready(); take('/api/aidn?id=1').reply(raw(true)); await tick();
      aiClick(); take('/api/aidn?id=1').reply(raw(true)); await tick();
      const a=aiRun(); take('/api/aidn/run').reply({job:'a'}); await tick();
      assert.ok(AILOCK); aiCancel($('取消')); const r=take('/api/job/cancel');
      assert.equal(r.body.job,'a'); r.reply({ok:true}); await advance(400);
      status('a').reply({status:'cancelled'}); await a;
      assert.ok(!AILOCK && !dialog && !E.dirty);
      await lookOpen(2); await lookOpen(1); assert.ok(!E.t.ai_denoise && !AIS[1].done);
      aiClick(); take('/api/aidn?id=1').reply(raw(true)); await tick();
      assert.match($('#mb').innerHTML,/开始降噪/);
    },
    async 快切降噪启动返回前关窗() {
      await ready(); take('/api/aidn?id=1').reply(raw(true)); await tick();
      aiClick(); take('/api/aidn?id=1').reply(raw(true)); await tick();
      const a=aiRun(); const start=take('/api/aidn/run');
      closeM(); await lookOpen(2); assert.equal(E.id,2);
      start.reply({job:'a'}); await tick();
      const blocked=!!dialog && AILOCK;
      assert.equal(take('/api/job/cancel').body.job,'a'); await a;
      assert.ok(!E.t.ai_denoise && !E.dirty); assert.equal(E.id,2);
      assert.ok(!blocked,'第一张的降噪进度锁住第二张');
    },
    async 首次询问关闭再手动打开() {
      const p=modelsAsk(); take('/api/models').reply(models()); await p;
      assert.equal(mdTicked().join(),'cull,people');
      closeM(); await modelsAsk(); assert.equal(dialog,null);
      const q=modelsOpen(['people']); take('/api/models').reply(models()); await q;
      assert.equal(mdTicked().join(),'people');
      document.querySelectorAll('.mdl [data-k]')[1].checked=false; mdSum();
      assert.equal($('.mdd .primary').disabled,true);
    },
    async 下载中切页再回设置取消() {
      await edit(); const p=modelsOpen(['people']);
      take('/api/models').reply(models()); await p;
      await startDownload('people'); closeM(); await goPage('cull');
      await settings({...models(),job:'m'}); assert.match($('#md-people').innerHTML,/25%/);
      assert.ok($('#mdB').disabled); mdStop($('取消'));
      const c=take('/api/job/cancel'); assert.equal(c.body.job,'m'); c.reply({ok:true});
      await finishModel({status:'cancelled'}); take('/api/models').reply(models()); await tick();
      assert.match(notice(),/已取消下载/); assert.match($('#md-people').innerHTML,/下载/);
      assert.equal($('#mdB').disabled,false);
    },
    async 进度窗口重开后取消失败可重试() {
      mdShow(models(),['cull']); await startDownload('cull');
      closeM(); await modelsOpen(); assert.ok($('#mb .mdp'));
      const b=$('停止'); mdStop(b); take('/api/job/cancel').offline(); await tick();
      assert.equal(b.disabled,false); assert.equal(MDW.stop,false);
      await finishModel({status:'error',failed:['cull']});
      assert.match(notice(),/自动选片没有下载成功/); assert.equal(MDW,null);
    },
    async 关闭窗口后启动请求返回() {
      mdShow(models(),['cull']); const p=mdGo($('.mdd .primary'));
      closeM(); take('/api/models/start').reply({job:'m'}); await p;
      status('m').reply(running('cull')); await tick();
      assert.ok(!dialog,'已关闭的下载窗口又被打开');
    },
    async 设置下载失败和重新下载() {
      await settings();
      const b=$('下载'), p=mdOne('people',b);
      take('/api/models/start').reply({error:'空间不足'}); await p;
      assert.equal(b.disabled,false); assert.match(notice(),/空间不足/);
      const q=mdOne('people',b); take('/api/models/start').reply({job:'m'}); await q;
      status('m').reply(running('people')); await tick();
      assert.match($('#md-people').innerHTML,/25%/);
      await finishModel({status:'done'});
      const s=models(); Object.assign(s.items[1],{ready:true,own:true});
      take('/api/models').reply(s); await tick();
      assert.match($('#md-people').innerHTML,/删除/); assert.equal($('#mdB').disabled,false);
    },
    async 设置换位置再删除() {
      await settings(); const p=mdPick($('#mdB'));
      take('/api/pickdir').reply({path:'/new'}); await tick();
      const d=take('/api/models/dir'); assert.equal(d.body.dir,'/new');
      const s={...models(),dir:'/new'}; d.reply(s); await p;
      assert.match($('#mdD').textContent,/new/); assert.match($('#md-denoise').innerHTML,/删除/);
      mdDel('denoise'); $('#aO').onclick();
      const del=take('/api/models/delete'); assert.equal(del.body.key,'denoise');
      Object.assign(s.items[2],{ready:false,own:false}); del.reply(s); await tick();
      assert.match($('#md-denoise').innerHTML,/下载/); assert.match($('#mdD').textContent,/new/);
    },
    async 模型窗口更换目录保留勾选() {
      mdShow(models(),['people']); const p=mdPick($('位置'));
      take('/api/pickdir').reply({path:'/new'}); await tick();
      take('/api/models/dir').reply({...models(),dir:'/new'}); await p;
      assert.equal(mdTicked().join(),'people'); assert.match($('#mb').innerHTML,/new/);
    },
    async 版本与手动检查更新() {
      await settings(); assert.match($('#mb').innerHTML,/0\.2\.6 测试版/);
      assert.ok(!requests.some(r=>r.url==='/api/update/check'));
      const b=$('检查'), check=async data=>{
        const p=upCheck(b); assert.ok(b.disabled);
        take('/api/update/check').reply(data); await p; assert.equal(b.disabled,false);
      };
      await check({error:'断网'}); assert.match($('#upN').textContent,/连不上/);
      await check({newer:[]}); assert.match($('#upN').textContent,/最新版本/);
      await check({current:'0.2.6',newer:['0.2.8','0.2.7'].map(version=>({version,url:'/release',notes:['亮度 < 1']}))});
      assert.match($('#mb').innerHTML,/有新版本 0.2.8/); assert.match($('#mb').innerHTML,/0\.2\.7/);
      assert.match($('#mb').innerHTML,/亮度 &lt; 1/);
    },
    async 拖入混合格式先等选择() {
      await drop(['tmp-retest/a.cr3','tmp-retest/a.jpg']);
      const p=impGo(); take('/api/import/check').reply({raw:1,jpg:1,all:1}); await p;
      assert.match($('#impK').innerHTML,/同名的 RAW 和 JPG 算一张/);
      assert.ok(!requests.some(r=>r.url==='/api/import'));
      $('#impK input:checked').value='raw'; const q=impGo();
      const r=take('/api/import'); assert.equal(r.body.kind,'raw');
      r.reply({job:'i'}); await q; status('i').reply({status:'cancelled'}); await tick();
    },
    async 拖入后打开新项目先保存裁剪() {
      await edit(); key('r'); setRatio('1:1'); assert.ok(E.crop.w<1);
      await drop(['tmp-retest/new.jpg']);
      take('/api/import/check').reply({raw:0,jpg:1,all:1}); await tick();
      const start=impGo(); take('/api/import').reply({job:'i'}); await start;
      status('i').reply({status:'done',project:'B'}); await tick();
      const saved=take(saveUrl); assert.ok(saved.body.crop?.w<1);      // 先存，再读项目
      saved.reply({ok:true}); await tick();
      take('/api/project?id=B').reply(project('B')); await tick();
      assert.equal(P.id,'B');
    },
    async 格式检查期间换一批拖入() {
      await drop(['tmp-retest/a.jpg','tmp-retest/a.cr3']);
      const first = take('/api/import/check'), start = impGo();
      DZ.imp.take(['tmp-retest/b.jpg']);
      const last = take('/api/import/check');
      first.reply({raw:1,jpg:1,all:1}); await tick();
      last.reply({raw:0,jpg:1,all:1}); await tick();
      assert.match($('#impF').innerHTML,/b.jpg/);
      const r = requests.find(r=>r.url==='/api/import');
      if (r) { r.reply({error:'停止模拟'}); assert.equal(r.body.items.join(), 'tmp-retest/b.jpg'); }
      await start;
    },
    async 后台下载完成不再弹出降噪() {
      await edit(); take('/api/aidn?id=1').reply(raw(false)); await tick();
      aiClick(); take('/api/aidn?id=1').reply(raw(false)); await tick();
      const s=models(); s.items[2].ready=false; s.items[2].own=false;
      take('/api/models').reply(s); await tick();
      await startDownload('denoise'); closeM();
      assert.equal(dialog,null);
      await advance(400); status('m').reply({status:'done',failed:[]}); await tick();
      // 面板刷新本身也会查询，给所有状态查询返回相同结果。
      for (const r of requests.filter(r=>r.url==='/api/aidn?id=1')) r.reply(raw(true));
      await tick(); assert.ok(!dialog,'后台下载完成又弹出了 '+$('#mb').innerHTML.slice(-110));
    },
    async 等图时确认裁剪后马上切片() {
      P = project(); PAGE = 'cull'; window.STY = styles;
      await lookOpen(1); key('r'); setRatio('1:1'); key('Enter');
      assert.ok(E.rd && E.rq === '1:1');
      const switching = lookOpen(2); await tick();
      await loaded(images[0]); await advance(100);
      const r = requests.find(x => x.url === saveUrl);
      if (r) r.reply({ok:true});
      await switching;
      assert.ok(P.edits[1]?.crop?.w < 1 || E.id === 1, '切走时没有保存已确认的方形裁剪');
    },
    async 按住原片进裁剪再松开() {
      await edit(); key('\\'); assert.ok($('#stage').classList.contains('hold'));
      key('r'); assert.equal(E.tool, 'crop'); key('\\', {}, 'keyup'); key('Enter');
      assert.equal(E.tool, 'tone');
      assert.ok(!$('#stage').classList.contains('hold'), '松开后还盖着原片');
    },
    async 自动保存中再改后切照片() {
      await edit(); setT('exposure',.2); await advance(700);
      const first = take(saveUrl);
      setT('exposure',.5); const next = lookOpen(2);
      assert.equal(E.id,1); first.reply({ok:true}); await tick();
      const last = take(saveUrl);
      assert.equal(last.body.shot,1); assert.equal(last.body.tweak.exposure,.5);
      last.reply({ok:true}); await next; assert.equal(E.id,2);
      await lookOpen(1); assert.equal(E.t.exposure,.5);
    },
    async 切页保存出错后重试() {
      await edit(); setT('contrast',.3);
      const next = goPage('cull'); take(saveUrl).offline(); await next;
      assert.ok(E.dirty && PAGE === 'edit'); assert.match(notice(),/保存失败/);
      closeM(); const b = await saved(() => goPage('cull'));
      assert.equal(PAGE,'cull'); assert.equal(b.tweak.contrast,.3);
    },
    async 保护人物撤销重做重置() {
      await portrait(); undo(); assert.equal(E.t.protect_off,undefined);
      redo(); assert.equal(E.t.protect_off,1);
      assert.equal(histLabel(E.hist.at(-2), E.hist.at(-1)),'保护人物');
      edReset(); assert.equal(E.t.protect_off,undefined);
      undo(); assert.equal(E.t.protect_off,1);
    },
    async 保护人物保存后进入导出() {
      await portrait(); XP = plans();
      const b = await saved(() => goPage('export'));
      assert.equal(PAGE,'export'); assert.equal(b.version,X.version);
      assert.equal(b.tweak.protect_off,1);
      assert.equal(P.vedits[X.version].edits[1].tweak.protect_off,1);
    },
    async 关闭浏览器保活保存() {
      await portrait(); setT('exposure',.25); pagehide();
      const r = take(saveUrl); assert.equal(r.keepalive,true);
      assert.equal(r.body.shot,1); assert.equal(r.body.tweak.exposure,.25);
      assert.equal(r.body.tweak.protect_off,1);
    },
    async 桌面直接退出等到保存完成() {
      await portrait(); let closed = '';
      window.pywebview = {api:{close_choice(v) {closed=v;}}};
      assert.ok(attuneSave()); assert.equal(closed,'');
      const r = take(saveUrl); assert.equal(r.body.tweak.protect_off,1);
      r.reply({ok:true}); await tick(); assert.equal(closed,'quit');
    },
    async 我的风格保留当前照片的保护开关() {
      await portrait(); ownOpen(); $('#ownN').value = '日落';
      const save = ownSave();
      take('/api/style/save').reply({name:'日落'}); await tick();
      take('/api/styles').reply([...STY, {name:'日落'}]); await save;
      const b = await saved(() => goPage('cull'));
      assert.equal(b.style, '日落');
      assert.equal(b.tweak.protect_off, 1);
    },
  };
}

(async () => {
  let failed = 0, passed = 0, now = '', unhandled = [];
  process.exitCode = 1;
  process.on('exit', () => {if (now) console.error('FAIL', now, '场景没有跑完');});
  // 轮询在点击函数返回后独立执行，拒绝的 Promise 也要算在当前场景中。
  process.on('unhandledRejection', e => unhandled.push(e));
  const filter = new RegExp(process.argv[2] || '');
  const names = Object.keys(page()).filter(name => filter.test(name));
  assert.ok(names.length, '没有匹配到场景');
  for (const name of names) {
    now = name;
    let problem;
    try {await page()[name]();} catch (e) {problem = e;}
    await new Promise(setImmediate);
    if (problem || unhandled.length) {
      failed++;
      console.error('FAIL', name, (problem || unhandled[0]).stack);
      if (problem && unhandled.length) console.error('另有未处理的异常', unhandled[0].message);
    } else {passed++; console.log('PASS', name);}
    unhandled = [];
  }
  now = '';
  console.log('通过', passed, '失败', failed);
  process.exitCode = failed ? 1 : 0;
})();
