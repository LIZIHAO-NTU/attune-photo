// 发布版页面回归。按 retest4 的方式在独立上下文中执行真实脚本。
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const assert = require('node:assert/strict');
const read = file => fs.readFileSync(path.join(__dirname, '../attune', file), 'utf8');
const html = read('web/index.html');
const files = [...html.matchAll(/<script src="\/web\/(\w+\.js)"/g)].map(m => m[1]);
const sources = files.map(f => read('web/' + f));
const en = JSON.parse(read('web/i18n/en.json'));

function page(platform = 'Win32') {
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
        getContext: () => ({drawImage(){}, getImageData(){return {data:[0,0,0,255]};}, fillRect(){}, closePath(){}, fill(){}, beginPath() {}, moveTo() {}, lineTo() {}, stroke() {}}),
        setAttribute(k, v) {this[k] = v;}, removeAttribute(k) {delete this[k];},
        get childNodes() {return [this.innerHTML];}, replaceChildren(...c) {this.innerHTML = c.join('');},
        remove() {}, appendChild(c) {this.children.push(c);},
        addEventListener(k, fn) {listeners[k] = fn;}, listeners,
        querySelector: el, querySelectorAll(q) {return q === 'button' ? this.children.filter(c => c.tagName === 'BUTTON') : [];},
      });
    }
    return nodes.get(key);
  }
  const doc = {body: el('body'), documentElement: el('html'), querySelector: el, getElementById:id=>el("#"+id), querySelectorAll: () => [],
    createElement(tag) {return Object.assign(el(tag + nodes.size), {tagName: tag.toUpperCase()});},
    addEventListener(k, f, capture) {(events[k] ??= [])[capture ? 'unshift' : 'push'](f);}, removeEventListener() {}};
  const ctx = vm.createContext({
    en, navigator: {language: 'zh-CN', platform}, assert, requests, timers, images, events, win, document: doc, innerWidth: 1200, innerHeight: 800,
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
      settings: {experience: 'expert', experimental: false}, edited: [], edits: {}, active_version: 'v1',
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
  function imageLoaded(width,height) {
    const im=images.find(i=>i.src?.startsWith('/look/') && !i.loaded);
    assert.ok(im,'没有预览请求');
    Object.assign(im,{naturalWidth:width,naturalHeight:height,loaded:true});
    im.onload();
  }
  function ratio(name) {
    const b=[...cropPanel().matchAll(/onclick="([^"]+)">([^<]+)<\/button>/g)].find(m=>m[2]===name);
    assert.ok(b,name); Function(b[1])();
  }
  function checkShape(c,r) {
    const actual=c.w*Z.W/(c.h*Z.H);
    assert.ok(Math.abs(actual-r)<.003,'实际宽高比 '+actual+'，预期 '+r);
  }
  function menu(open,id) {
    const c=$('#menu-target'); c.dataset.k=String(id-1); c.closest=()=>c;
    open({currentTarget:c,preventDefault(){},stopPropagation(){}},id);
    const buttons=document.body.children.at(-1).children;
    return label=>{
      const b=buttons.find(b=>b.textContent===label);
      assert.ok(b && !b.disabled,'菜单缺少 '+label);
      b.onclick();
    };
  }
  async function removeAndUndo(id) {
    const old=project(), p=project();
    p.items=p.items.filter(i=>i.id!==id); p.selected=p.selected.filter(i=>i!==id);
    menu(cardMenu,id)('从项目里删除…'); $('#aO').onclick();
    const r=take('/api/shot/remove'); assert.equal(r.body.id,id);
    r.reply({ok:true}); await tick(); fresh().reply(p); await tick();
    assert.ok(!P.selected.includes(id));
    const undoButton=$('#toast').children.at(-1);
    assert.equal(undoButton.textContent,'撤销'); undoButton.onclick();
    const back=take('/api/shot/restore'); assert.equal(back.body.id,id);
    back.reply({ok:true}); await tick(); fresh().reply(old); await tick();
    assert.ok(P.selected.includes(id));
  }
  const language=l=>({language:l,languages:{zh:'中文',en:'English'},messages:l==='en'?en:{}});
  const profile=(slot='默认')=>({channel:'release',version:'1.0.0',github:'o/r',settings:{learning:true},slots:['默认','Film'],active_slot:slot,styles:[]});
  async function settings() {
    window.STY=styles; applyLanguage(language('zh'));
    const show=profOpen(); await tick(); take('/api/profile').reply(profile()); await show;
    take('/api/cache').reply({thumbs:1,ai:0}); await tick();
    const pc=$('.pcon'), sections=['gen','learn','style'].map((cat,i)=>({offsetTop:i*420,dataset:{cat}}));
    Object.assign(pc,{clientHeight:500,scrollHeight:1240,scrollTop:0,
      querySelector:q=>sections.find(s=>q.includes('"'+s.dataset.cat+'"')),querySelectorAll:()=>sections,
      scrollTo({top}){this.scrollTop=Math.min(top,this.scrollHeight-this.clientHeight);setSpy(this);}});
    return pc;
  }
  async function profileRefresh(slot) {
    await tick(); if (has('/api/styles')) {take('/api/styles').reply(styles); await tick();}
    take('/api/profile').reply(profile(slot)); await tick();
    take('/api/cache').reply({thumbs:1,ai:0}); await tick();
  }
  return {
    async crop_untrained_straighten_keeps_portrait() {
      await edit(); key('r'); ratio('竖'); ratio('5:4'); checkShape(E.crop,.8);
      const ai=cropAI();
      take('/api/crop/suggest?id=1&aspect=0.8').reply({learned:false,angle:2,crops:[],describe:[],aspect:1.5});
      await ai; assert.equal(E.crop.angle,2);
      key('Enter'); const b=await saved(()=>edSave(true));
      checkShape(b.crop,.8);
    },
    async reopen_vertical_crop_drag_edge() {
      await edit(); imageLoaded(900,600); key('r'); imageLoaded(900,600);
      ratio('竖'); ratio('5:4'); key('Enter'); imageLoaded(480,600);
      const b=await saved(()=>edSave(true)); await lookOpen(2); imageLoaded(900,600);
      await lookOpen(1); imageLoaded(480,600);
      key('r'); imageLoaded(900,600); checkShape(b.crop,.8);
      cropMove('e',E.crop,-.02,0); key('Enter');
      const next=await saved(()=>edSave(true)); checkShape(next.crop,.8);
    },
    async crop_while_next_preview_loading() {
      await edit(); imageLoaded(900,600);
      await lookOpen(2); key('r'); ratio('1:1');
      imageLoaded(600,900); imageLoaded(600,900);
      key('Enter'); const b=await saved(()=>edSave(true));
      assert.equal(b.shot,2); assert.ok(b.crop.h>0,'保存的框为 '+JSON.stringify(b.crop));
      checkShape(b.crop,1);
    },
    async mac_command_keys() {
      await edit();
      assert.equal(t('撤销（Ctrl+Z）'),'撤销（⌘+Z）'); assert.equal(t('历史记录（Ctrl+H）'),'历史记录（⌘+Y）');
      LANG='en'; messages=en; const help=HELP.editkeys(); assert.doesNotMatch(help,/Ctrl/); assert.match(help,/⌘\+Shift\+Z\|?<|⌘\+Shift\+Z/);
      setT('exposure',.3); commit(); assert.equal(E.hist.length,2);
      key('z',{metaKey:true}); assert.equal(E.t.exposure||0,0);
      key('y',{metaKey:true}); assert.equal(E.t.exposure||0,0,'⌘Y 是历史记录，不是重做');
      closeM(); key('z',{metaKey:true,shiftKey:true}); assert.equal(E.t.exposure,.3);
      key('z',{ctrlKey:true}); assert.equal(E.t.exposure||0,0,'Control 也能用');
      // 窗口转来的键：在打字时按文字处理，不动照片
      const sent=[],ran=[]; document.execCommand=c=>ran.push(c); globalThis.KeyboardEvent=class {constructor(type,o){Object.assign(this,o)}};
      document.activeElement={matches:()=>true,dispatchEvent:e=>sent.push(e)};
      attuneCmd('z',false); attuneCmd('z',true); attuneCmd('a',false); assert.equal(ran.join(),'undo,redo,selectAll'); assert.equal(sent.length,0);
      document.activeElement.matches=()=>false; attuneCmd('a',false);
      assert.ok(sent[0].metaKey && sent[0].key==='a' && !sent[0].shiftKey);
    },
    async crop_reset_then_drag() {
      await edit(); key('r'); ratio('1:1'); ratio('重置裁剪');
      assert.ok(E.crop.w===1 && E.crop.h===1);
      const advertised=ratioPx();
      cropMove('e',E.crop,-.01,0);
      assert.ok(E.crop.w<1,'重置后向内拖右边框 1%，宽度仍是 '+E.crop.w+'，比例控件仍为 '+advertised);
      assert.ok(advertised===0 || Math.abs(advertised-1.5)<.001);
    },
    async portrait_perspective_and_turn() {
      await edit(); imageLoaded(600,900); key('r'); imageLoaded(600,900);
      assert.equal(vert(),true); ratio('4:3'); checkShape(E.crop,.75);
      setAngle(7); setPersp({pv:22,ph:-10});
      assert.ok(cvalid(E.crop)); checkShape(E.crop,.75);
      ratio('横'); assert.ok(cvalid(E.crop)); checkShape(E.crop,4/3);
      ratio('原比例'); checkShape(E.crop,1.5);
      ratio('竖'); checkShape(E.crop,2/3);
      key('Enter'); const b=await saved(()=>edSave(false));
      assert.deepEqual([b.crop.pv,b.crop.ph,b.crop.angle],[22,-10,7]); checkShape(b.crop,2/3);
    },
    async portrait_after_rotate_change_ratio() {
      await edit(); imageLoaded(900,600); key('r'); imageLoaded(900,600);
      const turn=rotate(1); await tick();
      take('/api/rotate').reply({ok:true,project:project()}); await turn;
      imageLoaded(600,900); imageLoaded(600,900);
      assert.equal(E.tool,'crop'); ratio('16:9'); checkShape(E.crop,9/16);
      ratio('横'); checkShape(E.crop,16/9); ratio('1:1'); assert.ok(!canTurn());
      ratio('自由'); assert.ok(!canTurn()); ratio('3:2'); checkShape(E.crop,1.5);
    },
    async portrait_suggestion_after_learning() {
      await edit(); imageLoaded(600,900); key('r'); imageLoaded(600,900);
      ratio('横'); ratio('3:2'); const ai=cropAI();
      const c={x:.05,y:.3,w:.9,h:.4,angle:0};
      take('/api/crop/suggest?id=1&aspect=1.5').reply({learned:true,crops:[c],describe:[],angle:0});
      await ai; key('Enter'); const b=await saved(()=>edSave(true)); assert.deepEqual(b.crop,c);
    },
    async filtered_remove_restore_selection() {
      P=project(); setF('sel'); await removeAndUndo(2);
      assert.equal(filter,'sel'); assert.equal(P.items.map(i=>i.id).join(),'1,2,3');
      assert.ok($('#app').innerHTML.includes('data-id="2"')); assert.equal(P.selected.join(),'1,2,3');
      XP=plans(); await goPage('export'); xGo(); assert.equal(take('/api/export').body.ids.join(),'1,2,3');
    },
    async remove_while_other_photo_excluded() {
      await exporting(); menu(xMenu,3)('不导出这张');
      await goPage('cull'); await removeAndUndo(2); await goPage('export');
      xGo(); assert.equal(take('/api/export').body.ids.join(),'1,2');
    },
    async two_exports_change_folder_and_page() {
      await exporting(); menu(xMenu,2)('不导出这张'); xAsk();
      const pick=dzPick('x'); take('/api/pickdir').reply({path:'/first'}); await pick;
      assert.match($('#xdest').innerHTML,/\/first\/A/); closeM();
      const start=xGo(); xGo(); const first=take('/api/export');
      assert.deepEqual([first.body.folder,first.body.ids.join()],['/first/A','1,3']);
      assert.ok(!has('/api/export')); first.reply({job:'j1'}); await start;
      await goPage('cull'); status('j1').reply({status:'running',done:1,total:2}); await tick();
      await goPage('export'); assert.match(xRun(),/1 \/ 2/); await xGo(); assert.ok(!has('/api/export'));
      runTimer([...timers].find(([,ms])=>ms===700)[0]);
      status('j1').reply({status:'done',done:2,folder:'/first/A'}); await tick();
      assert.match(xRun(),/再导出一次/);
      xAll(false); menu(xMenu,2)('导出这张'); assert.match(xRun(),/xAsk/);
      xAsk(); dzTake('x',['/second'],[true]); closeM(); xGo();
      const second=take('/api/export').body;
      assert.deepEqual([second.ids.join(),second.folder,P.selected.join()],['2','/second/A','1,2,3']);
    },
    async export_plan_menu_and_image_menu() {
      await exporting(); XP.saved=[{name:'印刷',plan:{...xPlan(),size:4000}}]; xSide();
      const action=$('#xside').innerHTML.match(/id="xplan"[^>]*onchange="([^"]+)"/)[1];
      Function(action).call({value:'印刷'}); assert.equal(X.size,4000);
      menu(xPlanMenu)('删除这个方案'); $('#aO').onclick();
      const r=take('/api/export/plans'); assert.deepEqual(r.body,{action:'delete',name:'印刷'});
      r.reply({saved:[]}); await tick(); assert.equal(X.plan,'');
      window.STY=styles; menu(xMenu,3)('打开「修图」'); await tick(); assert.equal(E.id,3);
    },
    async settings_scroll_theme_slot_and_import() {
      const pc=await settings();
      assert.ok(!$('#mb').innerHTML.includes('setExperimental('));
      assert.equal(document.activeElement,$('.pcat .on'));
      setCat('style'); assert.equal(SETCAT,'style'); assert.equal(SETTOP,740);
      const unhold=$('#mb').innerHTML.match(/onwheel="([^"]+)"/)[1]; Function(unhold)();
      pc.scrollTop=380; setSpy(pc); assert.equal(SETCAT,'learn');
      setTheme('dark'); assert.equal(curTheme(),'dark'); assert.equal(pc.scrollTop,380);
      const change=profAct('use_slot',{name:'Film'});
      take('/api/profile/use_slot').reply({ok:true}); await change; pc.scrollTop=0;
      await profileRefresh('Film'); assert.equal(SLOTS.on,'Film'); assert.equal(pc.scrollTop,380);
      setCat('style'); $('#pfI').value='PA1-EXAMPLE'; const imported=profImport();
      take('/api/style/import_code').reply({name:'Warm'}); await imported; pc.scrollTop=0;
      await profileRefresh('Film'); assert.ok($('#mb').innerHTML.includes('Warm'));
      assert.equal(pc.scrollTop,740); assert.equal(SETCAT,'style');
    },
    async settings_language_and_slot_menu() {
      await settings(); setCat('gen'); const el=$('#language'); el.value='en';
      const change=setLang(el); take('/api/language').reply(language('en'));
      await change; take('/api/projects').reply({projects:[],experience:'expert'});
      await profileRefresh(); assert.equal(LANG,'en'); assert.ok(dialog);
      assert.equal(document.activeElement,$('.pcat .on'));
      assert.doesNotMatch($('#mb').innerHTML.replaceAll('中文','').replace(/ on\w+="[^"]*"/g,''),/[\u4e00-\u9fff]|undefined|\{\w+\}/);
      menu(e=>ctxMenu(e,slotMenu('Film')))(t("重命名"));
      assert.match($('#mb').innerHTML,/id="aT"[^>]*value="Film"/); key('Escape'); assert.ok(dialog);
    },
    async closed_heal_existing_marks_and_switch() {
      await edit(); key('q'); assert.equal(E.tool,'tone'); assert.ok($('#r_more').hidden);
      clipOpen(); assert.ok(!$('#mb').innerHTML.includes('data-clip="heal"')); closeM();
      P.edits[2]={style:'本色',strength:1,tweak:{},heal:[{id:'spot',r:.01,p:[.3,.5]}]};
      await lookOpen(2); assert.ok(!$('#r_more').hidden);
      menu(e=>ctxMenu(e,moreTools()))('去污点（Q）'); assert.equal(E.tool,'heal');
      key('q'); assert.equal(E.tool,'tone'); key('q'); assert.equal(E.tool,'heal');
      await lookOpen(3); assert.equal(E.tool,'tone'); assert.ok($('#r_more').hidden);
    },
    async heal_copy_paste_and_sync() {
      await edit(); const toggle=setExperimental(true); take('/api/settings').reply({experimental:true}); await toggle;
      key('q'); assert.equal(E.tool,'heal'); pointer('pointerdown',450,300); pointer('pointerup',450,300);
      const save=await saved(()=>lookOpen(2)); assert.equal(E.tool,'heal'); assert.equal(save.heal.length,1);
      await lookOpen(1); key('q'); assert.equal(E.tool,'tone'); clipOpen();
      assert.match($('#mb').innerHTML,/data-clip="heal"/);
      document.querySelectorAll=q=>q==='[data-clip]'?[{dataset:{clip:'heal'},checked:true}]:[];
      clipCopy(); menu(fsMenu,2)('粘贴调整'); await tick();
      assert.equal(E.id,2); assert.deepEqual(E.d[0].p,[.5,.5]); undo(); assert.equal(E.d.length,0); redo();
      menu(fsMenu,3)('勾选，准备同步'); $('#lhl').checked=true;
      const start=lookSync(); const r=take(saveUrl); assert.equal(r.body.shot,2); assert.equal(r.body.heal.length,1);
      r.reply({ok:true}); await tick(); const sync=take('/api/sync');
      assert.ok(sync.body.heal); assert.deepEqual(sync.body.targets,[3]); sync.reply({job:'s'}); await start;
    },
    async rapid_strip_switch_saves_and_resets_history() {
      await edit(); slIn('exposure',{value:'.55',max:5},.05,1);
      fsClick({},2); fsClick({},3);
      const a=take(saveUrl); assert.equal(a.body.shot,1); a.reply({ok:true}); await tick();
      if (has(saveUrl)) {
        const b=take(saveUrl); assert.equal(b.body.shot,1); b.reply({ok:true}); await tick();
      }
      assert.equal(E.id,3); assert.equal(P.edits[1].tweak.exposure,.55);
      undo(); assert.deepEqual(E.t,{}); assert.equal(E.hist.length,1);
      await lookOpen(1); assert.equal(E.t.exposure,.55);
    },
    async autosave_then_drag_leave_fail_retry() {
      await edit(); setT('exposure',.35); runTimer(E.sv);
      const auto=take(saveUrl); setT('exposure',.65);
      const move=lookOpen(2); assert.ok(!has(saveUrl)); auto.reply({ok:true}); await tick();
      const later=take(saveUrl); assert.equal(later.body.tweak.exposure,.65);
      later.reply({error:'磁盘空间不足'},500); await move;
      assert.equal(E.id,1); assert.ok(E.dirty && dialog);
      const retry=$('#mb').innerHTML.match(/onclick="([^"]+)">重试保存/)[1];
      Function(retry)(); const r=take(saveUrl); assert.deepEqual(r.body,later.body); r.reply({ok:true}); await tick();
      assert.ok(!E.dirty); assert.equal(P.edits[1].tweak.exposure,.65);
      histOpen(); histGo(1); assert.equal(E.t.exposure,.35); key('y',{ctrlKey:true}); assert.equal(E.t.exposure,.65);
      const b=await saved(()=>lookOpen(2)); assert.equal(b.shot,1); assert.equal(E.id,2);
    },
    async strip_menu_reset_and_undo_correct_target() {
      await edit(); P.edits[2]={style:'本色',strength:1,tweak:{contrast:.3}};
      setT('contrast',.1); menu(fsMenu,2)('重置这张');
      const r=take(saveUrl); assert.equal(r.body.shot,1); r.reply({ok:true}); await tick();
      assert.equal(E.id,2); assert.deepEqual(E.t,{}); undo(); assert.equal(E.t.contrast,.3);
      assert.equal(P.edits[1].tweak.contrast,.1);
    },
    async home_and_style_context_actions() {
      PAGE='home'; HOME={projects:[{id:'A',name:'A',created:'2026-01-01',thumbs:[1,2],n:2,picks:2,selected:2}]};
      renderHome(); menu(rollMenu,'A')('重命名'); assert.match($('#mb').innerHTML,/id="aT"[^>]*value="A"/); closeM();
      menu(rollMenu,'A')('打开'); fresh().reply(project()); await tick(); assert.equal(PAGE,'cull');
      window.STY=[...styles,{name:'Film',mine:true}]; await lookOpen(1);
      menu(styMenu,'Film')('删除这个风格'); assert.match($('#mb').innerHTML,/删除「Film」/);
      const confirm=ownDelGo('Film'); const r=take('/api/style/delete'); assert.equal(r.body.name,'Film');
      r.reply({ok:true}); await tick(); take('/api/styles').reply(styles); await confirm;
      assert.equal(E.style,'本色'); assert.equal(STY.length,1);
    },
    async english_crop_more_and_menus() {
      applyLanguage(language('en')); await edit();
      function english(h) {
        const visible=h.replace(/ (?:on\w+|data-[\w-]+)="[^"]*"/g,'');
        assert.doesNotMatch(visible,/[\u4e00-\u9fff]|\{\w+\}|\[s:|undefined/);
      }
      key('r'); english(cropPanel()); key('Escape'); english(HELP.editkeys());
      assert.ok(!HELP.editkeys().includes('<dt>Q</dt>'));
      P.settings.experimental=true; edPanel(); english(HELP.editkeys());
      assert.ok(HELP.editkeys().includes('<dt>Q</dt>'));
      HOME={projects:[{id:'A',name:'A'}]}; XP=plans(); X.plan='Film';
      for (const [open,id] of [[rollMenu,'A'],[cardMenu,1],[fsMenu,2],[styMenu,'Film'],
        [e=>ctxMenu(e,moreTools())],[e=>ctxMenu(e,slotMenu('Film'))],[xMenu,1],[xPlanMenu]]) {
        menu(open,id);
        const children=document.body.children.at(-1).children;
        for(const b of [...children,...children.flatMap(c=>c.children)]) english(b.textContent+(b.title||''));
      }
      await expPage(); english($('#xside').innerHTML); english($('#xgrid').innerHTML);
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
    try {await page(name.startsWith('mac_') ? 'MacIntel' : undefined)[name]();} catch (e) {problem = e;}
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
