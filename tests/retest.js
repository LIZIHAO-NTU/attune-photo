// 用独立假页面跑每个场景。只给真实脚本提供 DOM、计时器和可指定回包次序的请求。
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const web = path.join(__dirname, '..', 'attune', 'web');
const en = JSON.parse(fs.readFileSync(path.join(web, 'i18n/en.json'), 'utf8'));

function page() {
  const nodes = new Map(), requests = [], handlers = {}, images = [], absent = new Set();
  function el(key) {
    if (absent.has(key)) return null;
    if (!nodes.has(key)) {
      const classes = new Set();
      nodes.set(key, {
        innerHTML: '', textContent: '', dataset: {}, value: '', style: {removeProperty() {}},
        classList: {add: x => classes.add(x), remove: x => classes.delete(x), contains: x => classes.has(x)},
        focus() {}, contains: () => false, addEventListener() {}, setAttribute(k, v) {this[k] = v;},
        removeAttribute(k) {delete this[k];}, querySelector: el, querySelectorAll: () => [],
      });
    }
    return nodes.get(key);
  }
  const ctx = vm.createContext({
    assert, en, requests, handlers, absent, images, URLSearchParams, pywebview: {},
    location: {search: '', hash: ''}, history: {replaceState() {}},
    localStorage: {getItem: () => null, setItem() {}}, matchMedia: () => ({matches: false}),
    addEventListener(k, f) {handlers[k] = f;}, setTimeout() {}, clearTimeout() {},
    document: {body: el('body'), documentElement: el('html'), addEventListener() {},
      querySelector: el, querySelectorAll: () => []},
    Image: class { constructor() {images.push(this);} },
    tick: () => new Promise(setImmediate),
    fetch(url, opts = {}) {
      return new Promise(resolve => requests.push({url, body: opts.body && JSON.parse(opts.body),
        reply(data, status = 200) {resolve({ok: status < 400, status, json: async () => data});}}));
    },
  });
  ctx.window = ctx;
  for (const file of ['masks.js', 'heal.js', 'app.js']) {
    vm.runInContext(fs.readFileSync(path.join(web, file), 'utf8'), ctx, {filename: file});
  }
  requests.length = 0;      // 打开页面时自己问的语言，不算在场景里
  return vm.runInContext('(' + scenarios.toString() + ')()', ctx);
}

