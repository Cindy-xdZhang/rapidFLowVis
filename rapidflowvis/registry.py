"""Trusted filesystem packages. The browser can select services, never Python paths."""
from dataclasses import dataclass
import importlib.util
import json
import logging
from pathlib import Path
import re
import sys
from threading import RLock

ID = re.compile(r'[a-z][a-z0-9-]{0,47}')
ASSET = re.compile(r'[a-zA-Z0-9_-]+\.(?:js|css|html|svg)')


@dataclass(frozen=True)
class VectorDownload:
    name: str
    components: tuple


class Package:
    def __init__(self, folder, host):
        self.folder, self.host = folder.resolve(), host
        self.lock = RLock()
        self.instance = None
        config = json.loads((folder/'plugin.json').read_text(encoding='utf-8-sig'))
        if config.get('api') != 1 or not ID.fullmatch(config['id']):
            raise ValueError('Invalid plugin API or id')
        self.name = config['id']
        self.assets = set(config.pop('assets', []))
        if not all(ASSET.fullmatch(asset) and (self.folder/asset).resolve().parent == self.folder
                   and (self.folder/asset).is_file() for asset in self.assets):
            raise ValueError('Invalid plugin asset')
        common = config.pop('controls', [])
        variants = config.pop('variants', [{}])
        self.descriptors = {}
        for variant in variants:
            item = {**config, **variant, 'package': self.name,
                    'controls': common + variant.get('controls', [])}
            if not ID.fullmatch(item['id']) or item['id'] in self.descriptors or item['id'] in ('flow','sources'):
                raise ValueError('Invalid plugin variant')
            if not isinstance(item.get('title'), str) or not item['title'].strip():
                raise ValueError('Missing plugin title')
            item.setdefault('short', item['title'])
            if item.get('requires') and not host.supports(item['requires']):
                item['unavailable'] = '需要配置 FMT 标注数据包与 fmt_root'
            if item.get('module') and item['module'] not in self.assets:
                raise ValueError('Missing client module')
            self.descriptors[item['id']] = item

    def call(self, name, action, body):
        descriptor = self.descriptors[name]
        if descriptor.get('unavailable'):
            raise ValueError(descriptor['unavailable'])
        if not ID.fullmatch(action):
            raise ValueError('Invalid action')
        return self.load().handle(descriptor, action, body)

    def load(self):
        with self.lock:
            if self.instance is None:
                path = self.folder/'backend.py'
                spec = importlib.util.spec_from_file_location('rapidflowvis.ext_'+self.name, path)
                module = importlib.util.module_from_spec(spec)
                sys.modules[spec.name] = module
                spec.loader.exec_module(module)
                self.instance = module.Plugin(self.host)
        return self.instance


class Registry:
    def __init__(self, host, roots):
        self.packages, self.owners, self.errors = {}, {}, []
        self.providers, self.observers = {}, {}
        self.default_observer = None
        for root in roots:
            for manifest in sorted(Path(root).glob('*/plugin.json')):
                try:
                    pkg = Package(manifest.parent, host)
                    services = [d['provides'] for d in pkg.descriptors.values()
                                if 'provides' in d and not d.get('unavailable')]
                    if any(not ID.fullmatch(s) or (s!='observer' and s in self.providers) for s in services):
                        raise ValueError('Invalid or duplicate service')
                    if pkg.name in self.packages or self.owners.keys() & pkg.descriptors.keys():
                        raise ValueError('Duplicate plugin id')
                except Exception as exc:
                    logging.exception('Invalid plugin %s', manifest)
                    self.errors.append(f'{manifest.parent.name} · {exc}')
                    continue
                for item in pkg.descriptors.values():
                    service = item.get('provides')
                    if not service or item.get('unavailable'):
                        continue
                    if service=='observer':
                        self.observers[item['id']] = pkg
                        if self.default_observer and not item.get('defaultObserver'):
                            continue
                        self.default_observer = item['id']
                    self.providers[service] = pkg
                self.packages[pkg.name] = pkg
                self.owners.update(dict.fromkeys(pkg.descriptors, pkg))

    def service(self, name):
        return self.providers[name].load() if name in self.providers else None

    def list(self):
        return [p.descriptors[k] for k, p in self.owners.items()]

    def asset(self, package, file):
        pkg = self.packages[package]
        if file not in pkg.assets:
            raise KeyError(file)
        return pkg.folder/file

    def call(self, name, action, body):
        return self.owners[name].call(name, action, body)
