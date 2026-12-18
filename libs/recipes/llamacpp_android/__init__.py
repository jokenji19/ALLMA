"""Build Android llama.cpp b11960 with matching Python bindings.

The CPU stays available independently of the optional OpenCL plugin.
No unrelated llama.cpp checkout or host-built wheel may replace its ABI.
"""
from pythonforandroid.recipe import CompiledComponentsPythonRecipe, Recipe
from pathlib import Path
import json
import hashlib
import shutil
import subprocess
import tarfile
from urllib.request import urlretrieve


NATIVE_RELEASE = 'b11960'
NATIVE_COMMIT = '8642541b255bfb5dc39cd351a178be09013a55d6'
NATIVE_SHA256 = '2b37ffa871595f90b94164f6c510ad9a34bd7f94da21557cc9878587e163af37'
RUNTIME_ID = 'allma-cpu-opencl-hexagon-b11960'


class LlamacppAndroidRecipe(CompiledComponentsPythonRecipe):
    name = 'llamacpp_android'
    version = '0.3.36'
    sha512sum = '97b00ab7eed4192e38c7e6da2a1fad493a338492d1f91c9787fa5e37e5e290ac7bca1584fea9a00c331655dcb0a40c8a988baf6a2586b962f13904115b0c6632'
    url = 'https://files.pythonhosted.org/packages/ec/e9/e7de2b0463ea3ffbf0ede6cb21b58c1258a8f6521aae45ca773a59fe7cf3/llama_cpp_python-0.3.36.tar.gz'
    depends = ['setuptools', 'numpy', 'opencl_link']
    site_packages_name = 'llama_cpp'
    call_hostpython_via_targetpython = False
    patches = ['patches/explicit-devices.patch', 'patches/b11960-bindings.patch']
    opencl_patch = 'patches/opencl-interactive.patch'

    def patch_digest(self):
        return hashlib.sha256(b''.join((Path(__file__).parent/name).read_bytes()
                                      for name in [self.opencl_patch, *self.patches])).hexdigest()

    def opencl_patch_digest(self):
        return hashlib.sha256((Path(__file__).parent / self.opencl_patch).read_bytes()).hexdigest()

    def apply_patches(self, arch, build_dir=None):
        super().apply_patches(arch, build_dir)
        root=Path(build_dir or self.get_build_dir(arch.arch))
        # A cached recipe can already have a .patched marker from the old build.
        if '_allma_explicit_devices' not in (root/'llama_cpp/llama.py').read_text():
            self.apply_patch(self.patches[0],arch.arch,build_dir=str(root))
        if '"moe_cache_size"' not in (root/'llama_cpp/llama_cpp.py').read_text():
            self.apply_patch(self.patches[1],arch.arch,build_dir=str(root))

    def native_source(self, root):
        source_root = root / ('allma-' + NATIVE_RELEASE)
        source = source_root / 'vendor' / 'llama.cpp'
        stamp = source_root / 'source.patch.sha256'
        patch = Path(__file__).parent / self.opencl_patch
        patch_hash = self.opencl_patch_digest()
        if stamp.is_file() and stamp.read_text() == patch_hash and (source/'CMakeLists.txt').is_file():
            return source
        archive = root / ('llama.cpp-' + NATIVE_RELEASE + '.tar.gz')
        if not archive.exists():
            partial = archive.with_suffix('.partial')
            urlretrieve('https://codeload.github.com/ggml-org/llama.cpp/tar.gz/refs/tags/'
                        + NATIVE_RELEASE, partial)
            partial.replace(archive)
        with archive.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != NATIVE_SHA256:
                raise RuntimeError('llama.cpp source archive checksum mismatch')
        vendor = source.parent
        vendor.mkdir(parents=True, exist_ok=True)
        extracted = vendor / ('llama.cpp-' + NATIVE_RELEASE)
        if source.exists():
            shutil.rmtree(source)
        if extracted.exists():
            shutil.rmtree(extracted)
        with tarfile.open(archive, 'r:gz') as package:
            package.extractall(vendor, filter='data')
        extracted.rename(source)
        subprocess.run(['patch', '--batch', '-p1', '-i', str(patch)], cwd=source_root, check=True)
        stamp.write_text(patch_hash)
        return source

    def should_build(self, arch):
        target = Path(self.ctx.get_python_install_dir(arch.arch)) / 'llama_cpp'
        try:
            metadata = json.loads((target / 'allma_runtime.json').read_text())
            manifest=json.loads((Path(__file__).parents[2]/'native_backend/hexagon/manifest.json').read_text())
            return (metadata.get('runtime_id') != RUNTIME_ID
                    or metadata.get('source_commit') != NATIVE_COMMIT
                    or metadata.get('lfm3') is not True
                    or metadata.get('validated_contracts') is not True
                    or metadata.get('patch_set_sha256') != self.patch_digest()
                    or metadata.get('patch_sha256') != self.opencl_patch_digest()
                    or metadata.get('hexagon') != manifest
                    or metadata.get('mtmd_vision') is not True
                    or not (target / 'libggml-opencl.so').is_file()
                    or not (target / 'libmtmd.so').is_file()
                    or any(hashlib.sha256((target/name).read_bytes()).hexdigest()!=digest
                           for name,digest in manifest['files'].items()))
        except (OSError, ValueError):
            return True

    def build_arch(self, arch):
        root = Path(self.get_build_dir(arch.arch))
        source = self.native_source(root)
        architecture = (source/'src'/'llama-arch.cpp').read_text()
        if not all(name in architecture for name in ('qwen35', 'lfm3')):
            raise RuntimeError('Pinned runtime lacks Qwen 3.5 or LFM3')
        output = root/('build-allma-' + NATIVE_RELEASE)
        headers = Recipe.get_recipe('opencl_headers', self.ctx).get_build_dir(arch.arch)
        link_root = Recipe.get_recipe('opencl_link', self.ctx).get_build_dir(arch.arch)
        link_library = Path(link_root) / 'allma-link-build/loader/libOpenCL.so'
        env = self.get_recipe_env(arch)
        # Cross flags from PythonRecipe are for Python extensions, not this C ABI.
        for variable in ('CFLAGS', 'CXXFLAGS', 'LDFLAGS', 'CMAKE_ARGS', 'SKBUILD_CMAKE_ARGS'):
            env.pop(variable, None)
        subprocess.run(['cmake', '-S', str(source), '-B', str(output),
            '-DCMAKE_TOOLCHAIN_FILE='+self.ctx.ndk_dir+'/build/cmake/android.toolchain.cmake',
            '-DANDROID_ABI='+arch.arch, '-DANDROID_PLATFORM=android-24',
            '-DANDROID_STL=c++_shared',
            '-DCMAKE_BUILD_TYPE=Release', '-DBUILD_SHARED_LIBS=ON',
            '-DGGML_NATIVE=OFF', '-DGGML_OPENMP=OFF', '-DGGML_CPU_ARM_ARCH=armv8-a',
            '-DGGML_CPU_KLEIDIAI=OFF', '-DGGML_VULKAN=OFF', '-DGGML_HEXAGON=OFF',
            '-DGGML_OPENCL=ON', '-DGGML_BACKEND_DL=ON',
            '-DOpenCL_INCLUDE_DIR='+headers, '-DOpenCL_LIBRARY='+str(link_library),
            '-DLLAMA_BUILD_COMMON=OFF', '-DLLAMA_BUILD_TESTS=OFF',
            '-DLLAMA_BUILD_EXAMPLES=OFF', '-DLLAMA_BUILD_TOOLS=OFF',
            '-DLLAMA_BUILD_MTMD=ON', '-DMTMD_VIDEO=OFF',
            '-DLLAMA_BUILD_APP=OFF', '-DLLAMA_BUILD_SERVER=OFF',
            '-DLLAMA_CURL=OFF', '-DLLAMA_HTTPLIB=OFF'], env=env, check=True)
        subprocess.run(['cmake', '--build', str(output), '--parallel', '4',
                        '--target', 'llama', 'mtmd', 'ggml-opencl'], env=env, check=True)
        target = Path(self.ctx.get_python_install_dir(arch.arch))/'llama_cpp'
        if target.exists():
            shutil.rmtree(target)  # Generated package only; avoid stale backend ABI.
        shutil.copytree(root/'llama_cpp', target, ignore=shutil.ignore_patterns('__pycache__'))
        libraries = {p.name:p for p in output.rglob('*.so') if p.name.startswith(('libllama', 'libggml', 'libmtmd'))}
        required = {'libllama.so', 'libggml.so', 'libggml-base.so', 'libggml-cpu.so', 'libggml-opencl.so', 'libmtmd.so'}
        if not required.issubset(libraries):
            raise RuntimeError('Incomplete native runtime: '+str(required-libraries.keys()))
        for name, path in libraries.items():
            shutil.copy2(path, target/name)
        optional=Path(__file__).parents[2]/'native_backend/hexagon'
        hexagon=json.loads((optional/'manifest.json').read_text())
        if hexagon['source_commit'] != NATIVE_COMMIT or hexagon['release'] != NATIVE_RELEASE:
            raise RuntimeError('Hexagon must match the pinned llama.cpp source')
        for name,digest in hexagon['files'].items():
            payload=(optional/name).read_bytes()
            if hashlib.sha256(payload).hexdigest()!=digest:
                raise RuntimeError('Hexagon component checksum mismatch: '+name)
            (target/name).write_bytes(payload)
        shutil.copy2(optional/'LICENSE.txt',target/'HEXAGON-LICENSE.txt')
        # Both the legacy wrapper and newer Python package resolve this directory.
        extension = target/'_ctypes_extensions.py'
        text = extension.read_text().replace(
            'sys.platform.startswith("freebsd")',
            '(sys.platform.startswith("freebsd") or sys.platform.startswith("android"))')
        extension.write_text(text)
        for module in ('llama_cpp.py', 'mtmd_cpp.py'):
            binding = target/module
            text = binding.read_text().replace(
                'pathlib.Path(os.path.abspath(os.path.dirname(__file__))) / "lib"',
                'pathlib.Path(os.path.abspath(os.path.dirname(__file__)))')
            binding.write_text(text)
        (target/'allma_runtime.json').write_text(json.dumps({
            'python_version':self.version, 'architecture':arch.arch,
            'source_sha256':NATIVE_SHA256, 'source_commit':NATIVE_COMMIT, 'llama_cpp_release':NATIVE_RELEASE,
            'runtime_id':RUNTIME_ID, 'dynamic_backends':True, 'validated_contracts':True,
            'explicit_devices':True, 'hexagon':hexagon,
            'patch_set_sha256':self.patch_digest(),
            'interactive_scheduling':True,
            'patch_sha256':self.opencl_patch_digest(),
            'opencl_link_version':'2025.07.22',
            'backends':['CPU', 'OpenCL', 'Hexagon'], 'qwen35':True, 'mtmd_vision':True, 'lfm3':True}))


recipe = LlamacppAndroidRecipe()
