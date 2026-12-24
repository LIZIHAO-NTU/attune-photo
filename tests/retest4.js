// 复用上轮假页面的写法。每个场景独立加载工作副本的脚本，手动控制请求顺序。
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
        getContext: () => ({beginPath() {}, moveTo() {}, lineTo() {}, stroke() {}}),
        setAttribute(k, v) {this[k] = v;}, removeAttribute(k) {delete this[k];},
        get childNodes() {return [this.innerHTML];}, replaceChildren(...c) {this.innerHTML = c.join('');},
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
      return new Promise((resolve, reject) => requests.push({url, keepalive: o.keepalive, body: o.body && parseBody(o.body),
        offline() {reject(new TypeError('断网'));},
        reply(data, status = 200) {resolve({ok: status < 400, status, json: async () => {
          if (data === undefined) throw new SyntaxError('不是 JSON');
          return data;
        }});}}));
    },
  });
  // 在页面上下文里反序列化，断言可以严格比较请求对象的原型。
  const parseBody = vm.runInContext('JSON.parse',ctx);
  ctx.window = ctx;
  sources.forEach((s, i) => vm.runInContext(s, ctx, {filename: files[i]}));
  ctx.boot = requests.shift();
  // 进度框和导出任务号在第一次渲染前不存在。
  const query = doc.querySelector;
  doc.querySelector = s => s === '#mb .aip' && !el('#mb').innerHTML.includes('class="aip"') ? null : query(s);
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
      settings: {experience: 'expert', experimental: true}, edited: [], edits: {}, active_version: 'v1',
      versions: [{id: 'v1', name: '本色'}, {id: 'v2', name: 'Film'}], vedits: {v1: {edits: {}}, v2: {edits: {}}}};
  }
  const plans = () => ({formats: [['jpeg', 'JPEG']], saved: [], downloads: '/out', path_sep: '/'});
  const styles = [{name: '本色', builtin: true}];
  async function edit() {
    P = project(); PAGE = 'cull'; window.STY = styles;
    await lookOpen(1);
    Object.assign(Z, {W: 900, H: 600, s: 1, x: 0, y: 0});
  }
  async function exporting() {P = project(); XP = plans(); await expPage();}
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
  const status = id => take('/api/import/status?job=' + id);
  const fresh = () => take('/api/project?id=A');
  const has = url => requests.some(r => r.url === url);
  const lang = language => ({language, languages: {zh:'中文', en:'English'}, messages: language === 'en' ? en : {}});
  const profile = name => ({current:name, profiles:['甲','乙'], users:['甲','乙'].map(n=>({name:n,label:n,avatar:''})), slots:['默认'], settings:{}, styles:[]});
  const notice = () => $('#toast').textContent + (dialog ? $('#mb').innerHTML : '');
  function pagehide() {for (const fn of win.pagehide) fn({persisted:false});}
  async function advance(ms) {
    const timer = [...timers].find(([,delay]) => delay === ms);
    assert.ok(timer, '没有 ' + ms + ' 毫秒的定时器');
    runTimer(timer[0]); await tick();
  }
  async function switchLanguage() {
    applyLanguage(lang('zh')); languageOpen(); $('#language').value = 'en';
    const change = changeLanguage({});
    take('/api/language').reply(lang('en')); await change;
    assert.equal(LANG, 'en');
  }
  function fullProject(id, tweak, extra = {}) {
    const p = project();
    p.edits[id] = {style:'本色', strength:1, tweak, ...extra};
    p.edited = [id]; p.vedits.v1.edits[id] = p.edits[id];
    return p;
  }
  const wrote = {2:{style:'本色',strength:1,tweak:{exposure:.5}}};
  function syncedProject(target,source={exposure:.5}) {
    const p=fullProject(2,target);
    p.edited.push(1);
    p.edits[1]=p.vedits.v1.edits[1]={style:'本色',strength:1,tweak:source};
    return p;
  }
  async function sync() {
    await edit(); setT('exposure', .5); msTick(2);
    const start = lookSync(); take(saveUrl).reply({ok:true}); await tick();
    const post = take('/api/sync');
    assert.equal(post.body.targets.join(), '2');
    post.reply({job:'s'}); await start;
  }
  async function cropAndSave() {
    await edit(); key('r'); setRatio('1:1'); key('Enter');
    const b = await saved(() => edSave(true));
    assert.ok(b.crop.w < 1 && b.crop.h === 1);
  }
  async function turn() {
    const done = rotate(1); await tick();
    // 转好的项目和回话一起来
    const r = take('/api/rotate');
    return {done, refresh:{reply:p => r.reply({ok:true, orient:1, project:p}), offline:r.offline}};
  }
  const rotated = {x:0,y:1/6,w:1,h:2/3,angle:0};
  async function switchingUser() {
    PAGE='home'; applyLanguage(lang('zh'));
    HOME={profile:'甲',experience:'expert',projects:[{id:'A',name:'甲的项目',created:'2026-01-01',thumbs:[1],n:1,picks:1,selected:1}]};
    renderHome();
    const open=userOpen(); take('/api/profile').reply(profile('甲')); await open;
    assert.match($('#mb').innerHTML,/切换用户：乙/);
    return {change:profAct('switch',{name:'乙'})};
  }
  async function merged() {
    P=project(); render(); const open=panoOpen();
    take('/api/pano/suggest').reply({runs:[]}); await open;
    const start=panoGo([1,2,3]); take('/api/pano').reply({job:'p'}); await start;
    status('p').reply({status:'done',project:'A',shot:4,n:3,used:3,width:800,height:400});
    await tick(); assert.match(notice(),/已经加进/);
    key('Escape'); return fresh();
  }
  function usePlan(name) {
    const code=$('#xside').innerHTML.match(/<select[^>]+onchange="([^"]+)"/)[1];
    Function(code).call({value:name});
  }
  return {
    async mask_copy_at_limit() {
      await edit(); key('m');
      for (let i=0;i<20;i++) maskNew('all',{exposure:(i+1)/100});
      const old=E.m.map(m=>m.id);
      maskPick(old[0]); maskCopy(true);
      if (dialog) closeM();
      const b=await saved(()=>edSave(true));
      assert.ok(b.masks.length<=20 && old.every(id=>b.masks.some(m=>m.id===id)),
        '复制后提交了 '+b.masks.length+' 个蒙版，服务端最多保留前 20 个');
    },
    async plan_delete_after_author_edit() {
      await exporting();
      XP.saved.push({name:'交付',plan:{...xPlan(),artist:'甲'}}); xSide(); usePlan('交付');
      const input=$('#xside').innerHTML.match(/oninput="(X.artist=[^"]+)"/)[1];
      Function(input).call({value:'乙'});
      assert.equal($('#xplan').value,'');
      if ($('#xpdel').hidden) return;
      xPlanDel();
      assert.ok(dialog && $('#mb').innerHTML.includes('交付'),'删除仍然可见，点后没反应');
    },
    async review_late_while_nine_open() {
      P=project(); render(); window.STY=styles;
      const review=reviewOpen();
      await nineOpen(); $('#nN').value='6'; assert.match($('#mb').innerHTML,/nineGo/);
      take('/api/review?project=A').reply({sections:[{title:'镜头',lines:['50 mm']}]});
      await review;
      assert.ok($('#mb').innerHTML.includes('nineGo'),'晚到的拍摄复盘替换了正在填写的九图窗口');
    },
    async sharp_without_zooming() {
      hist=clipDraw=peakDraw=()=>{};
      const last=w=>images.findLast(i=>i.src?.includes('/look/1?')&&i.src.includes('w='+w)), n=()=>images.filter(i=>i.src?.includes('w=2780')&&i.src.includes('/look/')).length;
      await edit(); Object.assign(last(1400),{naturalWidth:1400,naturalHeight:933}); await last(1400).onload();
      window.devicePixelRatio=1; $('#stage').getBoundingClientRect=()=>({left:0,top:0,width:1200,height:900}); zoomFit();
      maybeHi(); assert.equal(n(),0,'屏幕放不下更多像素时不用换');
      window.devicePixelRatio=1.5; maybeHi(); assert.equal(n(),1);
      // 等的时候又调了：旧的不能换上来
      setT('exposure',.3); const old=last(2780); Object.assign(old,{naturalWidth:2780,naturalHeight:1853}); old.onload();
      assert.ok(!Z.mid);
      LD.busy=0; maybeHi(); const im=last(2780); assert.notEqual(im,old);
      Object.assign(im,{naturalWidth:2780,naturalHeight:1853}); im.onload();
      assert.ok(Z.mid && Z.fit && $('#eimg').src===im.src && !images.some(i=>i.src?.includes('w=full')));
      // 换上以后再调，直接出清晰的；还没出来又拖滑块，就不等它
      setT('contrast',.2); edLoad(false); const next=last(2780); assert.ok(next!==im && LD.swap===next);
      edLoad(false,true); assert.ok(!next.onload && images.at(-1).src.includes('live=1'));
    },
    async opens_already_styled() {
      hist=clipDraw=peakDraw=()=>{};
      await edit(); LD.busy=0; preDrop(); P.edits[2]={style:'本色',strength:1,tweak:{exposure:.5}};
      finPut([2]); const u=finURL(2), im=images.find(i=>i.src===u); assert.ok(im && u.includes('bg=1') && u.includes('exposure'));
      Object.assign(im,{naturalWidth:1400,naturalHeight:933}); im.onload();
      await lookOpen(2); assert.equal($('#eimg').src,u,'点开就是调好的，不先放相机原图');
      // 之后又改过参数：旧的预览不能再用
      P.edits[2]={style:'本色',strength:1,tweak:{exposure:-.5}}; assert.ok(!FIN.has(finURL(2)));
    },
    async full_size_ready_before_zooming() {
      hist=clipDraw=peakDraw=()=>{};
      const full=()=>images.filter(i=>i.src?.includes('/look/1?')&&i.src.includes('w=full')), size={naturalWidth:5400,naturalHeight:3600};
      await edit(); const im=images.findLast(i=>i.src?.includes('/look/1?')&&i.src.includes('w=1400'));
      Object.assign(im,{naturalWidth:1400,naturalHeight:933}); await im.onload();
      runTimer(Z.p); assert.equal(full().length,1); assert.ok(!Z.hi && !Z.hiBusy);
      // 还没取完就放大：接着用这一次的，不重新取
      const f=full()[0]; loadHi(); assert.equal(full().length,1); Object.assign(f,size); f.onload();
      assert.ok(Z.hi && $('#eimg').src===f.src);
      Z.hi=false; loadHi(); assert.ok(Z.hi && full().length===1,'取好的要直接换上');
      Z.hi=false; setT('exposure',.4); LD.busy=0; preHi(); runTimer(Z.p); assert.equal(full().length,2);
      const g=full()[1]; edLoad(false,true); assert.ok(!PRE && !g.onload,'拖滑块时让路');
    },
    async zoom_back_before_full_image() {
      await edit(); Z.nat=900; zoomFit(); key('z');
      const full=images.find(i=>i.src?.includes('w=full')); assert.ok(full);
      key('z'); assert.ok(Z.fit);
      $('#stage').getBoundingClientRect=()=>({width:630,height:480});
      for (const resize of win.resize) resize();
      assert.equal(Z.s,fitS());
      Object.assign(full,{naturalWidth:5400,naturalHeight:3600}); full.onload();
      assert.ok(Z.fit && Z.s===fitS(),'已按 Z 回到适应窗口，原尺寸图晚到又变成 100%');
    },
    async first_language_cancel_desktop_close() {
      boot.reply({...lang('zh'),first:true}); await tick();
      assert.ok(dialog.first);
      attuneClose(false);
      assert.match($('#mb').innerHTML,/关闭同调/);
      const cancel=$('#mb').innerHTML.match(/<button class="ghost" onclick="([^"]+)"/)[1];
      Function(cancel)();
      assert.match($('#mb').innerHTML,/changeLanguage/,'取消退出后无法继续首次语言选择');
    },
    async zoom_drag_before_full_image() {
      await edit(); Z.nat=900; zoomFit(); key('z');
      const full=images.find(i=>i.src?.includes('w=full')); assert.ok(full);
      pointer('pointerdown',400,300); pointer('pointermove',300,250); pointer('pointerup',300,250);
      const mid=()=>[(450-Z.x)/Z.s,(300-Z.y)/Z.s].map(Math.round), before=mid();
      Object.assign(full,{naturalWidth:5400,naturalHeight:3600}); full.onload();
      assert.deepEqual(mid(),before,'等大图时拖到的地方，加载完又跳开了');
      assert.equal(Math.round(Z.s*Z.W),5400);
    },
    async plan_save_apply_export_delete() {
      await exporting(); xTick({},2);
      const name='客户 "A" <印刷>';
      Object.assign(X,{size:3800,quality:90,sharpen:'print',naming:'custom',prefix:'样张',artist:'甲',copyright:'© 甲',xmp:false,base:'/print',sub:false});
      const plan=xPlan();
      xPlanSave(); $('#aT').value=name; $('#aO').onclick();
      const url='/api/export/plans', req=take(url);
      assert.deepEqual(req.body,{name,action:'save',plan});
      req.reply({saved:[{name,plan}],last:null}); await tick();
      assert.ok($('#xside').innerHTML.includes(esc(name)));
      xSet('size',1440); usePlan(name);
      assert.equal(X.custom,3800); xGo();
      const job=take('/api/export'); assert.deepEqual(job.body.plan,plan);
      assert.equal(job.body.folder,'/print'); assert.equal(job.body.ids.join(),'1,3');
      job.reply({job:'e'}); await tick();
      status('e').reply({status:'done',done:2,saved:2,folder:'/print'}); await tick();
      xPlanDel(); $('#aO').onclick(); const del=take(url);
      assert.deepEqual(del.body,{action:'delete',name});
      del.reply({saved:[],last:plan}); await tick();
      assert.equal(X.plan,''); assert.deepEqual(xPlan(),plan); assert.equal(XP.saved.length,0);
    },
    async plan_delete_error_retry() {
      await exporting(); XP.saved=[{name:'交付',plan:xPlan()}]; xSide(); usePlan('交付');
      const url='/api/export/plans', del=xPlanDelGo(); take(url).offline(); await del;
      assert.ok(dialog); closeM(); assert.equal(X.plan,'交付');
      const retry=xPlanDelGo(); take(url).reply({saved:[],last:null}); await retry;
      assert.equal(X.plan,''); assert.equal(XP.saved.length,0);
    },
    async heal_find_delete_undo_redo() {
      await edit(); key('q'); pointer('pointerdown',450,300); pointer('pointerup',450,300);
      const finding=healFind();
      take('/api/heal/find').reply({heal:[{p:[.5,.5],r:.008},{p:[.1,.2],r:.005}]});
      await finding; assert.equal(E.d.length,2);
      const id=E.d[1].id; healDel(id);
      key('z',{ctrlKey:true}); assert.equal(E.d[1].id,id);
      key('y',{ctrlKey:true}); assert.equal(E.d.length,1);
      const b=await saved(()=>edSave(true)); assert.deepEqual(b.heal[0].p,[.5,.5]);
    },
    async mask_brush_erase_invert_and_undo() {
      await edit(); key('m'); maskNew('brush'); setT('exposure',.3);
      for (const x of [200,220]) {
        pointer('pointerdown',x,100); pointer('pointermove',x+10,110); pointer('pointerup',x+10,110);
        key('x');
      }
      maskCopy(true); undo(); redo();
      const b=await saved(()=>edSave(true)); const [a,c]=b.masks;
      assert.deepEqual(a.parts[0].strokes.map(s=>s.e),[0,1]);
      assert.ok(c.invert && c.id!==a.id && c.parts[0].id!==a.parts[0].id);
      assert.deepEqual(c.ops,{}); assert.equal(a.ops.exposure,.3);
    },
    async rotate_pagehide_after_reply() {
      await cropAndSave(); const {done,refresh}=await turn();
      setT('contrast',.25); pagehide(); assert.ok(!has(saveUrl));
      refresh.reply(fullProject(1,{}, {crop:rotated})); await done; await tick();
      pagehide(); const r=take(saveUrl);
      assert.ok(r.keepalive); assert.deepEqual(r.body.crop,rotated); assert.equal(r.body.tweak.contrast,.25);
    },
    async reopen_after_raw_import() {
      await edit();
      take('/api/aidn?id=1').reply({raw:false}); take('/api/lens?id=1').reply({state:'camera'}); await tick();
      await goPage('cull'); const reload=openP('A'); const p=project();
      p.items[0].raw=true; fresh().reply(p); await reload; await lookOpen(1);
      take('/api/aidn?id=1').reply({raw:true,supported:true}); take('/api/lens?id=1').reply({state:'ok'}); await tick();
      assert.match(aiRow(),/aiClick/); assert.match(lensTag(1),/✓/);
    },
    async style_retry_after_error() {
      await edit(); setT('exposure',.15); ownOpen(); $('#ownN').value='暖阳';
      const url='/api/style/save', first=ownSave(); await ownSave();
      assert.equal(requests.filter(r=>r.url===url).length,1);
      take(url).reply({error:'请重试'},500); await first; assert.ok(dialog);
      const retry=ownSave(); take(url).reply({name:'暖阳'}); await tick();
      take('/api/styles').offline(); await retry;
      assert.ok(!dialog && window.STY===styles); assert.equal(E.t.exposure,.15);
    },
    async english_home_search() {
      boot.reply({...lang('zh'),first:true}); await tick();
      key('Escape'); assert.ok(dialog.first); $('#mb input:checked').value='en';
      const change=changeLanguage({}); take('/api/language').reply(lang('en')); await tick();
      const info={id:'A',name:'Rain <A> "01"',day:'2026-05-12',created:'2026-05-15',thumbs:[1],n:1,picks:1,selected:1,exif:'Nikon Z 8'};
      take('/api/projects').reply({projects:[info],profile:'A',experience:'expert'}); await change;
      assert.equal(LANG,'en'); assert.equal(dialog,null);
      const search=Function($('#app').innerHTML.match(/id="hq"[^>]*oninput="([^"]+)"/)[1]);
      for(const value of ['rain','NIKON','2026-05-12','2026-05-15']) {
        search.call({value}); const h=$('#rolls').innerHTML;
        assert.ok(h.includes(esc(info.name))); assert.match(h,/May/);
        assert.doesNotMatch(h,/undefined|\{\w+\}|\[s:/);
      }
      search.call({value:'<missing>'}); assert.match($('#rolls').innerHTML,/&lt;missing&gt;/);
    },
    async english_review_and_shortcuts() {
      applyLanguage(lang('en')); P=project(); render();
      const open=reviewOpen(); take('/api/review?project=A').reply({sections:[{title:'Lens <1>',lines:['35 mm & 50 mm']}]});
      await open; assert.match(notice(),/Lens &lt;1&gt;/); assert.match(notice(),/35 mm &amp; 50 mm/);
      key('Escape'); assert.ok(!dialog);
      for (const html of [HELP.keys(),HELP.editkeys()]) {
        assert.match(html,/Ctrl/); assert.doesNotMatch(html,/undefined|\{\w+\}|[\u4e00-\u9fff]/);
      }
    },
    async recommendation_refresh_offline_returns_home() {
      await edit(); msTick(2); const open=recOpen(); take(saveUrl).reply({ok:true}); await tick();
      take('/api/recommend').reply({picks:[{style:'暖',strength:.8,why:'试用'}]}); await open;
      REC.pick=1; recDraw(); const apply=recApply([1,2]);
      take('/api/recommend/apply').reply({ok:true,before:{1:null,2:null},logged:[1,2],n:2}); await tick();
      fresh().offline(); await apply;
      assert.equal(PAGE,'home'); assert.ok(!dialog);
      take('/api/projects').reply({projects:[],profile:'A',experience:'expert'}); await tick();
      pagehide(); assert.ok(!has(saveUrl));
    },
    async english_mask_and_heal() {
      await edit(); key('m'); maskNew('luma'); setT('exposure',.2);
      await switchLanguage();
      assert.match(maskPanel(),/Luminance range/);
      assert.doesNotMatch(maskPanel(),/undefined|\{\w+\}|\[s:/);
      key('q'); assert.match(healPanel(),/Remove spots/);
      const b=await saved(()=>edSave(true)); assert.equal(b.masks[0].ops.exposure,.2);
    },
    async rebase_while_target_in_crop() {
      await sync(); closeM(); await lookOpen(2);
      Object.assign(Z,{W:900,H:600}); key('r'); setRatio('1:1');
      status('s').reply({status:'done',done:1,wrote}); await tick();
      fresh().reply(syncedProject({exposure:.5})); await tick();
      assert.equal(E.tool,'crop'); assert.equal(E.t.exposure,.5);
      const before=await saved(()=>edSave(false)); assert.equal(before.crop,null);
      key('Enter'); const after=await saved(()=>edSave(true));
      assert.ok(after.crop.w<1 && after.tweak.exposure===.5);
    },
    async empty_home_after_search_and_resize() {
      HOME={experience:'expert',projects:[]}; HQ='旧项目'; renderHome();
      assert.match($('#rolls').innerHTML,/还没有项目/);
      const imgs=Array.from({length:9},()=>({hidden:true}));
      const strip={clientWidth:250,querySelectorAll:()=>imgs};
      document.querySelectorAll=q=>q==='.stripw'?[strip]:[];
      stripFit(); assert.deepEqual(imgs.map((o,i)=>o.hidden?null:i).filter(i=>i!=null),[0,8]);
      strip.clientWidth=550; stripFit();
      assert.equal(imgs.filter(o=>!o.hidden).length,5);
      assert.ok(!imgs[0].hidden && !imgs[8].hidden);
    },
  };
}

(async () => {
  let failed = 0, passed = 0, now = '', unhandled = [];
  process.exitCode = 1;
  process.on('exit', () => {if (now) console.error('FAIL', now, '场景没有跑完');});
  // 轮询在点击函数返回后独立执行，拒绝的 Promise 也要算在当前场景中。
  process.on('unhandledRejection', e => unhandled.push(e));
  for (const name of Object.keys(page())) {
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
