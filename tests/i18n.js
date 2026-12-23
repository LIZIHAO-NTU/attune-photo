// 用最小的页面对象运行真实网页脚本，不需要用户的照片或浏览器档案。
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const web = path.join(__dirname, '../attune/web');
const en = JSON.parse(fs.readFileSync(path.join(web, 'i18n/en.json'), 'utf8'));
const elements = new Map();
function element(key) {
  if (!elements.has(key)) {
    const classes = new Set();
    elements.set(key, {
      style: {}, dataset: {}, focus() {}, scrollIntoView() {}, addEventListener() {},
      contains: () => false, querySelector: element, querySelectorAll: () => [],
      setAttribute(k, v) { this[k] = v; },
      classList: {add: k => classes.add(k), remove: k => classes.delete(k),
        contains: k => classes.has(k), toggle() {}},
    });
  }
  return elements.get(key);
}
const context = vm.createContext({
  assert, URLSearchParams, navigator: {language:'en-US'}, Image: class {},
  addEventListener() {}, location: {hash:'',search:''}, history: {replaceState() {}},
  document: {...element('doc'), documentElement: element('html'), getElementById:element},
  localStorage: {getItem: () => null, setItem() {}}, matchMedia: () => ({matches:false}),
  setTimeout, clearTimeout,
  async fetch(url, opts) {
    const language = opts.body ? JSON.parse(opts.body).language : 'zh';
    const data = {
      '/api/language': {language, first: !opts.body, messages: language==='en'?en:{},
        languages:{zh:'中文',en:'English'}},
      '/api/projects': {projects:[],profile:'default'},
      '/api/styles': [{name:'本色',builtin:true},{name:'高光'}],
      '/api/cache': {thumbs:0,ai:0},
      '/api/models': {dir:'/m',free:9e9,job:null,items:[{key:'cull',size:1,ready:true,own:true},{key:'people',size:1,ready:false,own:false},{key:'denoise',size:1,ready:false,own:false}]},
      '/api/profile': {current:'照片',profiles:['照片'],users:[{name:'照片',label:'照片',avatar:''}],slots:['默认'],styles:[],settings:{}},
    };
    return {json: async () => data[url]};
  }
});
context.window = context;
for (const f of ['masks.js','heal.js','app.js']) vm.runInContext(fs.readFileSync(path.join(web,f),'utf8'), context);
async function check() {
  assert.match($('#mb').innerHTML,/中文.*English/);
  assert.match($('#mb').innerHTML,/value="en" checked/);
  const change = async lang => {
    $(dialog.first?'#mb input:checked':'#language').value=lang;
    await changeLanguage({});
  };
  await change('en');
  assert.match($('#mb').innerHTML,/Have you edited photos before/);
  assert.equal(document.title,'Attune Photo');
  assert.equal(document.documentElement.lang,'en');
  closeM();
  assert.equal(t('导出 {n} 张',{n:1}),'Export 1 photo');
  assert.equal(t('导出 {n} 张',{n:0}),'Export 0 photos');
  assert.equal(t('缺少 {n}',{n:'{m}'}),'缺少 {m}');
  assert.equal(reasonText('技术提示：大面积过曝（31%）'),'Technical note: Large areas of blown highlights (31%)');
  assert.equal(reasonText('旧版未记录的理由'),'旧版未记录的理由');
  assert.equal(tweakText('更冷（一点）'),'Cooler (a little)');
  for (const help of Object.values(HELP)) assert.doesNotMatch(help(),/[一-鿿]/);
  await profOpen();
  assert.match($('#mb').innerHTML,/aria-label="Language"/);
  assert.match($('#mb').innerHTML,/Default/);
  await userOpen();
  assert.match($('#mb').innerHTML,/照片/);
  await profOpen();
  assert.match($('#mb').innerHTML,/>高光</);
  closeM();
  P={id:'1',name:'曝光',items:[{id:1,name:'暖',status:'pick',group:0}],settings:{experience:'expert'},
    active_version:'v1',versions:[{id:'v1',name:'本色'}],selected:[1],edited:[],edits:{}};
  render();
  assert.match($('#app').innerHTML,/Faithful/);
  assert.match($('#app').innerHTML,/>曝光</);
  await lookOpen(1);
  const editor=E;
  E.t.exposure=.4;
  E.dirty=true;
  assert.match($('#panel').innerHTML,/Exposure/);
  assert.match($('#app').innerHTML,/aria-label="Undo"/);
  assert.match($('#app').innerHTML,/aria-label="Compare side by side"/);
  assert.equal(versionName({id:'v1',name:'本色',user_named:true}),'本色');
  assert.equal(versionName({id:'v2',name:'高光'}),'高光');
  assert.equal(styleName('高光'),'高光');
  languageOpen();
  await change('zh');
  assert.equal(editor,E);
  assert.equal(E.t.exposure,.4);
  assert.equal(E.dirty,true);
  assert.equal(E.style,'本色');
  assert.match($('#panel').innerHTML,/曝光/);
  languageOpen();
  await change('en');
  assert.match(cropPanel(),/Straighten/);
  XP={formats:[['jpeg','JPEG','无损，适合网页和设计稿']],downloads:'tmp',path_sep:'/',saved:[]};
  await expPage();
  assert.match($('#xside').innerHTML,/Lossless/);
  X.job={state:{status:'done',stage:'Done',done:1,folder:'out'}};
  assert.match(xRun(),/Export complete/);
  assert.equal(jobStatus({stage:'完成',status:'error'}),'error');
}
setImmediate(async () => {
  await vm.runInContext('('+check.toString()+')()',context);
});
