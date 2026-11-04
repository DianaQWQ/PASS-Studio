"""Independent preparation adapters work without biological or UI fallbacks."""
import csv,json,shutil,tempfile,unittest
from pathlib import Path
from dataclasses import replace
from unittest.mock import patch
import test_maxquant_import as fixtures
from app.preparation import (PreparationRegistry,PreparationSource,PreparationDataset,PreparationRunner,
    PreparationPlan,PreparedOutput,SampleRule,default_registry,normalized_plan,inspect_preparation,
    validate_preparation,run_preparation,read_preparation_summary,pipeline_outputs,handoff_preparation)
from app.preparation_builtins import register_builtins,maxquant_tsv_inspector,legacy_plan
from app.module_contracts import ParameterSpec
from app.proteomics import RUNS_DIR,PipelineError,RunResult
from app.results_library import ResultsLibrary

class PreparationRegistryTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixtures.MaxQuantTests('test_exact_output_schemas_numeric_raw_order_and_site_position');self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.root=self.fixture.root;self.registry=PreparationRegistry();register_builtins(self.registry);self.library=ResultsLibrary(self.root/'generic-output');self.calls=[]
        header=['Intensity '+s for s in fixtures.SAMPLES]
        fixtures.write_tsv(self.fixture.txt/'customSites.txt',header,[{h:'2' for h in header}])
        def custom(context):
            self.calls.append(context)
            folder=Path(tempfile.mkdtemp(prefix='independent-custom-',dir=RUNS_DIR))
            (folder/'custom.csv').write_text('id,value\nsite1,9\n',encoding='utf-8')
            return RunResult(folder,{'status':'complete','custom_input':'1','custom_output':'1','custom_removed':'0'},{'table':folder/'custom.csv'},'independent custom result')
        self.custom=custom;self.registry.register_runner(PreparationRunner('custom','maxquant',('custom',),custom))
        self.custom_spec=PreparationDataset('custom','maxquant','测试修饰数据',('customSites.txt',),maxquant_tsv_inspector('customSites.txt','Intensity '),'custom',(PreparedOutput('table','测试表','custom.csv','custom_input','custom_file'),),(ParameterSpec('localization_min','测试阈值','0.2',kind='number',minimum=0,maximum=1),),input_metric='custom_input',output_metric='custom_output',excluded_metric='custom_removed',description='Independent fixture, not a production omics implementation')
        self.registry.register_dataset(self.custom_spec)
    def plan(self,datasets=('protein','acetyl'),mapping=(),own=None):
        return PreparationPlan('maxquant',str(self.fixture.txt),tuple(datasets),tuple(mapping),{'fasta_file':str(self.fixture.fasta),'reference_file':str(self.fixture.reference)},own or {})
    def execute(self,plan):
        with self.library.execution_scope(project='Registry',dataset='joint',title='generic'):
            return run_preparation(plan,registry=self.registry)
    def test_new_dataset_inspection_and_runner_are_independent(self):
        info=inspect_preparation('maxquant',self.fixture.txt,self.registry);self.assertTrue(info['datasets']['custom']['available'])
        with patch('app.maxquant_import.run_maxquant_import',side_effect=AssertionError('Wrong biological fallback')):
            result=self.execute(self.plan(('custom',)))
        self.assertEqual(result.metrics['status'],'complete');self.assertEqual(len(self.calls),1)
        self.assertEqual(set(pipeline_outputs(result)),{'custom_file'})
        self.assertFalse(any(p.name=='ace.xlsx' for p in result.run_dir.rglob('*')))
        with self.assertRaisesRegex(PipelineError,'后续分析模块尚未接入'):handoff_preparation(object(),result,'custom',self.registry)
    def test_dataset_without_its_own_supported_runner_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'不会套用其他组学'):
            self.registry.register_dataset(replace(self.custom_spec,key='unknown',runner_key='standard'))
        with self.assertRaises(PipelineError):normalized_plan(self.plan(('not_installed',)),self.registry)
    def test_parameters_with_same_name_stay_scoped_to_each_dataset(self):
        plan=normalized_plan(self.plan(('acetyl','custom'),own={'acetyl':{'localization_min':'0.75'},'custom':{'localization_min':'0.92'}}),self.registry)
        self.assertEqual(plan.dataset_options['acetyl']['localization_min'],'0.75');self.assertEqual(plan.dataset_options['custom']['localization_min'],'0.92')
        result=self.execute(plan);self.assertEqual(result.metrics['status'],'complete');self.assertEqual(self.calls[0].plan.dataset_options,{'custom':{'localization_min':'0.92'}})
    def test_sample_requirements_belong_to_dataset_not_common_kernel(self):
        mapping=[{'experiment':s,'group':'exclude' if s.endswith('_3') else 'control' if s.startswith('Con') else 'case'} for s in fixtures.SAMPLES]
        validated,_=validate_preparation(self.plan(('custom',),mapping),self.registry);self.assertEqual(len(validated.sample_mapping),4)
        self.execute(validated);self.assertEqual(len(self.calls[0].plan.sample_mapping),4)
        with self.assertRaisesRegex(PipelineError,'各三个重复'):validate_preparation(self.plan(('acetyl',),mapping),self.registry)
    def test_missing_declared_output_is_not_published_as_success(self):
        bad=replace(self.custom_spec,key='missing',runner_key='missing',outputs=(PreparedOutput('table','缺少文件','absent.csv','missing_input'),))
        self.registry.register_runner(PreparationRunner('missing','maxquant',('missing',),self.custom));self.registry.register_dataset(bad)
        result=self.execute(self.plan(('missing',)));summary=read_preparation_summary(result)
        self.assertEqual(result.metrics['status'],'failed');self.assertEqual(summary['outputs'],[])
    def test_partial_failure_keeps_only_successful_module_outputs(self):
        def fail(context):raise PipelineError('custom module unavailable')
        self.registry.register_runner(PreparationRunner('failing','maxquant',('failed_type',),fail));self.registry.register_dataset(replace(self.custom_spec,key='failed_type',runner_key='failing'))
        result=self.execute(self.plan(('protein','failed_type')));self.assertEqual(result.metrics['status'],'partial')
        self.assertEqual({o['dataset_key'] for o in read_preparation_summary(result)['outputs']},{'protein'})
        self.assertEqual(self.library.list_tasks()[0]['status'],'partial')
    def test_distinct_output_files_cannot_silently_overwrite_same_pipeline_role(self):
        def both(context):
            result=self.custom(context);(result.run_dir/'second.csv').write_text('id,value\nb,2\n',encoding='utf-8');return result
        self.registry.register_runner(PreparationRunner('collision','maxquant',('a','b'),both))
        for key,name in (('a','custom.csv'),('b','second.csv')):
            self.registry.register_dataset(replace(self.custom_spec,key=key,runner_key='collision',outputs=(PreparedOutput('table',key,name,key+'_role','same_input'),)))
        result=self.execute(self.plan(('a','b')));self.assertEqual(result.metrics['status'],'failed');self.assertIn('用途相同',result.log)
    def test_invalid_registration_paths_and_duplicate_sources_are_rejected(self):
        with self.assertRaises(ValueError):self.registry.register_source(self.registry.source('maxquant'))
        self.registry.register_runner(PreparationRunner('bad_path','maxquant',('bad_path',),self.custom))
        with self.assertRaisesRegex(ValueError,'输出文件名'):
            self.registry.register_dataset(replace(self.custom_spec,key='bad_path',runner_key='bad_path',outputs=(PreparedOutput('table','bad','../escape.csv','bad'),)))
    def test_moved_complete_result_resolves_declared_outputs_relative_to_task(self):
        result=self.execute(self.plan(('protein','custom')));copy=self.root/'moved-result'
        task_root=next(p.parent for p in result.run_dir.parents if p.name=='运行记录')
        shutil.copytree(task_root,copy)
        moved=RunResult(copy/result.run_dir.relative_to(task_root),result.metrics,{},result.log)
        self.assertTrue(all(Path(p).is_relative_to(copy) and Path(p).is_file() for p in pipeline_outputs(moved).values()))
    def test_new_source_with_own_file_format_uses_same_orchestrator(self):
        file=self.root/'different.csv';file.write_text('id,A,B\ng,5,8\n',encoding='utf-8')
        source=PreparationSource('different','另一种软件',lambda path,profiles:Path(path),suggest_group=lambda name:'case' if name=='A' else 'control',input_kind='file')
        self.registry.register_source(source)
        self.registry.register_runner(PreparationRunner('copy','different',('matrix',),self.custom))
        self.registry.register_dataset(PreparationDataset('matrix','different','测试矩阵',('different.csv',),lambda root:{'available':True,'samples':['A','B'],'files':[str(root)]},'copy',(PreparedOutput('table','整理矩阵','custom.csv','matrix_input'),),samples=SampleRule(minimum=(('case',1),('control',1)),description='一对一测试样本')))
        with patch('app.maxquant_import.run_maxquant_import',side_effect=AssertionError('Wrong source fallback')):
            result=self.execute(PreparationPlan('different',str(file),('matrix',)))
        self.assertEqual(result.metrics['status'],'complete');self.assertEqual(self.calls[-1].plan.source_key,'different')
    def test_adapter_can_declare_that_sample_grouping_is_not_required(self):
        self.registry.register_runner(PreparationRunner('names_only','maxquant',('names_only',),self.custom))
        self.registry.register_dataset(replace(self.custom_spec,key='names_only',runner_key='names_only',inspect=lambda root:{'available':True,'files':[],'samples':[]},samples=SampleRule(minimum=(),description='此整理不需要样本分组')))
        # Other registered tables may have samples; explicitly leave them unused.
        mapping=[{'experiment':s,'group':'exclude'} for s in fixtures.SAMPLES]
        result=self.execute(self.plan(('names_only',),mapping));self.assertEqual(result.metrics['status'],'complete')
    def test_inactive_type_parameters_are_saved_but_not_passed_to_selected_runner(self):
        plan=self.plan(('custom',),own={'custom':{'localization_min':'0.62'},'acetyl':{'localization_min':'unfinished draft'}})
        normalized=normalized_plan(plan,self.registry)
        self.assertEqual(normalized.dataset_options['acetyl']['localization_min'],'unfinished draft')
        self.execute(normalized);self.assertEqual(set(self.calls[-1].plan.dataset_options),{'custom'})
        with self.assertRaises(PipelineError):normalized_plan(replace(plan,datasets=('acetyl',)),self.registry)
    def test_legacy_plan_keeps_previous_filters_and_selection(self):
        plan=legacy_plan(str(self.fixture.txt),{'mode':'protein','min_unique_peptides':'2','localization_min':'0.9'})
        normalized=normalized_plan(plan,self.registry);self.assertEqual(normalized.datasets,('protein',));self.assertEqual(normalized.dataset_options['protein'],{'remove_site_only':'true','min_unique_peptides':'2'});self.assertEqual(normalized.dataset_options['acetyl']['localization_min'],'0.9')

if __name__=='__main__':unittest.main()
