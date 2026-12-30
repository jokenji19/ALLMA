"""Read-only inventory of the Android bundle. Run from repository root."""
import ast
import sys
import collections
import hashlib
import json
from pathlib import Path
import zipfile


def audit():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from pack_brain import BUILD, EARLY
    prepare_file = BUILD / 'runtime.zip'
    if not prepare_file.is_file():
        raise ValueError('Run python3 pack_brain.py before auditing Android inputs')
    archive = zipfile.ZipFile(prepare_file)
    assert archive.testzip() is None
    entries = {}
    refs = collections.Counter()
    duplicates = collections.defaultdict(list)
    index = json.loads((BUILD / 'index.json').read_text())
    for path in archive.namelist() + sorted(EARLY):
        assert path not in entries and not Path(path).is_absolute() and ".." not in Path(path).parts
        data = Path(path).read_bytes() if path in EARLY else archive.read(path)
        if index[path] != hashlib.sha256(data).hexdigest():
            raise ValueError(f'Runtime index differs from {path}')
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
    archive.close()
    if set(index) != set(entries):
        raise ValueError("Missing or unexpected runtime data")
    for path, row in entries.items():
        if "imports" in row:
            row["static_name_hits"] = refs[Path(path).stem]
    return dict(entries=entries, duplicates=[v for v in duplicates.values() if len(v)>1],
                outside=sorted(str(p) for p in Path("allma_model").rglob("*.py") if str(p) not in entries))


if __name__ == "__main__":
    print(json.dumps(audit(), indent=2))
