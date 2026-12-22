// 用可控的请求和计时器驱动实际网页脚本，无需服务或照片。
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const nodes = new Map();
const requests = [];
const timers = new Map();
let timer = 0;
const context = vm.createContext({
  assert, requests, timers, URLSearchParams, addEventListener() {},
  localStorage: {getItem: () => null, setItem() {}},
  matchMedia: () => ({matches: false}),
  document: {
    documentElement: {dataset: {}}, addEventListener() {},
    querySelectorAll: () => [],
    querySelector(selector) {
      if (!nodes.has(selector)) {
        const classes = new Set();
        nodes.set(selector, {innerHTML: '', textContent: '', style: {}, focus() {},
          addEventListener() {}, contains: () => false, querySelectorAll: () => [],
          querySelector: s => context.document.querySelector(s),
          setAttribute(k, v) {this[k] = v;},
          classList: {add: x => classes.add(x), remove: x => classes.delete(x),
            contains: x => classes.has(x)}});
      }
      return nodes.get(selector);
    },
  },
  location: {search: '', hash: ''}, history: {replaceState() {}},
  setTimeout(fn) {timers.set(++timer, fn); return timer;},
  clearTimeout(id) {timers.delete(id);},
  tick: () => new Promise(setImmediate),
  fetch(url, options) {
    return new Promise(resolve => requests.push({
      url, body: options.body && JSON.parse(options.body),
      reply(data, status = 200) {
        resolve({ok: status >= 200 && status < 300, status, json: async () => data});
      },
    }));
  },
});
context.window = context;
const app = path.join(__dirname, '..', 'attune', 'web', 'app.js');
for (const f of [path.join(path.dirname(app), 'masks.js'), path.join(path.dirname(app), 'heal.js'), app]) vm.runInContext(fs.readFileSync(f, 'utf8'), context, {filename: f});

