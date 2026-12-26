"""Local HTTP boundary for the shared field services and installed plugins."""
from importlib.util import find_spec
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import numpy as np
import logging
import secrets
from urllib.parse import parse_qs, urlparse, unquote

from coreline_ivd import surface
from coreline_observer import Pending
from coreline_wire import MIME, pack_curves, pack_vectors, pack_surface, read_xyz
from .fields import BASE
from .registry import ASSET, ID, VectorDownload

UI=BASE/'ui'
TYPES={'.js':'text/javascript','.css':'text/css','.html':'text/html','.svg':'image/svg+xml'}


class Handler(BaseHTTPRequestHandler):
    @property
    def host(self):
        return self.server.host

    def send(self,body,kind='application/json',code=200):
        self.send_response(code)
        self.send_header('Content-Type',kind)
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Security-Policy',"default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; worker-src 'self' blob:; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def json(self,result,code=200):
        self.send(json.dumps(result,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode(),code=code)

    def invoke(self,post):
        try:
            host=self.headers.get('Host','')
            if host not in {f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}'}:
                return self.json(dict(error='仅接受本机请求'),403)
            url=urlparse(self.path)
            binary=self.headers.get('Accept')==MIME
            if not post:
                return self.get(url.path,parse_qs(url.query),binary)
            if (self.headers.get('Origin','http://'+host)!='http://'+host or
                  not secrets.compare_digest(self.headers.get('X-Task6-Editor-Token',''),self.host.token)):
                return self.json(dict(error='会话已过期，请刷新页面'),403)
            size=int(self.headers.get('Content-Length',0))
            if url.path=='/api/flow/import2d':
                if self.headers.get('Content-Type')!='application/x-netcdf':
                    raise ValueError('请选择二维 NetCDF')
                title=unquote(self.headers.get('X-Flow-Name',''))
                return self.json(self.host.import_planar(self.rfile,size,title))
            if not 0<size<=16_000_000:
                raise ValueError('请求大小超限')
            content=self.rfile.read(size)
            if url.path=='/api/flow/sample' and self.headers.get('Content-Type')=='application/x-coreline-xyz':
                # XYZ stays in the existing packed format. Only accept the
                # vector selection from the header, never the frame or points.
                selector = json.loads(unquote(self.headers.get('X-RapidFlow-Field','{}')))
                if not isinstance(selector,dict) or selector.keys()-{'source','observer','observerRadius'}:
                    raise ValueError('无效的向量场选择')
                body=dict(key=unquote(self.headers.get('X-Coreline-Frame','')),points=read_xyz(content),**selector)
            else:
                body=json.loads(content)
            if not isinstance(body,dict):
                raise ValueError('需要 JSON 对象')
            return self.post(url.path,body,binary)
        except Pending as e:
            self.json(dict(pending=str(e)),202)
        except (KeyError,IndexError,TypeError,ValueError,OverflowError) as e:
            self.json(dict(error=str(e)),400)
        except ConnectionError:
            # A newer preview or frame can supersede a large in-flight response.
            return
        except (ImportError,OSError) as e:
            self.json(dict(error=f'插件或文件不可用 · {e}'),422)
        except Exception as e:
            logging.exception('Request failed')
            self.json(dict(error=str(e) or type(e).__name__),500)

    def do_GET(self):
        try:self.invoke(False)
        except (BrokenPipeError, ConnectionError):pass

    def do_POST(self):
        try:self.invoke(True)
        except (BrokenPipeError, ConnectionError):pass

    def get(self,path,q,binary):
        h=self.host
        parts=path.strip('/').split('/')
        file=None
        if path in ('/','/index.html'):
            html=(UI/'index.html').read_text(encoding='utf-8-sig')
            html=html.replace('<!-- visual-controls -->',(UI/'panel.html').read_text(encoding='utf-8-sig'))
            return self.send(html.encode(),'text/html; charset=utf-8')
        if path=='/api/manifest':return self.json(h.manifest())
        if path=='/api/plugins':return self.json(h.plugins.list())
        if path=='/api/frame':return self.json(h.record(q['key'][0]))
        if path=='/api/flow/palettes':return self.json(h.maps)
        if path=='/api/flow/grid':
            # Annotation volumes may be downsampled. Read velocity metadata
            # only on demand, without loading a snapshot or solving a frame.
            raw,_=h.flow.velocity(q['key'][0])
            return self.json(dict(shape=list(map(int,raw.shape)),bounds=raw.bounds.tolist()))
        if path=='/api/ivd/frame':
            f=h.record(q['key'][0])
            grid,view,verified,derived=h.preview_grid(f)
            result=dict(surface(grid,view,q.get('mode',['percentile'])[0],
                                float(q.get('value',[95])[0]),arrays=binary))
            result.update(key=f['key'],verified=verified,derived=derived,shape=view['shape_xyz'])
            return self.send(pack_surface(result),MIME) if binary else self.json(result)
        if path=='/favicon.ico':return self.send(b'','image/x-icon',204)
        if path=='/plotly.min.js':
            file=h.path('plotly_js')
            if not file and h.path('fmt_root'):
                file=h.path('fmt_root')/'experiments/templates/plotly-task6.min.js'
            if not file or not file.is_file():
                spec=find_spec('plotly')
                if spec and spec.origin:
                    file=Path(spec.origin).parent/'package_data/plotly.min.js'
        elif len(parts)==3 and parts[0]=='plugins':
            file=h.plugins.asset(parts[1],parts[2])
        elif len(parts)==1 and ASSET.fullmatch(parts[0]):
            file=UI/parts[0]
        if file and file.is_file():
            return self.send(file.read_bytes(),TYPES[file.suffix]+'; charset=utf-8')
        return self.json(dict(error='未找到资源'),404)

    def download(self, result):
        if not ID.fullmatch(result.name):
            raise ValueError('无效文件名')
        data = result.components
        if len(data)!=3 or any(a.shape!=data[0].shape or a.ndim!=3 for a in data):
            raise ValueError('需要三维矢量场')
        header = io.BytesIO()
        np.lib.format.write_array_header_1_0(header,dict(
            descr='<f4',fortran_order=False,shape=(*data[0].shape,3)))
        self.send_response(200)
        self.send_header('Content-Type','application/x-npy')
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Disposition',f'attachment; filename="{result.name}.npy"')
        self.send_header('Content-Length',str(header.tell()+data[0].size*12))
        self.end_headers()
        self.wfile.write(header.getvalue())
        # Interleave only one z plane at a time, including for strided mmap views.
        for z in range(len(data[0])):
            self.wfile.write(np.stack([a[z] for a in data],axis=-1).astype('<f4',copy=False).tobytes())

    def post(self,path,body,binary):
        parts=path.strip('/').split('/')
        if len(parts)==4 and parts[:2]==['api','plugins']:
            result=self.host.plugins.call(parts[2],parts[3],body)
            if isinstance(result,VectorDownload):
                return self.download(result)
            return self.json(result)
        if path=='/api/flow/plane':
            from coreline_wire import packet
            from .planar import slice_vectors
            with self.host.flow.locks['sample']:
                field,index=self.host.flow.velocity(body['key'],body.get('source','raw'),
                    observer_radius=body.get('observerRadius'),observer=body.get('observer'))
                meta,pixels=slice_vectors(field,index,body)
            return self.send(packet(meta,pixels),MIME)
        if path in ('/api/flow/sample','/api/flow/domain','/api/flow/integrate'):
            op=parts[2]
            result=self.host.flow.run(op,body,arrays=binary)
            if binary:
                return self.send(pack_vectors(result) if op=='sample' else pack_curves(result),MIME)
            return self.json(result)
        self.json(dict(error='未注册的操作'),404)


def create_server(host,port):
    server=ThreadingHTTPServer(('127.0.0.1',port),Handler)
    server.host=host
    return server
