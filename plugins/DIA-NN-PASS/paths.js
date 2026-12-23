// Path feedback stays separate from transient engine status and validation notices.
const pathLabels={destination:'结果目录',engine:'DIA-NN 引擎',fasta:'蛋白 FASTA',raw:'样品'};
const pathAdvice={
 destination:'请改用英文目录，例如 D:\\DIA-NN-PASS\\runs，否则无法写出 Parquet 报告。批次名称可用中文。',
 engine:'建议选择英文路径下的 diann.exe，避免引擎或依赖文件加载失败。',
 fasta:'运行时会将 FASTA 复制到批次的英文路径，原文件不变。',
 raw:'程序会按需解压或建立英文路径副本，原文件不变。请预留本地磁盘空间。'
};
function pathIssues(paths){
 const unique=[...new Set(paths.map(s=>String(s||'').trim()).filter(s=>/[^\x00-\x7F]/.test(s)))];
 if(!unique.length)return null;
 const chinese=unique.some(s=>/\p{Script=Han}/u.test(s));
 return {paths:unique,reason:chinese?'含中文':'含非 ASCII 字符'};
}
function pathMessage(k,issue){
 return pathLabels[k]+'路径'+issue.reason+'。'+pathAdvice[k];
}
function drawPathWarnings(el,items){
 const signature=JSON.stringify(items);
 if(el.dataset.issues===signature)return;
 el.dataset.issues=signature;el.replaceChildren();el.hidden=!items.length;
 for(const [k,issue] of items){
  const box=node('div');box.className='path-line'+(k==='destination'?' blocking':'');
  box.append(node('strong',pathLabels[k]+'路径'+issue.reason+(issue.paths.length>1?'（'+issue.paths.length+' 条）':'')+'。'),document.createTextNode(pathAdvice[k]));
  if(issue.paths.length===1){const line=node('div',issue.paths[0]);line.className='path-example';box.append(line)}
  else{
   const detail=node('details');detail.append(node('summary','查看涉及的 '+issue.paths.length+' 条路径'));
   for(const s of issue.paths)detail.append(node('div',s));
   box.append(detail)
  }
  el.append(box)
 }
}
function checkPaths(){
 const items=[];
 for(const k of ['destination','engine','fasta']){
  const field=$(k),issue=pathIssues([field.value]);
  field.classList.toggle('path-caution',!!issue);
  field.setAttribute('aria-invalid',String(!!issue&&k==='destination'));
  field.setAttribute('aria-describedby',k==='engine'?'engine-warning':'path-warnings');
  if(issue)items.push([k,issue]);
  if(k==='engine')drawPathWarnings($('engine-warning'),issue?[[k,issue]]:[])
 }
 const raw=pathIssues(active().flatMap(p=>p.raw));
 if(raw)items.push(['raw',raw]);
 const previous=q('#notice span').textContent;
 if(previous.startsWith('结果目录路径含')&&!items.some(([k,issue])=>k==='destination'&&pathMessage(k,issue)===previous))notice('');
 drawPathWarnings($('path-warnings'),items);
 return items
}
function pastedPaths(){return $('paths').value.split(/\r?\n/).map(s=>s.trim().replace(/^"|"$/g,'')).filter(Boolean)}
function checkImport(){
 const inputs=all('#candidates input');
 const selected=inputs.filter(t=>t.checked);
 const candidates=selected.length?selected:inputs;
 const issue=pathIssues([...candidates.map(t=>choices[t.value]),...pastedPaths()]);
 drawPathWarnings($('import-warning'),issue?[['raw',issue]]:[]);
}
function bindPathWarnings(){
 for(const k of ['destination','engine','fasta'])$(k).addEventListener('input',checkPaths);
 $('candidates').addEventListener('change',checkImport);
 $('paths').addEventListener('input',checkImport);
}
