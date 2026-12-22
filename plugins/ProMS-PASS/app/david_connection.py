"""Read-only DAVID connectivity checks. No gene lists or background are accepted."""
from __future__ import annotations

import http.cookiejar
import re
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone, timedelta

from app.david_analysis import DavidSOAPClient, SOAP_ENDPOINT, CONNECTION_MODES, _return_text, _return_values

HOME_URL = 'https://davidbioinformatics.nih.gov/'
WSDL_URL = HOME_URL + 'webservice/services/DAVIDWebService?wsdl'
ROUTES = CONNECTION_MODES


def safe_detail(value) -> str:
    text = re.sub(r'(https?://)[^/\s@]+@', r'\1[已隐藏]@', str(value))
    return re.sub(r'[\w.+-]+@[\w.-]+', '[邮箱]', text)


def error_detail(exc: Exception) -> str:
    chain = []
    seen = set()
    current = exc
    while isinstance(current, BaseException) and id(current) not in seen:
        seen.add(id(current)); chain.append(current)
        current = current.__cause__ or (current.reason if isinstance(current, urllib.error.URLError) and isinstance(current.reason, BaseException) else None)
    if any(isinstance(e, ssl.SSLCertVerificationError) for e in chain): reason = '证书验证失败'
    elif any(isinstance(e, socket.gaierror) for e in chain): reason = '域名解析失败'
    elif any(isinstance(e, (TimeoutError, socket.timeout)) for e in chain): reason = '请求超时'
    elif any(isinstance(e, ConnectionResetError) for e in chain): reason = '连接被重置'
    elif any(isinstance(e, ConnectionRefusedError) for e in chain): reason = '连接被拒绝，请检查本机代理或目标服务'
    elif any(isinstance(e, urllib.error.HTTPError) for e in chain): reason = 'HTTP 服务错误'
    elif any(isinstance(e, ssl.SSLError) for e in chain): reason = 'TLS 连接失败'
    else: reason = '请求失败'
    return reason + '：' + ' → '.join(type(e).__name__ + ': ' + safe_detail(e) for e in chain)


def _dns(timeout):
    # getaddrinfo has no timeout argument. A daemon bounds the diagnostic wait.
    import queue
    result = queue.Queue()
    def resolve():
        try: result.put((True, socket.getaddrinfo('davidbioinformatics.nih.gov', 443)))
        except Exception as exc: result.put((False, exc))
    threading.Thread(target=resolve, daemon=True).start()
    try: ok, value = result.get(timeout=timeout)
    except queue.Empty as exc: raise TimeoutError('域名解析超时') from exc
    if not ok: raise value
    return '解析成功：' + ', '.join(sorted({item[4][0] for item in value}))


def _fetch(opener, url, timeout, xml=False):
    from xml.etree import ElementTree as ET
    with opener.open(urllib.request.Request(url, method='GET'), timeout=timeout) as response:
        status = response.status
        raw = response.read(2_000_000 if xml else 2048)
        if status != 200: raise OSError(f'HTTP {status}')
        if xml:
            root = ET.fromstring(raw)
            if root.tag.rsplit('}', 1)[-1] != 'definitions':
                raise ValueError('接口地址未返回有效 WSDL，可能被代理或登录页面替换')
    return 'HTTP 200；' + ('接口定义有效' if xml else '官网可访问')