function scenarios() {
  const take = url => {
    const i = requests.findIndex(r => r.url === url);
    assert.ok(i >= 0, '缺少请求 ' + url);
    return requests.splice(i, 1)[0];
  };
  const project = id => ({id, name: id, items: [{id: 1, name: 'photo'}], selected: [1],
    created: '2026-01-01', thumbs: [1], n: 1, picks: 1, settings: {experience: 'expert'},
    active_version: 'v1', versions: [{id: 'v1', name: 'Base'}], edited: [], vedits: {v1: {edits: {}}}});
  function exporting() {
    P = project('A');
    PAGE = 'export';
    XP = {formats: [['jpeg', 'JPEG']], saved: [], downloads: '/out', path_sep: '/'};
    X.pid = P.id;
    X.version = 'v1';
    xSide();
  }
  function drop(target, isDir) {
    handlers.drop({preventDefault() {}, target, dataTransfer: {types: ['Files'],
      items: [{kind: 'file', webkitGetAsEntry: () => ({isDirectory: isDir})}]}});
  }
  async function importing() {
    const open = impOpen();
    take('/api/projects').reply({projects: []});
    await open;
  }
  function decode(s) {
    return s.replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&lt;/g, '<')
      .replace(/&gt;/g, '>').replace(/&amp;/g, '&');
  }
  return {
    wrong_drop_type() {
      migOpen();
      dzTake('mgC', ['bad.jpg'], [false]);
      assert.ok(!DZ.mgC.path);
      dz('style', {file: true});
      dzTake('style', ['folder'], [true]);
      assert.ok(!DZ.style.path);
      dzTake('mgF', ['bad.jpg', 'good'], [false, true]);
      assert.equal(DZ.mgF.path, 'good');
    },
    drop_outside_modal() {
      migOpen();
      const zones = ['mgC', 'mgF'].map(id => {
        dzSet(id, '/' + id);
        const z = $('#dz-' + id);
        z.dataset.dz = id;
        return z;
      });
      $('#mb').querySelectorAll = s => s === '[data-dz]' ? zones : [];
      drop($('#app'), true);
      attuneDrop(['/out']);
      assert.equal(DZ.mgC.path, '/mgC');
      assert.equal(DZ.mgF.path, '/mgF');
    },
    async delayed_bridge_after_close() {
      migOpen();
      drop({closest: () => ({dataset: {dz: 'mgC'}})}, true);
      closeM();
      attuneDrop(['/out']);
      requests.find(r => r.url === '/api/projects')?.reply({projects: []});
      await tick();
      assert.ok(!dialog && !IMPI, '关闭后改走了新建项目导入');
    },
    async picker_replaced() {
      await importing();
      const pending = impPick();
      closeM();
      migOpen();
      const other = dzPick('mgC');
      closeM();
      migOpen();
      take('/api/pickdir').reply({path: '/old'});
      take('/api/pickdir').reply({path: '/other'});
      await Promise.all([pending, other]);
      assert.equal(IMPF, '');
      assert.ok(!DZ.mgC.path);
    },
    async picker_after_export_close() {
      exporting();
      xAsk();
      const pending = dzPick('x');
      closeM();
      take('/api/pickdir').reply({path: '/stale'});
      await pending;
      assert.equal(X.base, '');
      assert.equal(dialog, null);
    },
    async double_import() {
      await importing();
      IMPF = '/in';
      impGo();
      impGo();
      assert.equal(requests.filter(r => r.url === '/api/import').length, 1);
    },
    double_nine_export() {
      P = project('A');
      showM('<button id="nX">导出</button>');
      NJ = {project: P, modal: MODAL, job: 'preview'};
      ND = {sep: '/', name: 'set'};
      DZ.nine = {path: '/out'};
      nineExp();
      if (!$('#nX').disabled) nineExp();
      assert.equal(requests.filter(r => r.url === '/api/export').length, 1);
    },
    async closed_nine_before_job_id() {
      P = project('A');
      showM('<div id="nOut"></div>');
      const start = nineGo();
      closeM();
      take('/api/nine').reply({job: 'preview'});
      await start;
      assert.equal(take('/api/job/cancel').body.job, 'preview');
    },
    async late_import_dialog() {
      const open = impOpen();
      migOpen();
      const text = $('#mb').innerHTML;
      take('/api/projects').reply({projects: []});
      await open;
      assert.ok($('#mb').innerHTML === text, '迟到的项目列表替换了学习弹窗');
    },
    async background_switch() {
      P = project('A');
      PAGE = 'cull';
      const pending = jobBg('j', 'ok');
      take('/api/import/status?job=j').reply({status: 'done', project: 'A'});
      await tick();
      const b = P = project('B');
      take('/api/project?id=A').reply(project('A'));
      await pending;
      assert.equal(P, b);
    },
    async export_leave_before_response() {
      exporting();
      const start = xGo();
      await goPage('cull');
      absent.add('#xrun');
      assert.equal(PAGE, 'cull');
      take('/api/export').reply({job: 'j'});
      await start;
      assert.ok(take('/api/import/status?job=j'));
    },
    async export_leave_after_response() {
      exporting();
      const start = xGo();
      take('/api/export').reply({job: 'j'});
      await start;
      await goPage('cull');
      absent.add('#xrun');
      take('/api/import/status?job=j').reply({status: 'done', done: 1, folder: '/out'});
      await tick();
      assert.equal(X.job.state.status, 'done');
      absent.delete('#xrun');
      await expPage();
      assert.match($('#xside').innerHTML, /导出完成/);
    },
    async sync_goes_to_ticked_photos_only() {
      P = {...project('A'), selected: [1, 2, 3, 4], items: [1, 2, 3, 4, 5].map(id => ({id, name: String(id)}))};
      PAGE = 'edit';
      E = {id: 2, tool: 'crop', d: [], m: []};
      const to = () => syncIds().join();
      assert.equal(to(), '', '没勾就不同步，不会一下子改掉全部');
      fsClick({ctrlKey: true}, 4);
      assert.equal(to(), '4');
      fsClick({shiftKey: true}, 1);
      assert.equal(to(), '1,3,4', '正在看的这张是来源，不算在内');
      fsClick({ctrlKey: true}, 3);
      assert.equal(to(), '1,4');
      msAll(true);
      assert.equal(to(), '1,3,4');
      assert.deepEqual([...P.selected], [1, 2, 3, 4], '不影响选片');
      assert.equal(requests.length, 0);
      E.tool = 'tone';
      const opening = openP('B');
      take('/api/project?id=B').reply(project('B'));
      await opening;
      assert.equal(MS.size, 0, '换了项目就清空');
    },
    async export_some_photos() {
      exporting();
      P.selected = [1, 2, 3, 4];
      P.items = [1, 2, 3, 4].map(id => ({id, name: String(id)}));
      const ids = () => xIds().join();
      assert.equal(ids(), '1,2,3,4', '默认全部');
      xAll(false);
      assert.match($('#xside').innerHTML, /disabled onclick="xAsk/);
      await xGo();
      assert.equal(requests.length, 0, '一张都没勾就不导出');
      xTick({}, 2);
      xTick({shiftKey: true}, 4);
      assert.equal(ids(), '2,3,4');
      xTick({}, 3);
      const start = xGo();
      const r = take('/api/export');
      assert.deepEqual([...r.body.ids], [2, 4]);
      r.reply({job: 'j'});
      await start;
      assert.equal(X.job.state.total, 2);
      assert.deepEqual([...P.selected], [1, 2, 3, 4], '这次不导的仍然算留下');
      X.job.state.status = 'done';
      xTick({}, 1);
      assert.equal(X.job, null, '改了勾选可以直接导下一批');
    },
    old_reason_uses_new_page_name() {
      assert.match(reasonText('地平线或竖线有点歪，调整页「裁剪」里可以一键拉直'), /修图页「裁剪」/);
    },
    async refresh_keeps_filter() {
      const items = [{id: 1, name: '1', status: 'pick'}, {id: 2, name: '2', status: 'near'}];
      const start = async (saved, want) => {
        localStorage.getItem = k => k === 'cullf' ? saved : null;
        location.hash = '#cull/A';
        filter = 'all';
        const going = startPage();
        take('/api/project?id=A').reply({...project('A'), items});
        await going;
        assert.equal(filter, want);
      };
      await start('A near', 'near');
      await start('B near', 'pick');
      await start(null, 'pick');
    },
    leaving_export_stops_small_images() {
      const dropped = [];
      document.querySelectorAll = q => q === '#xgrid img' ? [{removeAttribute: k => dropped.push(k)}] : [];
      PAGE = 'cull';
      lookOpen(1);
      assert.equal(dropped.length, 0);
      PAGE = 'export';
      lookOpen(1);
      assert.deepEqual(dropped, ['src']);
    },
    reset_leaves_crop() {
      P = project('A');
      E = {id: 1, tool: 'crop', crop: {x: 0, y: 0, w: 1, h: 1, angle: 3}, t: {}, m: [], d: [], said: [], hist: [], redo: []};
      commit = edPanel = changed = edLoad = () => {};
      edReset();
      assert.equal(E.crop, null);
      assert.equal(E.tool, 'tone', '裁剪时点重置：退出裁剪，后面的裁剪按钮不会对着空的框');
    },
    empty_kind_says_so() {
      P = {...project('A'), items: [{id: 1, name: '1', status: 'pick', group: 0}]};
      setF('star');
      assert.match($('#app').innerHTML, /还没有打星的照片/);
      setF('pick');
      assert.doesNotMatch($('#app').innerHTML, /还没有打星的照片|这一类没有照片/);
    },
    edit_lists_ticked_only() {
      P = {...project('A'), selected: [1, 3], items: [1, 2, 3].map(id => ({id, name: String(id), status: id === 2 ? 'pick' : 'rest'}))};
      E = null;
      PAGE = 'cull';
      filter = 'pick';
      const ids = () => lookList().map(i => i.id).join();
      assert.equal(ids(), '1,3', '选片页在看哪一类，不影响修图页');
      E = {id: 2};
      assert.equal(ids(), '1,3', '上次看过、已经取消勾选的不再出现');
      PAGE = 'edit';
      assert.equal(ids(), '1,2,3', '正在看的这张总在');
    },
    export_count() {
      exporting();
      X.job = {id: 'j', state: {status: 'done', done: 3, failed_total: 2, failed: ['a', 'b']}};
      const text = xRun().replace(/<[^>]+>/g, '');
      assert.ok(text.includes('导出完成：1 张'), text);
    },
    async export_retry() {
      exporting();
      X.job = {id: 'j', state: {status: 'done', done: 3, saved: 2, failed_total: 1, failed: ['a'], left: 1}};
      assert.match(xRun(), /xRetry\(\)/);
      const p = xRetry(); const r = take('/api/export/retry'); assert.equal(r.body.job, 'j');
      r.reply({job: 'k'}); await p; assert.ok(X.job.id === 'k' && xBusy());
      take('/api/import/status?job=k').reply({status: 'done', done: 1, saved: 1, failed_total: 0, left: 0}); await tick();
      assert.ok(!xRun().includes('xRetry'));
    },
    async deleted_project_card() {
      const current = P = project('A');
      const open = openP('B');
      PAGE = 'home';
      take('/api/project?id=B').reply({error: '找不到请求的资源'}, 404);
      await tick();
      take('/api/projects').reply({projects: [], experience: 'expert'});
      await open;
      assert.ok(P === current && PAGE === 'home', '打不开就留在主页，并刷新列表');
    },
    escaped_names() {
      const name = "a'\"\\&<b>&quot;";
      P = project('A');
      P.name = P.versions[0].name = name;
      HOME = {projects: [P]};
      rolls();
      const html = $('#rolls').innerHTML + verBtn();
      assert.ok(!html.includes('&<b>'));
      const calls = [];
      const record = (id, label) => calls.push([id, label]);
      // 首页每个项目的菜单：打开、重命名、删除
      ren = delP = record;
      ctxMenu = (e, items) => {
        assert.equal(items.filter(x => x !== '-').length, 3);
        for (const x of [items[1], items.at(-1)]) x[1]();
      };
      for (const [, code] of html.matchAll(/(?:onclick|ondblclick)="([^"]*)"/g)) {
        if (!/(?:rollMenu|verRen)\(/.test(code)) continue;
        Function('verRen', 'event', decode(code))(record, {currentTarget: {matches: () => false}});
      }
      assert.deepEqual(calls, [['A', name], ['A', name], ['v1', name]]);
      verDel(P.versions[0]);
      assert.ok($('#mb').innerHTML.includes(esc(name)));
    },
    preview_keys() {
      exporting();
      const e = P.vedits.v1.edits[1] = {masks: [], heal: []};
      const url = () => lookURLof(1, 440);
      const plain = url();
      assert.doesNotMatch(plain, /[?&](p|ver|k)=/);
      e.masks.push({id: 'm', ops: {exposure: .4}});
      const a = url();
      e.masks[0].ops.exposure = .5;
      const b = url();
      e.masks = [];
      e.heal.push({p: [.2, .2], r: .01});
      const c = url();
      e.heal[0].p[0] = .25;
      assert.equal(new Set([plain, a, b, c, url()]).size, 5);
      e.heal = [];
      assert.equal(url(), plain);
    },
    async mask_changed_while_syncing() {
      E = {id: 1, m: [{id: 'm', ops: {exposure: .5}}], d: [], hist: [], t: {}};
      const first = maskSync();
      E.m[0].ops.exposure = .6;
      take('/api/mask/draft').reply({token: 'v1'});
      await first;
      const second = maskSync();
      take('/api/mask/draft').reply({token: 'v2'});
      await second;
      assert.match(edURL(false), /&m=v2/);
      assert.equal(E.mj, draftOf(E));
    },
    async editor_bad_photo() {
      E = {id: 1, m: [], d: [], t: {}, style: 'Base', s: 1};
      $('#eimg').src = '/look/1?w=1400';
      E.t.exposure = .5;
      edFetch(false);
      const pending = images[0].onerror();
      take(images[0].src).reply({error: '文件损坏'}, 500);
      await pending;
      assert.match($('#edmiss').innerHTML + $('#toast').textContent, /文件损坏/);
    },
    strip_grows_without_moving() {
      for (const n of [0, 1, 2, 7, 30]) {
        assert.deepEqual([...stripOrder(n)].sort((a, b) => a - b), Array.from({length: n}, (_, i) => i));
      }
      assert.deepEqual([...stripOrder(30)].slice(0, 3), [0, 29, 14]);
    },
    async opens_on_recommended() {
      const item = (id, status) => ({id, name: 'p' + id, group: id, status, stars: 0, why: []});
      const open = async (id, items) => {
        const done = openP(id);
        take('/api/project?id=' + id).reply({...project(id), items});
        await done;
        return filter;
      };
      assert.equal(await open('A', [item(1, 'pick'), item(2, 'near')]), 'pick');
      filter = 'near';
      assert.equal(await open('A', [item(1, 'pick')]), 'near');
      assert.equal(await open('B', [item(1, 'near')]), 'all');
    },
    all_projects_broken() {
      HOME = {projects: [], broken: 2};
      rolls();
      assert.match($('#rolls').innerHTML, /损坏/);
    },
    async bilingual_controls() {
      for (const lang of ['en', 'zh']) {
        applyLanguage({language: lang, messages: lang === 'en' ? en : {}});
        migOpen();
        const parts = [$('#mb').innerHTML, ...Object.values(maskKinds()), ...Object.values(MODES())];
        closeM();
        await importing();
        parts.push($('#mb').innerHTML);
        closeM();
        exporting();
        xAsk();
        parts.push($('#mb').innerHTML, $('#xside').innerHTML, stopIn({cancelling: true}));
        closeM();
        const cache = cacheOpen();
        take('/api/cache').reply({thumbs: 67, ai: 1});
        await cache;
        parts.push($('#mb').innerHTML);
        closeM();
        for (const s of parts) {
          const text = s.replace(/<\/?[a-zA-Z][^>]*>/g, '');
          assert.equal(/[一-鿿]/.test(text), lang === 'zh', text);
        }
      }
    },
  };
}

(async () => {
  let failed = 0, now = '';
  // 场景卡住时 Node 会安静地以 0 退出，后面的都没跑；先当作失败，全部跑完才改回来
  process.exitCode = 1;
  process.on('exit', () => {if (now) console.error('FAIL', now, '没有跑完');});
  for (const key of Object.keys(page())) {
    now = key;
    try {
      await page()[key]();
      console.log('PASS', key);
    } catch (e) {
      failed++;
      console.error('FAIL', key, e.stack);
    }
  }
  now = '';
  process.exitCode = failed ? 1 : 0;
})();
