(function () {
  const el = name => document.getElementById('ai-' + name);
  const api = () => window.pywebview.api;
  const refs = {config: '共享引擎配置', search: 'ProSearch 设置', proms: 'ProMS 使用说明'};
  let chats = [];
  let chat;
  let busy = false;
  let switching = false;
  let ready;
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
    el('plan-summary').textContent = JSON.stringify({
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

  function moduleFields() {
    const mode = el('module').value;
    const info = moduleSchemas.find(schema => schema.id === mode);
    moduleFiles = {};
    invalidatePlan();
    el('protein-fields').hidden = !!info;
    el('extra-fields').hidden = !info;
    el('extra-fields').replaceChildren();
    if (!info) return;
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
        }
      };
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
      const options = mode === 'fragpipe' ? {
        threads: Number(el('threads').value), ram: Number(el('ram').value), dry_run: el('dry-run').checked
      } : mode === 'proms_batch' ? {online: el('online').checked} : {};
      const plan = mode === 'protein'
        ? await api().ai_prepare_run(runFiles, el('case').value, el('control').value, el('volcano').checked)
        : await api().ai_prepare_module(mode, moduleFiles, options);
      if (plan.error) throw new Error(plan.error);
      runPlan = plan;
      const details = plan.kind ? [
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
      const message = (result.status === 'complete' ? '分析完成' : result.status === 'validated' ? '工作流校验完成（dry run）' : '分析失败 · ' + (result.error || result.status)) +
        '\n结果目录：' + result.output;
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
    saving = saving.then(() => api().ai_save(snapshot))
      .catch(() => notice('历史记录保存失败，请检查配置目录。'));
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
      const btn = element('button', item.title, el('list'));
      btn.className = 'sidebar-link' + (item === chat ? ' selected' : '');
      btn.title = item.title;
      btn.onclick = () => openChat(item);
    }
  }

  function openChat(item) {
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
    if (switching) return;
    if (busy) {
      await api().ai_stop();
      return;
    }
    const question = el('input').value.trim();
    if (!question) return;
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
      let job = await api().ai_start(Number(el('port').value), el('key').value, model,
        messages, selected.map(x => x.id));
      while (!job.done && !job.error) {
        reply.content = job.text || '正在生成…';
        reply.trace = job.trace;
        render();
        await new Promise(resolve => setTimeout(resolve, 150));
        job = await api().ai_poll();
      }
      reply.content = job.text || '';
      reply.trace = job.trace;
      reply.error = job.error;
      reply.evidence = job.evidence;
      wantsPlan = job.prepare;
      requestedModule = job.module;
    } catch (error) {
      reply.content = '';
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
    el('new').onclick = el('fresh').onclick = () => openChat();
    el('send').onclick = send;
    el('root').onclick = async () => {
      const result = await api().ai_add_root();
      if (result.error) notice(result.error);
      else if (result.path) notice('已添加任务目录：' + result.path);
    };
    el('plan').onclick = showPlan;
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
    el('module').onchange = moduleFields;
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
