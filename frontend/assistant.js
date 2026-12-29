(function () {
  const el = name => document.getElementById('ai-' + name);
  const api = () => window.pywebview.api;
  const refs = {config: '共享引擎配置', search: 'ProSearch 设置', proms: 'ProMS 使用说明'};
  let chats = [];
  let chat;
  let busy = false;
  let switching = false;
  let ready;
  let deleting = false;
  let saving = Promise.resolve();
  let selected = [];
  const runFiles = {};
  let moduleFiles = {};
  let moduleSchemas = [];
  let runPlan;
  let runBusy = false;

  function invalidatePlan() {
    runPlan = null;
    el('execute').hidden = true;
    el('plan-summary').hidden = true;
    el('open-run').hidden = true;
    el('replay').hidden = true;
    el('dia-transfer').hidden = true;
    el('search-transfer').hidden = true;
  }

  function showPlan() {
    el('run-panel').hidden = false;
    el('scroll').scrollTop = 0;
  }

  async function loadReplay(id) {
    if (runBusy || !id) return;
    const next = await api().ai_replay_run(id);
    if (next.error) return runText(next.error);
    runPlan = next;
    el('plan-summary').textContent = next.search_preview ? searchPlan(next).join('\n') : next.diann_preview ? diaPlan(next).join('\n') : next.prm_preview ? prmPlan(next).join('\n') : JSON.stringify({
      原任务: id, 新任务: next.id, 模块: next.name, 阶段: next.stages,
      参数: next.options || next.analysis, 输入: next.files, 输出: next.output
    }, null, 2);
    el('plan-summary').hidden = false;
    el('execute').hidden = false;
    runText('复现方案已生成。确认执行时将重新检查原始输入及引擎的哈希值。');
    el('plan-summary').scrollIntoView({block:'start'});
  }

  function lockRun(locked) {
    runBusy = locked;
    for (const node of el('run-panel').querySelectorAll('input, select, button[data-input], button[data-module-input], #ai-prepare, #ai-execute')) {
      node.disabled = locked;
    }
  }

  let reportSamples = [];
  let reportRequest = '';

  function reportFields(data) {
    const area = el('report-fields');
    area.replaceChildren();
    reportSamples = data.samples;
    area.dataset.fingerprint=data.fingerprint;
    element('strong',data.source_kind + ' · ' + data.total_proteins + ' 个蛋白组 · ' + data.samples.length + ' 个样本',area);
    element('div','请核对建议分组。清空组名可排除该样本。',area);
    const table = element('table','',area);
    const head = element('tr','',table);
    for (const title of ['样本','检出','缺失率','分组']) element('th',title,head);
    data.samples.forEach((s,i)=>{
      const row = element('tr','',table);
      element('td',s.name,row).title=s.column;
      element('td',String(s.detected),row);
      element('td',data.total_proteins ? (100*s.missing/data.total_proteins).toFixed(1)+'%' : '—',row);
      const input=element('input','',element('td','',row));
      input.id='ai-r-group-'+i;
      input.value=s.group || '';
      input.setAttribute('aria-label',s.name+' 分组');
    });
    const grid=element('div','',area);
    grid.className='ai-report-grid';
    function field(key,label,value,choices) {
      const wrap=element('label',label,grid);
      const input=element(choices?'select':'input','',wrap);
      input.id='ai-r-'+key;
      if (choices) for(const [val,text] of choices) element('option',text,input).value=val;
      input.value=value;
      return input;
    }
    const q=reportRequest;
    const pair=q.match(/([\w.-]+)\s+vs\.?\s+([\w.-]+)/i);
    const fromRole=role=>q.match(new RegExp('([A-Za-z0-9_.-]+)\\s*(?:是|为)\\s*'+role))?.[1] || '';
    field('case','处理组',pair?.[1] || fromRole('(?:实验组|处理组)'));
    field('control','对照组',pair?.[2] || fromRole('对照组'));
    field('title','项目名（可选）','');
    const sp=data.species_options.find(x=>q.includes(x.latin)||(x.cn && q.includes(x.cn)));
    field('species','物种（请核对）',sp?.latin || data.species?.latin || '',[['','请选择'],...data.species_options.map(x=>[x.latin,x.cn+' · '+x.latin])]);
    field('test','双样本 t 检验',/welch/i.test(q)?'welch':'student',[['student','Student'],['welch','Welch']]);
    field('sig','显著性指标',/BH|FDR/i.test(q)&&!/不用|不做|不使用|原始/i.test(q)?'bh_fdr':'raw_p',[['raw_p','原始 P'],['bh_fdr','BH-FDR']]);
    field('fc','上调 FC（下调取倒数）',q.match(/\bFC\s*(?:阈值|改为|改成)?\s*[≥>=为]*\s*(\d+(?:\.\d+)?)/i)?.[1] || '1.5');
    field('p','显著性阈值',q.match(/(?:P|FDR)\s*[<≤=]+\s*(0?\.\d+)/i)?.[1] || '0.05');
    field('enrichment','富集分析','none',[['none','关闭（离线）'],['david','DAVID'],['string','STRING']]);
    field('email','DAVID 注册邮箱','').type='email';
    for(const [key,label] of [['ppi','生成 STRING PPI 网络（Cytoscape）'],['online','允许向所选服务提交基因列表、物种和分析参数，DAVID 还会收到注册邮箱']]){
      const wrap=element('label','',area);
      const box=element('input','',wrap);
      box.type='checkbox';box.id='ai-r-'+key;wrap.append(' '+label);
    }
    area.oninput=invalidatePlan;
    area.onchange=invalidatePlan;
    runText('请确认物种、分组与比较方向。联网功能默认关闭。');
  }

  function reportOptions() {
    if(!el('r-case')) throw new Error('请先选择文件并等待样本检查完成');
    const opts={fingerprint:el('report-fields').dataset.fingerprint,groups:reportSamples.map((s,i)=>({column:s.column,group:el('r-group-'+i).value}))};
    for(const key of ['case','control','title','species','fc','p','sig','test','enrichment','email']) opts[key]=el('r-'+key).value;
    for(const key of ['ppi','online']) opts[key]=el('r-'+key).checked;
    return opts;
  }

  function reportPlan(plan) {
    const o=plan.options;
    return ['Report PASS · '+o.source_kind+' · '+o.total_proteins+' 个蛋白组',plan.files.source,
      o.species+' ｜ '+o.case+' vs '+o.control, ...[o.case,o.control,''].map(g=>(g||'排除')+'：'+(o.groups.filter(s=>s.group===g).map(s=>s.name).join('、')||'无')),
      o.test+' · '+o.sig+' < '+o.p+' · FC 上调 '+o.fc+' / 下调 '+(1/o.fc).toFixed(4),
      '项目：'+(o.title||'自动命名')+' ｜ 每组至少 2 个非零值 · 不额外归一化',
      '富集：'+o.enrichment+' ｜ PPI：'+(o.ppi?'STRING + Cytoscape':'关闭'), '输出：'+plan.output];
  }

  function reportSummary(result) {
    if(!result.report || result.status!=='complete')return '';
    const s=result.report.summary;
    return ['','Report PASS · '+s.case_group+' vs '+s.control_group,
      s.ttest_method+' · '+s.significance_metric+' 阈值 '+result.options.p+' · FC '+result.options.fc,
      '保留 '+s.kept_rows+' 个蛋白组，统计上调 '+s.up_rows+'，下调 '+s.down_rows,
      '组特异检出（另列）：'+s.case_group+' '+s.case_specific_rows+'，'+s.control_group+' '+s.control_specific_rows,
      '富集 '+JSON.stringify(result.report.enrichment_status)+' ｜ PPI '+result.report.ppi_status,
      '网页报告：'+result.report.report_html].join('\n');
  }


  async function prmFields(area) {
    const box=element('div','',area);
    box.className='ai-prm-settings';
    const label=element('label','定量参数来源 ',box);
    const select=element('select','',label);
    select.id='ai-prm-template';
    element('option','历史 run.json 或定量预设 JSON',select).value='';
    const presetRow=area.querySelector('[data-module-input="preset"]').parentElement;
    area.insertBefore(box,presetRow);
    select.onchange=()=>{
      presetRow.hidden=!!select.value;
      invalidatePlan();
      runText(select.value?'使用所选模板当前的默认参数，请在执行前核对算法。':'请选择 PRM PASS 的定量预设或历史 run.json。');
    };
    const note=element('div','正在读取本机 PRM PASS 模板…',box);
    note.className='form-hint';
    try {
      const result=await api().ai_prm_templates();
      if(result.error)throw new Error(result.error);
      for(const item of result.templates) element('option',item.name,select).value=item.id;
      note.textContent='可选单个 .d 或包含多个 .d 的目录。采集表需与样本和模板匹配。';
    } catch(err) {note.textContent=err.message;}
  }

  function prmPlan(plan) {
    const data=plan.prm_preview;
    const q=data.quantitation;
    const samples=Object.entries(plan.references).filter(([k])=>k.startsWith('raw_')).map(([,p])=>p);
    const lines=['PRM PASS · '+data.template,
      data.sample_count+' 个样本 · '+data.schedule_rows+' 条采集记录 · '+data.targets+' 个靶标条目',
      '采集方法：'+data.methods.join('、'),'采集表：'+plan.files.schedule,
      '定量预设：'+(plan.files.preset || '已安装模板默认参数'),
      ...Object.entries(data.algorithms).map(([k,v])=>k.toUpperCase()+' · '+v),
      '样本：',...samples,'Skyline：'+plan.references.skyline,'输出目录：'+plan.output];
    for(const [key,label] of [['ms1_extraction','MS1 提取'],['ms2_extraction','MS2 提取'],
        ['ms2_top','MS2 Top'],['ion_mobility','离子淌度'],['rt_filter','RT 筛选'],['qc','质控']]){
      if(q[key]!=null)lines.push(label+'：'+JSON.stringify(q[key]));
    }
    return lines;
  }

  function prmSummary(result) {
    const s=result.prm_summary;
    if(!s || result.status!=='complete')return '';
    return ['','PRM PASS · '+s.samples+' 个样本 · 定量表 '+s.rows+' 行',
      '需复核 '+s.review+' 行 · 无质控标注 '+s.unknown+' 行',
      ...s.examples.map(x=>[x.sample,x.sequence,x.qc].filter(Boolean).join(' · ')),
      '定量表：'+s.source].join('\n');
  }


  async function transferReport(path){
    reportRequest='';
    el('module').value='report';
    moduleFields();
    moduleFiles.source=path;
    el('extra-fields').querySelector('[data-module-input="source"]').nextElementSibling.textContent=path;
    lockRun(true);
    showPlan();
    runText('正在读取 DIA-NN 主报告…');
    try {
      const data=await api().ai_report_inspect(path);
      if(data.error)throw new Error(data.error);
      reportFields(data);
    } catch(err){runText(err.message);}
    finally{lockRun(false);}
  }

  let searchRequest='';
  let searchSamples=[];

  async function searchFields(area) {
    const box=element('div','',area);
    box.id='ai-search-fields';
    runText('正在读取 ProSearch PASS 预设…');
    const cfg=await api().ai_search_settings();
    if(!box.isConnected)return;
    if(cfg.error)return runText(cfg.error);
    const files=moduleFiles;
    const grid=element('div','',box);
    grid.className='ai-report-grid';
    const preset=element('select','',element('label','工作流',grid));
    preset.id='ai-search-preset';
    for(const [key,item] of Object.entries(cfg.presets))element('option',item.title,preset).value=key;
    element('option','自选 .workflow 文件',preset).value='';
    const match=Object.keys(cfg.presets).find(k=>searchRequest.includes(cfg.presets[k].title));
    preset.value=match || (/多肽组|肽组学/.test(searchRequest)&&cfg.presets.peptidomics?'peptidomics':cfg.presets[cfg.preset]?cfg.preset:'');
    for(const [key,label,pattern] of [['threads','线程数',/(\d+)\s*(?:个)?线程/],['ram','内存 (GB)',/(\d+)\s*G(?:B)?\s*(?:内存)?/i]]){
      const field=element('input','',element('label',label,grid));
      field.type='number';field.min=0;field.id='ai-search-'+key;
      field.value=searchRequest.match(pattern)?.[1]??cfg[key];
    }
    const dry=element('input','',element('label','',box));
    dry.id='ai-search-dry';dry.type='checkbox';dry.checked=true;
    dry.parentElement.append(' 只预演工作流（取消勾选后才会正式搜库）');
    const pathRows={};
    for(const [key,title] of Object.entries({installation:'FragPipe 目录',workflow:'工作流文件',fasta:'蛋白 FASTA',output_parent:'结果目录'})){
      const row=element('div','',box);row.className='ai-run-field';
      const btn=element('button',title,row);
      btn.dataset.moduleInput=key;
      const label=element('span','',row);
      pathRows[key]={row,label};
      label.textContent=files[key]=cfg[key]||'';
      btn.onclick=async()=>{
        const r=await api().ai_search_pick(key);
        if(!box.isConnected||runBusy)return;
        if(r.error)return runText(r.error);
        if(!r.paths)return;
        label.textContent=files[key]=r.paths[0];
        invalidatePlan();
      };
    }
    const info=element('div','',box);info.className='form-hint';
    function applyPreset(){
      const item=cfg.presets[preset.value];
      pathRows.workflow.row.hidden=!!item;
      if(item?.fasta)pathRows.fasta.label.textContent=files.fasta=item.fasta;
      info.textContent=(item?.detail||'请核对工作流与 FASTA')+'。切换预设保留现有样本的采集类型，请逐行确认。';
      invalidatePlan();
    }
    preset.onchange=applyPreset;applyPreset();
    const actions=element('div','',box);actions.className='ai-search-buttons';
    const list=element('div','',box);
    list.className='ai-search-list';
    searchSamples=[];
    function renderRows(){
      list.replaceChildren();
      if(!searchSamples.length)return;
      for(const title of ['样本','实验名','重复','采集类型',''])element('strong',title,list);
      searchSamples.forEach((s,i)=>{
        element('span',s.path.split(/[\\/]/).pop(),list).title=s.path;
        for(const key of ['experiment','replicate','kind']){
          const input=element(key==='kind'?'select':'input','',list);
          input.setAttribute('aria-label',key+' '+(i+1));
          if(key==='kind')for(const type of cfg.types)element('option',type,input).value=type;
          input.value=s[key];
          input.oninput=()=>{s[key]=input.value;};
        }
        const remove=element('button','移除',list);remove.dataset.moduleInput='remove';
        remove.onclick=()=>{searchSamples.splice(i,1);invalidatePlan();renderRows();};
      });
    }
    for(const [key,title] of Object.entries({folder:'添加 .d 或目录',raw:'添加质谱文件',manifest:'导入样本清单'})){
      const btn=element('button',title,actions);btn.dataset.moduleInput=key;
      btn.onclick=async()=>{
        const r=await api().ai_search_pick(key);
        if(!box.isConnected||runBusy)return;
        if(r.error)return runText(r.error);
        const rows=r.samples||r.paths?.map(path=>({path,experiment:path.split(/[\\/]/).pop().replace(/\.[^.]+$/,'').replace(/[^\w\u4e00-\u9fff.-]/g,'_'),replicate:'1',kind:cfg.presets[preset.value]?.sample_type||'DDA'}));
        if(!rows)return;
        const seen=new Set(searchSamples.map(s=>s.path.toLowerCase()));
        for(const row of rows)if(!seen.has(row.path.toLowerCase())){
          seen.add(row.path.toLowerCase());searchSamples.push(row);
        }
        invalidatePlan();renderRows();runText('已添加 '+searchSamples.length+' 个样本，请核对实验名、重复和采集类型。');
      };
    }
    const target=element('button','已有 combined_ion.tsv？生成 PRM 靶标表',box);
    target.dataset.moduleInput='targets';
    target.onclick=()=>openTargets();
    box.oninput=invalidatePlan;box.onchange=invalidatePlan;
    runText('请核对 FASTA 物种。结果目录使用英文路径，线程和内存填 0 表示自动。');
  }

  function openTargets(path){
    if(runBusy)return;
    el('module').value='prosearch_targets';
    moduleFields();
    if(path){
      moduleFiles.ions=path;
      el('extra-fields').querySelector('[data-module-input="ions"]').nextElementSibling.textContent=path;
    }
    runText('选择靶肽清单（CSV 或 TSV）和 combined_ion.tsv，确认后生成完整表与仪器输入表。');
    showPlan();
  }

  function searchOptions(){
    if(!el('search-dry'))throw new Error('请等待读取预设');
    if(!el('search-threads').value||!el('search-ram').value)throw new Error('请填写线程和内存');
    return {preset:el('search-preset').value,threads:Number(el('search-threads').value),
      ram:Number(el('search-ram').value),dry_run:el('search-dry').checked,samples:searchSamples};
  }

  function searchPlan(plan){
    const s=plan.search_preview,o=plan.options,p=s.params;
    return ['ProSearch PASS · '+(o.dry_run?'仅预演，不执行搜库':'正式搜库')+' · '+s.title,
      s.jars.join('、')+' · 线程 '+(o.threads||'自动')+' · 内存 '+(o.ram?o.ram+' GB':'自动'),
      'FASTA：'+plan.files.fasta,'工作流：'+(plan.files.workflow||s.title),
      '酶切：'+(p['msfragger.search_enzyme_name_1']||'见工作流')+' · 肽长：'+(p['msfragger.digest_min_length']||'?')+'–'+(p['msfragger.digest_max_length']||'?'),
      '结果根目录：'+o.output_parent+'（新建独立批次）',
      ...o.samples.map((x,i)=>[i+1,x.kind,x.experiment||'未分组',x.replicate||'未编号',x.path].join(' · '))];
  }

  function searchSummary(result){
    const s=result.search_summary,t=result.target_summary;
    if(t)return '\n靶肽 '+t.targets+' 条 · 可导出离子 '+t.ions+' 条 · 未匹配 '+t.unmatched+' 条 · 测量不完整 '+t.incomplete+' 条 · 已过滤 '+t.filtered+' 条'+
      (t.ions?'\n完整表及仪器输入表：'+t.folder:'\n没有可导出的离子，请查看 review.json');
    if(!s)return '';
    if(s.dry_run)return '\n仅完成 FragPipe 预演，未生成鉴定结果。';
    return '\n'+s.samples+' 个样本 · '+s.tables.length+' 份结果表\n'+s.tables.slice(0,10).map(x=>x.file+(x.rows==null?'':' · '+x.rows+' 行')).join('\n');
  }


  let diaRequest='';
  async function diaFields(area) {
    const box=element('div','',area);
    box.id='ai-dia-fields';
    runText('正在读取本机 DIA-NN PASS 预设…');
    const cfg=await api().ai_diann_settings();
    if(!box.isConnected)return;
    if(cfg.error)return runText(cfg.error);
    const grid=element('div','',box);
    grid.className='ai-report-grid';
    function field(key,label,type,value) {
      const wrap=element('label',label,grid);
      const input=element(type==='select'?'select':'input','',wrap);
      input.id='ai-dia-'+key;
      if(type!=='select'){input.type=type;input.value=value??'';}
      return input;
    }
    const profile=field('profile','搜库预设','select');
    for(const item of cfg.profiles)element('option',item.name,profile).value=item.id;
    const wanted=cfg.profiles.find(x=>(x.id==='kgg'&&diaRequest.includes('泛素化'))||diaRequest.includes(x.name)||new RegExp('\\b'+x.id+'\\b','i').test(diaRequest));
    profile.value=wanted?.id||'global';
    field('title','批次名','text','PASS AI');
    field('threads','线程数','number',cfg.threads);
    const get=k=>el('dia-'+k);
    const flags=element('div','',box);
    flags.className='ai-dia-flags';
    const labels={misses:'漏切次数',charge:'最大电荷',varMods:'可变修饰上限',maxPepLen:'最长肽长',ms1:'MS1 精度 (ppm)',ms2:'MS2 精度 (ppm)',window:'扫描窗',fdr:'前体 FDR (%)',low:'前体 m/z 下限',high:'前体 m/z 上限'};
    const switches={cam:'固定 CAM',excision:'起始 M 切除',oxidation:'M 氧化',nAc:'蛋白 N 端乙酰化',mbr:'MBR（多样本）',contaminants:'cRAP 污染物库'};
    for(const [key,name] of Object.entries(labels))field(key,name,'number').step='any';
    for(const [key,name] of Object.entries(switches)){
      const label=element('label','',flags);
      const check=element('input','',label);
      check.type='checkbox'; check.id='ai-dia-'+key;label.append(' '+name);
    }
    function apply() {
      const preset=cfg.profiles.find(x=>x.id===profile.value);
      const values={...preset.params,...preset.options};
      for(const key of Object.keys(labels))get(key).value=values[key];
      for(const key of Object.keys(switches))get(key).checked=values[key];
      invalidatePlan();
    }
    profile.onchange=apply;
    apply();
    const fdr=diaRequest.match(/FDR\s*[<≤=为]*\s*(\d+(?:\.\d+)?)\s*%/i);
    if(fdr)get('fdr').value=fdr[1];
    const threads=diaRequest.match(/(\d+)\s*(?:个)?线程/);
    if(threads)get('threads').value=threads[1];
    element('div','Bruker 前体范围填 0 / 0 自动读取。其他格式请填写范围。请核对 FASTA 物种和固定修饰。',box).className='form-hint';
    const files=moduleFiles;
    files.samples=[];
    const list=element('div','',box);
    function renderSamples(){
      list.replaceChildren();
      files.samples.forEach((path,i)=>{
        const row=element('div','',list);row.className='ai-run-field';
        element('span',path,row);
        const del=element('button','移除',row);
        del.dataset.moduleInput='sample';
        del.onclick=()=>{files.samples.splice(i,1);invalidatePlan();renderSamples();};
      });
    }
    for(const [key,title] of Object.entries({engine:'DIA-NN 引擎',fasta:'FASTA',destination:'结果根目录',folder:'添加 .d 或目录',raw:'添加 RAW / mzML / DIA'})){
      const row=element('div','',box);row.className='ai-run-field';
      const button=element('button',title,row);
      button.dataset.moduleInput=key;
      const label=element('span','',row);
      if(key in cfg)label.textContent=files[key]=cfg[key]||'';
      button.onclick=async()=>{
        const result=await api().ai_diann_pick(key);
        if(!box.isConnected||runBusy)return;
        if(result.error)return runText(result.error);
        if(!result.paths?.length)return;
        invalidatePlan();
        if(key in cfg)label.textContent=files[key]=result.paths[0];
        else {files.samples=[...new Set([...files.samples,...result.paths])];renderSamples();}
      };
    }
    box.append(list);
    const previous=element('button','已有搜库结果？选择蛋白矩阵或报告交给 Report PASS',box);
    previous.dataset.moduleInput='previous';
    previous.onclick=async()=>{
      const file=await api().ai_pick_module_file('report','source');
      if(file.error)return runText(file.error);
      if(file.path && box.isConnected && !runBusy)await transferReport(file.path);
    };
    box.oninput=invalidatePlan;
    box.onchange=invalidatePlan;
    runText('每个任务运行一个预设。请添加样本并核对参数。');
  }

  function diaOptions(){
    const box=el('dia-fields');
    if(!el('dia-profile'))throw new Error('请等待预设加载');
    const result={};
    for(const node of box.querySelectorAll('input,select')){
      if(node.type==='number'&&!node.value.trim())throw new Error('请填全搜库参数');
      result[node.id.slice(7)]=node.type==='checkbox'?node.checked:node.type==='number'?Number(node.value):node.value;
    }
    return result;
  }

  function diaPlan(plan){
    const d=plan.diann_preview,t=d.task,o=t.options,c=plan.options.config;
    return ['DIA-NN PASS v'+d.version+' · '+t.name+' · '+c.name,
      t.raw.length+' 个样本 · '+c.threads+' 线程 · MBR '+(t.mbr?'开启':'关闭'),
      '前体范围 '+d.bounds.join(' – ')+' m/z · 前体 FDR '+o.fdr+'%',
      '漏切 '+t.misses+' · 最大电荷 '+t.charge+' · 最长肽长 '+t.maxPepLen+' · 可变修饰上限 '+t.varMods,
      'MS1 / MS2 精度 '+o.ms1+' / '+o.ms2+' ppm · 扫描窗 '+o.window,
      '固定 CAM '+(o.cam?'开':'关')+' · 起始 M 切除 '+(o.excision?'开':'关')+' · M 氧化 '+(o.oxidation&&t.varMods?'开':'关')+' · N 端乙酰化 '+(o.nAc&&t.varMods?'开':'关'),
      '污染物库：'+(t.contaminants||'关闭'),'FASTA：'+c.fasta,'引擎：'+c.engine,
      '结果根目录：'+c.destination+'（新建独立批次）',...t.raw];
  }

  function diaSummary(result){
    const s=result.diann_summary;
    if(!s||result.status!=='complete')return '';
    return ['','DIA-NN PASS · '+result.diann_preview.task.name,
      '报告检出 '+s.runs.length+' 个运行 · '+s.rows+' 行中 '+s.passed+' 行通过 '+s.fdr+'% 筛选',
      ...(s.target==null?[]:['目标修饰前体行 '+s.target+' · 定位概率 ≥0.90 的位点行 '+s.p90]),
      ...[...s.warnings,...(s.engineWarnings||[])].map(x=>'需复核：'+x),'主报告：'+s.report].join('\n');
  }


  function moduleFields() {
    const mode = el('module').value;
    const info = moduleSchemas.find(schema => schema.id === mode);
    moduleFiles = {};
    invalidatePlan();
    el('protein-fields').hidden = !!info;
    el('extra-fields').hidden = !info;
    el('extra-fields').replaceChildren();
    if (!info) return;
    if(mode==='prosearch'){
      searchFields(el('extra-fields')).catch(e=>runText(e.message));
      return;
    }
    if (mode==='diann') {
      diaFields(el('extra-fields')).catch(e=>runText(e.message));
      return;
    }
    for (const field of info.fields) {
      const row = element('div', '', el('extra-fields'));
      row.className = 'ai-run-field';
      const button = element('button', '选择 ' + field.label, row);
      button.dataset.moduleInput = field.key;
      const label = element('span', '未选择', row);
      button.onclick = async () => {
        const result = await api().ai_pick_module_file(mode, field.key);
        if (result.error) runText(result.error);
        else if (result.path) {
          moduleFiles[field.key] = result.path;
          label.textContent = result.path;
          invalidatePlan();
          if (mode === 'report') {
            el('report-fields').replaceChildren();
            lockRun(true);
            runText('Report PASS 正在检查文件与样本…');
            try {
              const data = await api().ai_report_inspect(result.path);
              if(data.error) throw new Error(data.error);
              reportFields(data);
            } catch(err) {runText(err.message);}
            finally {lockRun(false);}
          }
        }
      };
    }
    if (mode === 'report') {
      element('div','',el('extra-fields')).id='ai-report-fields';
      runText('选择 DIA-NN 蛋白矩阵、report.parquet 或 Spectronaut 导出包。');
    }
    if (mode === 'prm') {
      runText('选择 Bruker 样本、采集靶标表和定量参数。');
      prmFields(el('extra-fields'));
    }
    if (mode === 'fragpipe') {
      for (const [key, title, initial] of [['threads','线程数',16], ['ram','内存 GB',32]]) {
        const label = element('label', title + ' ', el('extra-fields'));
        const input = element('input','',label);
        input.id = 'ai-' + key;
        input.type = 'number';
        input.min = '1';
        input.value = initial;
        input.onchange = invalidatePlan;
      }
      const label = element('label','',el('extra-fields'));
      const box = element('input','',label);
      box.id = 'ai-dry-run';
      box.type = 'checkbox';
      box.checked = true;
      box.onchange = invalidatePlan;
      label.append(' 仅校验工作流（dry run）');
    }
    if (mode === 'proms_batch') {
      const label = element('label','',el('extra-fields'));
      const box = element('input','',label);
      box.id = 'ai-online';
      box.type = 'checkbox';
      box.onchange = invalidatePlan;
      label.append(' 允许该预设向 DAVID 提交基因列表及相关分析参数');
    }
  }

  function runText(text) {
    el('run-state').textContent = text;
  }

  async function prepareRun() {
    if (runBusy) return;
    invalidatePlan();
    lockRun(true);
    runText('正在校验文件、分组和预设…');
    try {
      const mode = el('module').value;
      const template = mode === 'prm' ? el('prm-template').value : '';
      const files = {...moduleFiles};
      if (template) delete files.preset;
      const options = mode==='prosearch' ? searchOptions() : mode==='diann' ? diaOptions() : template ? {template_id:template} : mode === 'report' ? reportOptions() : mode === 'fragpipe' ? {
        threads: Number(el('threads').value), ram: Number(el('ram').value), dry_run: el('dry-run').checked
      } : mode === 'proms_batch' ? {online: el('online').checked} : {};
      const plan = mode === 'protein'
        ? await api().ai_prepare_run(runFiles, el('case').value, el('control').value, el('volcano').checked)
        : await api().ai_prepare_module(mode, files, options);
      if (plan.error) throw new Error(plan.error);
      runPlan = plan;
      const details = plan.search_preview ? searchPlan(plan) : plan.diann_preview ? diaPlan(plan) : plan.prm_preview ? prmPlan(plan) : plan.kind === 'report' ? reportPlan(plan) : plan.kind ? [
        '模块：' + plan.name, '执行引擎：' + plan.engine, '选项：' + JSON.stringify(plan.options, null, 2),
        '输入：' + JSON.stringify(plan.files, null, 2),
        '依赖：' + JSON.stringify(plan.references, null, 2), '输出目录：' + plan.output
      ] : [
        '预设：' + plan.name,
        '执行模块：' + plan.stages.join(' → '),
        '处理组 / 对照组：' + plan.analysis.case_group + ' / ' + plan.analysis.control_group,
        '样本数：' + JSON.stringify(plan.sample_counts),
        '统计参数：' + JSON.stringify(plan.analysis, null, 2),
        '文件：' + JSON.stringify(plan.files, null, 2),
        '输出目录：' + plan.output
      ];
      if (!plan.kind && plan.stages.includes('volcano')) details.push('火山图：' + JSON.stringify(plan.plot, null, 2));
      el('plan-summary').textContent = details.join('\n');
      el('plan-summary').hidden = false;
      el('execute').hidden = false;
      runText('请核对方案，并确认是否执行。');
      el('plan-summary').scrollIntoView({block:'start'});
    } catch (err) {
      runText(err.message);
    } finally {
      lockRun(false);
    }
  }

  async function executeRun() {
    if (runBusy || !runPlan) return;
    if(runPlan.search_preview && !runPlan.options.dry_run &&
       !window.confirm('确认执行正式 FragPipe 搜库？将使用已核对的 FASTA 和样本，新建独立结果目录。'))return;
    const id = runPlan.id;
    const taskChat = chat;
    lockRun(true);
    el('execute').hidden = true;
    runText('正在提交已确认的方案…');
    try {
      let result = await api().ai_execute_run(id);
      if (result.error) throw new Error(result.error);
      while (['queued', 'running'].includes(result.status)) {
        runText('运行中 · ' + (result.stage || '排队'));
        await new Promise(resolve => setTimeout(resolve, 1500));
        result = await api().ai_run_status(id);
        if (!result.status) throw new Error(result.error || '无法读取任务状态');
      }
      const message = (result.status === 'complete' ? (result.diann_summary?.status==='review'?'搜库完成 · 需复核':'分析完成') : result.status === 'validated' ? '工作流校验完成（dry run）' : '分析失败 · ' + (result.error || result.status)) +
        '\n结果目录：' + (['diann','prosearch'].includes(result.kind) && result.native_result || result.output) + reportSummary(result) + prmSummary(result) + diaSummary(result) + searchSummary(result);
      const ions=result.search_summary?.tables.find(t=>t.file.split('/').pop()==='combined_ion.tsv');
      if(ions && result.status==='complete'){
        el('search-transfer').hidden=false;
        el('search-transfer').onclick=()=>openTargets(result.search_summary.folder+'/'+ions.file);
      }
      if(result.diann_summary?.downstream && result.status==='complete'){
        el('dia-transfer').hidden=false;
        el('dia-transfer').onclick=async()=>{
          if(runBusy)return;
          const path=result.diann_summary.downstream;
          await transferReport(path);
        };
      }
      runText(message);
      el('open-run').hidden = false;
      el('open-run').onclick = async () => {
        const result = await api().ai_open_run(id);
        if (result.error) runText(result.error);
      };
      el('replay').hidden = false;
      el('replay').onclick = () => loadReplay(id);
      taskChat.messages.push({role:'assistant', content:message, trace:['正式模块执行记录', result.output + '/ai-run.json']});
      if (!taskChat.title) taskChat.title = '分析任务';
      if (!chats.includes(taskChat)) chats.unshift(taskChat);
      history();
      if (taskChat === chat) render();
      save();
    } catch (err) {
      runText(err.message);
    } finally {
      runPlan = null;
      lockRun(false);
    }
  }

  function element(tag, text, parent) {
    const node = document.createElement(tag);
    node.textContent = text;
    parent.append(node);
    return node;
  }

  function notice(text) {
    el('notice').textContent = text;
  }

  function save() {
    const snapshot = JSON.parse(JSON.stringify({chats, port: Number(el('port').value)}));
    saving = saving.then(() => api().ai_save(snapshot)).then(() => true)
      .catch(() => { notice('历史记录保存失败，请检查配置目录。'); return false; });
    return saving;
  }

  function lockModel(locked) {
    switching = locked;
    for (const field of ['port', 'key', 'test', 'power', 'send', 'model']) {
      el(field).disabled = locked;
    }
    el('release').hidden = true;
  }

  function updatePower() {
    const online = !!el('model').value;
    const local = Number(el('port').value) === 18501;
    el('power').hidden = !local;
    el('power').disabled = busy || switching;
    el('power').classList.toggle('load', !online);
    el('power').textContent = online ? '释放显存' : '启动 Qwen4';
    el('release').hidden = true;
  }

  async function power(action) {
    if (busy || switching) return;
    lockModel(true);
    el('model').replaceChildren();
    const start = Date.now();
    function progress() {
      const seconds = Math.floor((Date.now() - start) / 1000);
      el('power').textContent = (action === 'load' ? '正在加载 ' : '正在释放 ') + seconds + ' 秒';
    }
    el('connect').textContent = 'Strata · 18501';
    notice('');
    progress();
    const timer = setInterval(progress, 1000);
    let error;
    try {
      error = (await api().ai_power(action)).error;
    } catch (err) {
      error = err.message;
    } finally {
      clearInterval(timer);
      await detect();
    }
    if (error) notice(error);
    else if (action === 'release' && !el('model').value) {
      el('settings').hidden = true;
      el('connect').textContent = '○  模型已释放';
      notice('');
    }
  }

  async function detect() {
    lockModel(true);
    el('model').replaceChildren();
    el('connect').textContent = '正在检测 Strata…';
    try {
      const result = await api().ai_models(Number(el('port').value), el('key').value);
      if (!result.models?.length) throw new Error(result.error || '请在 Strata 中加载模型。');
      for (const id of result.models) element('option', id, el('model'));
      el('connect').textContent = '●  Strata 已连接 · ' + el('port').value;
      el('settings').hidden = true;
      notice('');
    } catch (error) {
      el('connect').textContent = '○  Strata 未连接';
      const offline = Number(el('port').value) === 18501 && error.message.includes('无法连接');
      el('settings').hidden = offline;
      notice(offline ? '' : error.message);
    } finally {
      lockModel(false);
      updatePower();
    }
  }

  function history() {
    el('list').replaceChildren();
    for (const item of chats) {
      const row = element('div', '', el('list'));
      const btn = element('button', item.title, row);
      const remove = element('button', '删除', row);
      remove.className = 'delete-chat';
      remove.title = '删除本地对话「' + item.title + '」';
      remove.setAttribute('aria-label', remove.title);
      remove.onclick = async () => {
        if (deleting) return;
        if (busy || runBusy) return notice('请等待任务结束或停止当前回复后再删除对话。');
        if (!window.confirm(remove.title + '？此操作无法撤销。分析任务和结果文件会保留。')) return;
        deleting = true;
        const previous = chats;
        chats = chats.filter(c => c !== item);
        const ok = await save();
        deleting = false;
        if (!ok) { chats = previous; history(); return; }
        if (chat === item) openChat();
        else history();
        notice('已删除本地对话。');
      };
      btn.className = 'sidebar-link' + (item === chat ? ' selected' : '');
      btn.title = item.title;
      btn.onclick = () => openChat(item);
    }
  }

  function openChat(item) {
    if (deleting) return;
    if (busy) return notice('请先停止当前回复。');
    chat = item || {title: '', messages: []};
    selected = [];
    for (const id of chat.refs || []) {
      if (Object.hasOwn(refs, id)) selected.push({id, name: refs[id]});
    }
    el('input').value = '';
    el('menu').hidden = true;
    notice(chat.hadFile ? '历史文件摘录已释放，继续引用请重新添加文件。' : '');
    tags();
    history();
    render();
    el('input').focus();
  }

  function render() {
    const feed = el('feed');
    feed.replaceChildren();
    el('welcome').hidden = !!chat.messages.length;
    for (const msg of chat.messages) {
      const block = element('article', '', feed);
      block.className = msg.role;
      if (msg.trace?.length) {
        const details = element('details', '', block);
        element('summary', '已读取 ' + msg.trace.length + ' 项规则与资料', details);
        element('div', msg.trace.join('\n'), details);
      }
      if (msg.evidence && Object.keys(msg.evidence).length) {
        const evidence = element('details', '', block);
        element('summary', '查看程序返回的原始证据', evidence);
        element('pre', JSON.stringify(msg.evidence, null, 2), evidence);
      }
      const body = element('div', '', block);
      for (const part of msg.content.split(/(\*\*[^*\n]+\*\*|‘[^’]+’)/g)) {
        if (part.startsWith('**') && part.endsWith('**')) element('strong', part.slice(2,-2), body);
        else body.append(document.createTextNode(part));
      }
      if (msg.progress) element('div', msg.progress, block).className = 'ai-progress';
      if (msg.error) element('small', msg.error, block);
      if (msg.role === 'assistant' && !busy) {
        const copy = element('button', '复制', block);
        copy.onclick = async () => {
          try {
            await navigator.clipboard.writeText(msg.content);
            copy.textContent = '已复制';
          } catch { notice('请选中文字后按 Ctrl+C。'); }
        };
      }
    }
    el('scroll').scrollTop = el('scroll').scrollHeight;
  }

  function tags() {
    el('tags').replaceChildren();
    for (const ref of selected) {
      const chip = element('button', ref.name + '  ×', el('tags'));
      chip.title = ref.preview || '移除引用';
      chip.onclick = () => {
        selected = selected.filter(x => x !== ref);
        tags();
      };
    }
  }

  function add(ref) {
    if (selected.length >= 5) return notice('每次最多引用五项。');
    if (!selected.some(x => x.id === ref.id)) selected.push(ref);
    el('menu').hidden = true;
    el('input').value = el('input').value.replace(/@$/, '');
    tags();
    el('input').focus();
  }

  async function send() {
    if (switching || deleting) return;
    if (busy) {
      await api().ai_stop();
      return;
    }
    const question = el('input').value.trim();
    if (!question) return;
    const isSearch=/pro\s*search|fragpipe|msfragger/i.test(question);
    const targets=/combined_ion|导出.*靶标|生成.*靶标表/i.test(question);
    if(!runBusy && targets && /导出|生成|创建|筛选/.test(question)){
      openTargets();el('input').value='';return;
    }
    const isDia = /dia[- ]?nn|dia-pasef/i.test(question) &&
      (!/report\s*pass|pg_matrix|差异|下游|解读|生成报告/i.test(question) || /搜库|建库/.test(question));
    const isPrm = /PRM\s*PASS|prm-pasef|靶向定量|\bPRM\b/i.test(question);
    if (!runBusy && (isSearch || isDia || isPrm || /report\s*pass|pg_matrix|(?:DIA-?NN|Spectronaut).*(?:差异|报告|下游)/i.test(question)) &&
        /生成|帮我分析|创建|运行|跑一|开始分析|进行分析|重新分析|出报告|帮我.*定量|开始定量|新建|帮我.*搜库|开始搜库|执行搜库|预演|预检|帮我跑/.test(question)) {
      searchRequest=isSearch?question:'';
      diaRequest=isDia?question:'';
      reportRequest=isPrm||isDia?'':question;
      el('module').value=isSearch?'prosearch':isDia?'diann':isPrm?'prm':'report';
      moduleFields();
      showPlan();
      el('input').value='';
      chat.messages.push({role:'user',content:question},{role:'assistant',content:isSearch?'已打开 ProSearch PASS。请选择工作流、FASTA 和样本，默认只执行预演。':isDia?'已打开 DIA-NN PASS。请添加原始数据，核对 FASTA、预设及参数，确认后执行搜库。':isPrm?'已打开 PRM PASS。请选择样本和采集表，再选择定量预设。检查完成后请核对模板、靶标和积分算法。':'已打开 Report PASS。请选择输入文件，核对分组和参数后确认执行。联网分析需要手动启用。'});
      if(!chat.title)chat.title=question.slice(0,28);
      if(!chats.includes(chat))chats.unshift(chat);
      history();render();save();showPlan();
      return;
    }
    const model = el('model').value;
    if (!model) {
      if (!el('power').hidden) return notice('请点击上方「启动 Qwen4」，连接后再发送。');
      el('settings').hidden = false;
      return notice('请先检测本地模型。');
    }
    busy = true;
    updatePower();
    notice('');
    el('send').textContent = '■';
    el('send').title = '停止生成';
    el('menu').hidden = true;
    el('input').value = '';
    if (!chat.title) chat.title = question.slice(0, 28);
    chats = [chat, ...chats.filter(item => item !== chat)];
    history();
    chat.refs = selected.map(x => x.id).filter(id => Object.hasOwn(refs, id));
    chat.hadFile = selected.length > chat.refs.length;
    chat.messages.push({role: 'user', content: question});
    const messages = chat.messages.filter(m => !m.error).slice(-11);
    const reply = {role: 'assistant', content: '正在读取资料…'};
    let wantsPlan = false;
    let requestedModule;
    chat.messages.push(reply);
    render();
    try {
      const started = performance.now();
      let first, initialLength, lastTrace = -1;
      function progress(job) {
        const now = performance.now();
        const length = Array.from(job.text || '').length;
        if (length && !first) { first = now; initialLength = length; }
        let label = job.done ? (job.error ? '已结束' : '已完成') : length ? '正在生成' : job.stage || '读取资料';
        label += ' · ' + ((now - started) / 1000).toFixed(1) + ' 秒';
        if (first && now - first >= 500 && length > initialLength)
          label += ' · ' + Math.round((length - initialLength) * 1000 / (now - first)) + ' 字符/秒';
        return label;
      }
      let job = await api().ai_start(Number(el('port').value), el('key').value, model,
        messages, selected.map(x => x.id));
      while (!job.done && !job.error) {
        reply.progress = progress(job);
        const count = job.trace?.length || 0;
        if (reply.content !== job.text || count !== lastTrace) {
          reply.content = job.text || '';
          reply.trace = job.trace;
          lastTrace = count;
          render();
        } else {
          const status = el('feed').lastElementChild?.querySelector('.ai-progress');
          if (status) status.textContent = reply.progress;
        }
        await new Promise(resolve => setTimeout(resolve, 150));
        job = await api().ai_poll();
      }
      reply.content = job.text || '';
      reply.trace = job.trace;
      reply.progress = job.done ? progress(job) : '';
      reply.error = job.error;
      reply.evidence = job.evidence;
      wantsPlan = job.prepare;
      requestedModule = job.module;
    } catch (error) {
      reply.content = '';
      reply.progress = '';
      reply.error = error.message;
    } finally {
      if (reply.error && !reply.content && !el('input').value) el('input').value = question;
      busy = false;
      updatePower();
      el('send').textContent = '↑';
      el('send').title = '发送';
      render();
      if (wantsPlan) {
        if (!runBusy && requestedModule && el('module').value !== requestedModule) {
          if(requestedModule==='prosearch')searchRequest=question;
          if(requestedModule==='diann')diaRequest=question;
          if(requestedModule==='report')reportRequest=question;
          el('module').value = requestedModule;
          moduleFields();
        }
        if (!runBusy && /火山图|volcano/i.test(question)) {
          el('volcano').checked = true;
          invalidatePlan();
        }
        showPlan();
      }
      save();
    }
  }

  async function init() {
    const data = await api().ai_history();
    chats = data.chats || [];
    el('port').value = data.port || 18501;
    el('new').onclick = el('fresh').onclick = () => {
      if(!runBusy && ['prm','report','diann','prosearch','prosearch_targets'].includes(el('module').value)){
        reportRequest='';diaRequest='';
        moduleFields();
        el('run-panel').hidden=true;
      }
      openChat();
    };
    el('send').onclick = send;
    el('root').onclick = async () => {
      const result = await api().ai_add_root();
      if (result.error) notice(result.error);
      else if (result.path) notice('已添加任务目录：' + result.path);
    };
    el('plan').onclick = showPlan;
    el('search-launch').onclick=()=>{
      if(runBusy)return;
      if(el('module').value!=='prosearch'){
        searchRequest=el('input').value;
        el('module').value='prosearch';
        moduleFields();
      }
      showPlan();
    };
    el('dia-launch').onclick=()=>{
      if(runBusy)return;
      if(el('module').value!=='diann'){
        diaRequest=el('input').value;
        el('module').value='diann';
        moduleFields();
      }
      showPlan();
    };
    el('prm-launch').onclick = () => {
      if(runBusy)return;
      if(el('module').value!=='prm'){
        el('module').value='prm';
        moduleFields();
      }
      showPlan();
    };
    el('report-launch').onclick = () => {
      if(runBusy)return;
      if(el('module').value!=='report'){
        reportRequest=el('input').value;
        el('module').value='report';
        moduleFields();
      }
      showPlan();
    };
    el('replay-history').onclick = async () => {
      if (runBusy) return;
      showPlan();
      el('history-select').hidden = false;
      el('run-list').replaceChildren();
      const tasks = await api().ai_run_history();
      for (const task of tasks) {
        const option = element('option', task.title + ' · ' + task.status + ' · ' + task.created_at, el('run-list'));
        option.value = task.id;
        option.disabled = !['complete','validated','failed'].includes(task.status);
      }
    };
    el('load-history').onclick = () => loadReplay(el('run-list').value);
    moduleSchemas = await api().ai_module_schemas();
    for (const schema of moduleSchemas) {
      const option = element('option', schema.name, el('module'));
      option.value = schema.id;
    }
    el('module').onchange = () => { reportRequest=''; diaRequest=''; searchRequest=''; moduleFields(); };
    el('run-close').onclick = () => el('run-panel').hidden = true;
    el('prepare').onclick = prepareRun;
    el('execute').onclick = executeRun;
    for (const btn of el('run-panel').querySelectorAll('[data-input]')) {
      btn.onclick = async () => {
        const kind = btn.dataset.input;
        const result = await api().ai_pick_input(kind);
        if (result.error) runText(result.error);
        else if (result.path) {
          runFiles[kind] = result.path;
          el('path-' + kind).textContent = result.path;
          invalidatePlan();
        }
      };
    }
    for (const field of ['case', 'control', 'volcano']) el(field).onchange = invalidatePlan;
    el('power').onclick = () => {
      if (el('model').value) el('release').hidden = false;
      else power('load');
    };
    el('confirm').onclick = () => power('release');
    el('cancel').onclick = () => el('release').hidden = true;
    el('connect').onclick = () => el('settings').hidden = !el('settings').hidden;
    el('test').onclick = async () => { await detect(); save(); };
    for (const field of ['port', 'key']) {
      el(field).oninput = () => {
        el('model').replaceChildren();
        el('connect').textContent = '重新检测 Strata';
        updatePower();
      };
    }
    el('input').onkeydown = event => {
      if (event.key === 'Escape') el('menu').hidden = true;
      if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        if (!busy) send();
      }
    };
    el('input').oninput = () => el('menu').hidden = !el('input').value.endsWith('@');
    el('add').onclick = () => el('menu').hidden = !el('menu').hidden;
    el('file').onclick = async () => {
      const result = await api().ai_attach();
      if (result.error) notice(result.error);
      else if (result.id) add(result);
    };
    for (const [id, name] of Object.entries(refs)) {
      element('button', name, el('menu')).onclick = () => add({id, name});
    }
    element('button', '选择任务清单、日志或文本…', el('menu')).onclick = el('file').onclick;
    for (const button of el('examples').children) {
      button.onclick = () => {
        const id = button.dataset.ref;
        add({id, name: refs[id]});
        el('input').value = button.textContent;
      };
    }
    openChat();
    await detect();
  }

  window.openAssistant = () => {
    if (!ready) ready = init().catch(() => notice('初始化失败，请检查本地历史记录。'));
    else if (!busy && !switching) detect();
  };
})();
