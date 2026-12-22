"""Vary the version, then vary one restore step. No installer or device writes."""
from pathlib import Path
import os, sys, subprocess, ast, json
p=Path(__file__).with_name('tray-610-restore-audit.py')
root=Path(os.environ['RUNNER_TEMP']); summaries=[]; errors=[]
repo=p.resolve().parents[2]
versions={'597':'2fa8a3c8399dfa79949d60f6a168535dc700dafc','600':'a462699','610':'585394f27652b2f1dd9b30aaa7c13440830d111f','612':'791620991b5386b1345d3b104be17f4dddd6c943'}
if not (repo/'srb_audio.dll').is_file():raise SystemExit('Run after the standard Windows native build')
import shutil,hashlib
built={subprocess.check_output(['git','rev-parse','HEAD:native_audio'],cwd=repo,text=True).strip():repo/'srb_audio.dll'}
for vid,commit in versions.items():
    target=root/('srb-v'+vid)
    sha=subprocess.check_output(['git','rev-parse',commit+'^{commit}'],cwd=repo,text=True).strip()
    if not target.exists():subprocess.run(['git','worktree','add','--detach',str(target),sha],cwd=repo,check=True)
    assert subprocess.check_output(['git','rev-parse','HEAD'],cwd=target,text=True).strip()==sha
    # Fixture measures Qt restore and the local mix. No external transports are initialized.
    tree=subprocess.check_output(['git','rev-parse','HEAD:native_audio'],cwd=target,text=True).strip()
    if tree not in built:
        build=target/'native-lab-build'
        subprocess.run(['cmake','-S',str(target/'native_audio'),'-B',str(build),'-A','x64'],check=True)
        subprocess.run(['cmake','--build',str(build),'--config','Release','--target','srb_audio'],check=True)
        built[tree]=build/'Release'/'srb_audio.dll'
    shutil.copy2(built[tree],target/'srb_audio.dll')
    for fname in ('libssl-3-x64.dll','libcrypto-3-x64.dll'):
        if (repo/fname).exists():shutil.copy2(repo/fname,target/fname)
    print('EXACT-SOURCE',vid,sha,hashlib.sha256((target/'srb_audio.dll').read_bytes()).hexdigest(),flush=True)

def trial(cell,version,case,extra=()):
    product=root/('srb-v'+version)
    args=[sys.executable,'-u',str(p),case,'--product-root',str(product),'--dense-list','--mmcss','--procesor','--restore-method','action',*extra]
    r=subprocess.run(args, cwd=product, text=True, errors='replace', capture_output=True,timeout=36)
    evidence=next((row for row in r.stdout.splitlines() if row.startswith('SRB-UI-PCM ')),None)
    if r.returncode or not evidence:
        print('RESTORE-ERROR',cell,version,case,r.returncode, r.stdout[-2500:],r.stderr[-3000:],flush=True)
        errors.append((cell,version,case));return
    data=ast.literal_eval(evidence.split(' ',2)[2]); outs=data['outputs'];
    row={'case':case,'version':version,'cell':cell,'gesture_ms':data['gesture_ms'],'phases':data['phases'],'drops':data['queue_drops'],'max_delivery_ms':max(o['max_delivery_ms'] for o in outs.values()),'phase_gaps':{k:sum(o['phase_discontinuities']) for k,o in outs.items()}}
    summaries.append(row);print('RESTORE-COMPARISON',json.dumps(row),flush=True)
orders=(('597','600','610','612'),('612','610','600','597'),('600','612','597','610'))
for i,order in enumerate(orders):
    for j,v in enumerate(order):
        kinds=['reposo','bandeja','bandeja-max']
        for case in kinds[(i+j)%3:]+kinds[:(i+j)%3]:
            trial(i+1,v,case,('--carga',)+(() if case=='reposo' else ('--first-show',)))
for i,choice in enumerate(('activate','raise','tray-hide')):
    trial(choice,'612','bandeja-max',('--carga','--first-show','--skip-qt-step',choice))
for v in ('597','612'):
    trial('no-external-load',v,'bandeja-max',('--first-show',))
print('RESTORE-SUMMARY',json.dumps({'ok':len(summaries),'errors':errors}),flush=True)
if errors:raise SystemExit(1)