def test_connection(email='', *, route='system', timeout=12.0, cancel_event=None, progress=None):
    """Only public GETs, authenticate and getConversionTypes are issued."""
    if route not in ROUTES or not 0 < timeout <= 60: raise ValueError('无效连接测试设置')
    email = email.strip()
    cancel_event = cancel_event or threading.Event()
    proxies = urllib.request.getproxies() if route == 'system' else {}
    raw_proxy = proxies.get('https', proxies.get('http', ''))
    proxy_text = '直接连接'
    if raw_proxy and not urllib.request.proxy_bypass('davidbioinformatics.nih.gov'):
        try:
            parsed = urllib.parse.urlsplit(raw_proxy if '://' in raw_proxy else 'http://' + raw_proxy)
            proxy_text = f'{parsed.hostname}:{parsed.port}' if parsed.port else str(parsed.hostname)
        except ValueError: proxy_text = '已配置代理（地址格式无效）'
    client = DavidSOAPClient(timeout=timeout, connection_mode=route)
    report = {'created_at': datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='seconds'),
              'route': route, 'route_label': ROUTES[route], 'proxy': proxy_text,
              'endpoint': SOAP_ENDPOINT, 'timeout_seconds': timeout,
              'authentication': 'not_tested', 'steps': [], 'experimental_uploads': 0}
    def step(key, label, operation):
        if cancel_event.is_set(): return
        if progress: progress({'key': key, 'label': label, 'status': 'running'})
        start = time.monotonic()
        try:
            detail = operation(); status = 'passed'
        except Exception as exc:
            detail = error_detail(exc); status = 'failed'
        item = {'key': key, 'label': label, 'status': status, 'seconds': round(time.monotonic()-start, 2), 'detail': safe_detail(detail)}
        report['steps'].append(item)
        if progress: progress(item)
    step('dns', '本机域名解析', lambda: _dns(timeout))
    step('home', 'DAVID 官网 HTTPS', lambda: _fetch(client.opener, HOME_URL, timeout))
    step('wsdl', 'Web Service 接口定义', lambda: _fetch(client.opener, WSDL_URL, timeout, xml=True))
    if email:
        def authenticate():
            if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email): raise ValueError('邮箱格式无效')
            accepted = _return_text(client.call('authenticate', email)[0]).casefold() == 'true'
            report['authentication'] = 'accepted' if accepted else 'rejected'
            if not accepted: raise ValueError('DAVID 未识别此邮箱，请检查 Web Service 注册')
            return '认证返回 true'
        step('authenticate', '注册邮箱认证', authenticate)
    else:
        item = {'key': 'authenticate', 'label': '注册邮箱认证', 'status': 'skipped', 'seconds': 0, 'detail': '未填写邮箱；仅检测网络和接口'}
        report['steps'].append(item)
        if progress: progress(item)
    def types():
        values = ','.join(_return_values(client.call('getConversionTypes')[0]))
        if not values.strip(): raise ValueError('接口未返回可用编号类型')
        if not any(key in values.split(',') for key in ('REFSEQ_PROTEIN', 'ENTREZ_GENE_ID', 'OFFICIAL_GENE_SYMBOL')):
            raise ValueError('接口未返回有效编号类型；请核对认证及会话。返回：' + values)
        return 'SOAP 调用成功；可用编号类型：' + values
    step('soap', 'SOAP 接口查询', types)
    report['network'] = 'reachable' if any(s['key']=='soap' and s['status']=='passed' for s in report['steps']) else 'not_confirmed'
    failed = [s for s in report['steps'] if s['status']=='failed']
    report['status'] = 'cancelled' if cancel_event.is_set() else 'partial' if failed and report['network']=='reachable' else 'failed' if failed else 'passed'
    report['summary'] = ('测试已取消' if report['status']=='cancelled' else 'SOAP 接口可达' if report['network']=='reachable' else '未能确认 SOAP 接口连通')
    if report['authentication']=='accepted': report['summary'] += '，邮箱认证通过'
    elif report['authentication']=='rejected': report['summary'] += '，邮箱认证未通过'
    elif email: report['summary'] += '，邮箱认证未完成'
    else: report['summary'] += '，未测试邮箱认证'
    if failed: report['summary'] += '；有失败步骤，请查看详情'
    return report


def format_report(report):
    labels = {'passed':'通过', 'failed':'失败', 'skipped':'跳过'}
    lines = [report['summary'], '时间：' + report['created_at'], '方式：' + report['route_label'],
             '代理：' + report['proxy'], '接口：' + report['endpoint'], '']
    for step in report['steps']:
        lines.extend([f"[{labels.get(step['status'],step['status'])}] {step['label']}（{step['seconds']} 秒）", step['detail'], ''])
    lines.extend(['测试仅查询网络和接口，未上传基因列表或背景。',
                  '本窗口不改变系统代理；正式分析请在分析页面选择相同连接方式。',
                  '测试通过不代表后续大列表上传、背景切换和富集计算一定成功。'])
    return '\n'.join(lines)
