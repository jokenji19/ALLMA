"""Extract the exact optional Hexagon backend from the verified upstream release."""
from pathlib import Path
import argparse
import hashlib
import json
import subprocess
import tarfile

ROOT=Path(__file__).resolve().parents[1]
ARCHIVE_SHA='b5f404eee508c2429d136cc95bcae2c6e1556612175fe3ccc223ac147a1a17cf'
SOURCE_COMMIT='8642541b255bfb5dc39cd351a178be09013a55d6'
ORIGINALS={
    'libggml-hexagon.so':'fed13fce6c0041f8ff96d46b13bdce620b59db6f60fa5554866bc7ea46c3c54b',
    'libggml-htp-v79.so':'9a134605681bea929079d2432feb8b28eac29a71d81e1a9d160739d38c774ccc',
}

def main():
    parser=argparse.ArgumentParser();parser.add_argument('archive',type=Path);args=parser.parse_args()
    with args.archive.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=ARCHIVE_SHA:raise ValueError('Upstream archive mismatch')
    destination=ROOT/'libs/native_backend/hexagon';destination.mkdir(exist_ok=True)
    files={}
    with tarfile.open(args.archive) as archive:
        for name,digest in ORIGINALS.items():
            member=archive.getmember('llama-b11960/lib/'+name)
            if not member.isfile() or member.size>10_000_000:raise ValueError('Unexpected binary entry')
            payload=archive.extractfile(member).read()
            if hashlib.sha256(payload).hexdigest()!=digest:raise ValueError('Unexpected upstream binary')
            filename=name if name=='libggml-hexagon.so' else name+'.bin'
            path=destination/filename;path.write_bytes(payload)
            if name=='libggml-hexagon.so':
                strip=ROOT/'.buildozer_local/android/platform/android-ndk-r27d/toolchains/llvm/prebuilt/darwin-x86_64/bin/llvm-strip'
                subprocess.run([str(strip),'--strip-unneeded',str(path)],check=True)
            files[filename]=hashlib.sha256(path.read_bytes()).hexdigest()
        (destination/'LICENSE.txt').write_bytes(archive.extractfile('llama-b11960/LICENSE').read())
    metadata={'release':'b11960','source_commit':SOURCE_COMMIT,'archive_sha256':ARCHIVE_SHA,
              'source_url':'https://github.com/ggml-org/llama.cpp/releases/tag/b11960',
              'architecture':'v79','role':'decider','files':files,'upstream_binary_sha256':ORIGINALS}
    (destination/'manifest.json').write_text(json.dumps(metadata,indent=2)+'\n')
    print(json.dumps(metadata,indent=2))

if __name__=='__main__':main()
