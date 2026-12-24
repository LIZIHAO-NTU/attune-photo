// 复用第四轮的模拟页面和操作函数，不启动浏览器或服务器。
const fs = require('node:fs');
const base = fs.readFileSync(__dirname + '/retest4.js', 'utf8');
const setup = base.slice(0, base.indexOf('  async function switchingUser()'));
const page = new Function('require', '__dirname', setup + `
  return (${scenarios.toString()})({edit, runTimer, take, project, turn, sync, status, fresh, syncedProject, wrote, exporting});
}
return page;`)(require, __dirname);

function scenarios({edit, runTimer, take, project, turn, sync, status, fresh, syncedProject, wrote, exporting}) {
  hist = clipDraw = peakDraw = () => {};
  const last = (w, id = 1) => images.findLast(i => i.src?.startsWith('/look/' + id + '?') && i.src.includes('w=' + w));
  async function show(im, w = 1400) {
    Object.assign(im, {naturalWidth:w, naturalHeight:Math.round(w * 2 / 3)});
    await im.onload();
  }
  async function open() {
    await edit();
    await show(last(1400));
  }
  return {
    async 放大等原图时调曝光() {
      await open();
      zoomAt(4, 400, 300);
      runTimer(Z.t);
      const old = last('full');
      setT('exposure', .4, true);
      await show(last(1400));
      runTimer(Z.t);
      runTimer(Z.p);
      await show(old, 5400);
      runTimer(Z.t);
      const now = last('full');
      if (now !== old) await show(now, 5400);
      assert.ok(Z.hi && $('#eimg').src === edURL(true), $('#eimg').src);
    },
    async 翻片时旧清晰图晚到() {
      await open();
      loadMid();
      const mid = last(2780);
      loadHi();
      const hi = last('full');
      await lookOpen(2);
      await show(last(1400, 2));
      await show(mid, 2780);
      await show(hi, 5400);
      assert.equal($('#eimg').src, edURL(false));
      assert.equal(E.id, 2);
    },
    async 预读转放大() {
      await open();
      runTimer(Z.p);
      const hi = last('full');
      zoom100();
      assert.equal(last('full'), hi);
      await show(hi, 5400);
      assert.ok(Z.hi && $('#eimg').src === hi.src);
    },
    async 预读后裁剪和蒙版() {
      await open();
      P.edits[2] = {style:'本色', tweak:{exposure:.3}, crop:{x:.1,y:0,w:.8,h:1,angle:0},
        masks:[{id:'a', parts:[], tweak:{exposure:.2}}]};
      finPut([2]);
      const bg = last(1400, 2);
      assert.ok(bg.src.includes('&p=A&ver=v1') && bg.src.includes('&c='));
      await show(bg);
      await lookOpen(2);
      assert.equal($('#eimg').src, bg.src);
      take('/api/mask/draft').reply({token:'new'});
      await tick();
      await show(last(1400, 2));
      assert.ok($('#eimg').src.includes('&m=new'));
      loadMid();
      const mid = last(2780, 2);
      setTool('crop');
      await show(last(1400, 2));
      await show(mid, 2780);
      assert.ok(!$('#eimg').src.includes('&c=') && $('#eimg').src.includes('&m=new'));
    },
    async 旋转丢弃旧预览() {
      await open();
      loadMid();
      const mid = last(2780);
      const {done, refresh} = await turn();
      refresh.reply(project());
      await done;
      await show(last(1400));
      await show(mid, 2780);
      assert.ok($('#eimg').src.includes('&rv=1'));
    },
    async 连点重试再重试() {
      await exporting();
      X.job = {id:'old',state:{status:'error',error:'空间不足',left:2}};
      const retry = xRetry();
      await xRetry();
      take('/api/export/retry').reply({job:'new'});
      await retry;
      assert.ok(!requests.some(r => r.url === '/api/export/retry'));
      status('new').reply({status:'error',error:'空间不足',left:1});
      await tick();
      const next = xRetry(), r = take('/api/export/retry');
      assert.equal(r.body.job, 'new');
      r.reply({job:'last'});
      await next;
      assert.equal(X.job.id, 'last');
    },
    async 大图快速切换() {
      P = project(); PAGE = 'cull'; window.devicePixelRatio = 1;
      const st = $('#bgst');
      st.clientWidth = 900; st.clientHeight = 600;
      st.replaceChildren = im => {st.image = im; im.style = {}};
      st.querySelector = () => st.image;
      bigOpen(1, [1, 2, 3]);
      bigZoom();
      bigStep(1);
      const full = id => images.find(i => i.src === '/full/' + id);
      await show(full(2), 5400);
      await show(full(1), 5400);
      await show(images.find(i => i.src === '/thumb/2?s=2000'), 2000);
      assert.equal(st.image, full(2));
    },
    async 同步后马上改目标() {
      await sync();
      closeM();
      await lookOpen(2);
      setT('contrast', .2);
      status('s').reply({status:'done',done:1,wrote});
      await tick();
      fresh().reply(syncedProject({exposure:.5}));
      await tick();
      assert.ok(E.t.exposure === .5 && E.t.contrast === .2);
      for (let i = 0; i < 4 && LD.busy; i++) await show(images.findLast(im => im.src?.startsWith('/look/')));
      assert.equal($('#eimg').src, edURL(false));
    },
    async 离开后不再预读() {
      await open();
      finPut([2, 3]);
      const bg = last(1400, 2);
      await goHome();
      const count = images.length;
      await show(bg);
      runTimer(FINT);
      runTimer(Z.p);
      assert.equal(images.length, count);
    },
  };
}

(async () => {
  for (const name of Object.keys(page())) {
    try {
      await page()[name]();
      console.log('PASS', name);
    } catch (e) {
      console.error('FAIL', name, e);
      process.exitCode = 1;
    }
  }
})();
