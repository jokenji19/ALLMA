"""Pinned text models; ALLMA's personal state never lives in these files."""
LEGACY_QWEN3 = {
    'name': 'Qwen 3 · 1.7B', 'quantization': 'Q8_0',
    'filename': 'qwen3-1.7b-q8_0.gguf', 'size_bytes': 1834426016,
    'sha256': '061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a',
    'reasoning': True,
}

MODELS = {
    'qwen35_2b': {
        'name': 'Qwen 3.5 · 2B', 'quantization': 'Q4_K_M', 'required': True,
        'url': 'https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/resolve/f6d5376be1edb4d416d56da11e5397a961aca8ae/Qwen3.5-2B-Q4_K_M.gguf?download=true',
        'filename': 'qwen3.5-2b-q4_k_m.gguf', 'size_bytes': 1280835840,
        'sha256': 'aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223',
        'reasoning': True,
    },
    'minicpm5_2b': {
        'name': 'MiniCPM5 · 2B', 'quantization': 'Q4_K_M', 'required': False,
        'url': 'https://huggingface.co/openbmb/MiniCPM5-2B-GGUF/resolve/8ad02b786ab81e33d465e1c80562640c55ab2877/MiniCPM5-2B-Q4_K_M.gguf?download=true',
        'filename': 'minicpm5-2b-q4_k_m.gguf', 'size_bytes': 1561318368,
        'sha256': 'ec2d5801640099e97d8d7e8003ad4d81f336e757811f03a26173dddf386602fd',
        'reasoning': True,
    },
}


def catalog():
    return {key: dict(info, size_mb=info['size_bytes']/(1024*1024))
            for key, info in MODELS.items()}


def model_info(filename):
    return next((info for info in (*MODELS.values(), LEGACY_QWEN3) if info['filename'] == filename), None)
