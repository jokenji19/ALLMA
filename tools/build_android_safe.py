import argparse
import configparser
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def iter_files():
    include_dirs = [
        ROOT / "allma_model",
        ROOT / "assets",
        ROOT / "libs" / "recipes",
        ROOT / "libs" / "patches",
        ROOT / "libs" / "native_backend" / "hexagon",
        ROOT / "libs" / "android_src",
        ROOT / "libs_custom",
        ROOT / "benchmarks",
    ]
    include_files = [
        ROOT / "main.py",
        ROOT / "buildozer.spec",
        ROOT / "android-build-constraints.txt",
        ROOT / "pack_brain.py",
        ROOT / "runtime_loader.py",
        ROOT / "runtime-files.txt",
        ROOT / "startup_ui.py",
        ROOT / "README.md",
        ROOT / "tools" / "verify_android_apk.py",
        ROOT / "tools" / "build_native_manifest.py",
        ROOT / "libs" / "native_backend" / "AndroidManifest.xml",
        ROOT / "libs" / "allma-native-manifest.aar",
        ROOT / "service.py",
        ROOT / "AndroidManifest.xml",
        ROOT / "benchmark_iq.py",
        ROOT / "reproduce_memory_fail.py",
        ROOT / "verify_soul.py",
    ]
    exclude_dirs = {".git", ".buildozer", "__pycache__", "unpacked_brain", "bin", "venv", ".venv"}
    exclude_exts = {".pyc", ".bak"}

    runtime_list = ROOT / 'runtime-files.txt'
    if runtime_list.is_file():
        include_files.extend(ROOT / name for name in runtime_list.read_text().splitlines() if '/' not in name)
    for path in set(include_files):
        if path.exists():
            yield path

    for base in include_dirs:
        if not base.exists():
            continue
        for root, dirs, files in os.walk(base):
            dirs[:] = [d for d in dirs if d not in exclude_dirs]
            for name in files:
                if name == ".DS_Store":
                    continue
                if any(name.endswith(ext) for ext in exclude_exts):
                    continue
                yield Path(root) / name


def compute_hash():
    hasher = hashlib.sha256()
    for path in sorted(iter_files()):
        relative = path.relative_to(ROOT).as_posix()
        hasher.update(relative.encode("utf-8"))
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                hasher.update(chunk)
    return hasher.hexdigest()


def load_state(state_path: Path):
    if not state_path.exists():
        return None
    try:
        with open(state_path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except Exception:
        return None


def save_state(state_path: Path, state: dict):
    state_path.parent.mkdir(parents=True, exist_ok=True)
    with open(state_path, "w", encoding="utf-8") as handle:
        json.dump(state, handle)


def android_ci_java(env):
    """LiteRT-LM exposes Java 21 classes. The Kivy container ships Java 17."""
    if env.get("APP_ANDROID_SDK_PATH") != "/opt/allma-android-sdk":
        return
    import shutil
    import tempfile
    from urllib.request import urlopen

    archive_url = ("https://github.com/adoptium/temurin21-binaries/releases/download/"
                   "jdk-21.0.13.1%2B2/OpenJDK21U-jdk_x64_linux_hotspot_21.0.13.1_2.tar.gz")
    expected = "bb8a93f9ae6e7a693b2b721e85dbeff26ae1a77447985a8d7afcdd9c7cf6222e"
    home = Path.home() / ("temurin-21-" + expected[:12])
    if not (home / "bin/javac").is_file():
        with tempfile.TemporaryDirectory(dir=home.parent) as tmp:
            archive = Path(tmp) / "jdk.tar.gz"
            with urlopen(archive_url, timeout=120) as response, archive.open("wb") as target:
                shutil.copyfileobj(response, target)
            with archive.open("rb") as source:
                digest = hashlib.sha256()
                for block in iter(lambda: source.read(1024 * 1024), b""):
                    digest.update(block)
                if digest.hexdigest() != expected:
                    raise RuntimeError("Unexpected Temurin JDK archive digest")
            staging = Path(tmp) / "jdk"
            staging.mkdir()
            subprocess.run(["tar", "-xzf", str(archive), "--strip-components=1", "-C", str(staging)],
                           check=True)
            staging.rename(home)
    env["JAVA_HOME"] = str(home)
    env["PATH"] = str(home / "bin") + os.pathsep + env["PATH"]
    subprocess.run([str(home / "bin/javac"), "-version"], env=env, check=True)


def run_command(command: list):
    env=dict(os.environ)
    if command[0] == 'buildozer':
        android_ci_java(env)
    env.setdefault('PIP_CONSTRAINT',str(ROOT/'android-build-constraints.txt'))
    result = subprocess.run(command, cwd=ROOT, env=env)
    if result.returncode != 0:
        sys.exit(result.returncode)


def android_toolchain_checkout():
    config = configparser.ConfigParser(interpolation=None)
    config.read(ROOT / 'buildozer.spec', encoding='utf-8')
    source = config.get('app', 'p4a.source_dir', fallback='').strip()
    if source:
        checkout = Path(source).expanduser()
    else:
        build_dir = Path(config.get('buildozer', 'build_dir', fallback='.buildozer')).expanduser()
        checkout = build_dir / 'android/platform/python-for-android'
    if not checkout.is_absolute():
        checkout = ROOT / checkout
    return checkout


def android_toolchain_ready():
    """Buildozer's clean command requires the p4a checkout as its cwd."""
    return android_toolchain_checkout().is_dir()


def prepare_android_toolchain():
    checkout=android_toolchain_checkout()
    source=checkout/'pythonforandroid/build.py'
    if not source.is_file() or 'from importlib.metadata import distributions' in source.read_text():
        return
    subprocess.run(['patch','--batch','-p1','-i',
                    str(ROOT/'libs/patches/p4a-installed-distributions.patch')],cwd=checkout,check=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    state_path = ROOT / ".buildozer" / "allma_build_state.json"
    if not args.dry_run:
        prepare_android_toolchain()
        run_command([sys.executable, "pack_brain.py"])
        run_command([sys.executable, "tools/build_native_manifest.py"])
    current_hash = compute_hash()
    previous_state = load_state(state_path)
    inputs_changed = previous_state is None or previous_state.get("hash") != current_hash
    needs_clean = inputs_changed and android_toolchain_ready()

    if args.dry_run:
        print("clean_required" if needs_clean else "clean_not_required")
        return

    if needs_clean:
        run_command(["buildozer", "android", "clean"])
    run_command(["buildozer", "android", "debug"])
    apks = list((ROOT / "bin").glob("*.apk"))
    if not apks:
        raise RuntimeError("Build completed without an APK")
    apk = max(apks, key=lambda path: path.stat().st_mtime_ns)
    run_command([sys.executable, "tools/verify_android_apk.py", str(apk)])
    save_state(state_path, {"hash": current_hash})


if __name__ == "__main__":
    main()
