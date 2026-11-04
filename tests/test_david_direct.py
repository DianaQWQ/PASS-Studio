"""Formal transport selection, isolated proxy handling and saved configuration."""
import json
import ssl
import urllib.error
import urllib.request
from dataclasses import replace
from unittest.mock import Mock, patch
import unittest

from app import david_analysis as d, presets
from app.proteomics import PipelineError
import test_david_pair as pair_fixtures
from app.preset_management import _payload


class DavidTransportTests(unittest.TestCase):
    def test_direct_opener_keeps_cookies_and_does_not_change_other_clients(self):
        with patch.object(d.urllib.request, 'build_opener') as build:
            d.DavidSOAPClient(connection_mode='direct')
            direct_handlers = build.call_args.args
            d.DavidSOAPClient()
            system_handlers = build.call_args.args
        self.assertTrue(any(isinstance(h, urllib.request.ProxyHandler) and h.proxies == {}
                            for h in direct_handlers))
        self.assertTrue(any(isinstance(h, urllib.request.HTTPCookieProcessor) for h in direct_handlers))
        self.assertFalse(any(isinstance(h, urllib.request.ProxyHandler) for h in system_handlers))

    def test_invalid_mode_is_rejected_before_network(self):
        with patch.object(d.urllib.request, 'build_opener') as build:
            with self.assertRaises(PipelineError): d.DavidSOAPClient(connection_mode='automatic')
            build.assert_not_called()

    def test_tls_error_identifies_operation_mode_and_redacts_contact(self):
        client = d.DavidSOAPClient()
        client.opener = Mock()
        client.opener.open.side_effect = urllib.error.URLError(
            ssl.SSLEOFError('private@example.invalid unexpected EOF'))
        with self.assertRaises(PipelineError) as caught:
            client.call('addList', 'NP_000537', 'REFSEQ_PROTEIN', 'demo', 0)
        text = str(caught.exception)
        for value in ('addList', 'TLS 连接提前关闭', '跟随系统代理', '直接连接'):
            self.assertIn(value, text)
        self.assertNotIn('private@example.invalid', text)

    def test_preset_old_defaults_and_direct_roundtrip(self):
        base = presets.built_in_presets()[0]
        old = replace(base, stages=('david_enrichment',), david_settings={'species':'Homo sapiens'})
        self.assertEqual(presets._validate_preset(old).david_settings['connection_mode'], 'system')
        direct = replace(old, david_settings={'species':'Homo sapiens', 'connection_mode':'direct'})
        payload = _payload(direct)
        self.assertEqual(presets.decode_preset(payload).david_settings['connection_mode'], 'direct')
        invalid = replace(direct, david_settings={'species':'Homo sapiens','connection_mode':'automatic'})
        with self.assertRaises(PipelineError):presets._validate_preset(invalid)


class DirectPairedTests(unittest.TestCase):
    def setUp(self):
        self.fixture = pair_fixtures.PairedDavidTests(methodName='test_prepare_both_without_network_and_keep_separate_gene_sheets')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def test_both_directions_use_direct_and_checkpoint_restores_mode(self):
        fixture = self.fixture
        clients, create = fixture.factory()
        modes = []
        def factory(**kwargs):
            modes.append(kwargs.get('connection_mode', 'system'))
            return create()
        with patch.object(d, 'DavidSOAPClient', side_effect=factory):
            result = fixture.run_pair(connection_mode='direct')
        self.assertEqual(result.metrics['status'], 'complete')
        self.assertEqual(modes, ['direct','direct'])
        self.assertEqual(result.metrics['connection_mode'], 'direct')
        checkpoint = json.loads((result.run_dir/'resume.json').read_text(encoding='utf-8'))
        self.assertEqual(checkpoint['config']['connection_mode'], 'direct')
        with patch.object(d, 'DavidSOAPClient') as network:
            resumed = fixture.run_pair(connection_mode='direct', resume_from=result.run_dir/'resume.json')
        network.assert_not_called()
        self.assertEqual(resumed.metrics['status'], 'complete')
        self.assertEqual(resumed.metrics['connection_mode'], 'direct')
