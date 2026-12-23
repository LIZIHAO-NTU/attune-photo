// 沿用 retest2 的独立假页面，保留启动请求，记录页面退出时的保活选项。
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
  async function sync() {
    await edit(); setT('exposure', .5); msTick(2);
    const start = lookSync(); take(saveUrl).reply({ok:true}); await tick();
    const post = take('/api/sync');
    assert.equal(post.body.targets.join(), '2');
    post.reply({job:'s'}); await start;
  }
  async function checkTarget() {
    await lookOpen(2); setT('contrast', .2);
    const b = await saved(() => edSave(true));
    assert.deepEqual([b.shot, b.tweak.exposure, b.tweak.contrast], [2,.5,.2]);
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
  async function recommend() {
    await edit(); msTick(2);
    const opening = recOpen();
    take(saveUrl).reply({ok:true}); await tick();
    take('/api/recommend').reply({picks:[{style:'暖',strength:.8,why:'试用'}]});
    await opening; REC.pick = 1; recDraw();
    const apply = recApply([1,2]);
    const r = take('/api/recommend/apply');
    assert.equal(r.body.version,'v1');
    return {apply, r};
  }
  async function previewNine() {
    P = project(); render(); window.STY = styles;
    await nineOpen();
    $('#nN').value = '3'; $('#nT').value = '1'; $('#nS').value = '本色'; $('#nU').checked = true;
    const start = nineGo(); take('/api/nine').reply({job:'n'}); await start;
    status('n').reply({status:'done', ids:[1,2,3], captions:['三张']}); await tick();
    return take('/api/export/plans');
  }
  async function openProfile() {
    window.STY = styles; applyLanguage(lang('zh'));
    const start = profOpen(); await tick();
    take('/api/profile').reply(profile('甲')); await start;
    take('/api/cache').reply({thumbs:20,ai:0}); await tick();
  }
  return {
    async sync_close_during_refresh() {
      await sync();
      status('s').reply({status:'done',done:1,wrote}); await tick();
      const refresh = fresh(); closeM();
      refresh.reply(fullProject(2,{exposure:.5})); await tick();
      await checkTarget();
    },
    async sync_target_edited_during_refresh() {
      await sync(); closeM();
      status('s').reply({status:'done',done:1,wrote}); await tick();
      const refresh = fresh();
      await lookOpen(2); setT('contrast', .2);
      refresh.reply(fullProject(2,{exposure:.5})); await tick();
      await checkTarget();
    },
    async sync_overwritten_by_autosave() {
      // 后台刚写完同步，这张的自动保存又把它盖掉：两边的调整都要留下
      await sync(); closeM();
      await lookOpen(2); setT('contrast', .2); await saved(() => edSave(false));
      status('s').reply({status:'done',done:1,wrote}); await tick();
      fresh().reply(fullProject(2,{contrast:.2})); await tick();
      const b = await saved(() => edSave(true));
      assert.deepEqual([b.tweak.exposure, b.tweak.contrast], [.5,.2]);
    },
    async sync_close_then_switch_project() {
      await sync(); closeM();
      const open = openP('B'); take('/api/project?id=B').reply(project('B')); await open;
      status('s').reply({status:'done',done:1}); await tick();
      assert.equal(P.id,'B'); assert.ok(!has('/api/project?id=A'));
    },
    async sync_close_before_start_returns() {
      await edit(); setT('exposure',.5); msTick(2);
      const start = lookSync(); take(saveUrl).reply({ok:true}); await tick();
      closeM(); take('/api/sync').reply({job:'s'}); await start;
      status('s').reply({status:'running'}); await tick(); await advance(600);
      status('s').reply({status:'done',done:1}); await tick();
      fresh().reply(fullProject(2,{exposure:.5})); await tick(); await checkTarget();
    },
    async crop_snapshot_history_pagehide() {
      await cropAndSave();
      const original = JSON.stringify(E.crop);
      setT('contrast',.2); key('r'); Z.W=900; Z.H=600; cropReady(); setAngle(4);
      assert.equal(JSON.stringify(JSON.parse(snap()).crop), original);
      pagehide();
      const r = take(saveUrl);
      assert.ok(r.keepalive); assert.equal(r.body.tweak.contrast,.2);
      assert.equal(JSON.stringify(r.body.crop),original);
      r.reply({ok:true}); key('Escape'); assert.equal(JSON.stringify(E.crop),original);
      key('r'); cropReady(); setAngle(4); key('Enter'); undo(); assert.equal(JSON.stringify(E.crop),original);
      redo(); assert.equal(E.crop.angle,4);
    },
    async rotation_waits_for_save_and_reopens_crop() {
      await edit(); key('r'); setRatio('1:1');
      const turning = rotate(1); const save = take(saveUrl);
      assert.ok(save.body.crop && !has('/api/rotate')); save.reply({ok:true}); await tick();
      take('/api/rotate').reply({ok:true, project:fullProject(1,{}, {crop:rotated})}); await turning;
      assert.equal(E.tool,'crop'); assert.equal(E.crop.w,1);
      key('Escape'); assert.equal(E.crop.h,rotated.h);
    },
    async rotation_late_save() {
      await cropAndSave();
      const {done,refresh} = await turn();
      setT('contrast',.25); runTimer(E.sv); await tick();
      assert.ok(!has(saveUrl));
      refresh.reply(fullProject(1,{}, {crop:rotated})); await done; await tick();
      const b = await saved(() => runTimer(E.sv));
      assert.deepEqual([b.crop.w,b.tweak.contrast],[1,.25]);
    },
    async rotation_error_then_save() {
      await cropAndSave();
      const {done,refresh} = await turn();
      setT('contrast',.25); runTimer(E.sv);
      refresh.offline(); await done; await tick();
      // 没转成：照片还是原来的方向，刚拖的滑块照常存
      const b = take(saveUrl).body;
      assert.ok(b.crop.w < 1); assert.equal(b.tweak.contrast,.25);
    },
    async rotation_pagehide() {
      await cropAndSave();
      const {done,refresh} = await turn();
      setT('contrast',.25); pagehide();
      const save = requests.find(r => r.url === saveUrl);
      refresh.reply(fullProject(1,{}, {crop:rotated})); await done;
      assert.ok(!save || save.body.crop?.w === 1,'离页保活请求带了旧裁剪');
    },
    async switch_photo_during_rotation() {
      await edit();
      const {done,refresh} = await turn();
      await lookOpen(2); setT('exposure',.4);
      const timer = E.sv; refresh.reply(project()); await done;
      runTimer(timer); await tick();
      assert.equal(E.id,2);
      assert.ok(requests.some(r => r.url === saveUrl && r.body.shot === 2 && r.body.tweak.exposure === .4),
        '新照片的自动保存因旧照片旋转换掉项目对象而失效');
    },
    async version_change_after_new_input() {
      await edit(); const change = verAct('switch',{id:'v2'}); await tick();
      take('/api/version/switch').reply({ok:true,active:'v2'}); await tick();
      setT('exposure',.75);
      fresh().reply({...project(),active_version:'v2'}); await change; await tick();
      assert.ok(E.t.exposure === .75 || requests.some(r => r.url === saveUrl && r.body.version === 'v1' && r.body.tweak.exposure === .75),
        '换版等待期间刚调的曝光消失且未保存');
    },
    async export_switch_version_before_edit() {
      await exporting(); window.STY = styles;
      X.version = 'v2'; xGrid();
      const open = xEdit(2);
      take('/api/version/switch').reply({active:'v2'}); await tick();
      const p = project(); p.active_version = 'v2';
      p.edits[2] = {tweak:{contrast:.3}}; p.vedits.v2.edits[2] = p.edits[2];
      fresh().reply(p); await open; await tick();
      assert.deepEqual([E.id,E.t.contrast],[2,.3]);
      setT('temp',.2);
      const b = await saved(() => edSave(false));
      assert.deepEqual([b.shot,b.version,b.tweak.contrast],[2,'v2',.3]);
    },
    async export_switch_failure_preserves_grid() {
      await exporting(); window.STY = styles; X.version = 'v2'; xGrid();
      const open = xEdit(1); take('/api/version/switch').reply({error:'版本不可用'},400);
      await open; assert.equal(PAGE,'export'); assert.ok(!E); assert.match(notice(),/版本不可用/);
    },
    async export_styles_error_preserves_thumbnails() {
      await exporting();
      const images = P.items.map(it => ({src:lookURLof(it.id,440),removeAttribute(k){delete this[k];}}));
      document.querySelectorAll = q => q === '#xgrid img' ? images : [];
      // 重画网格时应有新的图片。
      let grid = $('#xgrid').innerHTML;
      Object.defineProperty($('#xgrid'),'innerHTML',{get:()=>grid,set(html){
        grid = html; images.forEach((im,i) => im.src = [...html.matchAll(/<img [^>]*src="([^"]+)"/g)][i]?.[1]);
      }});
      await xEdit(1); take('/api/styles').offline(); await tick();
      assert.equal(PAGE,'export'); assert.ok(images.every(i => i.src),'仍在导出页，预览图地址却全清空了');
    },
    async grade_memory_per_mask_and_photo() {
      await edit(); setT('grade.shadow.0',45);
      key('m'); maskNew('sky'); setT('grade.shadow.0',75); setT('grade.shadow.1',.3);
      assert.equal(curM().ops.grade.shadow[0],75);
      key('m'); setT('grade.shadow.1',.2); assert.equal(E.t.grade.shadow[0],45);
      await saved(() => lookOpen(2));
      setT('grade.shadow.1',.2); assert.equal(E.t.grade.shadow[0],210);
    },
    async tweak_same_slider() {
      await edit(); $('#ltw').value = '更亮'; const modify = lookTweak();
      setT('exposure',-.5);
      take('/api/tweak').reply({ops:{exposure:.25},understood:['更亮'],unknown:[]}); await modify;
      assert.equal(E.t.exposure,-.5);
    },
    async attune_save_crop() {
      await edit(); key('r'); setRatio('1:1');
      const calls = []; window.pywebview = {api:{close_choice(how){calls.push(how);}}};
      assert.equal(window.attuneSave(),true);
      const save = take(saveUrl); assert.ok(save.body.crop); assert.equal(calls.length,0);
      save.reply({ok:true}); await tick(); assert.equal(calls.join(),'quit');
    },
    async attune_save_error() {
      await edit(); setT('contrast',.3);
      const calls = []; window.pywebview = {api:{close_choice(how){calls.push(how);}}};
      assert.ok(window.attuneSave()); take(saveUrl).offline(); await tick();
      assert.ok(E.dirty && dialog); assert.equal(calls.length,0);
    },
    async export_placeholder_failure_retry() {
      await exporting(); const one = xGo(); await xGo();
      assert.equal(requests.filter(r => r.url === '/api/export').length,1);
      assert.ok(!xRun().includes('jobStop')); take('/api/export').reply(undefined,502); await one;
      assert.ok(!X.job && xRun().includes('xAsk'));
      const two = xGo(); take('/api/export').reply({job:'ex'}); await two;
      status('ex').reply({status:'cancelled'}); await tick(); assert.match(xRun(),/已取消/);
    },
    async export_retries_exhausted() {
      await exporting(); const start = xGo(); take('/api/export').reply({job:'ex'}); await start;
      for (let i=0; i<4; i++) {
        status('ex').offline(); await tick();
        if (i<3) await advance(700);
      }
      assert.equal(jobStatus(X.job.state),'error'); assert.match(xRun(),/没有连上/);
    },
    async first_language_close_button() {
      boot.reply({...lang('zh'),first:true}); await tick();
      const x = $('#mb').innerHTML.match(/<button class="mx"[^>]*onclick="([^"]+)"/);
      if (x && !x[0].includes('hidden')) Function(x[1])();
      await tick();
      assert.ok(dialog || has('/api/projects') || $('#app').innerHTML,
        '第一次选择语言点右上角关闭，既没有页面也没有下一步请求');
    },
    async first_language_error_and_retry() {
      boot.reply({...lang('zh'),first:true}); await tick();
      const b = {}; $('#mb input:checked').value = 'en';
      const fail = changeLanguage(b); take('/api/language').offline(); await fail;
      assert.ok(dialog.first && !b.disabled && $('#langError').textContent);
      const retry = changeLanguage(b); take('/api/language').reply(lang('en')); await tick();
      take('/api/projects').reply({projects:[],profile:'A'}); await retry;
      assert.ok(dialog); assert.match(notice(),/Have you edited/);
    },
    async boot_language_error_profile() {
      boot.offline(); await tick();
      if (!has('/api/projects')) return assert.ok(dialog || has('/api/language'));
      take('/api/projects').reply({projects:[],profile:'甲',experience:'expert'}); await tick();
      window.STY = styles;
      const open = profOpen(); await tick();
      take('/api/profile').reply(profile('甲')); await open;
      assert.ok(dialog);
    },
    async first_experience_offline() {
      askExp(); const select = setExp('expert'); take('/api/settings').offline(); await select;
      assert.ok(dialog || $('#toast').textContent, '经验没有保存，弹窗直接关了且没有提示');
    },
    async vision_error_not_a_download() {
      const ask = modelsAsk(); take('/api/models').offline(); await ask;
      assert.ok(!dialog && !localStorage.getItem('models_asked'), '查询失败，却把引导记作已经看过');
      const again = modelsAsk(); take('/api/models').reply(models()); await again;
      assert.ok(dialog && localStorage.getItem('models_asked')); assert.match($('#mb').innerHTML,/427 MB[\s\S]*114 MB[\s\S]*已下载/);
      closeM(); await modelsAsk(); assert.ok(!has('/api/models'), '问过一次还问');
    },
    async models_background_then_done() {
      PAGE='home'; PEO[1]=false; const watch = mdWatch('m',true); await tick();
      const items={cull:.5,people:0}; status('m').reply({status:'running',stage:'下载中',items,failed:[],done:5,total:10,eta:200}); await tick();
      assert.ok(dialog && MDW); closeM(); assert.ok(!dialog && MDW, '关掉窗口后不再继续');
      assert.equal(mdState('cull',MDW.st),'50%'); assert.equal(mdState('people',MDW.st),'等待中');
      await advance(400); status('m').reply({status:'error',error:'x',items:{cull:1,people:0},failed:['people']}); await tick();
      assert.ok(!MDW && !(1 in PEO)); assert.match(notice(),/天空和人物识别没有下载成功/);
    },
    async vision_refresh_error() {
      P = project(); render();
      const start = visionStart(); take('/api/vision/start').reply({job:'v'}); await tick();
      await advance(400); status('v').reply({status:'done',projects:1}); await tick();
      fresh().offline(); await start;
      assert.equal(P.id,'A');
    },
    async import_list_error_keeps_target() {
      P = project(); render();
      const open = impOpen('A',['/test']); take('/api/projects').offline(); await open;
      const form = $('#mb').innerHTML;
      if (!form.includes('onclick="impGo()"')) return;
      const selected = form.match(/<option value="([^"]+)" selected>/);
      $('#impI').value = selected?.[1] || '';
      impGo(); await tick();
      if (has('/api/import')) assert.equal(take('/api/import').body.into,'A');
    },
    async nine_preview_export_retry() {
      const d = await previewNine(); d.reply(plans()); await tick();
      const start = nineExp(); await nineExp();
      const ex = take('/api/export'); assert.equal(ex.body.nine,'n'); assert.ok(!has('/api/export'));
      ex.offline(); await start;
      assert.ok(!$('#nX').disabled && $('#nMsg').textContent);
      const retry = nineExp(); take('/api/export').reply({job:'nine-out'}); await retry;
      status('nine-out').reply({status:'done',saved:3,folder:'/out'}); await tick();
      assert.match($('#nMsg').textContent,/已导出 3 张/); assert.ok(!$('#nX').disabled);
    },
    async nine_missing_destination() {
      const d = await previewNine(); d.reply({error:'无法读取目录'},500); await tick();
      const btn = $('#nOut').innerHTML.match(/<button id="nX"[^>]*>/)?.[0];
      if (!btn || btn.includes('disabled') || $('#nX').disabled) return;
      $('#toast').textContent = ''; nineExp(); await tick();
      assert.ok(has('/api/export') || has('/api/export/plans') || $('#nMsg').textContent || $('#toast').textContent,
        '目录获取失败后，导出按钮看似可用，点击没有任何响应');
    },
    async nine_new_preview_wins() {
      P = project(); render(); window.STY = styles; await nineOpen();
      const a = nineGo(), b = nineGo();
      const old = take('/api/nine'); take('/api/nine').reply({job:'b'}); await b;
      old.reply({job:'a'}); await a;
      assert.equal(take('/api/job/cancel').body.job,'a');
      status('b').reply({status:'done',ids:[1,2,3],captions:[]}); await tick();
      assert.equal(NJ.job,'b'); closeM();
      take('/api/export/plans').reply(plans()); await tick(); assert.ok(!DZ.nine);
    },
    async pano_close_before_job_id() {
      P = project(); render(); const open = panoOpen('hdr');
      take('/api/hdr/suggest').reply({runs:[]}); await open;
      const start = panoGo([1,2,3],'hdr'); closeM();
      take('/api/hdr').reply({job:'hdr'}); await start; await tick();
      assert.ok(has('/api/import/status?job=hdr') || has('/api/job/cancel'),
        '合成任务已启动，却没有转入后台跟踪或取消');
    },
    async pano_close_result_refreshes_grid() {
      P = project(); render(); const open = panoOpen();
      take('/api/pano/suggest').reply({runs:[]}); await open;
      const start = panoGo([1,2,3]); take('/api/pano').reply({job:'p'}); await start;
      status('p').reply({status:'done',project:'A',shot:4,n:3,used:3,width:800,height:400});
      await tick(); assert.match(notice(),/已经加进/);
      key('Escape'); await tick();
      if (has('/api/project?id=A')) {fresh().reply(project('A',4)); await tick();}
      XP = plans(); await goPage('export'); xGo();
      assert.equal(take('/api/export').body.ids.join(),'1,2,3,4');
    },
    async pano_start_error_retry() {
      P = project(); render(); const open = panoOpen('stack');
      take('/api/stack/suggest').reply({runs:[]}); await open;
      const start = panoGo([1,2],'stack'); take('/api/stack').offline(); await start;
      assert.ok($('#panoMsg').textContent && !$('#panoMsg').dataset.busy);
      const retry = panoGo([1,2],'stack'); take('/api/stack').reply({job:'st'}); await retry;
      status('st').reply({status:'cancelled'}); await tick(); assert.ok(!dialog);
    },
    async ai_prompt_on_next_photo() {
      await edit();
      const raw = {raw:true,supported:true,model:true,done:false};
      take('/api/aidn?id=1').reply(raw); await tick();
      aiClick(); const pending = take('/api/aidn?id=1');
      await lookOpen(2); take('/api/aidn?id=2').reply(raw);
      pending.reply(raw); await tick();
      if (dialog && $('#mb').innerHTML.includes('aiRun()')) {
        aiRun(); assert.equal(take('/api/aidn/run').body.id,1,'第一张的降噪确认框启动了第二张的任务');
      }
    },
    async ai_cancel_request_failed() {
      await edit(); showM(aiBody({model:true}));
      aiRun(); take('/api/aidn/run').reply({job:'ai'}); await tick();
      const b = $('#mb .aip button'); aiCancel(b); take('/api/job/cancel').offline(); await tick();
      await advance(400); status('ai').reply({status:'running',done:2,total:10,cancelling:false}); await tick();
      assert.ok(!b.disabled || !AILOCK, '取消未送达但取消键仍禁用，窗口仍锁定');
    },
    async ai_failure_releases_dialog() {
      await edit(); showM(aiBody({model:true}));
      const start = aiRun(); take('/api/aidn/run').reply({job:'ai'}); await tick();
      assert.ok(AILOCK); await advance(400); status('ai').reply({error:'计算失败'},500); await start;
      assert.ok(!dialog && !AILOCK && !E.t.ai_denoise); assert.match(notice(),/计算失败/);
    },
    async ai_status_offline_then_reopen() {
      await edit(); take('/api/aidn?id=1').offline(); await tick();
      await lookOpen(2); await lookOpen(1);
      assert.ok(has('/api/aidn?id=1') || aiRow().includes('aiClick'),
        '临时失败被缓存，回到这张也不再检查 AI 降噪是否可用');
    },
    async migration_cancel_after_learning() {
      migOpen(); dzSet('mgC','/cards'); dzSet('mgF','/finals'); $('#mgB').checked = true;
      const start = migGo(); await migGo();
      const r = take('/api/migrate'); assert.ok(!has('/api/migrate'));
      assert.deepEqual([r.body.cards,r.body.finals,r.body.color],['/cards','/finals',true]);
      r.reply({job:'m'}); await start;
      status('m').reply({status:'cancelled',head:'选片已学好'}); await tick();
      assert.match(notice(),/选片已学好/); assert.match(notice(),/本色/);
    },
    async migration_background_error() {
      migOpen(); dzSet('mgC','/cards'); dzSet('mgF','/finals');
      const start = migGo(); closeM(); askExp(); const before = $('#mb').innerHTML;
      take('/api/migrate').reply({job:'m'}); await tick();
      status('m').reply({status:'error',error:'读取失败'}); await start;
      assert.match($('#toast').textContent,/读取失败/); assert.ok($('#mb').innerHTML === before);
    },
    async profile_switch_close_x() {
      HOME = {profile:'甲',experience:'expert',projects:[{id:'A',name:'甲的项目',created:'2026-01-01',thumbs:[1],n:1,picks:1,selected:1}]};
      renderHome(); await openProfile();
      const change = profAct('switch',{name:'乙'});
      take('/api/profile/switch').reply(profile('乙')); await change;
      take('/api/profile').reply(profile('乙')); await tick();
      assert.ok($('#mb').innerHTML.includes('切换用户：甲'));
      key('Escape'); await tick();
      if (has('/api/projects')) {
        take('/api/projects').reply({profile:'乙',experience:'expert',projects:[]}); await tick();
      }
      assert.ok(!$('#rolls').innerHTML.includes('甲的项目') && HOME.profile === '乙',
        '已切换到乙，按 Esc 回首页仍能打开甲的项目');
    },
    async share_code_out_of_order() {
      await openProfile();
      window.STY = [...styles,{name:'暖'},{name:'冷'}];
      const shown = profOpen(); await tick(); take('/api/profile').reply(profile('甲')); await shown;
      $('#pfS').value = '暖'; const a = profCode();
      $('#pfS').value = '冷'; const b = profCode();
      const old = take('/api/style/code'); take('/api/style/code').reply({code:'PA1-cold'}); await b;
      old.reply({code:'PA1-warm'}); await a;
      assert.equal($('#pfC').textContent,'PA1-cold');
    },
    async import_style_conflict() {
      await openProfile(); $('#pfI').value = ' PA1-test ';
      const start = profImport(); const r = take('/api/style/import_code');
      assert.equal(r.body.code,'PA1-test'); r.reply({conflict:'暖',can_overwrite:true,suggest:'暖（1）'});
      await start; $('#icN').value = '暖（2）'; impClashGo('暖');
      const again = take('/api/style/import_code');
      assert.equal(again.body.name,'暖（2）'); assert.ok(!again.body.overwrite);
      assert.equal(again.body.code,'PA1-test');
    },
    async failed_style_import_keeps_export_selection() {
      await exporting(); xTick({},2); X.base = '/out2';
      const homePage = goHome(); take('/api/projects').reply({experience:'expert',projects:[],profile:'甲'}); await homePage;
      await openProfile(); $('#pfI').value = 'PA1-bad';
      const start = profImport(); take('/api/style/import_code').reply({error:'分享码无效'},400); await tick();
      if (has('/api/styles')) {take('/api/styles').reply(styles); await tick();}
      if (has('/api/profile')) take('/api/profile').reply(profile('甲'));
      await start;
      assert.equal(X.base,'/out2'); assert.equal(xIds().join(),'1,3');
    },
    async recommend_refresh_failed() {
      const {apply,r} = await recommend();
      r.reply({ok:true,before:{1:null,2:null},logged:[1,2],n:2}); await tick();
      fresh().offline(); await apply;
      if (notice().includes('已用在 2 张')) {
        closeM(); setT('contrast',.1);
        const b = await saved(() => edSave(true));
        assert.equal(b.style,'暖','显示已应用，再动滑块却把本色存回去');
      } else assert.ok(notice());
    },
    async recommend_undo() {
      const {apply,r} = await recommend();
      r.reply({ok:true,before:{1:null,2:null},logged:[1,2],n:2}); await tick();
      fresh().reply(fullProject(1,{}, {style:'暖',strength:.8})); await apply;
      assert.equal(E.style,'暖');
      const undo = recUndo(); const restore = take('/api/recommend/restore');
      assert.equal(restore.body.applied.join(),'暖,0.8'); assert.equal(restore.body.version,'v1');
      restore.reply({ok:true,kept:1}); await tick(); fresh().reply(project()); await undo;
      assert.equal(E.style,'本色'); assert.match(notice(),/保留了新的调整/);
    },
    async own_save_reload_error() {
      await edit(); setT('exposure',.2); ownOpen(); $('#ownN').value = '日落';
      const start = ownSave(); take('/api/style/save').reply({name:'日落'}); await tick();
      take('/api/styles').offline(); await start; closeM();
      assert.doesNotThrow(() => undo(),'刷新风格列表失败后撤销不应抛错');
    },
    async own_save_double_click() {
      await edit(); setT('exposure',.2); ownOpen(); $('#ownN').value = '日落';
      const button = document.createElement('button');
      const run = Function('event',$('#mb').innerHTML.match(/onclick="(ownSave\(\))"/)[1]);
      run.call(button,{currentTarget:button});
      if (!button.disabled && $('#mb').innerHTML.includes('ownSave()')) run.call(button,{currentTarget:button});
      assert.equal(requests.filter(r => r.url === '/api/style/save').length,1);
    },
    async own_save_normal() {
      await cropAndSave(); setT('temp',.2); ownOpen(); $('#ownN').value = '日落';
      const start = ownSave(); const req = take('/api/style/save');
      assert.equal(req.body.tweak.temp,.2); assert.ok(!req.body.crop);
      req.reply({name:'日落'}); await tick();
      take('/api/styles').reply([...styles,{name:'日落',mine:true}]); await start;
      const b = await saved(() => edSave(true));
      assert.equal(b.style,'日落'); assert.equal(Object.keys(b.tweak).length,0); assert.ok(b.crop);
      undo(); assert.equal(E.t.temp,.2);
    },
    async paste_empty_crop_then_ratio() {
      await edit(); setT('exposure',.2);
      document.querySelectorAll = q => q === '[data-clip]' ? ['crop','light'].map(clip=>({dataset:{clip},checked:true})) : [];
      clipOpen(); clipCopy(); await saved(() => lookOpen(2));
      Object.assign(Z,{W:900,H:600}); key('r'); setRatio('1:1');
      key('V',{ctrlKey:true,shiftKey:true});
      if (E.tool === 'crop') assert.doesNotThrow(() => setRatio('4:5'));
    },
    async language_during_crop() {
      await edit(); setT('contrast',.2); key('r'); setRatio('1:1'); setAngle(3);
      const box = JSON.stringify(E.crop), timer = E.sv;
      await switchLanguage();
      assert.equal(E.tool,'crop'); assert.equal(JSON.stringify(E.crop),box); assert.equal(timer,E.sv);
      assert.match($('#panel').innerHTML,/Straighten/);
      assert.equal((await saved(() => runTimer(timer))).crop,null);
      key('Enter'); assert.equal(JSON.stringify((await saved(() => edSave(true))).crop),box);
    },
    async language_during_brush() {
      await edit(); key('m'); maskNew('brush');
      pointer('pointerdown',20,20); pointer('pointermove',60,70);
      await switchLanguage();
      pointer('pointermove',90,105); pointer('pointerup',90,105);
      const b = await saved(() => edSave(false));
      const strokes = b.masks[0].parts[0].strokes;
      assert.equal(strokes.length,1); assert.equal(strokes[0].p.length,6);
      undo(); assert.equal(curP().strokes.length,0);
    },
    async language_keeps_hue_and_input() {
      await edit(); setT('grade.mid.0',120);
      const change = $('#panel').innerHTML.match(/id="ltw"[^>]*oninput="([^"]+)"/)[1];
      Function(change).call({value:'再暖一点'}); await switchLanguage();
      assert.ok($('#panel').innerHTML.includes('value="再暖一点"'));
      setT('grade.mid.1',.15); assert.equal(E.t.grade.mid[0],120);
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
