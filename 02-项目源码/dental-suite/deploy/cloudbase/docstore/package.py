from pathlib import Path
import sys,zipfile
base=Path(__file__).resolve().parent
server=base.parent
root=server.parents[1]
files={name:base/name for name in ["Dockerfile"]}
for name in ("document_service.py","store.cjs"):
    files["cloud/"+name]=base/name
for name in ("state.py","service.py"):
    files["cloud/"+name]=server/name
files["requirements.lock.txt"]=root/"requirements.lock.txt"
files["cloud-requirements.txt"]=server/"cloud-requirements.txt"
for mask in ("suite/*.py","suite/schema.sql","web/build/**/*","web/assets/*.png","web/VUE-LICENSE"):
    for p in root.glob(mask):
        if p.is_file():
            files[p.relative_to(root).as_posix()]=p
out=Path(sys.argv[1])
with zipfile.ZipFile(out,"w",zipfile.ZIP_DEFLATED) as z:
    for name,path in files.items():
        z.write(path,name)
with zipfile.ZipFile(out) as z:
    assert z.testzip() is None
