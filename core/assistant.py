"""Local, read-only context and streaming inference for PASS Studio."""
import http.client
import json
import re
import socket
from contextlib import contextmanager
import threading
import uuid
from pathlib import Path

RULES = Path(__file__).resolve().parents[1] / 'frontend' / 'ai'
DOMAINS = {
    'search': r'prosearch|搜库|fragpipe|maxquant|fasta|dia[- ]?nn',
    'proms': r'proms|差异|热图|富集|预设|批处理|火山图|蛋白组',
    'prm': r'prm\s*pass|\bprm\b|skyline|靶向|prm-pasef',
    'spectronaut': r'report\s*pass|pg_matrix|dia[- ]?nn|spectronaut|parquet|proteoscape|artifact-export',
}
SECRET = re.compile(r'(?i)((?:api[_-]?key|token|password|secret|authorization|密码)["\x27 ]*[:=]\s*).*')


def excerpt(path):
    if path.suffix.lower() not in {'.md', '.txt', '.log', '.json', '.csv', '.tsv'}:
        raise ValueError('仅支持文本、日志、JSON、CSV 和 TSV。')
    tail = path.suffix.lower() == '.log'
    with path.open('rb') as handle:
        size = handle.seek(0, 2)
        handle.seek(max(0, size - 16000) if tail else 0)
        raw = handle.read(16000)
    if b'\0' in raw:
        raise ValueError('请选择 UTF-8 文本文件。')
    data = raw.decode('utf-8-sig', errors='replace')
    if path.name == 'task.json' and size <= 5000000:
        task = json.loads(path.read_text(encoding='utf-8-sig'))
        keys = ('project', 'dataset', 'title', 'created_at', 'status', 'id')
        data = json.dumps({k: task.get(k) for k in keys}, ensure_ascii=False)
    elif size > len(raw) or len(data) > 4000:
        data = '仅末尾摘录\n' + data[-4000:] if tail else '仅开头摘录\n' + data[:4000]
    return SECRET.sub(r'\1[已隐藏]', data)


def simple_question(question):
    text = question.strip(" 。！？!?，,~～").lower()
    if re.fullmatch(r"(你好呀?|您好|在吗|早上好|晚上好|谢谢你?|再见|hi|hello|你是谁|你能做什么|你是什么模型)", text):
        return True
    if re.search(r"任务|项目|目录|历史|本地|最近|当前|我的|上次|这个|那个|结果|配置|参数|日志|版本|安装|状态|运行|报错|启动|执行|文件", text):
        return False
    return bool(re.fullmatch(r"(?:请问)?(?:什么是.{1,32}|.{1,32}是什么(?:意思)?|.{1,28}的区别|解释一下.{1,32})", text))


def connect(port, key, path, payload=None, on_socket=None):
    if not isinstance(port, int) or not 1024 <= port <= 65535:
        raise ValueError('端口应为 1024–65535。')
    headers = {'Content-Type': 'application/json'}
    if key:
        headers['Authorization'] = 'Bearer ' + key
    client = http.client.HTTPConnection('127.0.0.1', port, timeout=120 if payload else 4)
    try:
        body = json.dumps(payload, ensure_ascii=False).encode() if payload else None
        client.request('POST' if payload else 'GET', path, body, headers)
        if on_socket:
            on_socket(client.sock)
        response = client.getresponse()
        if response.status in (401, 403):
            raise ValueError('Strata 要求有效的 API 密钥，请在连接设置中填写。')
        if response.status != 200:
            raise ValueError(f'Strata 返回 HTTP {response.status}，请检查模型状态或缩短上下文。')
        return response
    except OSError as exc:
        raise ValueError('无法连接本地 Strata，请启动模型并检查端口。') from exc
    finally:
        client.close()


