const $=byId, q=s=>document.querySelector(s), all=s=>[...document.querySelectorAll(s)];
const escapeHtml=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const label=(id,text)=>$(id).textContent=text;
const fileName=s=>String(s||'').split('::').at(-1).split(/[/\\]/).filter(Boolean).at(-1)||'';
const fmt=n=>n==null?'—':n.toLocaleString('zh-CN');
const statuses={checking:'校验中',queued:'待运行',running:'运行中',input:'准备样本',prediction:'预测建库',search:'谱库搜库',done:'已完成',cancelled:'已取消',failed:'失败',review:'待复核'};
const tone=s=>({done:'complete',failed:'failed',running:'running',review:'checking',checking:'checking'}[s]||'');
const numbers={ms1:['MS1 质量精度 (ppm)',15],ms2:['MS2 质量精度 (ppm)',15],window:['扫描窗 (点)',0],fdr:['前体 FDR (%)',1],low:['前体 m/z 下限',0],high:['前体 m/z 上限',0]};
const flags={cam:'固定 CAM (C)',excision:'去起始 M',oxidation:'氧化 (M)',nAc:'蛋白 N 端乙酰化',contaminants:'cRAP 污染物库',mbr:'多样本 MBR'};
const fields=['name','engine','fasta','destination','threads','jobs',...Object.keys(numbers)];
let api,ps=[],cores=1,live=null,running=false,pending=false,checking=false,records=[],details=null,view='search',draft=[],choices=[],dirs=[],timer,lastKey='',logKey='',logText='',sampleTotal=0;
function notice(s,ok=false){
 const n=$('notice');n.hidden=!s;n.classList.toggle('ok',ok);n.classList.toggle('error',!ok);n.querySelector('span').textContent=s?.message||s||'';
 clearTimeout(timer);if(ok)timer=setTimeout(()=>n.hidden=true,6500);
}
window.addEventListener('unhandledrejection',e=>notice(e.reason));
q('#notice button').onclick=()=>notice('');
function ask(title,body,action){
 label('ask-title',title);label('ask-message',body);label('ask-ok',action);const d=$('ask');d.returnValue='';d.showModal();
 return new Promise(resolve=>d.addEventListener('close',()=>resolve(d.returnValue==='yes'),{once:true}))
}
$('ask-ok').onclick=()=>$('ask').close('yes');
all('[data-close]').forEach(b=>b.onclick=()=>b.closest('dialog').close(''));
function openSettings(tab='engine'){
 $('settings').hidden=false;selectSettingsTab(tab);
 $('cpu-edit').value=$('threads').value;$('jobs-edit').value=$('jobs').value;
}
function closeSettings(){const open=!$('settings').hidden;$('settings').hidden=true;if(open){sync();checkEngine()}}
function navigate(where){
 closeSettings();view=where;const inSearch=where==='search';
 $('resources').hidden=$('search').hidden=!inSearch;$('results').hidden=inSearch;
 q('.heading-actions').hidden=!inSearch;$('header-workflow-pill').hidden=!inSearch;
 q('.current-title').textContent=inSearch?'新建任务':'结果报告';
 for(const [b,selected] of [[q('[data-page=search]'),inSearch],[$('nav-reports'),!inSearch]]){
  b.classList.toggle('selected',selected);
  if(selected)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current');
 }
 if(!inSearch)refresh();else{notifyReady();updateLog()}
}
function defaults(p){return {varMods:p.kind==='ptm'?3:0,charge:p.maxCharge||4,misses:p.misses??(p.kind==='ptm'?3:1)}}
function active(){return ps.filter(p=>p.on)}
function loadConfig(cfg){
 for(const id of fields)if(cfg[id]!=null)$(id).value=cfg[id];
 for(const id of Object.keys(flags))if(id in cfg)$(id).checked=!!cfg[id];
 for(const p of ps){
  const t=cfg.tasks?.find(t=>t.id===p.id);p.on=cfg.tasks?!!t:p.id==='global';p.raw=t?.raw||[];
  p.params=t?{misses:t.misses,charge:t.charge,varMods:t.varMods}:defaults(p)
 }
 sync();checkEngine()
}
function payload(){
 const c=Object.fromEntries(fields.map(k=>[k,$(k).value.trim()]));
 for(const k in flags)c[k]=$(k).checked;
 c.tasks=active().map(p=>({id:p.id,raw:[...p.raw],...p.params}));return c;
}
function renderProfiles(){
 $('profiles').innerHTML=draft.map((p,i)=>'<tr class="'+(p.on?'active':'')+'"><td><label><input type="checkbox" data-index="'+i+'" '+(p.on?'checked':'')+'>'+p.name+'</label></td><td>'+p.scoring+'</td><td>'+(p.mass?p.sites+'　+'+p.mass+'<small>UniMod:'+p.unimod+'</small>':'—')+'</td>'+
 ['varMods','misses','charge'].map((k,j)=>'<td>'+(j===2?'2– ':'')+'<input type="number" data-index="'+i+'" data-key="'+k+'" aria-label="'+p.name+['可变上限','漏切','最大电荷'][j]+'" min="'+[p.kind==='ptm'?1:0,0,2][j]+'" max="'+[5,4,6][j]+'" required value="'+p.params[k]+'"></td>').join('')+'<td>'+p.raw.length+' 针</td></tr>').join('');
}
function manager(){draft=structuredClone(ps);renderProfiles();$('manager').showModal()}
$('profiles').oninput=e=>{
 const t=e.target,p=draft[t.dataset.index];if(!p)return;
 if(t.type==='checkbox'){p.on=t.checked;t.closest('tr').classList.toggle('active',p.on)}
 else p.params[t.dataset.key]=t.value
};
$('default-profiles').onclick=()=>{draft.forEach(p=>p.params=defaults(p));renderProfiles()};
$('apply-profiles').onclick=()=>{
 if(!draft.some(p=>p.on)){const t=q('#profiles input');t.setCustomValidity('至少选择一个任务');t.reportValidity();t.setCustomValidity('');return}
 for(const input of all('#profiles input[type=number]'))if(!input.reportValidity())return;
 ps=draft;$('manager').close();sync();navigate('search')
};
$('multi').onclick=$('nav-presets').onclick=manager;
$('preset').onchange=e=>{
 const id=e.target.value;
 if(id==='multi'){sync();return manager()}
 for(const p of ps)p.on=p.id===id;
 sync()
};
function chooseRows(){
 const a=all('#samples-table tbody input:checked');
 $('remove-samples').hidden=!a.length;$('select-all').indeterminate=a.length>0&&a.length<sampleTotal;
 $('select-all').checked=a.length>0&&a.length===sampleTotal;
 for(const t of all('#samples-table tbody input'))t.closest('tr').classList.toggle('selected',t.checked)
}
function renderSamples(){
 const samples=active().flatMap(p=>p.raw.map((f,i)=>({p,f,i})));sampleTotal=samples.length;
 label('sample-count',sampleTotal+' 针');label('nav-sample-badge',sampleTotal);
 $('samples-empty').hidden=!!sampleTotal;$('select-all').disabled=!sampleTotal;
 q('#samples-table tbody').innerHTML=samples.map(({p,f,i})=>{
 const name=fileName(f),kind=name.toLowerCase().endsWith('.d')?'Bruker DIA':name.split('.').at(-1);
 return '<tr><td class="select-cell"><input type="checkbox" aria-label="选择 '+escapeHtml(name)+'" data-code="'+p.id+'" data-row="'+i+'"></td><td title="'+escapeHtml(name)+'">'+escapeHtml(name)+'</td><td>'+p.name+'</td><td>'+escapeHtml(kind)+'</td><td title="'+escapeHtml(f)+'">'+escapeHtml(f)+'</td></tr>'
 }).join('');
 chooseRows();label('summary-samples',[...new Set(samples.map(({f})=>fileName(f).split('.').at(-1).toLowerCase()))].map(k=>k==='d'?'Bruker DIA':k).join('、')||'—')
}
$('select-all').onchange=()=>{for(const t of all('#samples-table tbody input'))t.checked=$('select-all').checked;chooseRows()};
q('#samples-table tbody').onchange=chooseRows;
$('remove-samples').onclick=()=>{for(const e of all('#samples-table tbody input:checked').reverse())ps.find(p=>p.id===e.dataset.code).raw.splice(+e.dataset.row,1);sync()};
function updateFields(){
 checkPaths();
 const threads=+$('threads').value,jobs=+$('jobs').value,over=threads*jobs>cores;
 label('budget',over?'超过 '+cores+' 个逻辑处理器':'');$('budget').classList.toggle('over',over);
 label('summary-fasta',fileName($('fasta').value)||'待选择');$('summary-fasta').title=$('fasta').value;
 for(const id of ['summary-resources','status-resources-text'])label(id,threads+' 线程 / '+jobs+' 项');
 const disabled=!sampleTotal||pending||running||!connected;
 $('precheck').disabled=$('run').disabled=disabled;$('clear').disabled=!ps.some(p=>p.raw.length)||pending||running;
 $('status-stop-btn').hidden=$('cancel').hidden=!running;
 if(!running&&!pending)label('run-samples',sampleTotal?sampleTotal+' 针':'—')
}
function sync(){
 const a=active(),p=a[0];if(!p)return;const title=a.length>1?a.length+' 项流程':p.name+'（DIA）';
 $('preset').replaceChildren(...ps.map(p=>new Option(p.name+'（DIA）',p.id)),new Option(a.length>1?a.map(t=>t.name).join('、'):'多选分析任务…','multi'));
 $('preset').value=a.length>1?'multi':p.id;
 label('header-workflow-pill',title);label('summary-workflow',a.length===1?title:a.map(p=>p.name).join('、'));
 label('preset-detail',a.length>1?'每项独立预测建库与搜库 · 可分别添加样品':p.scoring+' · '+(p.mass?p.sites+' / UniMod:'+p.unimod+' · ':'')+'FASTA 预测建库 → 谱库搜库');
 renderSamples();updateFields()
}
async function checkEngine(){
 const ok=await api.check_engine($('engine').value);
 const text=ok?($('engine').value.includes('2.7.0')?'DIA-NN 2.7.0':'DIA-NN · 已连接'):'未找到 diann.exe';
 label('sidebar-engine-text',text);q('#engine-status span').textContent=text;label('engine-check',text);
 q('.input-pane .pane-pill').textContent=text;
 for(const id of ['sidebar-engine-dot','status-engine-dot'])$(id).className='status-dot '+(ok?'open':'failed')
}
function importer(){
 choices=[];$('candidates').replaceChildren();$('paths').hidden=true;$('paths').value='';$('toggle-all').hidden=true;
 label('pick-info','单独添加不同富集样品，或同时勾选几项来共用样品。');
 $('targets').innerHTML=active().map(p=>'<label><input type="checkbox" value="'+p.id+'" checked>'+p.name+'</label>').join('');
 checkImport();$('importer').showModal()
}
$('add').onclick=importer;
$('paste').onclick=()=>{$('paths').hidden=false;$('paths').focus()};
$('toggle-all').onclick=()=>{const a=all('#candidates input');const v=a.some(e=>!e.checked);a.forEach(e=>e.checked=v);checkImport()};
for(const b of all('[data-input]'))b.onclick=async()=>{
 const buttons=all('[data-input],#confirm-add');buttons.forEach(x=>x.disabled=true);label('pick-info','正在读取样品…');
 try{
  const items=await api.pick(b.dataset.input);
  for(const path of items){
    if(choices.includes(path))continue;
    const index=choices.push(path)-1,row=node('label');row.title=path;
    row.innerHTML='<input type="checkbox" value="'+index+'" '+(path.includes('::')&&items.length>1?'':'checked')+'>'+escapeHtml(fileName(path))+' <span class="subtle">'+escapeHtml(path.includes('::')?fileName(path.split('::')[0]):'')+'</span>';$('candidates').append(row)
  }
  $('toggle-all').hidden=!choices.length;label('pick-info',choices.length?'请核对勾选的样品及上方任务。':'未选择样品。')
 }catch(e){label('pick-info',e.message)}finally{checkImport();buttons.forEach(x=>x.disabled=false)}
};
$('confirm-add').onclick=()=>{
 const a=all('#targets input:checked').map(e=>e.value),paths=[...all('#candidates input:checked').map(e=>choices[e.value]),...pastedPaths()];
 if(!a.length||!paths.length)return label('pick-info','请至少选择一个任务和一个样品。');
 for(const p of active())if(a.includes(p.id))p.raw=[...new Set([...p.raw,...paths])];
 $('importer').close();sync()
};
function notifyReady(){
 checkPaths();
 const d=$('destination').value.trim();if(!d)return;
 dirs=[d,...dirs.filter(k=>k!==d)].slice(0,8);
 $('directories').replaceChildren(...dirs.map(k=>new Option(fileName(k)||k,k)));$('directories').title=d;
}
$('directories').onchange=()=>{$('destination').value=$('directories').value;refresh()};
for(const b of all('[data-pick]'))b.onclick=async()=>{const k=b.dataset.pick,f=await api.pick(k);if(f.length){$(k).value=f[0];if(k==='destination')refresh();if(k==='engine')checkEngine();updateFields()}};
$('destination').onchange=()=>refresh();$('engine').onchange=checkEngine;
$('clear').onclick=async()=>{if(await ask('清空输入','移除所有任务的样品分配，保留 FASTA、参数和磁盘上的原始文件。','清空')){ps.forEach(p=>p.raw=[]);sync()}};
function renderRun(){
 const s=live||{},tasks=Object.values(s.tasks||{}),current=statuses[s.status]||'空闲';
 label('run-status',current);label('footer-status',current);
 $('run-status-dot').className='status-dot '+tone(s.status);$('header-progress-line').hidden=$('progress').hidden=!running;
 $('run-error').hidden=!s.error;label('run-error',s.error||'');
 $('tasks-live').hidden=!tasks.length;$('tasks-live').innerHTML=tasks.map(t=>'<div><b>'+escapeHtml(t.name)+'</b> · '+escapeHtml(statuses[t.stage]||t.stage)+'<div class="subtle">'+escapeHtml(t.detail||'')+'</div></div>').join('');
 $('run-actions').hidden=!running&&!s.folder;$('open-folder').hidden=!s.folder;$('stage-row').hidden=!tasks.length;
 label('stage',tasks.filter(t=>['done','cancelled','review','failed'].includes(t.stage)).length+' / '+tasks.length+' 项结束');
 updateFields()
}
async function start(dry){
 if(pending||running)return;const c=payload(),issues=checkPaths();
 if(!c.engine){openSettings('engine');$('engine').focus();label('engine-check','请先选择本机 DIA-NN 命令行程序 diann.exe');return}
 if(!c.fasta){$('fasta').focus();return notice('请选择与样品物种一致的 FASTA')}
 const blocked=issues.find(([k])=>k==='destination');
 if(blocked){$('destination').focus();return notice(pathMessage(...blocked))}
 const empty=active().filter(p=>!p.raw.length);if(empty.length)return notice('请添加样品 · '+empty.map(p=>p.name).join('、'));
 notice('');pending=true;updateFields();label('footer-status',dry?'正在预检…':'正在启动…');
 try{
 if(dry){
  const r=await api.precheck(c);if(r.error)return notice(r.error);
  notice((issues.length?'请留意下方路径提醒。':'')+'预检通过 · '+c.tasks.length+' 项任务，'+sampleTotal+' 针。'+(r.compressed?'ZIP 解压和 CRC 校验在正式运行时执行。':'')+'尚未启动搜库。',true)
 }else{
  const r=await api.start(c);if(r.error)return notice(r.error);
  running=true;live={status:'checking',tasks:{}};details=null;lastKey='';renderRun();await poll()
 }
 }finally{pending=false;updateFields();label('footer-status',statuses[live?.status]||'空闲')}
}
$('precheck').onclick=()=>start(true);$('run').onclick=()=>start(false);
$('open-folder').onclick=()=>api.show(live.folder);
$('cancel').onclick=$('status-stop-btn').onclick=async()=>{if(running&&await ask('停止当前任务','已写入的阶段结果和运行日志会保留。','停止任务'))await api.cancel()};
function nameOf(s){return s.name||fileName(s.folder)}
function showDetails(s){
 details=s;const d=$('details');d.replaceChildren();if(!s){d.textContent='选择批次查看报告和日志。';return}
 d.append(node('strong',nameOf(s)),node('small',s.folder));
 const actions=node('div');actions.className='tools wrap';
 for(const [title,fn] of [['打开目录',()=>api.show(s.folder)],['复用配置',async()=>{if(running)return notice('请等待当前任务结束');loadConfig(await api.reuse(s.folder));navigate('search')}],['日志',()=>toggleLog(true)]]){
  const b=node('button',title);b.onclick=fn;actions.append(b)
 }d.append(actions);
 for(const [id,t] of Object.entries(s.tasks)){
  const r=node('div');r.className='report-row';r.append(node('b',t.name+' · '+(statuses[t.stage]||t.stage)),node('small',t.scoring+' · MBR '+(t.mbr?'开':'关')),node('span',t.detail||''));
  if(t.precursors)r.append(node('small','预测前体 '+fmt(t.precursors)));
  if(t.rows!=null)r.append(node('span','报告 '+fmt(t.rows)+' 行 · 通过 '+fmt(t.passed)+' 行'));
  if(t.target!=null)r.append(node('small','目标修饰 '+fmt(t.target)+' 行 · 位点 ≥0.90 / ≥0.99　'+fmt(t.p90)+' / '+fmt(t.p99)));
  if(t.engineWarnings?.length){const z=node('details');z.append(node('summary','引擎警告 · '+t.engineWarnings.length+' 条'),node('small',t.engineWarnings.join('\n')));r.append(z)}
  const b=node('button',t.rows!=null?'查看报告文件':'查看任务目录');b.onclick=()=>api.show(s.folder,id);r.append(b);d.append(r)
 }
 updateLog()
}
function drawHistory(){
 const tree=$('recent-runs-list'),body=$('batches');tree.replaceChildren();body.replaceChildren();
 $('no-batches').hidden=!!records.length;label('nav-report-badge',records.filter(r=>Object.values(r.tasks).some(t=>t.rows!=null)).length);
 if(!records.length){const p=node('p','此目录暂无分析任务');p.className='sidebar-empty';tree.append(p)}
 for(const r of records){
  const entry=node('div');entry.className='sidebar-tab';const b=node('button');b.className='run-item-btn';b.title=r.folder;
  b.innerHTML='<i class="status-dot '+tone(r.status)+'"></i><span class="recent-name">'+escapeHtml(nameOf(r))+'</span>';
  b.onclick=()=>{details=r;navigate('results')};entry.append(b);tree.append(entry);
  const row=node('tr');row.title=r.folder;
  row.innerHTML='<td>'+escapeHtml(nameOf(r))+'<br><small class="subtle">'+escapeHtml(fileName(r.folder).substring(0,15))+'</small></td><td>'+escapeHtml(Object.values(r.tasks).map(t=>t.name).join('、'))+'</td><td>'+escapeHtml(statuses[r.status]||r.status)+'</td><td><button>详情</button></td>';
  row.onclick=()=>{all('#batches tr').forEach(el=>el.classList.toggle('active',el===row));showDetails(r)};body.append(row)
 }
 const current=records.find(r=>r.folder===details?.folder)||records[0];
 if(current)body.children[records.indexOf(current)].classList.add('active');showDetails(current)
}
async function refresh(){
 notifyReady();const d=$('destination').value;const next=await api.history(d);if(d!==$('destination').value)return;
 records=next;drawHistory()
}
$('refresh-results').onclick=$('refresh-runs').onclick=()=>refresh();
$('current-engine-group').onclick=()=>$('recent-runs-list').hidden=!$('recent-runs-list').hidden;
async function updateLog(){
 const s=view==='results'?details:live;const id=s?.folder;
 if(!id){logKey='';logText=''}
 else if(logKey!==id||running){logKey=id;const text=await api.logs(id);if(logKey!==id)return;logText=text}
 const log=$('run-log'),follow=log.scrollHeight-log.clientHeight-log.scrollTop<40;
 if(log.textContent!==(logText||'暂无日志')){log.textContent=logText||'暂无日志';if(follow)log.scrollTop=log.scrollHeight}
 label('log-line-count',logText?logText.split('\n').length+' 行':'0 行')
}
function toggleLog(open=$('run-log').hidden){
 $('run-log').hidden=$('copy-log').hidden=!open;q('.dock-heading').setAttribute('aria-expanded',String(open));if(open){logKey='';updateLog()}
}
$('nav-log').onclick=q('.dock-heading').onclick=()=>toggleLog();
$('copy-log').onclick=async()=>{if(!logText)return;try{await navigator.clipboard.writeText(logText)}catch{let el=node('textarea');el.value=logText;document.body.append(el);el.select();document.execCommand('copy');el.remove()}notice('已复制当前显示的日志。',true)};
async function poll(){
 if(checking)return;checking=true;
 try{
 const x=await api.status(),prev=running;running=x.running;live=x.state;
 const key=JSON.stringify(live);
 if(lastKey!==key||prev!==running){lastKey=key;renderRun();if(prev&&!running){logKey='';await refresh()}else if(view==='results'&&running&&live?.folder){records=[live,...records.filter(r=>r.folder!==live.folder)];drawHistory()}}
 if(running||prev)await updateLog()
 }finally{checking=false}
}
function bind(){
 bindPathWarnings();
 $('numbers').innerHTML=Object.entries(numbers).map(([id,[t,v]])=>'<label>'+t+'<input id="'+id+'" type="number" min="0" step="any" value="'+v+'"></label>').join('');
 $('flags').innerHTML=Object.entries(flags).map(([id,t])=>'<label class="choice"><input type="checkbox" id="'+id+'" checked>'+t+'</label>').join('');
 $('resource-edit').innerHTML='<label>每任务线程数<input id="cpu-edit" type="number" min="1"></label><label>并行任务数<input id="jobs-edit" type="number" min="1" max="4"></label>';
 $('budget').insertAdjacentHTML('beforebegin','<label class="resource-field"><span>批次名称</span><input id="name" maxlength="55" value="DIA" style="width:126px;height:32px;min-height:32px"></label>');
 for(const [from,to] of [['cpu-edit','threads'],['jobs-edit','jobs']])$(from).oninput=()=>{$(to).value=$(from).value;updateFields()};
 for(const k of ['fasta','threads','jobs'])$(k).oninput=updateFields;
 q('[data-page=search]').onclick=$('brand-home').onclick=()=>navigate('search');$('nav-reports').onclick=()=>navigate('results');
 q('[data-page=settings]').onclick=()=>openSettings('engine');
 for(const [tab,ids] of Object.entries({engine:['sidebar-settings-icon','engine-status','sidebar-engine-btn','nav-params'],appearance:['nav-appearance','status-theme-btn'],resources:['status-resources-btn','summary-open-resources']}))for(const id of ids)$(id).onclick=()=>openSettings(tab);
 all('[data-settings-tab]').forEach(b=>b.onclick=()=>selectSettingsTab(b.dataset.settingsTab));
 $('settings-back').onclick=$('settings-done').onclick=closeSettings;
 window.addEventListener('keydown',e=>{
  if(q('dialog[open]'))return;
  if(e.key==='Escape'&&!$('settings').hidden)return closeSettings();
  if(!e.ctrlKey&&!e.metaKey)return;const k=e.key.toLowerCase();
  if(k===','){e.preventDefault();openSettings(activeSettingsTab);return}
  if(!$('settings').hidden)return;
  if(k==='b'){e.preventDefault();toggleSidebar()}else if(k==='j'){e.preventDefault();toggleLog()}
  else if(view==='search'&&k==='i'){e.preventDefault();importer()}
  else if(view==='search'&&(k==='enter'||(k==='p'&&e.shiftKey))){e.preventDefault();if(!$('run').disabled)start(k==='p')}
 });
}
window.addEventListener('pywebviewready',async()=>{
 api=window.pywebview.api;const data=await api.initial();cores=data.cores;ps=data.presets;
 bind();populatePresetSelects();studioContext=data.studio;appearance=normalizeAppearance(data.appearance);connected=true;
 if(studioContext.managed&&!appearance.overrideStudio)await syncAppearanceFromStudio();else applyAppearance();
 label('app-version','DIA-NN PASS v'+data.version);$('threads').max=cores;
 loadConfig(data.cfg);records=data.history;notifyReady();drawHistory();await poll();setInterval(poll,1700)
});
