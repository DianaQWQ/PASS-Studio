const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const elements = {};
function element(id) {
  return elements[id] ??= {
    style: {}, classList: {toggle() {}, add() {}, remove() {}},
    addEventListener() {}, querySelectorAll() {return []}, contains() {return false}
  };
}
const context = {
  document: {getElementById: element, querySelector: () => null},
  window: {PASSTheme: {defaultAppearance: () => ({})}, matchMedia: () => ({}), addEventListener() {}}
};
const source = fs.readFileSync(require.resolve('../frontend/studio.js'), 'utf8');
vm.runInNewContext(source.replace(/\}\)\(\);\s*$/,
  'Object.assign(window, {state, renderUpdates, renderToolModal}); })();'), context);
const {state, renderUpdates, renderToolModal} = context.window;
const release = {tag:'v1.2.3', asset:{name:'tool.zip', size:1024, digest:'sha256:example'}};
const remote = {ok:true, releases:[release]};
const tool = {kind:'pass', source:'managed', config:{}, dev:{}, id:'tool', name:'Tool', repo:'repo',
  activeVersion:'v1.2.3', managed:{current:'v1.2.3', versions:[{active:true, version:'v1.2.3'}]}, local:{versions:[]}, remote};
state.tools = [tool];
state.modalToolId = tool.id;
state.selfUpdate = {currentVersion:'1.2.3', remote};
state.runtime = {portableReady:true, release:'v1.2.3'};
state.runtimeRemote = remote;
function card(changes = {}) {
  state.tools = [{...tool, ...changes}];
  renderUpdates();
  return element('updates-list').innerHTML;
}
assert.match(card(), /已是最新版本/);
assert.doesNotMatch(card(), /data-upd-install/);
assert.match(element('self-update-slot').innerHTML, /已是最新版本/);
assert.match(element('runtime-status').textContent, /已是最新版本/);
assert.doesNotMatch(element('self-update-slot').innerHTML, /self-upd-dl/);
renderToolModal(true);
assert.match(element('tm-body').innerHTML, /id="tm-reinstall"/);
assert.match(card({activeVersion:'未安装', managed:{versions:[]}}), />安装 v1.2.3/);
assert.match(card({activeVersion:'v1.2.2'}), /更新至 v1.2.3/);
assert.match(card({activeVersion:'v1.2.4'}), /本地版本较新/);
assert.doesNotMatch(card({activeVersion:'v1.2.4'}), /data-upd-install/);
assert.match(card({source:'local', activeVersion:'本地版'}), /安装并切换至托管版/);
for (const changes of [{remote:null}, {remote:{ok:false}}, {remote:{ok:true,releases:[]}},
  {installTask:{state:'installing'}}, {activeVersion:'v1.0.0',remote:{ok:true,releases:[{tag:'v1.2.3',asset:{}}]}}]) {
  assert.doesNotMatch(card(changes), /已是最新版本|data-upd-install/);
}
state.selfUpdate.currentVersion='1.2.2';
card();
assert.match(element('self-update-slot').innerHTML, /下载升级 v1.2.3/);
console.log('Update cards and reinstall controls passed');