class Assistant:
    def __init__(self, config):
        self.config = config
        self.business = None
        self.sources = {}
        self.lock = threading.Lock()
        self.job = {'done': True}
        self.active_socket = None

    def stop(self):
        with self.lock:
            if self.job['done']:
                return
            self.job = dict(self.job, done=True, error='已停止生成', prepare=False)
            if self.active_socket:
                try:
                    self.active_socket.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                self.active_socket.close()
                self.active_socket = None

    @contextmanager
    def request(self, job, port, key, payload):
        def register(sock):
            with self.lock:
                if job is not self.job:
                    raise ValueError('已停止生成')
                self.active_socket = sock.dup()

        if job is not self.job:
            raise ValueError('已停止生成')
        try:
            with connect(port, key, '/v1/chat/completions', payload, register) as response:
                yield response
        finally:
            with self.lock:
                if job is self.job and self.active_socket:
                    self.active_socket.close()
                    self.active_socket = None

    def attach(self, path):
        data = excerpt(path)
        token = uuid.uuid4().hex
        self.sources[token] = (path.name, data)
        return {'id': token, 'name': path.name, 'preview': data}

    def context(self, question, selected):
        domains = {name for name, pattern in DOMAINS.items() if re.search(pattern, question, re.I)}
        evidence = {}
        if len(selected) > 5:
            raise ValueError('每次最多选择五项资料。')
        for item in selected:
            if item in self.sources:
                name, content = self.sources[item]
                evidence[f'{len(evidence)+1}. {name}'] = content
                if name in ('task.json', 'batch.log'):
                    domains.add('proms')
            elif item == 'config':
                cfg = json.loads((self.config / 'toolbox.json').read_text(encoding='utf-8-sig'))
                evidence['toolbox.json · 引擎配置'] = {
                    k: str(v)[:260] for k, v in cfg['engines'].items()
                    if k in ('fragpipe', 'maxquant', 'skyline', 'fasta', 'rscript')
                }
            elif item == 'search':
                settings = self.config / 'prosearch-pass' / 'settings.json'
                cfg = json.loads(settings.read_text(encoding='utf-8-sig'))
                evidence['ProSearch settings.json'] = {
                    k: str(cfg[k])[:260] for k in ('threads', 'ram', 'workflow', 'fasta', 'output_parent', 'preset')
                    if k in cfg and isinstance(cfg[k], (str, int, float))
                }
                domains.add('search')
            elif item == 'proms':
                cfg = json.loads((self.config / 'toolbox.json').read_text(encoding='utf-8-sig'))
                manual = Path(cfg['tools']['proms-pass']['localDir']).parent / 'README.md'
                if not manual.is_absolute() or str(manual).startswith('\\\\'):
                    raise ValueError('请手动选择本地 ProMS PASS 使用说明。')
                evidence['ProMS PASS · README.md'] = excerpt(manual)
                domains.add('proms')
            else:
                raise ValueError('无效的资料引用，请重新选择。')
        rules = (RULES / 'AGENTS.md').read_text(encoding='utf8')
        trace = ['AGENTS.md']
        for domain in ['studio', *sorted(domains)]:
            rules += '\n' + (RULES / domain / 'SKILL.md').read_text(encoding='utf8')
            trace.append(domain + '/SKILL.md')
        data = json.dumps(evidence, ensure_ascii=False)
        if len(data) > 8500:
            raise ValueError('资料过长，请减少引用。')
        if self.business:
            rules += '\n' + (RULES / 'business.md').read_text(encoding='utf8')
        return rules, data, trace + list(evidence)

    def business_context(self, port, key, model, question, history, job):
        business = self.business
        if not business:
            return {}
        job['stage'] = '检索任务目录'
        catalog = business.catalog()
        job['stage'] = '分析意图'
        short = [{k: t[k] for k in ('id', 'name', 'project', 'title', 'kind', 'status', 'path',
                                   'has_results', 'created_at', 'exit_code', 'dry_run') if k in t}
                 for t in catalog['tasks'][:35]]
        from .workflows import MODES
        registry = {'protein':'蛋白预处理与火山图', **{k:v[0] for k,v in MODES.items()}}
        job['trace'].append('索引本地任务目录')
        instruction = (
            '你是 PASS 的只读工具路由器。依据用户问题和目录，输出一个 JSON 对象，'
            '格式 {"status":false,"parameters":false,"tasks":[{"id":"目录ID","mode":"status|logs|parameters|results",'
            '"gene":"","comparison":""}],"prepare":false,"module":"protein"}。status 表示检查所有插件；parameters 表示 ProSearch 当前配置检查；'
            'tasks 最多2项，只有确切的任务 ID；gene 为用户明确询问的 Gene/UniProt/GeneID，comparison 为确切比较名称或空字符串。'
            '用户要求启动搜库、PRM 或下游分析任务时 prepare=true；仅准备界面，无执行权限。'
            '查询结果优先选择 has_results=true 的任务；根据路径和日期区分交付版与中间任务。'
            '缺少任务时 tasks=[]，不要猜测 ID。只输出 JSON。')
        payload = {'model': model, 'messages': [{'role': 'system', 'content': instruction},
                    {'role': 'user', 'content': json.dumps({'catalog': short, 'question': question,
                      'modules': registry, 'previous': [m['content'][-450:] for m in history[-3:]]}, ensure_ascii=False)}],
                   'stream': False, 'temperature': 0, 'max_tokens': 450}
        try:
            with self.request(job, port, key, payload) as response:
                answer = json.load(response)['choices'][0]['message']['content']
            route = json.loads(re.sub(r'^```(?:json)?\s*|\s*```$', '', answer.strip()))
        except Exception:
            route = {}
            job['trace'].append('工具路由未返回有效 JSON')
        if not isinstance(route, dict):
            route = {}
        if job is not self.job:
            raise ValueError('已停止生成')
        job['stage'] = '读取任务资料'
        result = {'catalog': short, 'unreadable_folders': catalog['inaccessible'], 'index_truncated': catalog['truncated']}
        if route.get('status') is True or re.search(r'软件|插件|版本|引擎|安装|运行状态', question):
            result['software'] = business.status()
            job['trace'].append('读取 PASS 插件状态')
        if route.get('parameters') is True or re.search(r'搜库.*参数|prosearch.*配置|fragpipe.*配置', question, re.I):
            try:
                result['search_parameters'] = business.parameters()
                job['trace'].append('检查 ProSearch 已保存参数')
            except (OSError, ValueError, KeyError) as exc:
                result['search_parameters'] = {'error': str(exc)}
        result['details'] = []
        tasks = route.get('tasks', [])
        if not isinstance(tasks, list):
            tasks = []
        for item in tasks[:2]:
            if not isinstance(item, dict):
                continue
            try:
                ident, mode = item.get('id'), item.get('mode')
                gene, comparison = item.get('gene', ''), item.get('comparison', '')
                if not all(isinstance(v, str) and len(v) <= 120 for v in (ident, mode, gene, comparison)):
                    continue
                if re.search(r'FASTA|工作流|workflow|参数对比|参数差异|参数.*比较', question, re.I):
                    mode = 'parameters'
                elif re.search(r'日志|报错|失败原因|为什么失败', question) and mode == 'status':
                    mode = 'logs'
                detail = business.detail(ident, mode, catalog, gene, comparison)
                result['details'].append(detail)
                job['trace'].append(f'{mode} · {detail["task"]["name"]}')
            except (OSError, ValueError, KeyError) as exc:
                result['details'].append({'error': str(exc)})
        job['prepare'] = route.get('prepare') is True
        if job['prepare']:
            requested = route.get('module')
            if isinstance(requested,str) and requested in registry:
                job['module'] = requested
            if requested=='prosearch_targets' or re.search(r'combined_ion|导出.*靶标',question,re.I):
                job['module']='prosearch_targets'
            elif re.search(r'report\s*pass|pg_matrix|spectronaut|dia-?nn.*(?:报告|差异|下游)', question,re.I) or requested == 'report':
                job['module'] = 'report'
            elif re.search(r'PRM|靶向定量',question,re.I):
                job['module'] = 'prm'
            elif re.search(r'MaxQuant.*搜库|MaxQuant.*mqpar',question,re.I):
                job['module'] = 'maxquant'
            elif requested == 'diann' or re.search(r'dia[- ]?nn|dia-pasef',question,re.I):
                job['module'] = 'diann'
            elif re.search(r'ProSearch|FragPipe|搜库',question,re.I) or requested=='fragpipe':
                job['module'] = 'prosearch'
            elif re.search(r'乙酰化.*预处理',question):
                job['module'] = 'acetyl_preprocess'
            elif re.search(r'批处理|完整预设|PCA|Pearson|RSD|DAVID|富集分析|MaxQuant.*整理',question,re.I):
                job['module'] = 'proms_batch'
        job['evidence'] = {k: result[k] for k in ('software', 'search_parameters', 'details',
                                                 'unreadable_folders') if result.get(k)}
        return result

    def start(self, port, key, model, messages, selected):
        with self.lock:
            if not self.job['done']:
                return {'error': '已有对话正在生成。'}
            self.job = {'stage': '读取资料', 'text': '', 'trace': [], 'done': False, 'error': ''}
            threading.Thread(target=self.generate, args=(self.job, port, key, model, messages, selected),
                             daemon=True).start()
            return self.job.copy()

    def generate(self, job, port, key, model, messages, selected):
        try:
            question = messages[-1]['content'].strip()
            if not question or len(question) > 2500:
                raise ValueError('请输入 1–2500 字的问题。')
            rules, data, job['trace'] = self.context(question, selected)
            history = []
            for msg in reversed(messages[:-1][-10:]):
                if msg['role'] not in ('user', 'assistant'):
                    raise ValueError('不支持的消息类型。')
                if sum(len(m['content']) for m in history) + len(msg['content']) > 3500:
                    break
                history.insert(0, {'role': msg['role'], 'content': msg['content']})
            direct = not selected and simple_question(question)
            automatic = {} if direct else self.business_context(port, key, model, question, history, job)
            job['stage'] = '等待首字（直接回答）' if direct else '等待首字'
            auto_text = json.dumps(automatic, ensure_ascii=False)
            if len(auto_text) > 12500:
                automatic['catalog'] = automatic['catalog'][:12]
                auto_text = json.dumps(automatic, ensure_ascii=False)
            if len(auto_text) > 18000:
                raise ValueError('自动检索结果过长，请指定单个任务或基因。')
            prompt = [{'role': 'system', 'content': rules}, *history,
                      {'role': 'user', 'content': '引用资料(JSON)：' + data +
                       '\n实际业务工具返回(JSON)：' + auto_text + '\n问题：' + question}]
            payload = {'model': model, 'messages': prompt, 'stream': True,
                       'temperature': 0, 'max_tokens': 1600}
            with self.request(job, port, key, payload) as stream:
                for raw in stream:
                    if job is not self.job:
                        job['error'] = '已停止生成'
                        break
                    if not raw.startswith(b'data:'):
                        continue
                    line = raw[5:].strip()
                    if line == b'[DONE]':
                        break
                    chunk = json.loads(line)
                    if 'error' in chunk:
                        raise ValueError('模型生成失败，请检查 Strata 或减少引用。')
                    for choice in chunk.get('choices', []):
                        job['text'] += choice.get('delta', {}).get('content') or ''
                        if choice.get('finish_reason') == 'length':
                            job['error'] = '已达到回复长度上限。'
                else:
                    if not job['error']:
                        job['error'] = '连接中断，回复可能不完整。'
            if not job['text'] and not job['error']:
                job['error'] = '模型未返回正文，请检查推理模式。'
        except (OSError, KeyError, json.JSONDecodeError, http.client.HTTPException):
            job['error'] = '读取资料或推理响应失败，请检查所选资料和服务连接。'
        except ValueError as exc:
            job['error'] = str(exc)
        except Exception:
            job['error'] = '生成失败，请检查模型和输入。'
        finally:
            job['done'] = True
