"""The batch shortcut selects the rebuilt desktop page."""
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
from app.desktop_api import DesktopState, DesktopServer

class BatchEntryTests(unittest.TestCase):
    def test_batch_entry_selects_new_frontend(self):
        from app.batch import main
        with patch('app.desktop.launch') as launch:
            main()
        launch.assert_called_once_with(['--page','batch'])

    def test_entry_url_carries_page_without_altering_session_auth(self):
        with tempfile.TemporaryDirectory() as tmp:
            state=DesktopState(Path(tmp)/'settings.json');state.start_page='batch'
            server=DesktopServer(state)
            try:
                self.assertTrue(server.url.endswith('&page=batch'))
                self.assertIn('#token='+server.token,server.url)
            finally:server.server_close()
