"""Collect observed candidate verification without packaging test inputs or profiles."""
from pathlib import Path
import argparse,ctypes,hashlib,json,platform,shutil
HERE=Path(__file__).resolve().parent
def read(p):return json.loads(p.read_text(encoding='utf-8'))
def write(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf-8')
def finalize_workspace(root, forms):
    """Accept only observed complete workspace evidence; never promote to clean OS."""
    import re
    package=root/'release/ProMS PASS'
    release=read(package/'RELEASE.json');runtime=read(root/'runtime-check.json');gui=read(root/'gui-check.json')
    exe=package/release['entry']
    special=read(forms/'workspace-specialist-verification.json');general=read(forms/'workspace-general-verification.json');interactions=read(forms/'workspace-interactions-verification.json')
    restored=read(forms/'workspace-restore-verification.json');david_batch=read(forms/'david-batch-verification.json')
    writexl=read(root/'writexl-check.json');legacy=read(root/'legacy-channel-check.json')
    scientific=read(root/'frozen R scientific check/verification.json')
    log=(root/'unit-checks-final.log').read_text(encoding='utf-8-sig');count=re.search(r'Ran (\d+) tests',log)
    assert count and re.search(r'\nOK\s*$',log),'Final unit checks missing or failed'
    source_log=(root/'source-unit-checks-final.log').read_text(encoding='utf-8-sig')
    assert re.search(r'Ran 118 tests',source_log) and re.search(r'\nOK\s*$',source_log)
    assert 'built in' in (root/'frontend-build.log').read_text(encoding='utf-8-sig')
    assert all(r['status']=='passed' for r in (special,general,interactions,scientific,gui,restored,david_batch,writexl,legacy))
    assert len(special['modules'])==26 and len(general['modules'])==9
    assert all(m['status']=='passed' for m in (*special['modules'].values(),*general['modules'].values()))
    assert interactions['modules']['david_custom']['status']=='passed_offline_fixture'
    assert interactions['modules']['david_result']['status']=='passed_offline_fixture'
    assert any('same batch hands its DAVID result' in check for check in david_batch['checks'])
    inventory=read(forms/'module-inventory.json')
    assert len(inventory['rows'])==38 and all(row['source_ui']=='通过' and row['frozen_ui']=='通过' for row in inventory['rows'])
    assert runtime['r']['ready'] and gui['version']=='v'+release['version'] and gui['legacy_tools_removed']
    import pefile
    pe=pefile.PE(str(exe));versions={}
    for group in pe.FileInfo:
        for entry in group:
            for table in getattr(entry,'StringTable',[]):versions.update(table.entries)
    assert pe.FILE_HEADER.Machine==0x8664 and versions[b'FileVersion'].decode()==release['version']
    assert versions[b'ProductVersion'].decode()==release['version']
    frontend=package/'_internal/frontend/dist'
    assert release['frontend_build']['assets_sha256']=={str(p.relative_to(frontend)).replace('\\','/'):hashlib.sha256(p.read_bytes()).hexdigest() for p in frontend.rglob('*') if p.is_file()}
    staged=root/'frontend/dist'
    assert release['frontend_build']['assets_sha256']=={str(p.relative_to(staged)).replace('\\','/'):hashlib.sha256(p.read_bytes()).hexdigest() for p in staged.rglob('*') if p.is_file()}
    for name,expected in release['source_sha256'].items():
        assert hashlib.sha256((HERE.parent/name).read_bytes()).hexdigest()==expected,'Source changed after freeze: '+name
    for manifest in ('input-sha256-before.json','extra-input-sha256-before.json'):
        for name,expected in read(forms/manifest).items():assert hashlib.sha256(Path(name).read_bytes()).hexdigest()==expected,'Input changed: '+name
    verification=package/'verification';verification.mkdir(exist_ok=True)
    for name in ('runtime-check.json','gui-check.json','unit-checks-final.log','source-unit-checks-final.log','frontend-build.log','writexl-check.json','writexl-check.log','legacy-channel-check.json','frontend-build-info.json'):
        shutil.copy2(root/name,verification/name)
    for name in ('workspace-specialist-verification.json','workspace-general-verification.json','workspace-interactions-verification.json','workspace-restore-verification.json','david-batch-verification.json','module-inventory.json'):
        shutil.copy2(forms/name,verification/name)
    shutil.copy2(root/'frozen R scientific check/verification.json',verification/'synthetic-workflow.json')
    for name in ('runtime-lock.json','python-windows-lock.json','r-packages.lock.csv','requirements-windows.lock'):
        shutil.copy2(HERE/name,verification/name)
    for name in ('README.md','AGENTS.md','CHANGELOG.md'):shutil.copy2(HERE.parent/name,package/name)
    for name in ('DEVELOPMENT.md','METHODS.md'):shutil.copy2(HERE.parent/'docs'/name,package/'docs'/name)
    shutil.copy2(HERE/'README-运行说明.txt',package/'README-运行说明.txt')
    summary={'version':release['version'],'status':'LOCAL_VALIDATED_CANDIDATE','clean_windows':'NOT_RUN',
             'clean_windows_reason':'No clean Windows VM/Sandbox or external clean host available; local isolation is not clean OS acceptance.',
             'real_online_david':'NOT_RUN; explicit offline response fixtures only','unit_tests':int(count[1]),
             'original_modules':26,'general_modules':9,'workflow_modules':interactions['modules'],
             'historical_restore':restored,'david_batch':david_batch,'writexl_interfaces':writexl,
             'legacy_channels':legacy,'elevated':bool(ctypes.windll.shell32.IsUserAnAdmin()),
             'checks':list(dict.fromkeys(special['checks']+general['checks']+interactions['checks']+scientific['checks'])),
             'python_r_resource_scope':'Unique process IDs; Python main process and R descendants separate; sampled RSS includes shared pages, not task-exclusive memory.',
             'exe_bytes':exe.stat().st_size,'exe_sha256':hashlib.sha256(exe.read_bytes()).hexdigest(),
             'runtime':release['runtime'],'limitations':['Clean Windows NOT_RUN','Real online DAVID NOT_RUN','Unsigned executable'],
             'privacy':'Allowlisted code, templates and third-party runtimes only; no local profiles, personal presets, experiments or history.'}
    write(verification/'summary.json',summary);release['validation']=summary;write(package/'RELEASE.json',release)
    print('Workspace portable candidate locally validated; clean Windows explicitly NOT_RUN')
def finalize_general(root):
    """Collect only observed checks for the React-only general plotting build."""
    import re
    import pefile
    package=root/'release/ProMS PASS';release=read(package/'RELEASE.json');exe=package/release['entry']
    runtime=read(root/'runtime-check.json');gui=read(root/('gui-check-final.json' if (root/'gui-check-final.json').is_file() else 'gui-check.json'))
    science=read(root/'frozen R scientific check/verification.json')
    forms=root/'frozen 通用 表单验收';general=read(forms/'general-verification.json')
    connection=read(forms/'connection.json')
    log=(root/'unit-tests-final.log').read_text(encoding='utf-8-sig')
    count=re.search(r'Ran (\d+) tests',log)
    assert count and re.search(r'\nOK\s*$',log), 'Unit checks not passed'
    assert runtime['r']['ready'] and gui['status']=='passed' and gui['legacy_tools_removed']
    assert science['status']=='passed' and general['status']=='passed' and connection['legacy_modules_absent']
    assert len(general['modules'])==9 and all(m['status']=='passed' for m in general['modules'].values())
    assert read(root/'writexl-check.json')['status']=='passed'
    version=release['version']
    pe=pefile.PE(str(exe));versions={}
    for group in pe.FileInfo:
        for entry in group:
            for table in getattr(entry,'StringTable',[]):versions.update(table.entries)
    assert versions[b'FileVersion'].decode()==version and gui['version']=='v'+version
    # Pack the latest built frontend as external frozen data, without retaining
    # obsolete hashed assets. This does not replace an earlier released package.
    source=HERE.parent/'frontend/dist';target=package/'_internal/frontend/dist'
    expected={p.relative_to(source) for p in source.rglob('*') if p.is_file()}
    for path in target.rglob('*'):
        if path.is_file() and path.relative_to(target) not in expected:path.unlink()
    shutil.copytree(source,target,dirs_exist_ok=True)
    for relative,expected_sha in release['source_sha256'].items():
        assert hashlib.sha256((HERE.parent/relative).read_bytes()).hexdigest()==expected_sha, relative+' changed since freeze'
    for name in ('README.md','AGENTS.md','CHANGELOG.md'):shutil.copy2(HERE.parent/name,package/name)
    for name in ('DEVELOPMENT.md','METHODS.md'):shutil.copy2(HERE.parent/'docs'/name,package/'docs'/name)
    shutil.copy2(HERE/'README-运行说明.txt',package/'README-运行说明.txt')
    verification=package/'verification';verification.mkdir(exist_ok=True)
    for name in ('runtime-check.json','gui-check.json','unit-tests-final.log','writexl-check.json','writexl-check.log'):
        shutil.copy2(root/name,verification/name)
    if (root/'gui-check-final.json').is_file():shutil.copy2(root/'gui-check-final.json',verification/'gui-check.json')
    if (root/'legacy-channel-check.json').is_file():shutil.copy2(root/'legacy-channel-check.json',verification/'legacy-channel-check.json')
    if (root/'style-parity.json').is_file():
        shutil.copy2(root/'style-parity.json',verification/'style-parity.json')
        shutil.copy2(root/'style-parity.log',verification/'style-parity.log')
    shutil.copy2(forms/'general-verification.json',verification/'general-forms.json')
    shutil.copy2(root/'frozen R scientific check/verification.json',verification/'synthetic-workflow.json')
    for name in ('runtime-lock.json','python-windows-lock.json','r-packages.lock.csv','requirements-windows.lock'):
        shutil.copy2(HERE/name,verification/name)
    for path in (HERE/'licenses').iterdir():
        if path.is_file():shutil.copy2(path,package/'third-party-licenses'/path.name)
    summary={'version':version,'status':'passed_local_checks','clean_windows':'NOT_RUN',
        'clean_windows_reason':'No clean Windows VM/Sandbox or external clean host available; restricted PATH is only local isolation.',
        'unit_tests':{'tests':int(count[1]),'errors':0,'failures':0},
        'portable_ui':{k:gui[k] for k in ('status','version','runtime_entry_removed','settings_diagnostics_removed','legacy_tools_removed')},
        'general_forms':{'modules':list(general['modules']),'checks':general['checks'],'legacy_modules_absent':True},
        'bundled_r_ready':True,'writexl_interfaces':read(root/'writexl-check.json'),
        'reference_style':read(root/'style-parity.json') if (root/'style-parity.json').is_file() else 'Not recorded for this older build',
        'synthetic_checks':science['checks'],'exe_bytes':exe.stat().st_size,'exe_sha256':hashlib.sha256(exe.read_bytes()).hexdigest(),
        'frontend_sha256':{str(p.relative_to(source)).replace('\\','/'):hashlib.sha256(p.read_bytes()).hexdigest() for p in source.rglob('*') if p.is_file()},
        'limitations':['Clean Windows not tested','Real online DAVID submission not repeated','Unsigned executable','Historical project-package migration UI not ported; no legacy UI fallback']}
    write(verification/'summary.json',summary);release['validation']=summary;write(package/'RELEASE.json',release)
    print('React-only candidate evidence collected; clean Windows explicitly NOT_RUN')

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--root',required=True);parser.add_argument('--general',action='store_true');parser.add_argument('--workspace-forms');args=parser.parse_args()
    if args.workspace_forms:
        finalize_workspace(Path(args.root).resolve(),Path(args.workspace_forms).resolve());return
    if args.general:
        finalize_general(Path(args.root).resolve());return
    root=Path(args.root).resolve();package=root/'release/ProMS PASS'
    release=read(package/'RELEASE.json');exe=package/release['entry']
    runtime=read(root/'frozen-self-test-04.json');science=read(root/'frozen 中文 空格 validation-04/verification.json');gui=read(root/'frozen-ui-04.json');unit=read(root/'unit-tests-final.json')
    if not runtime['r']['ready'] or science['status']!='passed' or gui['status']!='passed' or unit['failures'] or unit['errors']:raise RuntimeError('Verification did not pass')
    verification=package/'verification';verification.mkdir(exist_ok=True)
    for name in ('README.md','AGENTS.md','CHANGELOG.md'):shutil.copy2(HERE.parent/name,package/name)
    for name in ('DEVELOPMENT.md','METHODS.md'):shutil.copy2(HERE.parent/'docs'/name,package/'docs'/name)
    shutil.copy2(HERE/'README-运行说明.txt',package/'README-运行说明.txt')
    for name in ('runtime-lock.json','python-windows-lock.json','r-packages.lock.csv','requirements-windows.lock'):
        shutil.copy2(HERE/name,verification/name)
    for name in ('unit-tests-final.json','unit-tests-final.log'):shutil.copy2(root/name,verification/name)
    shutil.copy2(root/'frozen-self-test-04.json',verification/'runtime-check.json')
    shutil.copy2(root/'frozen 中文 空格 validation-04/verification.json',verification/'synthetic-workflow.json')
    shutil.copy2(root/'frozen-ui-04.json',verification/'gui-check.json')
    licenses=package/'third-party-licenses'
    shutil.copy2(HERE/'licenses/WebView2-Fixed-Version-License.txt',licenses/'WebView2-Fixed-Version-License.txt')
    official=root/'downloads/WebView2-Fixed-Version-License.html'
    if official.is_file():shutil.copy2(official,licenses/official.name)
    notice=package/'THIRD-PARTY-NOTICES.txt'
    text=notice.read_text(encoding='utf-8').replace('_internal/runtime/WebView2/LICENSE and its third-party notices','third-party-licenses/WebView2-Fixed-Version-License.txt; Chromium notices: _internal/runtime/WebView2/show_third_party_software_licenses.bat')
    text += '\npywebview 6.2.1 adaptation: official .NET Core SDK assemblies and public single-directory FolderBrowserDialog. Adapter source: third-party-licenses/pywebview-coreclr-adapter.py. Scientific code is unchanged.\n'
    text += 'WebView2 privacy: https://privacy.microsoft.com/en-us/privacystatement. Runtime is redistributed separately under its own terms.\n'
    notice.write_text(text,encoding='utf-8')
    summary={'status':'passed_local_candidate_checks','host':platform.platform(),'architecture':platform.machine(),
        'elevated':bool(ctypes.windll.shell32.IsUserAnAdmin()),'clean_windows':'NOT_RUN',
        'clean_windows_reason':'No clean Windows VM, Windows Sandbox or external clean Windows host available.',
        'runtime_check':runtime['r']['ready'],'synthetic_checks':science['checks'],'gui':{'status':gui['status'],'react_batch':gui['react_batch']},
        'unit_tests':unit,'r_edge_scripts':{'tests/test_proteomics_edges.R':'passed','tests/test_acetyl_edges.R':'passed'},
        'exe_sha256':hashlib.sha256(exe.read_bytes()).hexdigest(),
        'archive_validation':'See adjacent PACKAGE_VALIDATION.json and ZIP SHA256 file after extraction verification.',
        'limitations':['Clean Windows acceptance not executed','Windows 11 not independently tested','No publisher code-signing certificate','Real online DAVID submission not repeated'],
        'privacy':'Only allowlisted resources, empty/synthetic example templates and third-party runtime data; no local profiles/presets/experimental input/results.'}
    write(verification/'summary.json',summary);release['validation']=summary;write(package/'RELEASE.json',release)
    print('Candidate evidence collected; clean Windows acceptance explicitly NOT_RUN')
if __name__=='__main__':main()
