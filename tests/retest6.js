// 0.2.1 前端回归，沿用 retest5 的假页面，每个用例重新加载产品脚本。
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
        getContext: () => ({clearRect(){}, drawImage(){}, getImageData(){return {data:[0,0,0,255]};}, fillRect(){}, closePath(){}, fill(){}, beginPath() {}, moveTo() {}, lineTo() {}, stroke() {}}),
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
    imageLoaded(900,600);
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
  const language=l=>({language:l,languages:{zh:'中文',en:'English'},messages:l==='en'?en:{}});
  async function failPreview(message='找不到原片') {
    const im=images.find(i=>i.src?.startsWith('/look/')&&!i.loaded);
    assert.ok(im); im.loaded=true;
    const failure=im.onerror();
    take(im.src).reply({missing:true,error:message},404); await failure;
  }
  function drain(w,h) {
    for(let i=0;i<8 && images.some(im=>im.src?.startsWith('/look/')&&!im.loaded);i++) imageLoaded(w,h);
  }
  function click(label) {
    const btn=[...$('#panel').innerHTML.matchAll(/<button([^>]+)>([^<]+)<\/button>/g)].find(b=>b[2]===label);
    assert.ok(btn,'找不到按钮 '+label);
    if (!btn[1].includes('disabled')) Function(btn[1].match(/onclick="([^"]+)"/)[1])();
  }
  // 用选片页实际生成的卡片顺序分派键盘操作，筛选后重新读取。
  function cardList() {
    document.querySelectorAll=q=>q!=='.card'?[]:[...$('#app').innerHTML.matchAll(/class="card [^"]*" data-k="(\d+)" data-id="(\d+)"/g)].map(([,k,id])=>{
      const c=$('#testCard'+id); c.dataset={k,id}; return c;
    });
  }
  // 按渲染出的菜单参数点击，包含用户命名时浏览器会先还原 HTML 实体。
  function inline(html,attr,prefix,index=0) {
    const entries=[...html.matchAll(/ (onclick|oncontextmenu|onchange)="([^"]+)"/g)]
      .filter(m=>m[1]===attr && m[2].startsWith(prefix));
    assert.ok(entries[index],attr+' '+prefix);
    const code=entries[index][2].replaceAll('&quot;','"').replaceAll('&#39;',"'")
      .replaceAll('&lt;','<').replaceAll('&gt;','>').replaceAll('&amp;','&');
    return Function('event',code);
  }
  function bothMenus(html,prefix,index=0) {
    const open=attr=>menu(inline(html,attr,prefix,index),index+1);
    open('oncontextmenu');
    const labels=()=>document.body.children.at(-1).children.map(b=>b.textContent);
    const first=labels(); popClose();
    const choose=open('onclick');
    assert.deepEqual(labels(),first); return choose;
  }
  function confirmExport() {
    inline($('#mb').innerHTML,'onclick','closeM();xGo()')();
    return take('/api/export');
  }
  return {
    async queued_square_then_done() {
      await edit(); await lookOpen(2); key('r'); ratio('1:1');
      assert.match($('#panel').innerHTML,/aria-pressed="true"[^>]*>1:1<\/button>/);
      click('完成'); drain(900,600); await tick();
      if(E.tool==='crop') click('完成');
      setT('contrast',.2);
      const b=await saved(()=>lookOpen(3));
      assert.equal(b.shot,2); assert.ok(b.crop,'1:1 已亮起，点完成后保存的裁剪却为空');
      assert.ok(Math.abs(b.crop.w*900/(b.crop.h*600)-1)<.003);
    },
    async perspective_reopen_small_adjustment() {
      await edit(); key('r'); imageLoaded(900,600);
      ratio('1:1'); setPersp({pv:20});
      const w=E.crop.w;
      cropDrag({button:0,clientX:500,clientY:300,preventDefault(){},stopPropagation(){}},'e');
      for(const move of win.pointermove) move({clientX:500-w*.35*Z.s*Z.W,clientY:300});
      for(const up of win.pointerup) up({});
      assert.ok(E.crop.w < w*.7);
      key('Enter'); const first=await saved(()=>edSave(true));
      imageLoaded(600,600); key('r'); imageLoaded(900,600);
      assert.equal(E.ratio,'1:1');
      assert.ok(cvalid({...first.crop,pv:21}));
      setPersp({pv:21}); key('Enter');
      const second=await saved(()=>edSave(true));
      assert.ok(second.crop.w<=first.crop.w*1.03,
        '竖直从 20 到 21，裁剪宽度从 '+first.crop.w+' 变为 '+second.crop.w);
    },
    async choose_suggestion_after_ratio_change() {
      await edit(); key('r'); imageLoaded(900,600);
      const ask=cropAI();
      take('/api/crop/suggest?id=1').reply({angle:0,learned:true,describe:[],aspect:1.5,crops:[
        {x:.1,y:.1,w:.8,h:.8,angle:0},{x:.2,y:.2,w:.6,h:.6,angle:0}]});
      await ask; ratio('1:1'); checkShape(E.crop,1);
      if (!$('#panel').innerHTML.includes('aiPick(1)')) return;
      click('B');
      const square=/aria-pressed="true"[^>]*>1:1<\/button>/.test($('#panel').innerHTML);
      click('完成'); const b=await saved(()=>edSave(true));
      if(square) checkShape(b.crop,1);
    },
    async rotate_before_crop_preview_then_square() {
      // 从修图页已裁好的预览进入，取整图需要重新渲染。
      const p=project(),crop={x:.1,y:.1,w:.8,h:.8,angle:0};
      p.edits[1]={style:'本色',strength:1,tweak:{},crop};
      p.vedits.v1.edits[1]=p.edits[1]; p.edited=[1];
      P=p; PAGE='cull'; window.STY=styles; await lookOpen(1); imageLoaded(720,480); key('r');
      // 转向时，刚进入裁剪请求的横版预览还没有回来。
      const turn=rotate(1); take('/api/rotate').reply({ok:true,orient:1,project:JSON.parse(JSON.stringify(p))}); await turn;
      assert.equal(E.tool,'crop'); ratio('1:1');
      imageLoaded(900,600); drain(600,900);
      assert.equal(Z.W,600); assert.equal(Z.H,900);
      click('完成'); const b=await saved(()=>edSave(true));
      checkShape(b.crop,1);
    },
    async cull_filter_keeps_keyboard_usable() {
      P=project('A',50); P.selected=[1,2,3]; window.STY=styles;
      cardList(); setF('all');
      for(let i=1;i<50;i++) key('ArrowRight');
      assert.equal(focusIdx,49); setF('sel');
      assert.equal(document.querySelectorAll('.card').length,3);
      key('ArrowLeft'); key('g'); await tick();
      assert.ok(PAGE==='edit' && P.selected.includes(E.id),'切到只有 3 张的已选，按左键后索引仍是 '+focusIdx+'，G 没有打开照片');
    },
    async remove_final_visible_shot_then_rate() {
      P=project(); cardList(); setF('sel');
      menu(cardMenu,3)('从项目里删除…'); $('#aO').onclick();
      take('/api/shot/remove').reply({ok:true}); await tick();
      fresh().reply(project('A',2)); await tick();
      assert.equal(document.querySelectorAll('.card').length,2);
      key('4',{code:'Digit4'});
      assert.ok(has('/api/stars'),'删除最后一张后按 4 打星没有目标');
      assert.equal(take('/api/stars').body.id,2);
    },
    async windows_ctrl_labels_unchanged() {
      assert.equal(navigator.platform,'Win32'); assert.equal(MAC,false);
      for (const [zh,english] of Object.entries(en)) {
        if (zh.includes('Ctrl')) {
          assert.equal(keyNames(zh),zh); assert.equal(keyNames(english),english);
          assert.ok(!english.includes('⌘') && english.includes('Ctrl'),zh);
        }
      }
      await edit();
      for (const lang of ['zh','en']) {
        applyLanguage(language(lang)); edFrame(); edPanel(); edStrip();
        const help=HELP.editkeys(), redo=lang==='en'?'Ctrl+Shift+Z or Ctrl+Y':'Ctrl+Shift+Z 或 Ctrl+Y';
        assert.ok(help.includes(redo)); assert.ok(help.includes('Ctrl+[ / Ctrl+]'));
        for(const k of ['Ctrl+Z','Ctrl+H','Ctrl+A','Ctrl+Shift+C','Ctrl+Shift+V']) assert.ok(help.includes(k));
        const bar=$('#app').innerHTML;
        assert.ok(bar.includes(lang==='zh'?'撤销（Ctrl+Z）':'Undo (Ctrl+Z)'));
        assert.ok(bar.includes(lang==='zh'?'历史记录（Ctrl+H）':'History (Ctrl+H)'));
        assert.match(tonePanel(),/title="Ctrl\+Shift\+C"/);
        assert.match(tonePanel(),/title="Ctrl\+Shift\+V"/);
        assert.doesNotMatch(bar+help+HELP.keys()+cropPanel()+$('#fs').innerHTML,/⌘/);
      }
    },
    async windows_ctrl_history_copy_and_sync() {
      await edit(); const ctrl={ctrlKey:true}, shifted={...ctrl,shiftKey:true};
      window.attuneCmd=()=>assert.fail('Windows 事件不走 Mac 菜单');
      setT('contrast',.35); key('z',ctrl); assert.deepEqual(E.t,{});
      key('y',ctrl); assert.equal(E.t.contrast,.35); assert.ok(!dialog);
      key('z',ctrl); key('Z',shifted); assert.equal(E.t.contrast,.35);
      key('h',ctrl); assert.match($('#mb').innerHTML,/histGo/);
      key('z',ctrl); assert.equal(E.t.contrast,.35); key('Escape');
      key('a',ctrl); assert.equal(syncIds().join(),'2,3');
      fsClick(ctrl,2); assert.equal(syncIds().join(),'3');
      document.querySelectorAll=q=>q==='[data-clip]'?[{dataset:{clip:'light'},checked:true}]:[];
      key('C',shifted); assert.match($('#mb').innerHTML,/Ctrl\+Shift\+V/); clipCopy();
      await saved(()=>lookOpen(2)); key('V',shifted); assert.equal(E.t.contrast,.35);
      key('z',ctrl); assert.deepEqual(E.t,{}); assert.equal(P.edits[1].tweak.contrast,.35);
    },
    async windows_ctrl_brackets_and_typing() {
      await edit();
      const input={tagName:'INPUT',type:'text',matches:()=>false,closest:q=>q.includes('input')?input:null};
      setT('exposure',.25);
      for (const k of ['z','y','a','h','[',']','V','C']) {
        key(k,{target:input,ctrlKey:true,shiftKey:k==='V'||k==='C'});
      }
      assert.equal(E.t.exposure,.25); assert.ok(!dialog && !MS.size && !has('/api/rotate') && !has(saveUrl));
      await saved(()=>edSave(true));
      for(const [k,q] of [['[',-1],[']',1]]) {
        assert.ok(key(k,{ctrlKey:true}).defaultPrevented);
        const r=take('/api/rotate'); assert.deepEqual(r.body,{id:1,q,project:'A'});
        r.reply({ok:true,project:JSON.parse(JSON.stringify(P))}); await tick();
      }
      key('h',{ctrlKey:true}); key(']',{ctrlKey:true}); assert.ok(!has('/api/rotate'));
    },
    async windows_delete_reset_not_backspace() {
      await edit(); setT('contrast',.35);
      const target={tagName:'INPUT',type:'range',matches:s=>s==='input[type="range"][ondblclick]',
        closest:()=>null,dispatchEvent:e=>{if(e.type==='dblclick')setT('contrast',0);}};
      globalThis.MouseEvent=class {constructor(type){this.type=type;}};
      key('Backspace',{target}); assert.equal(E.t.contrast,.35);
      key('Delete',{target}); assert.equal(E.t.contrast,undefined);
    },
    async relink_after_switch_keeps_pending_edit() {
      P=project(); window.STY=styles; PAGE='cull'; await lookOpen(1);
      await failPreview(); assert.match($('#edmiss').innerHTML,/relink\(\)/);
      const locating=relink(); const linked=take('/api/relink');
      await lookOpen(2); imageLoaded(900,600); setT('exposure',.55);
      const timer=E.sv;
      linked.reply({fixed:1,still:0}); await tick();
      if (has('/api/project?id=A')) fresh().reply(project());
      await tick(); if (timers.has(timer)) runTimer(timer); await tick();
      const sent=requests.find(r=>r.url===saveUrl && r.body.shot===2);
      if (sent) sent.reply({ok:true}); await locating; await tick();
      assert.ok(sent?.body.tweak.exposure===.55 || E.id===2 && E.t.exposure===.55,
        '找回第 1 张后跳回旧照片，第 2 张曝光消失且未发保存请求');
    },
    async crop_failure_keeps_previous_frame_and_allows_retry() {
      await edit(); key('r'); imageLoaded(900,600); ratio('竖'); ratio('5:4');
      click('完成'); const b=await saved(()=>edSave(false)); imageLoaded(480,600);
      key('r'); ratio('1:1'); await failPreview();
      assert.ok(!E.cz && !LD.busy); assert.equal($('#cbox').style.display,'none');
      assert.match($('#edmiss').innerHTML,/找不到原片/);
      key('Escape'); assert.deepEqual(E.crop,b.crop);
      imageLoaded(480,600); key('r'); imageLoaded(900,600);
      assert.equal(E.ratio,'4:5'); assert.deepEqual(E.crop,b.crop);
      assert.equal($('#eimg').style.visibility,'');
    },
    async failed_image_on_old_photo_never_blanks_new_one() {
      await edit(); await lookOpen(2);
      const im=images.find(i=>!i.loaded && i.src?.startsWith('/look/2?'));
      im.loaded=true; const error=im.onerror(); const old=take(im.src);
      await lookOpen(3); key('r'); ratio('16:9'); drain(600,900);
      old.reply({error:'原片不存在',missing:true},404); await error;
      assert.equal(E.id,3); assert.ok(E.cz); checkShape(E.crop,9/16);
      assert.match($('#eimg').src,/^\/look\/3\?/); assert.equal($('#eimg').style.visibility,'');
    },
    async queued_ratio_last_click_and_reset() {
      await edit(); await lookOpen(2); key('r');
      ratio('1:1'); ratio('5:4'); ratio('16:9'); drain(600,900);
      assert.ok(E.cz); checkShape(E.crop,9/16);
      key('Escape'); drain(600,900); await lookOpen(3);
      key('r'); ratio('1:1'); click('重置裁剪'); drain(900,600);
      assert.equal(E.ratio,'orig'); assert.equal(E.rq,''); checkShape(E.crop,1.5);
      click('完成'); assert.equal(E.crop,null);
    },
    async free_crop_reopen_and_rotate() {
      await edit(); key('r'); imageLoaded(900,600); ratio('自由');
      cropMove('se',E.crop,-.23,-.12); click('完成');
      const b=await saved(()=>edSave(true)); drain(693,528);
      key('r'); imageLoaded(900,600); assert.equal(E.ratio,'free');
      const turn=rotate(1);
      const p=project(),turned={x:.12,y:0,w:.88,h:.77,angle:0};
      p.edits[1]={style:b.style,strength:b.strength,tweak:b.tweak,crop:turned};
      p.vedits.v1.edits[1]=p.edits[1]; p.edited=[1];
      take('/api/rotate').reply({ok:true,orient:1,project:p}); await turn;
      imageLoaded(528,693); imageLoaded(600,900);
      assert.equal(E.tool,'crop'); assert.equal(E.ratio,'free'); assert.deepEqual(E.crop,turned);
      setAngle(4); key('Escape'); assert.deepEqual(E.crop,turned);
    },
    async ai_reply_after_full_reset_or_new_photo() {
      await edit(); key('r'); imageLoaded(900,600);
      const req=cropAI(); const late=take('/api/crop/suggest?id=1');
      click('重置裁剪'); late.reply({learned:false,angle:5}); await req;
      assert.equal(E.crop.angle,0); assert.equal(E.ai,null);
      const next=cropAI(), old=take('/api/crop/suggest?id=1');
      await lookOpen(2); key('r'); ratio('1:1'); drain(600,900);
      old.reply({learned:true,crops:[{x:.1,y:.1,w:.8,h:.8,angle:3}],describe:[]}); await next;
      assert.equal(E.id,2); assert.equal(E.crop.angle,0); checkShape(E.crop,1);
    },
    async crop_queued_after_saved_portrait() {
      await edit(); key('r'); imageLoaded(900,600);
      ratio('竖'); ratio('5:4'); setAngle(-4); click('完成'); imageLoaded(480,600);
      await saved(()=>edSave(true)); key('r'); ratio('4:3');
      assert.equal($('#cbox').style.display,'none'); imageLoaded(900,600);
      assert.ok(E.cz); assert.equal(E.ratio,'3:4'); checkShape(E.crop,.75);
      assert.equal(E.crop.angle,-4); assert.ok(cvalid(E.crop));
    },
    async roll_and_style_more_with_quoted_name() {
      const name='Jane\'s "A&B" <film>';
      HOME={projects:[{id:'A',name,n:3,picks:1,selected:1,thumbs:[1],created:'2026-01-01'}]};
      renderHome(); bothMenus($('#rolls').innerHTML,'rollMenu(')('重命名');
      assert.ok($('#mb').innerHTML.includes(esc(name))); closeM();
      await edit(); window.STY=[...styles,{name,mine:true}]; edPanel();
      bothMenus($('#panel').innerHTML,'styMenu(')('删除这个风格');
      inline($('#mb').innerHTML,'onclick','ownDelGo(')();
      const del=take('/api/style/delete'); assert.equal(del.body.name,name);
      del.reply({ok:true}); await tick(); take('/api/styles').reply(styles); await tick();
      assert.equal(E.style,'本色'); assert.ok(!dialog);
    },
    async slot_menu_targets_named_slot() {
      applyLanguage(language('en')); window.STY=styles;
      const show=profOpen(); await tick();
      const name='Film "B"', label='Print & Film';
      take('/api/profile').reply({channel:'release',settings:{slot_labels:{[name]:label}},
        slots:['默认',name],active_slot:'默认',styles:[]}); await show;
      const h=$('#mb').innerHTML;
      bothMenus(h,'ctxMenu(event,slotMenu(',1)(t('重命名'));
      assert.ok($('#mb').innerHTML.includes(esc(label))); key('Escape');
      bothMenus($('#mb').innerHTML,'ctxMenu(event,slotMenu(',1)(t('删除'));
      assert.ok($('#mb').innerHTML.includes(esc(label))); $('#aO').onclick();
      assert.deepEqual(take('/api/profile/delete_slot').body,{name});
    },
    async star_menu_then_delete_undo_without_adding_pick() {
      P=project(); P.items[1].stars=4; P.selected=[1,3]; cardList(); setF('star');
      const original=JSON.parse(JSON.stringify(P));
      assert.equal(document.querySelectorAll('.card').length,1);
      bothMenus($('#app').innerHTML,'cardMenu(')('从项目里删除…'); $('#aO').onclick();
      const r=take('/api/shot/remove'); assert.equal(r.body.id,2); r.reply({ok:true}); await tick();
      fresh().reply({...original,items:original.items.filter(i=>i.id!==2)}); await tick();
      assert.equal(document.querySelectorAll('.card').length,0);
      $('#toast').children.at(-1).onclick(); const restore=take('/api/shot/restore');
      assert.equal(restore.body.id,2); restore.reply({ok:true}); await tick();
      fresh().reply(original); await tick();
      assert.equal(filter,'star'); assert.equal(document.querySelectorAll('.card')[0].dataset.id,'2');
      assert.equal(P.selected.join(),'1,3'); assert.equal(P.items[1].stars,4);
      key('g'); take('/api/styles').reply(styles); await tick(); assert.equal(E.id,2);
    },
    async strip_star_and_copy_from_another_photo() {
      await edit(); setT('exposure',.2); P.edits[2]={style:'本色',strength:1,tweak:{contrast:.3}};
      const open=inline($('#fs').innerHTML,'oncontextmenu','fsMenu(event,2)');
      menu(open,2);
      const stars=document.body.children.at(-1).children.find(c=>c.className==='pstars');
      stars.children[3].onclick(); const rate=take('/api/stars');
      assert.deepEqual(rate.body,{id:2,n:4,project:'A'}); rate.reply({stars:4}); await tick();
      assert.equal(E.id,1); menu(open,2)('复制调整');
      const save=take(saveUrl); assert.equal(save.body.shot,1); save.reply({ok:true}); await tick();
      assert.equal(E.id,2); assert.ok(dialog);
      document.querySelectorAll=q=>q==='[data-clip]'?[{dataset:{clip:'light'},checked:true}]:[];
      clipCopy(); menu(fsMenu,3)('粘贴调整'); await tick();
      const b=await saved(()=>edSave(true)); assert.equal(b.shot,3); assert.deepEqual(b.tweak,{contrast:.3});
      assert.equal(P.edits[1].tweak.exposure,.2);
    },
    async export_menu_range_folder_and_second_batch() {
      P=project('A',7); XP=plans(); await expPage();
      bothMenus($('#xgrid').innerHTML,'xMenu(',1)('不导出这张'); xTick({shiftKey:true},5);
      assert.equal(xIds().join(),'1,6,7'); assert.equal(P.selected.length,7);
      xAsk(); const folder=dzPick('x');
      take('/api/pickdir').reply({path:'/client'}); await folder;
      const sub=inline($('#mb').innerHTML,'onchange','X.sub='); sub.call({checked:false});
      assert.equal(xFolder(),'/client'); const first=confirmExport();
      assert.equal(first.body.ids.join(),'1,6,7'); assert.equal(first.body.folder,'/client');
      first.reply({job:'one'}); await tick(); await goPage('cull');
      status('one').reply({status:'done',saved:3,done:3,folder:'/client'}); await tick();
      await goPage('export'); assert.match(xRun(),/再导出一次/);
      inline(xRun(),'onclick','X.job=null')(); xAsk();
      const replace=dzPick('x'); take('/api/pickdir').reply({path:'/print'}); await replace;
      const second=confirmExport(); assert.equal(second.body.folder,'/print');
      assert.deepEqual(second.body.ids,first.body.ids); assert.equal(second.body.plan.sub,false);
    },
    async export_plan_more_cancel_then_confirm() {
      await exporting(); const name='A "large" & B'; XP.saved=[{name,plan:{...xPlan(),size:3600}}]; xSide();
      inline($('#xside').innerHTML,'onchange','if(this.value)').call({value:name});
      const open=inline($('#xside').innerHTML,'onclick','xPlanMenu(');
      menu(open)('删除这个方案'); key('Escape'); assert.ok(!has('/api/export/plans') && X.plan===name);
      menu(open)('删除这个方案'); $('#aO').onclick();
      const r=take('/api/export/plans'); assert.deepEqual(r.body,{action:'delete',name}); r.reply({saved:[]}); await tick();
      assert.equal(X.size,3600); assert.equal(X.plan,'');
    },
    async rapid_click_after_failed_leave_retry_history() {
      await edit(); setT('contrast',.15);
      slIn('exposure',{value:'.4',max:5},.05,1); commit();
      fsClick({},2); fsClick({},3);
      take(saveUrl).offline(); await tick();
      assert.ok(E.id===1 && E.dirty && dialog);
      inline($('#mb').innerHTML,'onclick','closeM();edSave(')();
      const retry=take(saveUrl); assert.equal(retry.body.shot,1); assert.equal(retry.body.tweak.exposure,.4);
      retry.reply({ok:true}); await tick();
      key('h',{ctrlKey:true}); inline($('#mb').innerHTML,'onclick','histGo(1)')();
      assert.deepEqual(E.t,{contrast:.15});
      key('y',{ctrlKey:true}); assert.equal(E.t.exposure,.4);
      const b=await saved(()=>lookOpen(3)); assert.equal(b.tweak.exposure,.4);
      assert.equal(E.id,3); key('z',{ctrlKey:true}); assert.deepEqual(E.t,{});
    },
    async export_while_switching_pages_and_cancelled_folder() {
      await exporting(); xTick({},1); xAsk(); const late=dzPick('x'); closeM();
      take('/api/pickdir').reply({path:'/ignored'}); await late;
      assert.ok(!dialog); xAsk(); const first=confirmExport();
      assert.equal(first.body.folder,'/out/A'); assert.equal(first.body.ids.join(),'2,3');
      await goPage('cull'); first.reply({job:'e'}); await tick(); await goPage('export');
      xGo(); assert.ok(!has('/api/export'));
      status('e').reply({status:'done',saved:2,done:2,folder:'/out/A'}); await tick();
      assert.match(xRun(),/再导出一次/);
    },
    async english_crop_suggestions_and_export() {
      applyLanguage(language('en')); await edit(); key('r'); imageLoaded(900,600); ratio('1:1');
      const ai=cropAI();
      take('/api/crop/suggest?id=1&aspect=1').reply({angle:0,learned:true,
        crops:[{x:1/6,y:0,w:2/3,h:1,angle:0}],describe:[]});
      await ai; assert.match(cropPanel(),/Crop A/);
      const untranslated=/[\u4e00-\u9fff]|\{\w+\}|undefined/;
      assert.doesNotMatch(cropPanel()+HELP.crop()+HELP.aicrop(),untranslated);
      key('Escape'); XP=plans(); await goPage('export'); xAsk();
      assert.doesNotMatch($('#mb').innerHTML+xRun(),untranslated);
    },
    async windows_curve_and_cull_shortcuts() {
      P=project(); cardList(); setF('all'); key('ArrowRight');
      key(']',{ctrlKey:true});
      const turn=take('/api/rotate'); assert.deepEqual(turn.body,{id:2,q:1,project:'A'});
      turn.reply({ok:true,project:project()}); await tick();
      await edit(); const target=$('#crv');
      key('Enter',{target}); assert.equal(curvePts().length,3);
      key('Backspace',{target}); assert.equal(curvePts().length,3);
      key('Delete',{target}); assert.equal(curvePts().length,2);
      key('z',{target,ctrlKey:true}); assert.equal(curvePts().length,3);
    },
    async undo_square_then_recrop_before_preview() {
      await edit(); key('r'); imageLoaded(900,600); ratio('1:1'); click('完成');
      imageLoaded(600,600); await saved(()=>edSave(false));
      key('z',{ctrlKey:true}); assert.equal(E.crop,null);
      key('r'); ratio('1:1'); drain(900,600); click('完成');
      const b=await saved(()=>edSave(true));
      assert.ok(b.crop,'撤销上一次裁剪后重新选择 1:1，使用了旧方图尺寸，保存时框为空');
      checkShape(b.crop,1);
    },
    async perspective_reset_then_straighten() {
      await edit(); key('r'); imageLoaded(900,600);
      setPersp({pv:35}); ratio('1:1');
      inline(cropPanel(),'onclick','setPersp({pv:0,ph:0})')();
      assert.ok(!hasPersp(E.crop)); assert.match(cropPanel(),/id="pvv">0</);
      setAngle(1); assert.match($('#panel').innerHTML,/id="pvv">0</);
      click('完成'); const b=await saved(()=>edSave(true));
      assert.equal(b.crop.angle,1);
      assert.ok(!hasPersp(b.crop),'透视归零后，拉直 1° 又存回了竖直透视 '+b.crop.pv);
    },
    async turning_denoise_off_goes_straight_back_to_the_sharp_photo() {
      await edit(); key('z');
      const done=i=>{Object.assign(i,{naturalWidth:5400,naturalHeight:3600}); i.onload();};
      const fulls=()=>images.filter(i=>i.src?.includes('w=full')), small=()=>images.filter(i=>i.src?.includes('w=1400')&&i.src.startsWith('/look/1?s')).length;
      done(fulls().at(-1)); assert.ok(Z.hi);
      const plain=$('#eimg').src, n=small();
      AIS[1]={raw:true,supported:true,done:true}; aiClick(); await tick();
      const on=fulls().at(-1); assert.match(on.src,/ai_denoise/);
      assert.equal($('#eimg').src,plain,'清晰的画面还没好就换成了模糊的'); done(on);
      assert.match($('#eimg').src,/ai_denoise/); assert.ok(Z.hi);
      const loads=images.length; aiClick(); await tick();
      assert.equal($('#eimg').src,plain,'取消降噪没有马上换回原来的画面'); assert.ok(Z.hi);
      assert.equal(images.length,loads); assert.equal(small(),n,'又退回了模糊的小图');
      // 等清晰画面的时候又拖了滑块：不等它
      setT('exposure',.3); await tick(); assert.equal(small(),n+1);
    },
    async draw_a_line_to_straighten() {
      await edit(); key('r'); imageLoaded(900,600);
      const rad=Math.PI/180, W=Z.W, H=Z.H;
      // 原图上的一条线，按当前角度和透视画在屏幕上的位置
      const on=(x,y)=>{const [a,b]=persp(E.crop,W,H).out(x,y); return {x:a/W+.5,y:b/H+.5};};
      for (const keep of [{}, {pv:40,ph:-25}]) for (const now of [0,-6]) for (const [dir,want] of [[7,7],[-4,-4],[90+5,5],[90-9,-9]]) {
        setPersp({pv:0,ph:0,...keep}); setAngle(now);
        const x=Math.cos(dir*rad)*150, y=Math.sin(dir*rad)*150, ends=[[-x+30,-y+20],[x+30,y+20]];
        for (const [a,b] of [[0,1],[1,0]]) {
          const got=lineAngle(on(...ends[a]),on(...ends[b]));
          if (!keep.pv) assert.ok(Math.abs(got-want)<.01, `${dir} ${got}`);
          const g=persp({...E.crop,angle:got},W,H), p=g.out(...ends[0]), q=g.out(...ends[1]);
          assert.ok(Math.min(Math.abs(p[0]-q[0]),Math.abs(p[1]-q[1]))<.05, '画的线没有转正');
        }
      }
      setPersp({pv:0,ph:0}); setAngle(0);
      const draw=(dx,dy)=>{$('#lvl').listeners.pointerdown({button:0,clientX:200,clientY:200,preventDefault(){},stopPropagation(){}});
        for (const type of ['pointermove','pointerup']) for (const f of [...win[type]||[]]) f({type,clientX:200+dx,clientY:200+dy});};
      click('画线拉直'); assert.ok(E.line); assert.equal($('#lvl').style.display,'block');
      draw(5,1); assert.ok(E.line); assert.equal(E.crop.angle,0,'误点一下也转了');
      draw(100,60); assert.ok(E.line); assert.equal(E.crop.angle,0); assert.match($('#lvmsg').textContent,/15°/);
      key('Escape'); assert.ok(!E.line); assert.equal(E.tool,'crop','Esc 应该先退出画线');
      click('画线拉直'); draw(200,20); assert.ok(!E.line); assert.equal($('#lvl').style.display,'none');
      assert.ok(Math.abs(E.crop.angle-5.71)<.02); assert.ok(cvalid(E.crop));
    },
    async two_quick_rotations_keep_latest_crop() {
      const withCrop=(x,y,w,h)=>{
        const p=project();
        p.edits[1]={style:'本色',strength:1,tweak:{},crop:{x,y,w,h,angle:0}};
        p.vedits.v1.edits[1]=p.edits[1]; p.edited=[1]; return p;
      };
      P=withCrop(.1,.2,.6,.5); PAGE='cull'; window.STY=styles;
      await lookOpen(1); imageLoaded(540,300);
      key(']',{ctrlKey:true}); key(']',{ctrlKey:true});
      const one=withCrop(.3,.1,.5,.6), two=withCrop(.3,.3,.6,.5);
      take('/api/rotate').reply({ok:true,orient:1,project:one}); await tick();
      const twice=has('/api/rotate');
      if(twice){take('/api/rotate').reply({ok:true,orient:2,project:two}); await tick();}
      drain(...(twice?[540,300]:[300,540]));
      const expected=JSON.parse(JSON.stringify((twice?two:one).edits[1].crop));
      setT('exposure',.25);
      const b=await saved(()=>lookOpen(2));
      assert.deepEqual(b.crop,expected);
    },
    async export_excluded_photo_edit_correct_version() {
      await exporting(); window.STY=styles;
      inline($('#xside').innerHTML,'onclick',"X.version='v2'")();
      xTick({},2); bothMenus($('#xgrid').innerHTML,'xMenu(',1)('打开「修图」');
      const sw=take('/api/version/switch'); assert.deepEqual(sw.body,{id:'v2',project:'A'});
      sw.reply({ok:true}); await tick();
      const p=project(); p.active_version='v2'; p.edits=p.vedits.v2.edits;
      p.edits[2]={style:'本色',strength:1,tweak:{contrast:.45}};
      fresh().reply(p); await tick(); imageLoaded(600,900);
      assert.equal(E.id,2); assert.equal(E.t.contrast,.45);
      setT('exposure',.7); const b=await saved(()=>goPage('export'));
      assert.equal(b.version,'v2'); assert.equal(b.shot,2);
      xAsk(); const actual=confirmExport().body;
      assert.equal(actual.version,'v2'); assert.equal(actual.ids.join(),'1,3');
      assert.equal(P.selected.join(),'1,2,3');
    },
    async english_pending_crop_and_export_retry() {
      applyLanguage(language('en')); await edit(); await lookOpen(2); key('r'); ratio('4:3');
      const english=h=>assert.doesNotMatch(h.replace(/ (?:on\w+|data-[\w-]+)="[^"]*"/g,''),
        /[\u4e00-\u9fff]|\{\w+\}|\[s:|undefined|⌘/);
      english(cropPanel()); drain(600,900); checkShape(E.crop,.75); english(cropPanel());
      key('Escape'); XP=plans(); await goPage('export');
      xAll(false); assert.match(xRun(),/disabled/);
      xAsk(); assert.ok(!dialog); xAll(true); xTick({},3);
      english($('#xgrid').innerHTML+$('#xbar').innerHTML+$('#xside').innerHTML);
      xAsk(); confirmExport().reply({error:'Disk full'},500); await tick();
      assert.match($('#xmsg').textContent,/Disk full/); assert.ok(!X.job);
      xAsk(); const exp=confirmExport(); assert.equal(exp.body.ids.join(),'1,2');
      exp.reply({job:'out2'}); await tick(); english(xRun());
      status('out2').reply({status:'done',saved:2,done:2,folder:'/out/A'}); await tick();
      english(xRun()); assert.match(xRun(),/X.job=null/);
    },
    async crop_cancel_waiting_and_reopen_on_other_photo() {
      await edit(); await lookOpen(2); key('r'); ratio('5:4'); key('Escape');
      await lookOpen(3); key('r'); ratio('16:9');
      imageLoaded(900,600); drain(600,900);
      assert.equal(E.id,3); assert.equal(E.ratio,'9:16'); checkShape(E.crop,9/16);
      key('Enter'); const b=await saved(()=>lookOpen(1));
      assert.equal(b.shot,3); assert.equal(P.edits[2],undefined);
      assert.ok(!has(saveUrl)); assert.equal(E.hist.length,1);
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
