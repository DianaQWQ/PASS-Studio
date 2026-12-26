"""Actual summary assets in batch output, caching, and recoverable plot failure."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import presets
from app.proteomics import RunResult, PipelineError
from app.results_library import ResultsLibrary
import test_preprocess_summary as summary_fixtures


class BatchPreprocessSummaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='proms-batch-bars-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.input = self.root/'input.xlsx'; self.input.write_bytes(b'input')
        self.design = self.root/'design.csv'; self.design.write_text('column,group\n')
        self.source = summary_fixtures.PreprocessSummaryTests._source(self.root, 'protein', 12, 7)
        self.source = RunResult(self.source.run_dir, self.source.metrics,
                               {'中心化结果表': self.source.run_dir/'pro_centered.xlsx'}, '')
        self.acetyl = summary_fixtures.PreprocessSummaryTests._source(self.root, 'acetyl', 2, 3)
        for key, value in (('app.presets.RUNS_DIR', self.root/'runs'),
                           ('app.preprocess_summary.RUNS_DIR', self.root/'runs')):
            context=patch(key,value);context.start();self.addCleanup(context.stop)
        context=patch.object(presets,'run_preprocess',return_value=self.source)
        context.start();self.addCleanup(context.stop)
        context=patch.object(presets,'run_acetyl_preprocess',return_value=self.acetyl)
        context.start();self.addCleanup(context.stop)
        context=patch('app.preprocess_summary._render_sample_qc', return_value={})
        self.sample_qc=context.start();self.addCleanup(context.stop)

    def preset(self, *stages):
        return presets.WorkflowPreset('bars', stages, str(self.design),
                                     {'case_group':'Case','control_group':'Control'}, {'title':'plot'})

    def test_both_datasets_generate_all_formats_and_are_visible_in_gallery(self):
        result=presets.run_batch(self.preset('preprocess','acetyl'),[
            presets.BatchItem('one',protein_file=str(self.input),ace_file=str(self.input))])
        self.assertEqual(result.status,'complete')
        outputs=result.items[0].stage_results
        summaries=[outputs[key] for key in ('preprocess_summary','acetyl_summary')]
        for summary in summaries:
            self.assertEqual({path.suffix for path in summary.files.values()}, {'.png','.pdf','.svg','.csv','.log'})
        library=ResultsLibrary(self.root/'library')
        entry=library.archive_results([(key,value) for key,value in outputs.items()],
             project='test',dataset='joint',title='bars')
        from app.result_figures import figure_catalog
        figures=figure_catalog(entry)
        bars=[figure for figure in figures if figure['kind']=='summary_bar']
        self.assertEqual(len(bars),2)
        self.assertEqual({figure['dataset'] for figure in bars},{'protein','acetyl'})
        self.assertEqual([(call.args[1], call.args[3]) for call in self.sample_qc.call_args_list],
                         [(dataset, ('intensity_boxplot', 'sample_detection')) for dataset in ('protein', 'acetyl')])

    def test_only_explicit_plots_with_the_same_input_replace_automatic_qc(self):
        from dataclasses import replace
        from app.matrix_input import QC_GENE

        preset = self.preset('acetyl', 'acetyl_intensity_boxplot', 'acetyl_sample_detection')
        inputs = {'acetyl_dir': str(self.acetyl.run_dir)}
        self.assertEqual(presets._automatic_sample_qc(preset, inputs, 'acetyl', self.acetyl.run_dir), ())
        different_level = replace(preset, graph_settings={'acetyl_intensity_boxplot': {'qc_level': QC_GENE}})
        self.assertEqual(presets._automatic_sample_qc(different_level, inputs, 'acetyl', self.acetyl.run_dir),
                         ('intensity_boxplot',))
        other_source = {**inputs, 'graph_inputs': json.dumps({
            'acetyl_sample_detection': {'inputs': {'acetyl_dir': str(self.root / 'elsewhere')}}
        })}
        self.assertEqual(presets._automatic_sample_qc(preset, other_source, 'acetyl', self.acetyl.run_dir),
                         ('sample_detection',))

    def test_resume_reuses_chart_and_does_not_render_again(self):
        preset=self.preset('preprocess');items=[presets.BatchItem('one',protein_file=str(self.input))]
        old=presets.run_batch(preset,items)
        checkpoint=json.loads((old.run_dir/'resume.json').read_text(encoding='utf-8'))
        self.assertIn('1:preprocess_summary',checkpoint['steps'])
        with patch.object(presets,'render_preprocess_summary') as render:
            new=presets.run_batch(preset,items,resume_from=old.run_dir)
        render.assert_not_called()
        self.assertEqual(new.status,'complete')
        self.assertEqual(old.items[0].stage_results['preprocess_summary'].run_dir,
                         new.items[0].stage_results['preprocess_summary'].run_dir)

    def test_plot_failure_keeps_statistics_and_downstream_and_can_resume(self):
        preset=self.preset('preprocess','volcano');items=[presets.BatchItem('one',protein_file=str(self.input))]
        fakeplot=self.root/'plot';fakeplot.mkdir();data=fakeplot/'plot.csv';data.write_text('x\n1\n')
        plotted=RunResult(fakeplot,{'status':'complete'},{'data':data},'')
        with patch.object(presets,'render_preprocess_summary',side_effect=PipelineError('plot failed')), \
             patch.object(presets,'run_volcano',return_value=plotted) as downstream:
            old=presets.run_batch(preset,items)
        downstream.assert_called_once()
        self.assertEqual(old.status,'partial')
        self.assertIn('preprocess',old.items[0].stage_results)
        self.assertIn('volcano',old.items[0].stage_results)
        self.assertIn('统计结果已保留',old.items[0].error)
        with patch.object(presets,'run_preprocess') as prep:
            new=presets.run_batch(preset,items,resume_from=old.run_dir)
        prep.assert_not_called()
        self.assertEqual(new.status,'complete')
        self.assertIn('preprocess_summary',new.items[0].stage_results)

    def test_invalid_statistical_manifest_cannot_silently_skip_bar(self):
        (self.source.run_dir/'run_info.tsv').unlink()
        result=presets.run_batch(self.preset('preprocess'),[
            presets.BatchItem('one',protein_file=str(self.input))])
        self.assertEqual(result.status,'partial')
        self.assertIn('缺少 run_info',result.items[0].error)

if __name__=='__main__':unittest.main()
