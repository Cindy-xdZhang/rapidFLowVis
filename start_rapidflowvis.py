"""Start the local RapidFlowVis workbench. No FMT installation is needed for --demo."""
from pathlib import Path
import argparse
import json
import os
import sys
import threading
import tomllib
import urllib.parse
import urllib.request
import webbrowser


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path)
    parser.add_argument('--port',type=int)
    parser.add_argument('--open',action='store_true')
    parser.add_argument('--demo',action='store_true')
    parser.add_argument('--plugin',help='Open an installed plugin with --open')
    args=parser.parse_args()
    root=Path(__file__).resolve().parent
    file=(args.config or next((p for p in (root/'rapidflowvis.local.toml',root/'coreline.local.toml') if p.exists()),
                             root/'rapidflowvis.local.toml')).resolve()
    if args.config and not file.exists():parser.error('Missing configuration file')
    cfg=tomllib.loads(file.read_text(encoding='utf-8-sig')) if file.exists() and not args.demo else {}
    port=args.port or int(cfg.get('port',18879 if args.demo else 18878))
    url=f'http://127.0.0.1:{port}/'
    page=url+('?'+urllib.parse.urlencode({'plugin':args.plugin}) if args.plugin else '')
    if args.open:
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url+'api/manifest',timeout=3) as resp:
                manifest=json.load(resp)
        except (OSError,ValueError):
            pass
        else:
            if manifest.get('app')!='RapidFlowVis':
                parser.error(f'Port {port} is in use by another application')
            webbrowser.open(page)
            return
    base=file.parent
    cache=(base/cfg.get('drafts','tmp/coreline_demo' if cfg.get('dataset') else 'tmp/rapidflowvis')).resolve()
    os.environ['NUMBA_CACHE_DIR']=str(cache/'numba')
    threads=max(1,min(os.cpu_count() or 1,int(cfg.get('compute_threads',6))))
    os.environ['CORELINE_THREADS']=str(threads)
    os.environ.setdefault('NUMBA_NUM_THREADS',str(threads))
    os.environ['CORELINE_ACCELERATION']='1' if cfg.get('acceleration',True) else '0'
    os.environ['CORELINE_CACHE_MIB']=str(max(0,int(cfg.get('snapshot_cache_mib',448))))
    if cfg.get('python_deps'):sys.path.append(str((base/cfg['python_deps']).resolve()))
    from rapidflowvis.fields import Host,ACCELERATE
    host=Host(base,cfg)
    from rapidflowvis.server import create_server
    if ACCELERATE:
        import vtk
        if vtk.vtkSMPTools.GetBackend()=='Sequential':vtk.vtkSMPTools.SetBackend('STDThread')
        vtk.vtkSMPTools.Initialize(threads)
        def prepare():
            from coreline_kernels import warmup
            from importlib.util import find_spec
            warmup(find_spec('h5py') is not None)
            print('CPU integration ready',flush=True)
        threading.Thread(target=prepare,daemon=True).start()
    with create_server(host,port) as server:
        print('RapidFlowVis',url,len(host.records),'frames',len(host.plugins.owners),'plugins',flush=True)
        if args.open:webbrowser.open(page)
        try:server.serve_forever()
        except KeyboardInterrupt:pass


if __name__=='__main__':
    main()
