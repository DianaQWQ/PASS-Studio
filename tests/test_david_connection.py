"""Read-only diagnostics, failure classification and privacy guarantees."""
import json
import ssl
import socket
import threading
import unittest
import urllib.error
import xml.etree.ElementTree as ET
from unittest.mock import patch
from app import david_connection as d

class Client:
    def __init__(self, timeout=12): self.opener=object(); self.calls=[]; self.accept=True
    def call(self,method,*args):
        assert method in ('authenticate','getConversionTypes')
        self.calls.append((method,args))
        root=ET.Element('Envelope');response=ET.SubElement(root,method+'Response')
        ET.SubElement(response,'return').text=('true' if self.accept else 'false') if method=='authenticate' else 'REFSEQ_PROTEIN,ENTREZ_GENE_ID'
        return root,ET.tostring(root)

class DavidConnectionTests(unittest.TestCase):
    def setUp(self):
        self.client=Client()
        for p in (patch.object(d,'DavidSOAPClient',return_value=self.client),
                  patch.object(d,'_dns',return_value='解析成功'),
                  patch.object(d,'_fetch',return_value='HTTP 200'),
                  patch.object(d.urllib.request,'getproxies',return_value={'https':'http://user:secret@127.0.0.1:7897'}),
                  patch.object(d.urllib.request,'proxy_bypass',return_value=False)):
            p.start();self.addCleanup(p.stop)
    def test_success_reports_interface_and_auth_without_persisting_email(self):
        r=d.test_connection('private@example.invalid')
        self.assertEqual(r['status'],'passed');self.assertEqual(r['authentication'],'accepted')
        self.assertEqual(r['proxy'],'127.0.0.1:7897')
        self.assertEqual([m for m,_ in self.client.calls],['authenticate','getConversionTypes'])
        self.assertEqual(r['experimental_uploads'],0)
        for secret in ('private@example.invalid','secret','user:'):
            self.assertNotIn(secret,json.dumps(r)+d.format_report(r))
    def test_missing_email_skips_authentication_and_queries_only_public_types(self):
        r=d.test_connection()
        self.assertEqual(r['status'],'passed');self.assertEqual(r['authentication'],'not_tested')
        self.assertEqual(self.client.calls,[('getConversionTypes',())])
        self.assertIn('未测试邮箱',r['summary'])
    def test_rejected_email_does_not_become_a_network_failure(self):
        self.client.accept=False;r=d.test_connection('private@example.invalid')
        self.assertEqual(r['network'],'reachable');self.assertEqual(r['authentication'],'rejected')
        self.assertEqual(r['status'],'partial');self.assertIn('邮箱认证未通过',r['summary'])
    def test_direct_probe_disables_proxy_only_on_its_own_opener(self):
        with patch.object(d,'DavidSOAPClient',return_value=self.client) as build:
            r=d.test_connection(route='direct')
        self.assertEqual(r['proxy'],'直接连接')
        build.assert_called_once_with(timeout=12.0,connection_mode='direct')
    def test_authentication_error_text_is_not_a_successful_type_list(self):
        root=ET.fromstring('<Envelope><getConversionTypesResponse><return>Authentication Failed</return></getConversionTypesResponse></Envelope>')
        with patch.object(self.client,'call',return_value=(root,b'')):
            r=d.test_connection()
        self.assertEqual(r['status'],'failed');self.assertEqual(r['network'],'not_confirmed')
        self.assertIn('认证及会话',d.format_report(r))
    def test_failed_tls_probe_retains_cause_and_does_not_expose_email(self):
        exc=urllib.error.URLError(ssl.SSLCertVerificationError('private@example.invalid certificate failed'))
        with patch.object(d,'_fetch',side_effect=exc):r=d.test_connection()
        self.assertEqual(r['status'],'partial')
        self.assertIn('证书验证失败',d.format_report(r));self.assertNotIn('private@example.invalid',d.format_report(r))
    def test_cancel_stops_before_later_probes(self):
        cancel=threading.Event()
        def progress(s):
            if s['key']=='dns' and s['status']=='passed':cancel.set()
        r=d.test_connection('private@example.invalid',cancel_event=cancel,progress=progress)
        self.assertEqual(r['status'],'cancelled');self.assertEqual(self.client.calls,[])
    def test_error_messages_distinguish_dns_timeout_and_refused_proxy(self):
        for exc,label in ((socket.gaierror('lookup failed'),'域名解析失败'),(TimeoutError('slow'),'请求超时'),(ConnectionRefusedError('refused'),'连接被拒绝'),(urllib.error.HTTPError('https://example.invalid',503,'unavailable',{},None),'HTTP 服务错误')):
            with self.subTest(label=label):self.assertIn(label,d.error_detail(exc))
        self.assertNotIn('password',d.safe_detail('https://user:password@proxy.invalid/error'))

if __name__=='__main__':unittest.main()
