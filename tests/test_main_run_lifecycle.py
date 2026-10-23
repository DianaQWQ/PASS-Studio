"""A failed or cancelled new attempt cannot hand off a previous success."""
import queue
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.main import ProMSApp
from app.proteomics import PipelineError, RunResult


class Variable:
    def __init__(self, value=''):
        self.value = value
    def get(self):
        return self.value
    def set(self, value):
        self.value = value


class Widget:
    def __init__(self, state='normal'):
        self.options = {'state': state}
    def configure(self, **kwargs):
        self.options.update(kwargs)


class PreprocessLifecycleTests(unittest.TestCase):
    def app(self):
        old = RunResult(Path('previous-protein'), {'kept_rows': '10'}, {}, 'old')
        other = RunResult(Path('previous-acetyl'), {'kept_rows': '20'}, {}, 'other')
        app = SimpleNamespace(
            results={'preprocess': old, 'acetyl': other},
            summary_results={'preprocess': old, 'acetyl': other},
            summary_errors={'preprocess': RuntimeError('old chart error'), 'acetyl': None},
            preprocess_dir_var=Variable(str(old.run_dir)),
            acetyl_preprocess_dir_var=Variable(str(other.run_dir)),
            protein_centered_var=Variable('explicit-correction.xlsx'),
            metric_vars={'kept_rows': Variable('10')},
            preview=SimpleNamespace(clear=Mock()),
            output_buttons={'table': Widget()}, summary_output_buttons={'chart': Widget()},
            summary_dir_button=Widget(),
            progress=SimpleNamespace(start=Mock(), stop=Mock()),
            events=queue.Queue(), running=False, close_after_cancel=False,
            capture_project=Mock(), _run_worker=Mock(), _set_log=Mock(),
            _set_project_controls=Mock(), _show_preview=Mock(), record_results=Mock(),
            _show_page=Mock(), active_project_name='test', after=Mock(return_value='poll'),
        )
        for name in ('run_button', 'preparation_combo', 'cancel_button', 'status_label',
                     'open_dir_button', 'plot_workspace_button', 'enrichment_button'):
            setattr(app, name, Widget())
        for name in ('_clear_current_preprocess_result', '_display_result', '_poll_events'):
            setattr(app, name, getattr(ProMSApp, name).__get__(app))
        return app

    def assert_results_disabled(self, app):
        for name in ('open_dir_button', 'plot_workspace_button', 'enrichment_button', 'summary_dir_button'):
            self.assertEqual(getattr(app, name).options['state'], 'disabled')
        self.assertTrue(all(button.options['state'] == 'disabled'
                            for button in (*app.output_buttons.values(), *app.summary_output_buttons.values())))

    def test_failed_or_cancelled_attempt_cannot_reuse_previous_success(self):
        for error in (PipelineError('input mismatch'), PipelineError('本次分析已取消。')):
            with self.subTest(error=str(error)):
                app = self.app()
                previous_other = app.results['acetyl']
                with patch('app.main.threading.Thread') as thread:
                    ProMSApp._start_task(app, 'preprocess', ('new.xlsx', 'design.csv', {}, 9))
                    thread.return_value.start.assert_called_once()
                self.assertIsNone(app.results['preprocess'])
                self.assertIsNone(app.summary_results['preprocess'])
                self.assertIsNone(app.summary_errors['preprocess'])
                self.assertEqual(app.preprocess_dir_var.get(), '')
                self.assertEqual(app.metric_vars['kept_rows'].get(), '—')
                self.assertIs(app.results['acetyl'], previous_other)
                self.assertEqual(app.acetyl_preprocess_dir_var.get(), str(previous_other.run_dir))
                self.assertEqual(app.protein_centered_var.get(), 'explicit-correction.xlsx')
                self.assert_results_disabled(app)
                app.events.put(('preprocess', 'error', error))
                ProMSApp._poll_events(app)
                self.assertFalse(app.running)
                self.assert_results_disabled(app)
                for method in ('_open_graphs_from_preprocess', '_open_david_from_preprocess'):
                    getattr(ProMSApp, method)(app, 'preprocess')
                app._show_page.assert_not_called()

    def test_successful_retry_restores_only_its_new_result_actions(self):
        app = self.app()
        old_other = app.results['acetyl']
        with patch('app.main.threading.Thread'):
            ProMSApp._start_task(app, 'preprocess', ('retry.xlsx', 'design.csv', {}, 9))
        result = RunResult(Path('new-protein'), {'kept_rows': '25'}, {}, 'new result')
        summary = RunResult(Path('new-chart'), {}, {'上下调柱状图 PNG': Path('new-chart.png')}, '')
        app.events.put(('preprocess', 'complete', (result, summary)))
        ProMSApp._poll_events(app)
        self.assertIs(app.results['preprocess'], result)
        self.assertIs(app.results['acetyl'], old_other)
        self.assertEqual(app.preprocess_dir_var.get(), 'new-protein')
        self.assertEqual(app.metric_vars['kept_rows'].get(), '25')
        self.assertEqual(app.enrichment_button.options['state'], 'normal')
        self.assertEqual(app.summary_dir_button.options['state'], 'normal')
        app._show_preview.assert_called_once_with(Path('new-chart.png'))
        app.record_results.assert_called_once()

    def test_starting_acetyl_keeps_protein_success_and_explicit_correction_input(self):
        app = self.app()
        protein = app.results['preprocess']
        with patch('app.main.threading.Thread'):
            ProMSApp._start_task(app, 'acetyl', ('new-ace.xlsx', 'explicit-correction.xlsx', 9))
        self.assertIsNone(app.results['acetyl'])
        self.assertEqual(app.acetyl_preprocess_dir_var.get(), '')
        self.assertIs(app.results['preprocess'], protein)
        self.assertEqual(app.preprocess_dir_var.get(), 'previous-protein')
        self.assertEqual(app.protein_centered_var.get(), 'explicit-correction.xlsx')
        self.assert_results_disabled(app)


if __name__ == '__main__':
    unittest.main()
