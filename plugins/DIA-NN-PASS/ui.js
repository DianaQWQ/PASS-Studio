const $=byId, q=s=>document.querySelector(s), all=s=>[...document.querySelectorAll(s)];
const escapeHtml=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const label=(id,text)=>$(id).textContent=text;
const fileName=s=>String(s||'').split('::').at(-1).split(/[/\\]/).filter(Boolean).at(-1)||'';
const fmt=n=>n==null?'—':n.toLocaleString('zh-CN');
const statuses={checking:'校验中',queued:'待运行',running:'运行中',input:'准备样本',prediction:'预测建库',search:'谱库搜库',done:'已完成',cancelled:'已取消',failed:'失败',review:'待复核'};
const terminalStates=new Set(['done','cancelled','failed','review']);
const tone=s=>({done:'complete',failed:'failed',running:'running',review:'checking',checking:'checking'}[s]||'');
const numbers={ms1:['MS1 质量精度 (ppm)',15],ms2:['MS2 质量精度 (ppm)',15],window:['扫描窗 (点)',6],fdr:['前体 FDR (%)',1],low:['前体 m/z 下限',0],high:['前体 m/z 上限',0]};
const flags={cam:'固定 CAM (C)',excision:'去起始 M',oxidation:'氧化 (M)',nAc:'蛋白 N 端乙酰化',contaminants:'cRAP 污染物库',mbr:'多样本 MBR'};
const fields=['name','engine','fasta','destination','threads','jobs',...Object.keys(numbers)];
let api,ps=[],cores=1,live=null,running=false,pending=false,checking=false,records=[],details=null,view='search',draft=[],choices=[],dirs=[],timer,lastKey='',logKey='',logText='',sampleTotal=0;
let sampleGroups=new Map(),projectTemplate=null;
function notice(s,ok=false){
 const n=$('notice');n.hidden=!s;n.classList.toggle('ok',ok);n.classList.toggle('error',!ok);n.querySelector('span').textContent=s?.message||s||'';
 clearTimeout(timer);if(ok)timer=setTimeout(()=>n.hidden=true,6500);
}
window.addEventListener('unhandledrejection',e=>notice(e.reason));
q('#notice button').onclick=()=>notice('');
function ask(title,body,action,danger=false){
 label('ask-title',title);label('ask-message',body);label('ask-ok',action);const d=$('ask');d.returnValue='';d.showModal();
 $('ask-ok').className=danger?'danger-btn':'primary';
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
function defaults(p){return {varMods:p.varMods,charge:p.maxCharge||4,misses:p.misses??(p.kind==='ptm'?3:1),maxPepLen:40}}
function defaultSearchOptions(){return Object.fromEntries([...Object.entries(numbers).map(([key,[,value]])=>[key,value]),...Object.keys(flags).map(key=>[key,true])])}
function taskSearchValues(p){return {...Object.fromEntries([...Object.keys(numbers).map(key=>[key,$(key).value]),...Object.keys(flags).map(key=>[key,$(key).checked])]),...p.options}}
function active(){return ps.filter(p=>p.on)}
function loadConfig(cfg){
 sampleGroups=new Map(Object.entries(cfg.groups||{}));projectTemplate=cfg.template||null;
 for(const id of fields)if(cfg[id]!=null)$(id).value=cfg[id];
 for(const id of Object.keys(flags))if(id in cfg)$(id).checked=!!cfg[id];
 for(const p of ps){
  const t=cfg.tasks?.find(t=>t.id===p.id);p.on=cfg.tasks?!!t:p.id==='global';p.raw=t?.raw||[];
  if(cfg.tasks&&!t)continue;
  const saved=cfg.presetSettings?.[p.id],values=t??saved?.params;
  const base=defaults(p);
  p.params=Object.fromEntries(Object.entries(base).map(([key,value])=>[key,values?.[key]??value]));
  p.options=t?{...(t.options??{...cfg.options,contaminants:!!cfg.contaminants})}:{...saved?.options};
 }
 sync();checkEngine()
}
function payload(){
 const c=Object.fromEntries(fields.map(k=>[k,$(k).value.trim()]));
 for(const k in flags)c[k]=$(k).checked;
 c.tasks=active().map(p=>({id:p.id,raw:[...p.raw],...p.params,options:taskSearchValues(p)}));
 c.groups=Object.fromEntries(c.tasks.flatMap(t=>t.raw.map(raw=>[sampleName(raw),sampleGroups.get(sampleName(raw))])).filter(([,v])=>v));
 c.template=projectTemplate;return c;
}
const sampleName=raw=>fileName(raw).replace(/\.[^.]+$/,'');
let selectedProfile='', savingPresets=false;
const presetSearchLimits={ms1:[0,500,'any'],ms2:[0,500,'any'],window:[0,500,1],fdr:[0.01,5,'any'],low:[0,3000,'any'],high:[0,4000,'any']};
const presetModificationLabels={cam:'Carbamidomethyl (C)',excision:'N-term M excision',oxidation:'Oxidation (M)',nAc:'Acetyl (Protein N-term)'};
function profileFields(p){return [['varMods','可变修饰上限',p.kind==='ptm'?1:0,5],['misses','漏切次数',0,4],['charge','最大前体电荷',2,6],['maxPepLen','最长肽长',7,null]]}
function profileError(message=''){$('profile-error').hidden=!message;label('profile-error',message)}
function presetNumber(key,title,value,min,max,step,update){
 const field=node('label',title),input=node('input');
 Object.assign(input,{id:'profile-field-'+key,type:'number',min,step,required:true,value});
 if(max!=null)input.max=max;
 input.oninput=()=>{update(input.value);profileError()};field.append(input);return field;
}
function selectProfile(id){
 const p=draft.find(task=>task.id===id);if(!p)return;
 selectedProfile=id;
 for(const button of all('#profiles button'))button.setAttribute('aria-pressed',String(button.dataset.profile===id));
 const panel=$('profile-details'),fields=node('div');fields.className='preset-fields';
 const target=p.mass?`${p.mod} (${p.sites}) · +${p.mass} Da · UniMod:${p.unimod}`:'—';
 panel.replaceChildren(node('h3',p.name),parameterPairs([['Scoring',p.scoring],['目标修饰',target],['最小前体电荷',p.minCharge??2],['最短肽长',7]]));
 for(const [key,title,min,max] of profileFields(p))fields.append(presetNumber(key,title,p.params[key],min,max,1,value=>p.params[key]=value));
 panel.append(fields,node('p',p.kind==='ptm'?'可变修饰上限包含目标及附加修饰。':'可变修饰上限设为 0 时不应用可变修饰。'));
 panel.lastElementChild.className='subtle';
 renderPresetSearch(p);
}
function renderProfiles(){
 const list=$('profiles');list.replaceChildren();
 for(const p of draft){
  const row=node('div');row.className='preset-task';
  const check=node('input');check.type='checkbox';check.checked=p.on;check.setAttribute('aria-label','运行 '+p.name);
  check.onchange=()=>{p.on=check.checked;selectProfile(p.id);profileError()};
  const button=node('button');button.type='button';button.dataset.profile=p.id;button.append(node('strong',p.name),node('small',`${p.scoring} · ${p.raw.length} 针`));
  button.onclick=()=>selectProfile(p.id);row.append(check,button);list.append(row);
 }
 selectProfile(selectedProfile);
}
function renderPresetSearch(p){
 const options=taskSearchValues(p);
 const update=(key,value)=>{p.options={...taskSearchValues(p),[key]:value};profileError()};
 $('profile-search-numbers').replaceChildren(...Object.entries(numbers).map(([key,[title]])=>presetNumber(key,title,options[key],...presetSearchLimits[key],value=>update(key,value))));
 const switches=$('profile-search-flags');switches.replaceChildren();
 for(const [key,title] of Object.entries(flags)){
  const field=node('label'),input=node('input');input.type='checkbox';input.checked=options[key];
  input.onchange=()=>update(key,input.checked);field.append(input,node('span',presetModificationLabels[key]||title));switches.append(field);
 }
}
function manager(){
 if(!ps.length)return;
 draft=structuredClone(ps);selectedProfile=(draft.find(p=>p.on)||draft[0]).id;
 profileError();renderProfiles();$('manager').showModal();
}
$('default-profiles').onclick=()=>{draft.forEach(p=>{p.params=defaults(p);p.options=defaultSearchOptions()});selectProfile(selectedProfile);profileError()};
$('manager').addEventListener('cancel',e=>{if(savingPresets)e.preventDefault()});
function invalidPresetValue(value,min,max,integer){
 const n=Number(value);
 return value==null||value===''||!Number.isFinite(n)||(integer&&!Number.isInteger(n))||n<min||(max!=null&&n>max);
}
$('apply-profiles').onclick=async()=>{
 if(savingPresets)return;
 if(!draft.some(p=>p.on)){profileError('请至少勾选一个分析任务。');q('#profiles input')?.focus();return}
 for(const p of draft){
  const options=taskSearchValues(p);
  const param=profileFields(p).find(([key,,min,max])=>invalidPresetValue(p.params[key],min,max,true));
  const search=Object.entries(presetSearchLimits).find(([key,[min,max,step]])=>invalidPresetValue(options[key],min,max,step!== 'any'));
  if(param||search){selectProfile(p.id);const input=$('profile-field-'+(param||search)[0]);input.reportValidity();input.focus();return}
  const low=Number(options.low),high=Number(options.high);
  if((low||high)&&!(low>0&&high>low)){selectProfile(p.id);profileError(`${p.name}的前体 m/z 上下限应同时为 0，或满足 0 < 下限 < 上限。`);$('profile-field-low').focus();return}
 }
 const dialog=$('manager');savingPresets=dialog.inert=true;
 try{
  await api.save_presets(Object.fromEntries(draft.map(p=>[p.id,{params:p.params,options:p.options}])));
  ps=draft;dialog.close();sync();navigate('search');
 }catch(e){profileError(e?.message||String(e))}finally{savingPresets=dialog.inert=false}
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
 const disabled=!sampleTotal||pending||!connected;
 $('precheck').disabled=$('run').disabled=disabled;$('clear').disabled=!ps.some(p=>p.raw.length)||pending;
 label('run-label',running?'加入队列':'开始搜库');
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
 choices=[];$('candidates').replaceChildren();$('paths').value='';$('toggle-all').hidden=true;
 label('pick-info','浏览时选择 .d 目录本身，或选择存放样品文件和 ZIP 的文件夹。');
 $('targets').innerHTML=active().map(p=>'<label><input type="checkbox" value="'+p.id+'" checked>'+p.name+'</label>').join('');
 checkImport();$('importer').showModal()
}
$('add').onclick=importer;
$('toggle-all').onclick=()=>{const a=all('#candidates input');const v=a.some(e=>!e.checked);a.forEach(e=>e.checked=v);checkImport()};
function addCandidates(items,selectAll=false){
 for(const path of items){
  if(choices.includes(path))continue;
  const index=choices.push(path)-1,row=node('label');row.title=path;
  row.innerHTML='<input type="checkbox" value="'+index+'" '+(selectAll||items.length===1?'checked':'')+'>'+escapeHtml(fileName(path))+' <span class="subtle">'+escapeHtml(path.includes('::')?fileName(path.split('::')[0]):'')+'</span>';
  $('candidates').append(row)
 }
 $('toggle-all').hidden=!choices.length;label('pick-info',choices.length?'请核对勾选的样品及上方任务。':'未找到支持的样品。');
 checkImport()
}
async function importDrop(paths){
 if(!api||view!=='search')return;
 try{
  const items=await api.discover(paths);
  if(!$('importer').open){if($('project-dialog').open)$('project-dialog').close();importer()}
  if($('importer').open)addCandidates(items,paths.length===items.length)
 }catch(error){if($('importer').open)label('pick-info',error.message);else notice(error)}
}
$('browse-samples').onclick=async()=>{
 const buttons=[$('browse-samples'),$('confirm-add')];buttons.forEach(x=>x.disabled=true);label('pick-info','正在读取样品…');
 try{
  const selected=await api.pick('destination');
  if(!selected.length){label('pick-info','请选择样品所在的文件夹。');return}
  const candidates=await api.discover(selected);
  if($('importer').open)addCandidates(candidates)
 }catch(e){label('pick-info',e.message)}finally{buttons.forEach(x=>x.disabled=false);checkImport()}
};
function importPasted(text){
 const paths=text.split(/\r?\n/).map(item=>item.trim().replace(/^"|"$/g,'')).filter(Boolean);
 if(paths.length)importDrop(paths)
}
$('importer').addEventListener('paste',event=>{
 const text=event.clipboardData?.getData('text/plain');
 if(text){event.preventDefault();$('paths').value='';importPasted(text)}
});
$('paths').addEventListener('keydown',event=>{
 if(event.key==='Enter'){event.preventDefault();event.stopPropagation();const text=$('paths').value;$('paths').value='';importPasted(text)}
});
$('confirm-add').onclick=()=>{
 const a=all('#targets input:checked').map(e=>e.value),paths=all('#candidates input:checked').map(e=>choices[e.value]);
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
 $('tasks-live').hidden=!tasks.length;$('tasks-live').innerHTML=tasks.map(t=>{
  const progress=t.stage==='search'&&t.currentSample?' · '+(t.mbr?'第 '+t.searchPass+' 轮 · ':'')+'第 '+t.currentSample+' / '+t.sampleCount+' 针':'';
  return '<div><b>'+escapeHtml(t.name)+'</b> · '+escapeHtml((statuses[t.stage]||t.stage)+progress)+'<div class="subtle">'+escapeHtml(t.detail||'')+'</div></div>'
 }).join('');
 $('run-actions').hidden=!running&&!s.folder;$('open-folder').hidden=!s.folder;$('stage-row').hidden=!tasks.length;
 label('stage',tasks.filter(t=>['done','cancelled','review','failed'].includes(t.stage)).length+' / '+tasks.length+' 项结束');
 updateFields()
}
async function start(dry){
 if(pending)return;const c=payload(),issues=checkPaths();
 if(!c.engine){openSettings('engine');$('engine').focus();label('engine-check','请先选择本机 DIA-NN 命令行程序 diann.exe');return}
 if(!c.fasta){$('fasta').focus();return notice('请选择与样品物种一致的 FASTA')}
 const blocked=issues.find(([k])=>k==='destination');
 if(blocked){$('destination').focus();return notice(pathMessage(...blocked))}
 const empty=active().filter(p=>!p.raw.length);if(empty.length)return notice('请添加样品 · '+empty.map(p=>p.name).join('、'));
 notice('');pending=true;updateFields();label('footer-status',dry?'正在预检…':'正在启动…');
 try{
 const checked=await api.precheck(c);if(checked.error)return notice(checked.error);
 const differences=(checked.warnings||[]).join('\n');
 if(dry){
  notice(differences||'预检通过 · '+c.tasks.length+' 项任务，'+sampleTotal+' 针。',!differences)
 }else{
  if(differences&&!await ask('核对方案差异',differences,'提交批次'))return;
  const wasRunning=running;
  const r=await api.start(c);if(r.error)return notice(r.error);
  if(wasRunning)notice('批次已加入队列。',true);
  await poll()
 }
 }finally{pending=false;updateFields();label('footer-status',statuses[live?.status]||'空闲')}
}
$('precheck').onclick=()=>start(true);$('run').onclick=()=>start(false);
let templates={};
function drawProject(){
 $('project-templates').replaceChildren(new Option('选择方案',''),...Object.entries(templates).map(([name,t])=>new Option(name+' · v'+t.revision,name)));
 const current=projectTemplate;
 label('project-current',current?'当前方案 '+current.name+' · v'+current.revision:'尚未应用方案');
 const samples=new Map();
 for(const task of active())for(const raw of task.raw){
  const names=samples.get(raw)||[];names.push(task.name);samples.set(raw,names)
 }
 const table=$('project-samples');table.replaceChildren();
 for(const [raw,names] of samples){
  const row=node('tr');row.title=raw;const name=sampleName(raw);
  const check=node('input');check.type='checkbox';check.setAttribute('aria-label','选择 '+name);
  const group=node('input');group.value=sampleGroups.get(name)||'';group.setAttribute('aria-label',name+' 组别');
  group.oninput=()=>sampleGroups.set(name,group.value.trim());
  const first=node('td'),last=node('td');first.append(check);last.append(group);
  row.append(first,node('td',name),node('td',names.join('、')),last);table.append(row)
 }
}
$('project-setup').onclick=async()=>{
 templates=await api.templates();drawProject();label('project-feedback','');$('project-dialog').showModal()
};
$('project-import').onclick=()=>{$('project-dialog').close();importer()};
$('group-apply').onclick=()=>{
 for(const row of all('#project-samples tr')){
  const [check,field]=row.querySelectorAll('input');
  if(check.checked){field.value=$('group-name').value;field.oninput()}
 }
};
$('project-save').onclick=async()=>{
 try{
  const name=$('project-name').value.trim();
  templates=await api.save_template(name,payload());
  projectTemplate=templates[name].config.template;drawProject();
  label('project-feedback','已保存 '+name+' · v'+templates[name].revision)
 }catch(error){label('project-feedback',error.message)}
};
$('project-apply').onclick=()=>{
 const saved=templates[$('project-templates').value];if(!saved)return;
 const draft=payload(),config=structuredClone(saved.config);
 for(const task of config.tasks)task.raw=draft.tasks.find(t=>t.id===task.id)?.raw||[];
 loadConfig({...config,name:draft.name,destination:draft.destination,groups:draft.groups});drawProject();
 label('project-feedback','已应用方案，请核对各任务的样本分配。')
};
async function drawQueue(data){
 data=data||await api.queue();const list=$('queue-list'),stamp=JSON.stringify(data);
 if(list.dataset.stamp===stamp)return;
 list.dataset.stamp=stamp;list.replaceChildren();
 $('queue-resume').hidden=!data.items.some(item=>item.state==='queued')||data.enabled;
 if(!data.items.length)list.append(node('p','暂无批次。'));
 for(const item of data.items){
  const row=node('div');row.className='report-row';
  row.append(node('strong',item.name),node('small',statuses[item.state]||(item.state==='interrupted'?'运行中断':item.state)));
  row.append(node('small',item.threads+' 线程 × '+item.jobs+' 并行'+(item.elapsedSeconds==null?'':' · '+item.elapsedSeconds+' 秒')));
  if(item.state==='queued'&&data.enabled&&data.items.some(task=>task.state==='running'))row.append(node('small','等待前一批释放运行资源'));
  const actions=node('div');actions.className='tools wrap';
  for(const [action,text] of [...(item.state==='queued'?[['up','提前']]:[]),
   ...(['failed','cancelled','interrupted'].includes(item.state)?[['retry','重试']]:[]),
   ...(item.state!=='running'?[['remove','移出队列']]:[])]){
   const button=node('button',text);button.onclick=async()=>drawQueue(await api.queue_action(action,item.id));actions.append(button)
  }
  row.append(actions);list.append(row)
 }
}
$('queue-open').onclick=async()=>{await drawQueue();$('queue-dialog').showModal()};
$('queue-resume').onclick=async()=>drawQueue(await api.queue_action('resume'));
async function drawLibraries(root){
 const buttons=[$('scan-current-libraries'),$('scan-other-libraries')];
 buttons.forEach(button=>button.disabled=true);
 label('library-feedback',root?'正在扫描谱库…':'正在读取历史…');
 try{
  const records=await api.library_records(root||null);
  const rows=records.map(record=>{
   const row=node('tr');row.title=record.source;
   for(const cell of [record.name,ps.find(p=>p.id===record.task)?.name||record.task,
    new Date(record.created*1000).toLocaleString('zh-CN'),fmt(record.count),record.reason||'可自动匹配']){
    row.append(node('td',cell))
   }
   return row
  });
  $('library-records').replaceChildren(...rows);
  label('library-feedback',records.length?'共 '+records.length+' 条建库记录':'暂无记录。可扫描已有结果目录。')
 }catch(error){label('library-feedback',error.message||String(error))}
 finally{buttons.forEach(button=>button.disabled=false)}
}
$('nav-libraries').onclick=()=>{$('library-dialog').showModal();drawLibraries()};
$('scan-current-libraries').onclick=()=>drawLibraries($('destination').value.trim());
$('scan-other-libraries').onclick=async()=>{const roots=await api.pick('destination');if(roots.length)await drawLibraries(roots[0])};
$('open-folder').onclick=()=>api.show(live.folder);
$('cancel').onclick=$('status-stop-btn').onclick=async()=>{if(running&&await ask('停止当前任务','已写入的阶段结果和运行日志会保留。','停止任务'))await api.cancel()};
function nameOf(s){return s.name||fileName(s.folder)}
let parameterRequest=0, parameterFolder='', parameterTask='';
function parameterValue(v){return v==null?'未记录':typeof v==='boolean'?(v?'开启':'关闭'):typeof v==='object'?JSON.stringify(v,null,2):String(v)}
function parameterPairs(pairs){const dl=node('dl');for(const [key,value] of pairs)dl.append(node('dt',key),node('dd',parameterValue(value)));return dl}
function parameterSection(title,body){const section=node('section');section.className='parameter-section';section.append(node('h3',title),body);return section}
function parameterBlock(title,data){const item=node('details');item.append(node('summary',title),node('pre',data==null?'未生成或未保存':JSON.stringify(data,null,2)));return item}
function commandValues(command,flag){return Array.isArray(command)?command.flatMap((value,index)=>value===flag&&command[index+1]!=null?[command[index+1]]:[]):[]}
const modificationNames={1:'Acetyl',4:'Carbamidomethyl',21:'Phospho',35:'Oxidation',64:'Succinyl',121:'GlyGly',2114:'Lactylation'};
function modificationCard(raw,kind){
 const [identifier,mass,sites]=String(raw).split(','),match=/^UniMod:(\d+)$/i.exec(identifier);
 const name=modificationNames[match?.[1]]||identifier;
 const location=sites==='*n'?'Protein N-term':sites==='*c'?'Protein C-term':sites||'Unspecified';
 const delta=mass&&Number.isFinite(Number(mass))?`${Number(mass)>=0?'+':''}${mass} Da`:mass||'';
 const card=node('div');card.className='mod-card '+kind;card.title=raw;
 card.append(node('b',`${name} (${location})`),node('small',[delta,identifier].filter(Boolean).join(' · ')));
 return card;
}
function unappliedModification(name,configured,recorded){
 const card=node('div');card.className='mod-card inactive';
 card.append(node('b',name),node('small',configured===false?'Disabled':configured===true?(recorded?'Enabled in settings · not applied':'Enabled in settings · command not recorded'):'Not recorded'));
 return card;
}
function modificationGroup(title,command,flag,kind,configured){
 const group=node('div');group.className='mod-group';group.append(node('h4',title));
 const cards=node('div');cards.className='mod-cards';
 const entries=commandValues(command,flag);
 if(!entries.length)cards.append(node('small',Array.isArray(command)?'None applied':'Command not recorded'));
 for(const entry of entries)cards.append(modificationCard(entry,kind));
 for(const item of configured){
  if(!entries.some(entry=>{const [identifier,,site]=String(entry).split(',');return identifier.toLowerCase()===item.identifier.toLowerCase()&&site===item.site}))cards.append(unappliedModification(item.name,item.enabled,Array.isArray(command)));
 }
 group.append(cards);return group;
}
function modificationPanel(prediction,options){
 const body=node('div');body.className='modification-panel';
 body.append(modificationGroup('Fixed modifications',prediction,'--fixed-mod','fixed',[{identifier:'UniMod:4',site:'C',name:'Carbamidomethyl (C)',enabled:options.cam}]),modificationGroup('Variable modifications',prediction,'--var-mod','variable',[{identifier:'UniMod:35',site:'M',name:'Oxidation (M)',enabled:options.oxidation},{identifier:'UniMod:1',site:'*n',name:'Acetyl (Protein N-term)',enabled:options.nAc}]));
 const group=node('div');group.className='mod-group';
 const applied=Array.isArray(prediction)&&prediction.includes('--met-excision');
 const card=applied?node('div'):unappliedModification('N-term M excision',options.excision,Array.isArray(prediction));
 if(applied){card.className='mod-card processing';card.append(node('b','N-term M excision'))}
 group.append(node('h4','Peptide processing'),card);body.append(group);
 return parameterSection('Modifications',body);
}
function algorithmParameters(t,c,record){
 const o=t.options??c.options??{},command=record.searchCommand??record.plan?.search,observed=record.searchObservations||{};
 const has=flag=>Array.isArray(command)&&command.includes(flag),value=flag=>commandValues(command,flag)[0];
 const engineDefault=Array.isArray(command)?'Engine default · not recorded':'Not recorded';
 const setting=(flag,configured,unit)=>{const v=value(flag)??configured;return v==null?'Not recorded':Number(v)===0?'Auto':`${v} ${unit}`};
 const calibration=setting('--mass-acc-cal',Array.isArray(command)?0:null,'ppm'),window=setting('--window',o.window,'points');
 const calObserved=observed.calibration?.map(([ms1,ms2])=>`MS1 ${ms1} / MS2 ${ms2} ppm`).join('; '),scanObserved=observed.scanWindow?.join(', ');
 const recorded=Array.isArray(command),defaultChoice=name=>recorded?`${name} · default`:'Not recorded';
 const pg=value('--pg-level'),proteotypicity=pg!=null?({'0':'Isoform IDs','1':'Protein names','2':'Genes'}[pg]||pg):defaultChoice(c.fasta?'Genes':'Isoform IDs');
 const library=has('--gen-spec-lib')?(has('--rt-profiling')?'IDs, RT & IM profiling':has('--id-profiling')?'IDs profiling':engineDefault):(recorded?'Off (empirical library)':'Not recorded');
 return [['MS1 accuracy',setting('--mass-acc-ms1',o.ms1,'ppm')],['MS2 accuracy',setting('--mass-acc',o.ms2,'ppm')],['Cal accuracy',calObserved?`${calibration} · ${calObserved}`:calibration],['Scan window',scanObserved?`${window} · actual ${scanObserved}`:window],['MBR',parameterValue(t.mbr)],['MBR setting',parameterValue(o.mbr)],['Unrelated runs',recorded?parameterValue(has('--individual-mass-acc')||has('--individual-windows')):'Not recorded'],['Protein inference',recorded?parameterValue(!has('--no-prot-inf'))+(observed.proteinInference?' · log confirmed':''):'Not recorded'],['Knowledge base',recorded?parameterValue(has('--kb')):'Not recorded'],['Scoring',t.scoring],['Proteotypicity',proteotypicity],['Machine learning',observed.neuralNetworks?'NNs · training confirmed; mode not recorded':engineDefault],['Quantification strategy',engineDefault],['Cross-run normalisation',has('--no-norm')?'Off':engineDefault],['Library generation',library],['Speed: peak filtering',engineDefault],['Speed: RT/IM filtering',engineDefault],['前体 FDR (%)',o.fdr]];
}
function databaseParameters(c,t,record,databases){
 const main=databases?.primary,location=t.contaminants??c.contaminants;
 const crap='contaminants' in t?record.contaminantDatabase:databases?.contaminants;
 const verification=main?.verification;
 const status=verification==='changed'?'文件 SHA-256 与批次记录不同':verification==='verified'?'与批次记录一致':main?'从当前文件读取，批次未保存 SHA-256':'未能读取历史 FASTA';
 const species=(main?.species||[]).map(x=>x.name&&x.taxon?`${x.name} (TaxID ${x.taxon})`:x.name||`TaxID ${x.taxon}`);
 if(main?.speciesCount>species.length)species.push(`另有 ${main.speciesCount-species.length} 种`);
 if(main?.unannotatedEntries&&species.length)species.push(`${fmt(main.unannotatedEntries)} 条未标注物种`);
 const panel=node('div');panel.className='analysis-parameters';
 const primary=node('div');primary.className='algorithm-parameters';primary.append(node('h4','主 FASTA'),parameterPairs([['来源（序列头）',main?.source||'未确认'],['物种',species.join('；')||'未确认'],['蛋白条目数',main?.entries==null?'未确认':fmt(main.entries)],['批次校验',status],['文件路径',c.fasta]]));
 const contaminants=node('div');contaminants.className='algorithm-parameters';
 const rows=[['状态',location?'已启用':location===''?'已关闭':'未记录']];
 if(location)rows.push(['文件路径',location],['当前文件条目数',crap?.entries==null?'未确认':fmt(crap.entries)]);
 contaminants.append(node('h4','cRAP 污染物库'),parameterPairs(rows));panel.append(primary,contaminants);return panel;
}
async function showParameters(s,id){
 const request=++parameterRequest, panel=$('parameters');panel.replaceChildren();
 if(!s||!id){panel.textContent='选择一项分析查看详细参数。';return}
 panel.append(node('small','正在读取所选分析的参数…'));
 try{
  const data=await api.batch_parameters(s.folder);if(request!==parameterRequest)return;
  panel.replaceChildren();const c=data.config;
  if(!c){panel.textContent='该批次未保存有效的配置记录。';return}
  const t=(c.tasks||[]).find(task=>task.id===id),status=s.tasks?.[id];
  if(!t){panel.textContent='该分析未保存有效的配置记录。';return}
  const record=data.tasks?.[id]||{},prediction=record.predictionCommand??record.plan?.prediction,values=flag=>commandValues(prediction,flag).join('、')||null;
  const options=t.options??c.options??{},rangeSettings=[['前体 m/z 下限（设置）',options.low],['前体 m/z 上限（设置）',options.high]];
  panel.append(node('strong',(t.name||t.id)+' · '+(status?(statuses[status.stage]||status.stage):'未记录')));
  const algorithm=node('div');algorithm.className='algorithm-parameters';algorithm.append(node('h4','Algorithm'),parameterPairs(algorithmParameters(t,c,record)));
  const general=parameterPairs([['漏切次数',t.misses],['可变修饰上限',t.varMods],['电荷范围',t.charge==null?null:'2–'+t.charge],['酶切规则',values('--cut')],['最短肽长',values('--min-pep-len')],['最长肽长',values('--max-pep-len')??t.maxPepLen],...rangeSettings,['实际前体 m/z 下限',values('--min-pr-mz')],['实际前体 m/z 上限',values('--max-pr-mz')],['CPU 线程',c.threads],['样品数',t.raw?.length]]);
  const analysis=node('div');analysis.className='analysis-parameters';analysis.append(databaseParameters(c,t,record,data.databases),algorithm,general);
  panel.append(modificationPanel(prediction,options),parameterSection('分析参数',analysis));
  const list=node('div');list.className='parameter-list';for(const path of t.raw||[])list.append(node('span',path));panel.append(parameterSection('样品路径',list));
  const batch=node('details');batch.append(node('summary','批次设置'),parameterPairs([['批次名称',c.name],['插件版本',c.version],['CPU 线程',c.threads],['并行任务',c.jobs],['引擎路径',c.engine],['结果根目录',c.destination]]));
  panel.append(batch,parameterBlock('预测及搜库计划',record.plan),parameterBlock('实际预测命令',record.predictionCommand),parameterBlock('实际搜库命令',record.searchCommand));
  if(record.inputs)panel.append(parameterBlock('输入文件记录',record.inputs));if(record.sampleMap)panel.append(parameterBlock('样品路径映射',record.sampleMap));
  panel.append(parameterBlock('版本及 SHA-256',data.versions),parameterBlock('原始分析参数 JSON',t));
 }catch(e){if(request===parameterRequest)panel.textContent='无法读取批次参数：'+(e?.message||String(e))}
}
function selectReportTask(s,id){
 parameterFolder=s?.folder||'';parameterTask=id||'';
 for(const card of all('#details .report-row')){const selected=card.dataset.task===parameterTask;card.classList.toggle('selected',selected);card.querySelector('.report-task-select').setAttribute('aria-pressed',String(selected))}
 const panel=$('parameters');panel.closest('.inspector').scrollTop=0;showParameters(s,id);
}
$('refresh-parameters').onclick=()=>showParameters(details,parameterTask);
function showDetails(s){
 details=s;const d=$('details');d.replaceChildren();if(!s){d.textContent='选择批次查看报告和日志。';selectReportTask(null,'');return}
 d.append(node('strong',nameOf(s)),node('small',s.folder));
 if(s.performance){
  const p=s.performance,peaks=Object.values(p.peak||{});
  d.append(node('small',Math.round(p.elapsedSeconds/60*10)/10+' 分钟 · '+p.threads+' 线程 × '+p.jobs+' 并行'));
  if(peaks.length)d.append(node('small','单进程峰值 '+Math.max(...peaks.map(x=>x.cpuEquivalent)).toFixed(1)+' CPU 当量 · '+gib(Math.max(...peaks.map(x=>x.memory)))));
 }
 const actions=node('div');actions.className='tools wrap';
 for(const [title,fn] of [['打开目录',()=>api.show(s.folder)],['复用配置',async()=>{if(running)return notice('请等待当前任务结束');loadConfig(await api.reuse(s.folder));navigate('search')}],['日志',()=>toggleLog(true)]]){
  const b=node('button',title);b.onclick=fn;actions.append(b)
 }
 if(terminalStates.has(s.status)){
  const deliver=node('button','导出交付目录');deliver.onclick=async()=>{await api.export(s.folder);notice('已生成交付目录。',true)};actions.append(deliver);
  if(['failed','cancelled'].includes(s.status)){
   const retry=node('button','从检查点重试');
   retry.onclick=async()=>{const response=await api.start(await api.reuse(s.folder),s.folder);notice(response.error||'重试批次已提交。',!response.error);await poll()};
   actions.append(retry)
  }
  const remove=node('button','删除结果…');remove.className='danger-btn';
  remove.onclick=()=>deleteResult(s,remove);actions.append(remove)
 }
 d.append(actions);
 for(const [id,t] of Object.entries(s.tasks)){
  const r=node('div');r.className='report-row';r.dataset.task=id;
  const select=node('button',t.name+' · '+(statuses[t.stage]||t.stage));select.className='report-task-select';select.type='button';select.title='查看此分析的详细参数';select.setAttribute('aria-pressed','false');r.append(select,node('small',t.scoring+' · MBR '+(t.mbr?'开':'关')),node('span',t.detail||''));
  r.onclick=e=>{if(!e.target.closest('button:not(.report-task-select),details'))selectReportTask(s,id)};
  if(t.precursors)r.append(node('small','预测前体 '+fmt(t.precursors)));
  if(t.libraryReused||t.quantReused){
   const reuse=node('small',[t.libraryReused?'已复用预测谱库':'',t.quantReused?'已续用 '+t.quantReused+' 个样本':''].filter(Boolean).join(' · '));
   if(t.libraryOrigin)reuse.title=t.libraryOrigin;
   r.append(reuse)
  }
  if(t.libraryIndexWarning)r.append(node('small','谱库未登记 · '+t.libraryIndexWarning));
  if(t.stageSeconds)r.append(node('small',Object.entries(t.stageSeconds).map(([stage,seconds])=>(statuses[stage]||stage)+' '+seconds+' 秒').join(' · ')));
  if(t.sampleQC?.final?.length){
   const qc=node('details');qc.append(node('summary','逐针质控'));
   const first=new Map((t.sampleQC.first||[]).map(row=>[row['File.Name'],row]));
   for(const row of t.sampleQC.final){
    const prior=first.get(row['File.Name']);
    qc.append(node('small',fileName(row['File.Name'])+' · 前体 '+(prior?prior['Precursors.Identified']+' → ':'')+row['Precursors.Identified']+' · 蛋白 '+(prior?prior['Proteins.Identified']+' → ':'')+row['Proteins.Identified']))
   }
   r.append(qc)
  }
  if(t.rows!=null)r.append(node('span','报告 '+fmt(t.rows)+' 行 · 通过 '+fmt(t.passed)+' 行'));
  if(t.target!=null)r.append(node('small','目标修饰 '+fmt(t.target)+' 行 · 位点 ≥0.90 / ≥0.99　'+fmt(t.p90)+' / '+fmt(t.p99)));
  if(t.engineWarnings?.length){const z=node('details');z.append(node('summary','引擎警告 · '+t.engineWarnings.length+' 条'),node('small',t.engineWarnings.join('\n')));r.append(z)}
  const b=node('button',t.rows!=null?'查看报告文件':'查看任务目录');b.onclick=()=>api.show(s.folder,id);r.append(b);d.append(r)
 }
 const selected=parameterFolder===s.folder&&Object.hasOwn(s.tasks,parameterTask)?parameterTask:Object.keys(s.tasks)[0];selectReportTask(s,selected);
 updateLog()
}
async function deleteResult(record,button){
 if(!await ask('删除历史分析','将「'+nameOf(record)+'」的结果目录移入 Windows 回收站。\n'+record.folder,'移入回收站',true))return;
 button.disabled=true;
 try{
  await api.delete_result(record.folder);
  if(!running&&live?.folder===record.folder){live=null;renderRun()}
  logKey='';logText='';await refresh();await updateLog();
  notice('结果已移入回收站。',true)
 }catch(error){notice(error)}finally{button.disabled=false}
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
let historyRequest=0;
async function refresh(){
 const request=++historyRequest;
 notifyReady();const d=$('destination').value;const next=await api.history(d);if(d!==$('destination').value)return;
 if(request!==historyRequest)return;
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
const gib=value=>value==null?'—':(value/1024**3).toFixed(1)+' GiB';
const ioRate=value=>value==null?'—':(value/1024**2).toFixed(1)+' MiB/s';
let performancePending=false;
function performanceMeter(title,value,description){
 const metric=node('div');metric.className='performance-metric';
 const row=node('div');row.append(node('span',title),node('strong',description));
 const bar=node('progress');bar.max=100;bar.setAttribute('aria-label',title);
 if(value==null)bar.hidden=true;else bar.value=value;
 metric.append(row,bar);return metric
}
async function refreshPerformance(){
 if(!api||$('performance-panel').hidden||performancePending)return;
 performancePending=true;
 try{
  const data=await api.performance();
  if($('performance-panel').hidden)return;
  const percent=n=>n==null?'—':n.toFixed(1)+'%';
  const mem=data.memory;
  $('performance-system').replaceChildren(
   performanceMeter('CPU · '+data.logical+' 逻辑处理器',data.cpu,percent(data.cpu)),
   ...data.groups.map(g=>performanceMeter('处理器组 '+g.id+' · '+g.logical+' 逻辑处理器',g.cpu,percent(g.cpu))),
   performanceMeter('物理内存',mem?100*mem.used/mem.total:null,mem?gib(mem.used)+' / '+gib(mem.total):'—')
  );
  const list=$('performance-processes');list.replaceChildren();
  if(!data.processes.length)list.append(node('p',running?'正在准备任务，等待引擎启动。':'暂无本批次 DIA-NN 进程。'));
  for(const process of data.processes){
   const card=node('div');card.className='performance-process';
   card.append(node('strong',process.name),node('small',(statuses[process.stage]||process.stage)+' · PID '+process.pid),
    parameterPairs([
     ['配置线程',process.threads],
     ['CPU 用量（逻辑处理器当量）',process.cpuEquivalent==null?'采样中':process.cpuEquivalent.toFixed(1)],
     ['驻留内存',gib(process.memory)],
     ['进程读取 / 写入',ioRate(process.readRate)+' / '+ioRate(process.writeRate)]
    ]));
   list.append(card)
  }
  label('performance-status','更新于 '+new Date().toLocaleTimeString('zh-CN'))
 }catch(error){
  $('performance-system').replaceChildren();$('performance-processes').replaceChildren();
  label('performance-status','无法读取性能计数器，请重新打开侧栏重试。')
 }finally{performancePending=false}
}
function togglePerformance(open){
 $('performance-panel').hidden=!open;
 $('nav-performance').setAttribute('aria-expanded',String(open));
 if(open){$('close-performance').focus();refreshPerformance()}
 else $('nav-performance').focus()
}
$('nav-performance').onclick=()=>togglePerformance($('performance-panel').hidden);
$('close-performance').onclick=()=>togglePerformance(false);
async function poll(){
 if(checking)return;checking=true;
 try{
 const x=await api.status(),prev=running,oldFolder=live?.folder;running=x.running;live=x.state;
 const key=JSON.stringify(live);
 if(lastKey!==key||prev!==running){lastKey=key;renderRun();if(prev&&(!running||oldFolder&&live?.folder!==oldFolder)){logKey='';await refresh()}else if(view==='results'&&running&&live?.folder){records=[live,...records.filter(r=>r.folder!==live.folder)];drawHistory()}}
 if(running||prev)await updateLog()
 if($('queue-dialog').open)await drawQueue()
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
 for(const [tab,ids] of Object.entries({engine:['sidebar-settings-icon','engine-status','sidebar-engine-btn'],appearance:['nav-appearance','status-theme-btn'],resources:['status-resources-btn','summary-open-resources']}))for(const id of ids)$(id).onclick=()=>openSettings(tab);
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
 loadConfig(data.cfg);records=data.history;notifyReady();drawHistory();await poll();setInterval(poll,1700);
 setInterval(refreshPerformance,1700)
});
