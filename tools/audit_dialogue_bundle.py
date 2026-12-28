"""Read-only inventory of the Android bundle. Run from repository root."""
import ast
import base64
import collections
import hashlib
import io
import json
from pathlib import Path
import re
import zipfile


def audit():
    source = Path("main.py").read_text()
    blob = re.search(r'ZIP_DATA = "([^"]+)"', source)[1]
    archive = zipfile.ZipFile(io.BytesIO(base64.b64decode(blob)))
    assert archive.testzip() is None
    entries = {}
    refs = collections.Counter()
    duplicates = collections.defaultdict(list)
    for info in archive.infolist():
        path = info.filename
        assert path not in entries and not Path(path).is_absolute() and ".." not in Path(path).parts
        data = archive.read(info)
        file = Path(path)
        status = "missing" if not file.is_file() else "same" if data == file.read_bytes() else "changed"
        row = entries[path] = dict(size=len(data), source=status)
        if len(data) > 256:
            duplicates[hashlib.sha256(data).hexdigest()].append(path)
        if path.endswith(".py"):
            tree = ast.parse(data, path)
            compile(tree, path, "exec")
            imports = set()
            repeated = []
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    imports.add(node.module or "")
                    imports.update(a.name for a in node.names)
                if isinstance(node, ast.Import):
                    imports.update(a.name for a in node.names)
                if isinstance(node, (ast.Module, ast.ClassDef)):
                    names = collections.Counter(f.name for f in node.body if isinstance(f, ast.FunctionDef))
                    repeated.extend(k for k,v in names.items() if v > 1)
            refs.update(i.split(".")[-1] for i in imports)
            row.update(imports=sorted(imports), repeated=repeated)
    for path, row in entries.items():
        if "imports" in row:
            row["static_name_hits"] = refs[Path(path).stem]
    return dict(entries=entries, duplicates=[v for v in duplicates.values() if len(v)>1],
                outside=sorted(str(p) for p in Path("allma_model").rglob("*.py") if str(p) not in entries))


if __name__ == "__main__":
    print(json.dumps(audit(), indent=2))
