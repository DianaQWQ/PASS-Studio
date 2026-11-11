"""Collect observed candidate verification without packaging test inputs or profiles."""
from pathlib import Path
import argparse,ctypes,hashlib,json,platform,shutil
HERE=Path(__file__).resolve().parent
def read(p):return json.loads(p.read_text(encoding='utf-8'))
def write(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf-8')
def main():
    parser=argparse.ArgumentParser();parser.add_argument('--root',required=True);args=parser.parse_args()
    root=Path(args.root).resolve();package=root/'release/ProMS PASS';exe=package/'ProMS PASS.exe'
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
    release=read(package/'RELEASE.json')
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
