// 只读网页源码，用可控的回包、按键、指针和计时器跑真实处理函数。
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const assert = require('node:assert/strict');
const read = file => fs.readFileSync(path.join(__dirname, '../attune', file), 'utf8');
const html = read('web/index.html'), server = read('server.py');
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
        setAttribute(k, v) {this[k] = v;}, replaceChildren(...c) {this.children = c;}, removeAttribute(k) {delete this[k];},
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
    en, server, sources, html, assert, requests, timers, images, events, win, document: doc, innerWidth: 1200,
    URLSearchParams, location: {hash: '', search: ''}, history: {replaceState() {}}, matchMedia: () => ({matches: false}),
    localStorage: {getItem: k => storage.get(k) ?? null, setItem: (k, v) => storage.set(k, String(v))},
    addEventListener(k, f) {(win[k] ??= new Set()).add(f);}, removeEventListener(k, f) {win[k]?.delete(f);},
    setTimeout(f, ms) {timers.set(f, ms); return f;}, clearTimeout(f) {timers.delete(f);},
    Image: class {constructor() {images.push(this);}},
    tick: () => new Promise(setImmediate),
    fetch(url, o = {}) {
      return new Promise((resolve, reject) => requests.push({url, body: o.body && JSON.parse(o.body),
        offline() {reject(new TypeError('断网'));},
        reply(data, status = 200) {resolve({ok: status < 400, status, json: async () => {
          if (data === undefined) throw new SyntaxError('不是 JSON');
          return data;
        }});}}));
    },
  });
  ctx.window = ctx;
  sources.forEach((s, i) => vm.runInContext(s, ctx, {filename: files[i]}));
  requests.length = 0;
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
  function decode(s) {
    return s.replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&lt;/g, '<')
      .replace(/&gt;/g, '>').replace(/&amp;/g, '&');
  }
  const cards = () => {
    const cs = P.items.map(i => Object.assign(document.createElement('div'), {dataset: {id: i.id, k: i.id - 1}}));
    document.querySelectorAll = q => q === '.card' ? cs : [];
    return cs;
  };
  return {
    async project_latest_click() {
      const a = openP('A'), b = openP('B');
      take('/api/project?id=B').reply(project('B')); await b;
      take('/api/project?id=A').reply(project('A')); await a;
      assert.equal(P.id, 'B');
    },
    async first_open_latest_photo() {
      P = project(); render();
      const a = lookOpen(1), b = lookOpen(2);
      const slow = take('/api/styles');
      take('/api/styles').reply(styles); await b;
      setT('exposure', .5);
      slow.reply(styles); await a;
      assert.deepEqual([E.id, E.t.exposure, E.dirty], [2, .5, true]);
    },
    async version_refresh_after_project_change() {
      P = project(); render();
      const switching = verAct('switch', {id: 'v2'});
      take('/api/version/switch').reply({ok: true}); await tick();
      const old = take('/api/project?id=A');
      const homePage = home();
      take('/api/projects').reply({projects: [], experience: 'expert'}); await homePage;
      const b = openP('B');
      take('/api/project?id=B').reply(project('B')); await b;
      old.reply({...project(), active_version: 'v2'}); await switching;
      assert.equal(P.id, 'B');
    },
    async edit_from_export_version() {
      await exporting(); window.STY = styles;
      const choose = $('#xside').innerHTML.match(/onclick="(X.version='v2'[^"]*)"/)[1];
      Function(choose)();
      const open = $('#xgrid').innerHTML.match(/onclick="(xEdit\(1\))"/)[1];
      const opening = Function('return ' + open)();
      take('/api/version/switch').reply({ok: true}); await tick();
      take('/api/project?id=A').reply({...project(), active_version: 'v2'}); await opening;
      setT('contrast', .3);
      const body = await saved(() => edSave(true));
      assert.equal(body.version, 'v2');
    },
    async edit_during_first_export_load() {
      await edit();
      await goPage('export');
      const pending = take('/api/export/plans');
      setT('exposure', .7);
      pending.reply(plans()); await tick();
      if (PAGE === 'export') {
        assert.ok(P.edits[1]?.tweak.exposure === .7, '已进入导出，刚才的曝光没有保存');
      } else assert.ok(E.dirty || requests.some(r => r.url === saveUrl));
    },
    async edit_during_rotation() {
      await edit();
      const turn = rotate(1);
      const r = take('/api/rotate'); assert.equal(r.body.project, 'A');
      setT('exposure', .4);
      r.reply({ok: true, orient: 1, project: project()}); await turn;
      assert.equal(E.t.exposure, .4);
    },
    async rotate_pending_crop() {
      await edit(); setTool('crop'); setRatio('1:1');
      const before = E.crop.w * E.crop.h;
      const turn = rotate(1); await tick();
      if (requests.some(r => r.url === saveUrl)) {
        assert.ok(take(saveUrl).body.crop); return;
      }
      take('/api/rotate').reply({ok: true, orient: 1, project: project()}); await turn;
      assert.equal(E.crop && E.crop.w * E.crop.h, before);
    },
    async autosave_cancel_crop() {
      await edit(); setT('contrast', .5);
      const timer = E.sv;
      setTool('crop'); setRatio('1:1');
      if (timers.has(timer)) await saved(() => runTimer(timer));
      key('Escape');
      assert.equal(E.crop, null);
      if (P.edits[1]?.crop) assert.ok(E.dirty && timers.has(E.sv), '取消后仍存着方形裁剪，且没有补存');
    },
    async old_level_after_reopen() {
      await edit(); setTool('crop');
      const level = cropLevel();
      key('Escape'); key('r'); setAngle(3);
      take('/api/crop/suggest?id=1').reply({angle: -1});
      await level;
      assert.equal(E.crop.angle, 3);
    },
    async heal_release_on_next_photo() {
      await edit(); key('q');
      pointer('pointerdown', 150, 200); pointer('pointermove', 190, 200);
      key('ArrowRight'); await tick();
      pointer('pointerup', 190, 200);
      if (E.id === 2 && E.d.length) {
        const body = await saved(() => edSave(false));
        assert.ok(!body.heal?.length, '第一张的污点写进第二张');
      }
    },
    async grade_hue_before_amount() {
      await edit();
      slIn('grade.shadow.0', {max: 360, value: 45}, 1, 1); commit();
      assert.equal($('#o_grade_shadow_0').textContent, '+45');
      slIn('grade.shadow.1', {max: 100, value: 30}, 1, .01); commit();
      const body = await saved(() => edSave(true));
      assert.equal(body.tweak.grade.shadow[0], 45);
    },
    async late_tweak_keeps_slider() {
      await edit(); $('#ltw').value = '更暖';
      const result = lookTweak();
      setT('exposure', .5);
      take('/api/tweak').reply({ops: {temp: .2}, understood: ['更暖'], unknown: []});
      await result;
      assert.equal(E.t.exposure, .5);
    },
    async export_late_unpick() {
      P = project(); XP = plans(); render();
      const change = tog(2);
      await goPage('export');
      take('/api/toggle').reply({selected: [1, 3]}); await change;
      assert.equal(xIds().join(), '1,3');
      assert.ok(!$('#xgrid').innerHTML.includes('data-id="2"'), '导出页仍显示刚取消的第二张');
    },
    async reversed_selection_responses() {
      P = project(); render();
      const a = tog(1), b = tog(2);
      const first = take('/api/toggle');
      take('/api/toggle').reply({selected: [3]}); await b;
      first.reply({selected: [2, 3]}); await a;
      XP = plans(); await expPage();
      xGo();
      assert.equal(take('/api/export').body.ids.join(), '3');
    },
    async deselect_keeps_three_scopes_separate() {
      await edit();
      key('a', {ctrlKey: true});
      assert.equal(syncIds().join(), '2,3');
      fsClick({ctrlKey: true}, 3);
      assert.equal(syncIds().join(), '2');
      fsClick({shiftKey: true}, 1);
      assert.equal(syncIds().join(), '2,3');
      XP = plans(); await goPage('export'); xTick({}, 2);
      assert.equal(xIds().join(), '1,3');
      await goPage('cull');
      const change = tog(1);
      take('/api/toggle').reply({selected: [2, 3]}); await change;
      await goPage('edit'); await tick();
      assert.equal(E.id, 2);
      assert.equal(syncIds().join(), '3');
      await goPage('export');
      assert.equal(xIds().join(), '3');
      assert.equal(P.selected.join(), '2,3');
      xAll(true); xTick({ctrlKey: true}, 2); xTick({shiftKey: true}, 3);
      assert.equal(xIds().length, 0);
      assert.equal(P.selected.join(), '2,3');
    },
    async selected_filter_shift_skip() {
      P = project(); setF('sel');
      const cs = cards();
      document.querySelectorAll = q => q === '.card' ? cs.filter(c => P.selected.includes(c.dataset.id)) : [];
      key('X', {shiftKey: true});
      take('/api/toggle').reply({selected: [2, 3]}); await tick();
      key('X', {shiftKey: true});
      assert.equal(take('/api/toggle').body.id, 2);
    },
    async composing_enter() {
      await edit();
      $('#ltw').value = '更暖';
      const handler = tonePanel().match(/id="ltw"[^>]*onkeydown="([^"]+)"/)[1];
      Function('event', decode(handler))({key: 'Enter', isComposing: true});
      assert.ok(!requests.some(r => r.url === '/api/tweak'), '拼字确认键提前发出了微调');
    },
    async composing_escape_dialog() {
      P = project(); render(); verRen('v1', '本色');
      key('Escape', {target: $('#aT'), isComposing: true});
      assert.ok(dialog, '拼字时按 Esc 关掉了改名框');
    },
    async menu_keeps_keys_inside() {
      P = project(); render(); cards();
      cullTools(document.createElement('button'));
      const menu = document.body.children.at(-1);
      const e = {key: '5', code: 'Digit5', target: document.activeElement,
        preventDefault() {this.defaultPrevented = true;}, stopPropagation() {this.stopped = true;}};
      menu.listeners.keydown(e);
      if (!e.stopped) key(e.key, e);
      assert.ok(!requests.some(r => r.url === '/api/stars'), '工具菜单里按 5 给背后照片打了星');
    },
    async dialog_focus_and_shortcuts() {
      await edit();
      const box = $('#mb'), [close, a, b] = ['close', 'a', 'b'].map(id => $('#' + id));
      close.matches = s => s === '.mx';
      box.querySelectorAll = () => [close, a, b];
      const back = $('#r_tone');
      showM('<button>甲</button><button>乙</button>', null, () => back);
      assert.equal(document.activeElement, a);
      b.focus(); key('Tab'); assert.equal(document.activeElement, close);
      key('Tab', {shiftKey: true}); assert.equal(document.activeElement, b);
      key('r'); key(']', {ctrlKey: true}); key('4');
      assert.equal(E.tool, 'tone'); key('Escape');
      assert.equal(document.activeElement, back); assert.equal($('#app').inert, false);
      const input = document.createElement('input'); input.type = 'text';
      for (const k of ['r', 'm', '4', 'Escape', 'q']) key(k, {target: input});
      assert.equal(E.tool, 'tone'); assert.equal(PAGE, 'edit');
      const button = document.createElement('button');
      button.matches = s => s.startsWith('button,');
      key('r'); key('Enter', {target: button}); key(' ', {target: button});
      assert.equal(E.tool, 'crop');
      assert.ok(!requests.some(r => ['/api/stars', '/api/rotate'].includes(r.url)));
    },
    async no_date_naming() {
      await exporting(); X.naming = 'date';
      assert.equal(xEg(), 'IMG_1.jpg');
    },
    async import_offline() {
      const opening = impOpen(); take('/api/projects').reply({projects: []}); await opening;
      IMPF = '/test';
      const start = impGo(); take('/api/import').offline();
      await start.catch(() => {});
      assert.ok(!$('#impB').disabled && $('#impMsg').textContent, '导入按钮仍禁用，未显示错误');
    },
    async import_asks_only_when_formats_are_mixed() {
      const start = async paths => {const o = impOpen('', paths); take('/api/projects').reply({projects: []}); await o;};
      await start(['/a']);
      take('/api/import/check').reply({raw: 3, jpg: 0, all: 3, other: false}); await tick();
      assert.equal($('#impK').innerHTML, '', '只有一种格式也问了');
      let go = impGo(); await tick();
      let req = take('/api/import'); assert.ok(!('kind' in req.body)); req.reply({error: '停'}, 400); await go;
      // 还没看完就点了开始：等结果，两种都有就停下来让用户选
      DZ.imp.take(['/b']); go = impGo(); await tick();
      assert.ok(!requests.some(r => r.url === '/api/import')); assert.ok($('#impB').disabled);
      take('/api/import/check').reply({raw: 3, jpg: 2, all: 4, other: false}); await go;
      assert.ok(!$('#impB').disabled); assert.ok(!requests.some(r => r.url === '/api/import'));
      assert.match($('#impK').innerHTML, /value="raw"/);
    },
    async import_json_error_retry() {
      const opening = impOpen(); take('/api/projects').reply({projects: []}); await opening;
      IMPF = '/test';
      for (const status of [400, 500]) {
        const start = impGo(); impGo();
        take('/api/import').reply({error: '无法导入'}, status); await start;
        assert.ok(!$('#impB').disabled);
        assert.match($('#impMsg').textContent, /无法导入/);
        assert.ok(!requests.some(r => r.url === '/api/import'));
      }
    },
    async export_poll_http_error() {
      await exporting();
      const start = xGo(); take('/api/export').reply({job: 'j'}); await start;
      take('/api/import/status?job=j').reply({error: '服务异常'}, 500); await tick();
      assert.doesNotMatch(xRun(), /正在导出/);
      assert.match(xRun(), /服务异常/);
    },
    async export_poll_offline() {
      await exporting();
      const start = xGo(); take('/api/export').reply({job: 'j'}); await start;
      take('/api/import/status?job=j').offline(); await tick();
      assert.ok(!xRun().includes('正在导出') || [...timers.values()].includes(700), '仍显示正在导出，也没有后续轮询');
    },
    async sync_non_json() {
      await edit(); msTick(2);
      const start = lookSync().catch(() => {});
      await tick(); take(saveUrl).reply({ok: true}); await tick();
      take('/api/sync').reply(undefined, 502); await start;
      assert.doesNotMatch($('#mb').innerHTML, /同步中/);
    },
    async crop_http_error() {
      await edit(); setTool('crop');
      const pending = cropAI();
      take('/api/crop/suggest?id=1').reply({error: '文件损坏'}, 500); await pending;
      assert.ok(($('#panel').innerHTML + $('#toast').textContent + $('#mb').innerHTML).includes('文件损坏'), '服务端错误被当作没有学到构图习惯');
    },
    async crop_offline() {
      await edit(); setTool('crop');
      const pending = cropAI(); take('/api/crop/suggest?id=1').offline();
      await pending.catch(() => {});
      assert.ok(!E.ai?.loading, '仍显示正在看这张照片');
    },
    async export_submit_twice() {
      await exporting();
      for (let i = 0; i < 2; i++) {
        if (!/disabled onclick="xAsk/.test(xRun()) && xRun().includes('xAsk()')) {
          xAsk();
          const confirm = $('#mb').innerHTML.match(/onclick="(closeM\(\);xGo\(\))"/);
          if (confirm) Function(confirm[1])();
        }
      }
      assert.equal(requests.filter(r => r.url === '/api/export').length, 1);
    },
    async auto_slider_preview_save_and_reset() {
      await edit();
      const auto = autoLoad(1);
      take('/api/auto?id=1').reply({exposure: .25, contrast: .1}); await auto;
      assert.equal($('#o_exposure').textContent, '+0.25');
      slIn('exposure', {max: 2, value: 0}, .05, 1); commit();
      assert.equal(E.t.exposure, -.25);
      assert.equal(JSON.parse(new URLSearchParams(edURL(false).split('?')[1]).get('t')).exposure, -.25);
      const body = await saved(() => edSave(false));
      assert.equal(body.tweak.exposure, -.25);
      const reset = rows('明暗').match(/ondblclick="([^"]+)"/)[1];
      Function(decode(reset))();
      assert.equal(E.t.exposure, undefined); assert.match(rows('明暗'), /o_exposure">\+0\.25/);
      undo(); assert.equal(E.t.exposure, -.25); redo(); assert.equal(E.t.exposure, undefined);
      key('\\'); assert.ok($('#stage').classList.contains('hold'));
      key('\\', {}, 'keyup'); assert.ok(!$('#stage').classList.contains('hold'));
      key('y'); assert.equal(E.cmp, 'split');
    },
    async clip_history_and_switch() {
      await edit(); setT('contrast', .5); setT('temp', .2);
      document.querySelectorAll = q => q === '[data-clip]' ? [{dataset: {clip: 'light'}, checked: true}] : [];
      key('C', {ctrlKey: true, shiftKey: true}); clipCopy();
      const body = await saved(() => lookOpen(2));
      assert.equal(body.shot, 1); assert.equal(E.id, 2);
      key('V', {ctrlKey: true, shiftKey: true});
      assert.deepEqual(E.t, {contrast: .5});
      key('z', {ctrlKey: true}); assert.deepEqual(E.t, {}); undo(); assert.deepEqual(E.t, {});
      key('y', {ctrlKey: true}); assert.deepEqual(E.t, {contrast: .5});
      edReset(); assert.deepEqual(E.t, {}); undo(); assert.equal(E.t.contrast, .5);
    },
    async mask_heal_edges_undo() {
      await edit(); key('m'); maskNew('brush');
      pointer('pointerdown', 895, 550); pointer('pointermove', 950, 650); pointer('pointerup', 950, 650);
      assert.equal(curP().strokes.length, 1); undo(); undo();
      assert.equal(E.m.length, 0); assert.doesNotMatch(edURL(false), /&m=/);
      key('q'); pointer('pointerdown', -2, 400); assert.equal(E.d.length, 0);
      pointer('pointerdown', 2, 400); pointer('pointerup', 2, 400);
      assert.equal(E.d.length, 1); undo(); assert.equal(E.d.length, 0);
      key('r'); setRatio('free'); cropMove('se', E.crop, -2, -2);
      assert.ok(cvalid(E.crop) && E.crop.w >= .03 && E.crop.h >= .03);
      setAngle(8); assert.ok(cvalid(E.crop));
      key('Enter'); assert.equal(E.tool, 'tone');
    },
    async empty_single_large() {
      for (const n of [0, 1, 3000]) {
        P = project('A' + n, n); XP = plans(); render(); await expPage();
        assert.equal(($('#xgrid').innerHTML.match(/data-id=/g) || []).length, n);
        P.selected = []; render(); await goPage('edit'); assert.equal(PAGE, 'cull');
        await expPage(); assert.match(xRun(), /disabled/);
        await xGo(); assert.ok(!requests.some(r => r.url === '/api/export'));
      }
    },
    async bilingual_controls() {
      for (const language of ['zh', 'en']) {
        applyLanguage({language, messages: language === 'en' ? en : {}});
        await edit();
        const parts = [$('#app').innerHTML, $('#panel').innerHTML, ...Object.values(HELP).map(f => f())];
        for (const tool of ['mask', 'heal', 'crop']) {setTool(tool); parts.push($('#panel').innerHTML);}
        render(); parts.push($('#app').innerHTML);
        XP = plans(); await expPage(); parts.push($('#xside').innerHTML, $('#xgrid').innerHTML);
        for (const part of parts) {
          const visible = part.replace(/<[^>]*>/g, '');
          assert.equal(visible.match(/\{\w+\}/)?.[0], undefined);
          if (language === 'en') assert.equal(visible.match(/.{0,10}[一-鿿].{0,10}/)?.[0], undefined);
          for (const [, attrs, body] of part.matchAll(/<button\b([^>]*)>([\s\S]*?)<\/button>/g)) {
            if (body.includes('<svg') && !body.replace(/<[^>]*>/g, '').trim()) assert.match(attrs, /aria-label="[^"]+"/);
          }
        }
      }
    },
    async long_quoted_filename() {
      await exporting();
      const name = 'A'.repeat(150) + '"<春天>&';
      P.items[0].name = name; render();
      assert.ok($('#app').innerHTML.includes(esc(name)));
      await expPage();
      const btn = $('#xgrid').innerHTML.match(/class="xed oi" aria-label="([^"]*)"/);
      assert.equal(decode(btn[1]), t('修图：{name}', {name}));
    },
    async quit_before_autosave() {
      await edit();
      const calls = [];
      window.pywebview = {api: {close_choice(how) {calls.push(how);}}};
      setT('exposure', .65);
      window.attuneClose(false);
      const closing = closeGo('quit'); await tick();
      assert.equal(calls.length, 0, '尚未确认保存就调用了退出');
      const save = take(saveUrl);
      assert.equal(save.body.tweak.exposure, .65);
      save.reply({ok: true}); await closing; await tick();
      assert.equal(calls.join(), 'quit');
    },
    async sync_options_after_target_click() {
      await edit(); key('m'); maskNew('sky', {exposure: .4}); key('m');
      // 重建面板相当于生成新的输入框，按新 HTML 中的 checked 属性恢复初始值。
      let content = '';
      Object.defineProperty($('#panel'), 'innerHTML', {get() {return content;}, set(s) {
        content = s;
        for (const id of ['lad', 'lmk', 'lhl']) {
          const input = s.match(new RegExp('<input [^>]*id="' + id + '"[^>]*>'));
          if (input) $('#' + id).checked = / checked /.test(input[0]);
        }
        if (s.includes('id="ltw"')) $('#ltw').value = '';
      }});
      msTick(2); assert.ok($('#lmk').checked);
      for (const [id, on] of [['lmk', false], ['lad', true]]) {
        $('#' + id).checked = on;
        Function(content.match(new RegExp('id="' + id + '"[^>]*onchange="([^"]+)"'))[1]).call($('#' + id));
      }
      fsClick({ctrlKey: true}, 3);
      const pending = lookSync();
      take(saveUrl).reply({ok: true}); await tick();
      const r = take('/api/sync');
      assert.equal(r.body.targets.join(), '2,3');
      r.reply({job: 's'}); await pending;
      assert.deepEqual([r.body.masks, r.body.adapt], [false, true]);
    },
    async sync_denoise_keeps_edits_made_while_computing() {
      await edit(); setT('ai_denoise', .7); msTick(2); $('#ldn').checked = true;
      const start = lookSync(); take(saveUrl).reply({ok: true}); await tick();
      const r = take('/api/sync'); assert.equal(r.body.denoise, true); r.reply({job: 's'}); await start;
      const wrote = {2: {style: '本色', strength: 1, tweak: {ai_denoise: .7}}};
      take('/api/import/status?job=s').reply({status: 'running', stage: 'AI 降噪', done: 0, total: 1, wrote}); await tick();
      const fresh = project(); fresh.edits[2] = wrote[2];
      take('/api/project?id=A').reply(fresh); await tick();
      assert.equal(P.edits[2].tweak.ai_denoise, .7, '还在算的时候，调整就应该收进来');
      closeM(); await lookOpen(2); setT('contrast', .1);
      const body = await saved(() => edSave(true));
      assert.deepEqual([body.tweak.ai_denoise, body.tweak.contrast], [.7, .1]);
    },
    async sync_close_same_project() {
      await edit(); setT('exposure', .5); msTick(2);
      const start = lookSync(); take(saveUrl).reply({ok: true}); await tick();
      take('/api/sync').reply({job: 's'}); await start;
      closeM();
      take('/api/import/status?job=s').reply({status: 'done', done: 1}); await tick();
      const fresh = project(); fresh.edits[2] = {style: '本色', strength: 1, tweak: {exposure: .5}};
      requests.find(r => r.url === '/api/project?id=A')?.reply(fresh); await tick();
      await lookOpen(2); setT('contrast', .1);
      const body = await saved(() => edSave(true));
      assert.equal(body.tweak.exposure, .5, '重新保存第二张时抹掉了刚同步的曝光');
    },
    async autosave_while_switching() {
      await edit(); setT('contrast', .3); runTimer(E.sv);
      const first = take(saveUrl);
      setT('contrast', .4); const next = lookOpen(2);
      assert.ok(!requests.some(r => r.url === saveUrl));
      first.reply({ok: true}); await tick();
      const last = take(saveUrl);
      assert.deepEqual([last.body.shot, last.body.tweak.contrast, last.body.log], [1, .4, true]);
      last.reply({ok: true}); await next;
      assert.equal(E.id, 2); assert.equal(E.hist.length, 1);
      undo(); assert.deepEqual(E.t, {});
      await lookOpen(1); assert.equal(E.t.contrast, .4);
    },
    async reset_inside_crop() {
      await edit(); key('r'); setAngle(4); edReset();
      if (E.tool === 'crop') {
        assert.doesNotThrow(() => setRatio('1:1'), '重置后比例按钮应能正常使用');
        assert.ok(E.crop);
      }
    },
    async history_inside_crop() {
      await edit(); setT('exposure', .25); key('r');
      key('h', {ctrlKey: true});
      if (!dialog) return;
      const first = $('#mb').innerHTML.match(/<button[^>]+onclick="histGo\(0\)"[^>]*>/)?.[0];
      if (!first || first.includes('disabled')) return;
      histGo(0);
      assert.ok(!dialog && !E.t.exposure, '历史记录按钮可点，点了没有反应');
    },
    async mask_rename_composition() {
      await edit(); key('m'); maskNew('brush');
      const m = curM(), old = m.name;
      let field;
      document.querySelector('[data-focus="mask-' + m.id + '"]').replaceWith = el => {field = el; el.select = () => {};};
      maskRename(m.id);
      field.value = 'tian'; field.onkeydown({key: 'Enter', isComposing: true, stopPropagation() {}});
      assert.equal(m.name, old);
    },
    async pano_double_start() {
      P = project(); render();
      const open = panoOpen('pano'); take('/api/pano/suggest').reply({runs: [[1, 2, 3]]}); await open;
      const btn = $('#mb').innerHTML.match(/onclick="(panoGo\(\[1,2,3\][^"]*)"/);
      const run = Function('event', decode(btn[1]));
      const target = document.createElement('button');
      run.call(target, {currentTarget: target});
      if (!target.disabled && $('#mb').innerHTML.includes(btn[0])) run.call(target, {currentTarget: target});
      assert.equal(requests.filter(r => r.url === '/api/pano').length, 1);
    },
    async refreshed_export_scopes() {
      location.hash = '#export/A'; XP = plans();
      const load = startPage(); const p = project(); p.selected = [2, 3];
      take('/api/project?id=A').reply(p); await load;
      assert.equal(xIds().join(), '2,3'); assert.equal(MS.size, 0);
      xAll(false); await goPage('cull');
      const opening = openP('B'); take('/api/project?id=B').reply(project('B')); await opening;
      await goPage('export'); assert.equal(xIds().join(), '1,2,3');
    },
    async shortcut_actions() {
      P = project(); render(); cards(); window.STY = styles;
      key('ArrowRight'); assert.equal(focusIdx, 1);
      key('x'); take('/api/toggle').reply({selected: [1, 3]}); await tick();
      key('p'); take('/api/toggle').reply({selected: [1, 2, 3]}); await tick();
      for (const k of ['u', ' ']) {
        key(k); const req = take('/api/toggle'); assert.equal(req.body.id, 2);
        req.reply({selected: k === 'u' ? [1, 3] : [1, 2, 3]}); await tick();
      }
      key('5', {code: 'Digit5'}); take('/api/stars').reply({stars: 5, selected: P.selected}); await tick();
      assert.equal(P.items[1].stars, 5);
      key('c'); assert.ok(dialog); closeM(); focusIdx = 1;
      key('Enter'); assert.equal(BG.id, 2); assert.equal(P.selected.includes(2), true); closeM(); focusIdx = 1; key('?'); assert.ok(dialog); closeM();
      key('g'); await tick(); assert.equal(E.id, 2);
      key('j'); assert.ok(CLIP); key('f'); assert.ok(PEAK);
      key('m'); maskNew('brush'); key('o'); assert.ok(!E.ov); key('O', {shiftKey: true});
      const r = BR.r; key(']'); assert.ok(BR.r > r); key('x'); assert.ok(BR.e);
      key('Delete'); assert.equal(curM().parts.length, 0); key('m');
      key('q'); key('v'); assert.ok(E.dust); key('q');
      key('r'); key('r'); assert.equal(E.tool, 'tone');
      key('?'); assert.ok(dialog); key('Escape'); assert.ok(!dialog);
    },
    async a_new_mask_never_hides_the_photo() {
      P = project(); render(); cards(); window.STY = styles; key('g'); await tick();
      localStorage.setItem('movc', 4); MOVI = null;
      assert.equal(movColor(), MOVC[0], '以前记下的黑白显示不再沿用');
      E.tool = 'mask'; maskNew('brush'); E.mt = 'token';
      while (movColor() !== 'bw') movNext();
      assert.equal(+localStorage.getItem('movc'), 0);
      maskOverlay(); assert.equal(E.mou, '', '一笔没涂，黑白显示不盖住照片');
      curP().strokes.push({e: 0, r: .04, h: .4, f: 1, a: 0, p: [.5, .5]});
      maskOverlay(); assert.ok(E.mou, '涂过以后照常显示');
      maskNew('brush'); assert.equal(movColor(), MOVC[0], '新建选区回到红色');
    },
    async dragging_asks_for_a_quick_picture_then_a_sharp_one() {
      P = project(); render(); cards(); window.STY = styles; key('g'); await tick();
      const real = edFetch, got = [];
      edFetch = refit => {got.push([!!refit, LD.live]); LD.busy = 0;};
      try {
        LD.busy = 0; LD.pend = 0; Z.fit = true; TURN = null; E.tool = 'tone'; E.m = []; E.d = [];
        setT('exposure', .3, true); setT('sharpen', .3, true); Z.fit = false; setT('exposure', .4, true);
        Z.fit = true; setT('exposure', .5); edLoad(true, true);
        assert.deepEqual(got, [[false, true], [false, false], [false, false], [false, false], [true, false]]);
      } finally {edFetch = real; LD.live = false;}
    },
    async numeric_export_size_and_fields() {
      await exporting();
      xSet('size', 2400);
      for (const [str, expected] of [['', 2400], ['20', 320], ['987.2', 987], ['15000', 12000]]) {
        const input = {value: str}; xSize(input);
        assert.equal(Number(input.value), expected); assert.equal(xPlan().size, expected);
      }
      xGo(); const r = take('/api/export');
      assert.equal(r.body.size, 12000); assert.equal(r.body.plan.size, 12000);
      const route = server.split('if u.path == "/api/export":')[1].split('if u.path ==')[0];
      for (const k of Object.keys(r.body)) assert.ok(route.includes('"' + k + '"'), k);
    },
    async quiz_without_questions() {
      P = project('A', 0); render(); quizStart();
      const start = quizGo(5);
      take('/api/quiz?project=A&n=5').reply([]); await start;
      assert.ok(!requests.some(r => r.url === '/api/quiz'), '没有出题也提交了空答案');
    },
    async quiz_skipped_all() {
      P = project('A', 1); render(); quizStart();
      const start = quizGo(5);
      const options = [0, 1, 2].map(key => ({key, feats: {}, crop: {x: 0, y: 0, w: 1, h: 1}}));
      take('/api/quiz?project=A&n=5').reply([{shot: 1, options}]); await start;
      quizAns(null);
      assert.ok(!requests.some(r => r.url === '/api/quiz'), '全部跳过仍提交了零个有效答案');
    },
    async quiz_error_does_not_submit() {
      P = project(); render(); quizStart();
      const start = quizGo(5);
      take('/api/quiz?project=A&n=5').reply({error: '原片找不到了'}, 404); await start;
      assert.ok(!requests.some(r => r.url === '/api/quiz'), '读取题目失败也提交了空答案');
    },
    async review_after_project_change() {
      P = project(); render();
      const review = reviewOpen();
      const goingHome = home();
      take('/api/projects').reply({projects: [], experience: 'expert'}); await goingHome;
      const b = openP('B'); take('/api/project?id=B').reply(project('B')); await b;
      take('/api/review?project=A').reply({sections: [{title: 'A 的统计', lines: ['120 张']}]});
      await review;
      assert.ok(!dialog || !$('#mb').innerHTML.includes('A 的统计'), '项目 B 的复盘显示 A 的统计');
    },
    async sync_regular_fields() {
      await edit(); setT('temp', .36); msTick(2);
      const start = lookSync(); const save = take(saveUrl);
      assert.equal(save.body.tweak.temp, .36); save.reply({ok: true}); await tick();
      const req = take('/api/sync');
      assert.deepEqual([req.body.src, req.body.targets.join(), req.body.project, req.body.version], [1, '2', 'A', 'v1']);
      req.reply({job: 's'}); await start;
      take('/api/import/status?job=s').reply({status: 'done', done: 1}); await tick();
      const fresh = project(); fresh.edits[2] = {tweak: {temp: .36}};
      take('/api/project?id=A').reply(fresh); await tick(); closeM(); await lookOpen(2);
      assert.equal(E.t.temp, .36);
    },
    async version_menu_and_merge_routes() {
      await edit(); verMenu(document.createElement('button'));
      const b = document.body.children.at(-1).querySelectorAll('button');
      assert.equal(b.length, 6); b[1].onclick({stopPropagation() {}}); await tick();
      const req = take('/api/version/switch');
      assert.equal(req.body.id, 'v2'); assert.equal(req.body.project, 'A');
      for (const k of ['pano', 'hdr', 'hdrpano', 'stack', 'mean', 'median']) {
        const {api: url} = MERGE(k);
        assert.ok(HELP[k]); assert.ok(server.includes('"' + url + '"') && server.includes('"' + url + '/suggest"'));
      }
    },
    async slider_endpoints() {
      await edit();
      for (const [, rows] of SL()) for (const [p, , min, max, step, scale] of rows) {
        for (const value of [min, max, 0]) {
          slIn(p, {value, max}, step, scale); commit();
          assert.equal(getP(p) ?? 0, +(value * scale).toFixed(4), p);
          assert.equal($('#o_' + p).textContent, fmt(value, step));
        }
      }
      assert.deepEqual(E.t, {});
    },
    async rendered_actions() {
      const markup = [];
      await edit();
      markup.push($('#app').innerHTML, $('#panel').innerHTML, $('#fs').innerHTML);
      key('m'); markup.push(maskPanel());
      for (const k of [...HAND_KINDS, ...AUTO_KINDS]) {
        maskNew(k); markup.push(maskPanel());
      }
      key('q'); markup.push(healPanel()); key('r'); markup.push(cropPanel());
      render(); markup.push($('#app').innerHTML);
      mergeMenu(); markup.push($('#mb').innerHTML); closeM();
      XP = plans(); await expPage(); xAsk();
      markup.push($('#xgrid').innerHTML, $('#xside').innerHTML, $('#mb').innerHTML);
      let count = 0;
      for (const s of markup) {
        for (const [, attr] of s.matchAll(/\bon\w+="([^"]+)"/g)) {
          const code = decode(attr);
          assert.doesNotThrow(() => Function('event', code), code);
          for (const [, name] of code.matchAll(/(?<![.\w$])([A-Za-z_$][\w$]*)\s*\(/g)) {
            if (!['if', 'for', 'return'].includes(name)) assert.equal(Function('return typeof ' + name)(), 'function', code);
          }
          count++;
        }
      }
      assert.ok(count > 200);
    },
    routes_and_handlers() {
      assert.match(html, /role="dialog" aria-modal="true"/);
      const urls = new Set(), names = new Set();
      for (const src of sources) {
        for (const [url] of src.matchAll(/\/api\/[\w/-]+/g)) urls.add(url);
        for (const [, handler] of src.matchAll(/\bon(?:click|input|change|dblclick|keydown|pointerdown)="((?:\$\{[^}]*\}|[^"$]|\$(?!\{))*)"/g)) {
          const simple = handler.replace(/\$\{[^}]*\}/g, '0');
          for (const [, name] of simple.matchAll(/(?<![.\w$])([A-Za-z_$][\w$]*)\s*\(/g)) {
            if (!['if', 'for', 'return'].includes(name)) names.add(name);
          }
        }
      }
      assert.ok(urls.size > 30 && names.size > 60);
      for (const [, group, act] of sources.join(' ').matchAll(/\b(profAct|verAct)\('(\w+)'/g)) {
        urls.add('/api/' + (group === 'profAct' ? 'profile' : 'version') + '/' + act);
      }
      for (const url of urls) {
        const act = url.match(/^\/api\/(profile|style|version)\/(\w+)$/);
        if (act && !server.includes('"' + url + '"')) {
          assert.ok(server.includes('startswith("/api/' + act[1] + '/")') && server.includes('act == "' + act[2] + '"'), url);
        } else assert.ok(server.includes('"' + url + '"'), url);
      }
      for (const name of names) assert.equal(Function('return typeof ' + name)(), 'function', name);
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
