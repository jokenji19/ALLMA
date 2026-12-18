"""Pinned text models; ALLMA's personal state never lives in these files."""
LEGACY_QWEN3 = {
    'name': 'Qwen 3 · 1.7B', 'short_name': 'Qwen 3', 'quantization': 'Q8_0',
    'filename': 'qwen3-1.7b-q8_0.gguf', 'size_bytes': 1834426016,
    'sha256': '061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a',
    'reasoning': True,
}

MODELS = {
    'qwen35_2b': {
        'name': 'Qwen 3.5 · 2B', 'short_name': 'Qwen 3.5', 'quantization': 'Q4_K_M', 'required': True,
        'family': 'Qwen', 'modalities': 'Testo e foto', 'architecture': 'qwen35',
        'hardware': 'CPU · GPU OpenCL sui dispositivi verificati',
        'url': 'https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/resolve/f6d5376be1edb4d416d56da11e5397a961aca8ae/Qwen3.5-2B-Q4_K_M.gguf?download=true',
        'filename': 'qwen3.5-2b-q4_k_m.gguf', 'size_bytes': 1280835840,
        'sha256': 'aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223',
        'reasoning': True,
    },
    'minicpm5_2b': {
        'name': 'MiniCPM5 · 2B', 'short_name': 'MiniCPM5', 'quantization': 'Q4_K_M', 'required': False,
        'family': 'MiniCPM', 'modalities': 'Testo', 'architecture': 'llama',
        'hardware': 'CPU · GPU OpenCL sui dispositivi verificati',
        'url': 'https://huggingface.co/openbmb/MiniCPM5-2B-GGUF/resolve/8ad02b786ab81e33d465e1c80562640c55ab2877/MiniCPM5-2B-Q4_K_M.gguf?download=true',
        'filename': 'minicpm5-2b-q4_k_m.gguf', 'size_bytes': 1561318368,
        'sha256': 'ec2d5801640099e97d8d7e8003ad4d81f336e757811f03a26173dddf386602fd',
        'reasoning': True,
    },
    'lfm3_1_7b': {
        'name': 'Liquid AI LFM3 · 1.7B', 'short_name': 'LFM3', 'quantization': 'Q4_K_M', 'required': False,
        'family': 'Liquid AI', 'modalities': 'Testo', 'architecture': 'lfm3',
        'hardware': 'CPU Android ARM64',
        'url': 'https://huggingface.co/LiquidAI/LFM3-1.7B-GGUF/resolve/cd0c74c575b5c416f3011b5b4c298077f26ca8c2/LFM3-1.7B-Q4_K_M.gguf?download=true',
        'filename': 'lfm3-1.7b-q4_k_m.gguf', 'size_bytes': 1099627808,
        'sha256': '3793e1e6e2266919d6e015287221b41100175a98eddaba92e111aed3b05c93c4',
        'reasoning': True, 'engine_supported': False,
        'engine_requirement': 'Questo GGUF richiede llama.cpp b11960 o successivo. Su Android puoi scegliere la variante LiteRT-LM.',
        'license': 'LFM Open License v1.0',
    },
    'lfm3_litert': {
        'name': 'Liquid AI LFM3 · LiteRT-LM', 'short_name': 'LFM3 · LiteRT',
        'family': 'Liquid AI', 'modalities': 'Testo', 'architecture': 'lfm3', 'engine': 'litert-lm',
        'quantization': 'Int4 / Int8', 'required': False, 'reasoning': False,
        'hardware': 'CPU Android ARM64',
        'url': 'https://huggingface.co/litert-community/LFM3-1.7B-LiteRT/resolve/d2669d42afebbb04551ebd80cf26230dd994755e/LFM3-1.7B_mixed_int4_ekv2048.litertlm?download=true',
        'filename': 'lfm3-mixed-int4-2048.litertlm', 'size_bytes': 1441677312,
        'sha256': '309897ee0d757f68bb9026c2a18c0379bbfad7d7c4161b556b484ed129d0ade3',
        'license': 'LFM Open License v1.0',
    },
    'gemma3_1b': {
        'name': 'Gemma 3 · 1B', 'short_name': 'Gemma 3', 'quantization': 'Q4_K_M', 'required': False,
        'family': 'Gemma', 'modalities': 'Testo', 'architecture': 'gemma3',
        'hardware': 'CPU',
        'url': 'https://huggingface.co/ggml-org/gemma-3-1b-it-GGUF/resolve/f9c28bcd85737ffc5aef028638d3341d49869c27/gemma-3-1b-it-Q4_K_M.gguf?download=true',
        'filename': 'gemma-3-1b-it-q4_k_m.gguf', 'size_bytes': 806058240,
        'sha256': '8ccc5cd1f1b3602548715ae25a66ed73fd5dc68a210412eea643eb20eb75a135',
        'reasoning': False, 'license': 'Gemma Terms of Use',
    },
}


def catalog():
    return {key: dict(info, size_mb=info['size_bytes']/(1024*1024))
            for key, info in MODELS.items()}


def model_info(filename):
    return next((info for info in (*MODELS.values(), LEGACY_QWEN3) if info['filename'] == filename), None)
