"""Load the version-pinned modules from the installed ProMS executable."""
import sys, os, marshal, zlib, _frozen_importlib
root = sys.argv[3]
sys.frozen = True
sys._MEIPASS = root
sys.executable = sys.argv[4]
binary = open('proms.pyz', 'rb').read()
toc = dict(marshal.loads(binary[int.from_bytes(binary[8:12], 'big'):]))

class Archive:
    def find_spec(self, fullname, path=None, target=None):
        if fullname in toc:
            return _frozen_importlib.spec_from_loader(fullname, self, is_package=toc[fullname][0] == 1)
    def create_module(self, spec):
        return None
    def get_code(self, name):
        _, i, n = toc[name]
        return marshal.loads(zlib.decompress(binary[i:i+n]))
    def exec_module(self, module):
        path = os.path.join(root, *module.__name__.split('.'))
        if toc[module.__name__][0] == 1:
            module.__path__ = [path]
            path += '/__init__'
        module.__file__ = path + '.py'
        exec(self.get_code(module.__name__), module.__dict__)

sys.meta_path.insert(0, Archive())
struct = type(sys)('struct')
sys.modules['struct'] = struct
exec(marshal.loads(open('struct.bin', 'rb').read()), struct.__dict__)
import json
request = json.loads(open(sys.argv[2], encoding='utf8').read())
os.environ.update(PASS_AI_PROMS_REQUEST=sys.argv[2], PROMS_PASS_RSCRIPT=request['rscript'],
                  LOCALAPPDATA=os.path.join(request['output'], 'private'),
                  MPLCONFIGDIR=os.path.join(request['output'], 'mpl'),
                  TEMP=os.path.join(request['output'], 'tmp'), TMP=os.path.join(request['output'], 'tmp'))
sys.stdout.reconfigure(encoding='utf8')
sys.stderr.reconfigure(encoding='utf8')
exec(compile(open(sys.argv[1], encoding='utf8').read(), sys.argv[1], 'exec'))