function fixture() {
  const project = (id, version = 'v1') => ({id, active_version: version,
    name: id, items: [{id: 1}, {id: 2}], settings: {experience: 'expert'},
    selected: [1, 2], edits: {}, edited: [], versions: [{id: version, name: version}],
    vedits: {[version]: {edits: {}}}});
  const take = url => {
    const i = requests.findIndex(r => r.url === url);
    assert.ok(i >= 0, '缺少请求 ' + url);
    return requests.splice(i, 1)[0];
  };
  const pending = url => requests.some(r => r.url === url);
  const startEdit = async () => {
    P = project('A');
    window.STY = [{name: '本色'}];
    edFrame = edPanel = edStrip = edLoad = () => {};
    await lookOpen(1);
    E.t = {exp: 1};
    E.dirty = true;
  };
  const startExport = () => {
    P = project('A');
    XP = {formats: [['jpeg', 'JPEG']], saved: [], downloads: '导出', path_sep: '/'};
    xSide();
  };

  return {
    async late_toggle_keeps_current_project() {
      P = project('A');
      PAGE = 'cull';
      const toggle = tog(1);
      const opening = openP('B');
      take('/api/project?id=B').reply(project('B'));
      await opening;
      take('/api/toggle').reply({selected: [2]});
      await toggle;
      assert.deepEqual(P.selected, [1, 2]);
    },
    async late_export_folder_after_profile_switch() {
      startExport();
      xAsk();
      const choosing = dzPick('x');
      xReset();
      startExport();
      take('/api/pickdir').reply({path: '之前档案的目录'});
      await choosing;
      assert.equal(X.base, '');
    },
    async late_plan_save() {
      startExport();
      const saving = xPlanSaveAs('旧方案');
      xReset();
      startExport();
      take('/api/export/plans').reply({saved: [{name: '旧方案'}]});
      await saving;
      assert.equal(XP.saved.length, 0);
      assert.equal(X.plan, '');
    },
    async late_plan_delete() {
      startExport();
      X.plan = '旧方案';
      const deleting = xPlanDelGo();
      xReset();
      startExport();
      take('/api/export/plans').reply({last: {artist: '上一位使用者'}});
      await deleting;
      assert.equal(XP.last, undefined);
    },
    async plan_delete_failure() {
      startExport();
      X.plan = '保留';
      const deleting = xPlanDelGo();
      take('/api/export/plans').reply({error: '不能删除'}, 400);
      await deleting;
      assert.equal(X.plan, '保留');
      assert.match($('#mb').innerHTML, /不能删除/);
    },
    async late_export_start_after_profile_switch() {
      startExport();
      X.artist = '原使用者';
      const starting = xGo();
      xReset();
      startExport();
      take('/api/export').reply({job: 'previous'});
      await starting;
      assert.equal(X.job, null);
      assert.equal(XP.last, undefined);
    },
    async late_plans_after_profile_switch() {
      P = project('A');
      PAGE = 'cull';
      const opening = expPage();
      xReset();
      startExport();
      const active = XP;
      take('/api/export/plans').reply({...active, downloads: '之前档案的目录'});
      await opening;
      assert.equal(XP, active);
    },
    async unreadable_plans_show_error() {
      P = project('A');
      PAGE = 'cull';
      const opening = expPage();
      take('/api/export/plans').reply({error: '暂时无法读取'}, 500);
      await opening;
      assert.match($('#mb').innerHTML, /暂时无法读取/);
      assert.equal(XP, null);
      assert.equal(PAGE, 'cull');
    },
    async readonly_quiz_shows_error() {
      P = project('A');
      Q = {ans: [{chosen: 0}]};
      showM('提交中');
      const submitting = quizEnd();
      take('/api/quiz').reply({error: '这是只读的参考档案'}, 400);
      await submitting;
      assert.match($('#mb').innerHTML, /只读/);
    },
    async look_save_version_conflict() {
      await startEdit();
      const saving = edSave(false);
      const save = take('/api/look/choose');
      assert.equal(save.body.version, 'v1');
      save.reply({error: '调色版本已变更'}, 409);
      await tick();
      assert.ok(pending('/api/project?id=A'));
      assert.equal(P.edits[1], undefined);
      take('/api/project?id=A').reply(project('A', 'v2'));
      await saving;
      assert.equal(P.active_version, 'v2');
      assert.equal(E.id, 1);
      assert.deepEqual(E.t, {});
      assert.match($('#mb').innerHTML, /调色版本.*刷新/);
    },
    async nine_job_does_not_follow_project() {
      P = project('A');
      PAGE = 'cull';
      window.STY = [{name: '本色'}];
      await nineOpen();
      const generating = nineGo();
      take('/api/nine').reply({job: 'nine-A'});
      await generating;
      take('/api/import/status?job=nine-A').reply({stage: '完成', captions: [], ids: [1]});
      await tick();
      take('/api/export/plans').reply({downloads: 'D:/下载', path_sep: '/'});
      await tick();
      const exporting = nineExp();
      const first = take('/api/export');
      assert.equal(first.body.folder, 'D:/下载/A 九图');
      assert.equal(first.body.project, 'A');
      assert.equal(first.body.nine, 'nine-A');
      first.reply({error: '测试结束'});
      await exporting;
      const again = nineGo();
      take('/api/nine').reply({job: 'late-A'});
      await again;
      closeM();
      const opening = openP('B');
      take('/api/project?id=B').reply(project('B'));
      await opening;
      take('/api/import/status?job=late-A').reply({stage: '完成', captions: [], ids: [1]});
      await tick();
      const stale = nineExp();
      assert.equal(pending('/api/export'), false);
      assert.equal(NJ, null);
      await stale;
    },
    async background_migration_leaves_new_modal_alone() {
      migOpen();
      DZ.mgC.path = 'D:/原片'; DZ.mgF.path = 'D:/成片';
      const starting = migGo();
      take('/api/migrate').reply({job: 'migration'});
      await starting;
      const poll = take('/api/import/status?job=migration');
      closeM();
      impOpen();
      const html = $('#mb').innerHTML;
      poll.reply({stage: '学习中'});
      await tick();
      assert.equal($('#mb').innerHTML, html);
      assert.equal(timers.size, 0);
    },
    async closed_import_stays_on_current_project() {
      const opened = impOpen();
      take('/api/projects').reply({projects: [{id: 'A', name: 'A', n: 2}]});
      await opened;
      IMPF = 'D:/photos';
      const starting = impGo();
      take('/api/import').reply({job: 'import'});
      await starting;
      const poll = take('/api/import/status?job=import');
      closeM();
      const opening = openP('B');
      take('/api/project?id=B').reply(project('B'));
      await opening;
      poll.reply({stage: '完成', project: 'A'});
      await tick();
      assert.equal(pending('/api/project?id=A'), false);
      assert.equal(P.id, 'B');
    },
    async closed_sync_ignores_late_project_refresh() {
      await startEdit();
      MS.add(2);
      const starting = lookSync();
      take('/api/look/choose').reply({ok: true});
      await tick();
      const sync = take('/api/sync');
      assert.equal(sync.body.version, 'v1');
      sync.reply({job: 'sync'});
      await starting;
      take('/api/import/status?job=sync').reply({stage: '完成', done: 1});
      await tick();
      const refreshing = take('/api/project?id=A');
      closeM();
      const opening = openP('B');
      take('/api/project?id=B').reply(project('B'));
      await opening;
      impOpen();
      const html = $('#mb').innerHTML;
      refreshing.reply(project('A'));
      await tick();
      assert.equal(P.id, 'B');
      assert.equal($('#mb').innerHTML, html);
    },
    async white_balance_cannot_change_next_photo() {
      await startEdit();
      E.dirty = false;
      npt = () => ({x: 0.5, y: 0.5});
      const sampling = wbAt({});
      await lookOpen(2);
      take('/api/wb?id=1&style=' + encodeURIComponent('本色') + '&s=1&x=0.5&y=0.5')
        .reply({temp: 10, tint: -5});
      await sampling;
      assert.deepEqual(E.t, {});
      assert.equal(E.dirty, false);
    },
    async text_tweak_cannot_change_next_photo() {
      await startEdit();
      E.dirty = false;
      $('#ltw').value = '亮一点';
      const tweaking = lookTweak();
      await lookOpen(2);
      take('/api/tweak').reply({ops: {exp: 2}, understood: ['亮一点'], unknown: []});
      await tweaking;
      assert.deepEqual(E.t, {});
      assert.equal(E.dirty, false);
    },
    async save_failure_preserves_edits_for_retry() {
      await startEdit();
      for (const [data, status] of [[{error: '磁盘写入失败'}, 200], [{}, 500]]) {
        const leaving = goPage('cull');
        take('/api/look/choose').reply(data, status);
        await leaving;
        assert.equal(PAGE, 'edit');
        assert.equal(E.dirty, true);
        assert.equal(E.t.exp, 1);
        assert.equal(P.edits[1], undefined);
        assert.match($('#mb').innerHTML, /保存失败.*重试/);
        closeM();
      }
      const leaving = goPage('cull');
      take('/api/look/choose').reply({ok: true});
      await leaving;
      assert.equal(PAGE, 'cull');
      assert.equal(E.dirty, false);
      assert.equal(P.edits[1].tweak.exp, 1);
    },
    custom_export_size_matches_input() {
      startExport();
      xSet('size', X.custom);
      const html = $('#xside').innerHTML;
      const [, handler] = html.match(/type="number"[^>]*onchange="([^"]+)"/);
      for (const [value, size] of [['100', 320], ['15000', 12000], ['', 2400], ['320.8', 320]]) {
        const input = {value};
        Function(handler).call(input);
        assert.equal(Number(input.value), size);
        assert.equal(xPlan().size, size);
        assert.equal(X.custom, size);
      }
    },
    async history_labels_and_jump() {
      await startEdit();
      E.hist = []; E.redo = []; E.t = {}; commit();
      E.t = {exposure: 0.3}; commit();
      E.t = {exposure: 0.3, contrast: 0.2}; commit();
      E.m = [{id: 'm', parts: []}]; commit();
      assert.deepEqual(E.hist.map((s, i) => histLabel(E.hist[i - 1], s)), ['打开时', '曝光 0.30', '对比度 20', '蒙版']);
      histGo(1);
      assert.deepEqual(E.t, {exposure: 0.3});
      assert.equal(E.hist.length, 2);
      assert.equal(E.redo.length, 2);
      redo();
      assert.deepEqual(E.t, {exposure: 0.3, contrast: 0.2});
      histGo(9);
      assert.equal(E.hist.length, 3);
    },
    mask_hint_offers_learned_sky() {
      MHINT = {sky_inv: {ops: {exposure: 0.25, dehaze: 0.1}, n: 4}};
      const m = {ops: {}, invert: true, parts: [{kind: 'sky', on: true}]};
      assert.match(maskHint(m), /曝光 \+0\.25、去除薄雾 \+10（4 张）/);
      assert.equal(maskHint({...m, invert: false}), '');
      assert.equal(maskHint({...m, ops: {exposure: 1}}), '');
    },
    async drop_goes_to_the_open_dialog() {
      migOpen();
      const both = [DZ.mgC, DZ.mgF];
      dzTake('mgC', ['D:/a.jpg'], [false]);                  // 这里要文件夹，放文件不收
      assert.equal(both[0].path, undefined);
      dzTake('mgC', ['D:/a.jpg', 'D:/原片'], [false, true]);
      dzTake('mgF', ['D:/成片'], []);                        // 认不出类型时照收，后台再检查
      assert.deepEqual(both.map(z => z.path), ['D:/原片', 'D:/成片']);
      const files = [];
      dz('one', {file: true, keep: false, on: p => files.push(p)});
      dzTake('one', ['D:/x'], [true]);
      dzTake('one', ['D:/x.cube'], [false]);
      assert.deepEqual(files, ['D:/x.cube']);
      assert.equal(DZ.one.path, undefined);
    },
    async export_preview_carries_masks_and_heal() {
      startExport();
      P.vedits.v1.default = {style: '本色', strength: 1};
      X.version = 'v1';
      assert.doesNotMatch(lookURLof(1, 440), /&p=/);
      P.vedits.v1.edits[1] = {style: '本色', strength: 1, masks: [{id: 'a'}]};
      const one = lookURLof(1, 440);
      assert.match(one, /&p=A&ver=v1&k=/);
      P.vedits.v1.edits[1].masks[0].invert = true;
      assert.notEqual(lookURLof(1, 440), one);               // 改过蒙版，地址也要变，不然浏览器用旧图
    },
    async export_requires_an_output() {
      startExport();
      xSetFmt('none');                                   // 不导出成片：原片自动换成「复制 RAW」，也不再给「不复制」这一项
      assert.equal(X.originals, 'raw');
      assert.doesNotMatch($('#xside').innerHTML, /不复制原片/);
      assert.doesNotMatch(xRun(), /disabled/);
      X.originals = 'none';                              // 万一什么都不写出（比如旧的存档方案），导出按钮仍然拦住
      assert.match(xRun(), /disabled onclick="xAsk/);
      const exporting = xGo();
      assert.equal(pending('/api/export'), false);
      await exporting;
      xSetFmt('jpeg');
      assert.match($('#xside').innerHTML, /不复制原片/);
    },
  };
}

context.scenario = process.argv[2];
const run = vm.runInContext('(' + fixture.toString() + ')()[scenario]()', context);
Promise.resolve(run).then(() => console.log('OK'), error => {
  console.error(error);
  process.exitCode = 1;
});
