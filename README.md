# ALLMA - Advanced Learning and Memory Architecture

**Android 0.9.1.125**

[Android release 0.9.1.125](https://github.com/jokenji19/ALLMA/releases/tag/v0.9.1.125) · [Build and verification](README_ANDROID.md) · [Free chat test results on Galaxy](docs/COLLAUDO_CHAT_LIBERA.md) · [Earlier dialogue tests](docs/COLLAUDO_DIALOGO_0.9.1.125.md)

See the [Internet research roadmap](docs/roadmap_ricerca_internet.md) for validation and remaining work, and the [0.9.1 release notes](docs/RELEASE_V0.9.1.md) for the earlier Android baseline. Some architecture sections below describe earlier development stages. Background activity, memory behavior and model compatibility depend on the Android configuration and build.

See [reproducible emotion tests](docs/TEST_EMOZIONI.md) for the follow-up correction to the three cache-dependent desktop tests, the separate pinned model suite and its documented model quality limit.

<div align="center">

**An AI with Long-Term Memory, Emotional Intelligence, and Evolutionary Learning**

[![Python](https://img.shields.io/badge/Python-3.10+-blue.svg)](https://www.python.org/)
[![Android](https://img.shields.io/badge/Platform-Android-green.svg)](https://www.android.com/)
[![License](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)

</div>

## Overview

ALLMA runs conversations on Android. The Core selects relevant history, interprets the current request and checks the answer before committing it. A model adapter handles generation. Qwen 3.5 2B on OpenCL is the reference configuration for the Galaxy tests. Other configurations require their own measurements.

- Text and voice share the conversation context. Diretta supports live interaction and photo input from the camera or gallery. Local image analysis requires a compatible vision component.
- Percorsi keeps work across sessions and asks for confirmation where needed. Supertonic 3, Sara and Nicola depend on installed voice resources.
- Chat runs locally once the required models are installed. Downloads and optional online research use the network.
- The memory system distinguishes user statements, assistant output and tool results. Recalled statements are evidence of what someone said. They can still be wrong.

## Android build

Use Python 3.11 and the Android tools in [the build guide](README_ANDROID.md). Run `python3 tools/build_android_safe.py` from this directory. The build prepares a deterministic runtime, validates version metadata and inspects the final APK. Model weights and personal archives stay outside the package.

## Desktop Installation

To run ALLMA in a desktop environment for development or testing:

```bash
pip install -r requirements.txt
python3 main.py
```

## System Architecture

```text
ALLMA/
├── allma_model/
│   ├── core/                  # Core runtime, Event Bus, Cognitive Pipeline
│   ├── emotional_system/      # Emotional state management and adaptation
│   ├── learning_system/       # Meta-learning and topic extraction
│   ├── memory_system/         # Vector Memory Engine, Temporal Memory
│   └── ui/                    # Kivy and Android interface
├── assets/                    # Webviews, CSS, JavaScript
└── service.py                 # Android Foreground Subconscious Daemon
```

### Source of Truth
The primary source code is located in `allma_model/`.

### Core Runtime
`allma_model/core/allma_core.py` coordinates a turn. `turn_context.py` prepares attributed context and `candidate_review.py` checks each attempt. Neither component selects a model. See `allma_model/utils/memory_evidence.py` for admission rules and [the Android guide](README_ANDROID.md) for storage limits.

## Documentation

Comprehensive documentation covering system architecture, module interactions, and implementation details:

- [SYSTEM_DOCUMENTATION.md](SYSTEM_DOCUMENTATION.md) - Complete system overview
- [TECHNICAL_ARCHITECTURE.md](TECHNICAL_ARCHITECTURE.md) - In-depth technical architecture
- [README_ANDROID.md](README_ANDROID.md) - Android specific guidelines
- [docs/](docs/) - Implementation guides and references

## Testing

Run `python3 -m pytest -o addopts="" -q tests/regression` for the regression suite. CI also runs isolated batches, JavaScript checks, a separate emotion model suite and Android packaging. Device dialogue quality, time to first visible text, completion time and reasoning budget are separate measurements. A successful build alone cannot certify conversation quality.

## Contributing

Contributions are welcome to enhance ALLMA's cognitive capabilities.

1. Fork the Project
2. Create your Feature Branch (`git checkout -b feature/AmazingCognitiveFeature`)
3. Commit your Changes (`git commit -m 'Add AmazingCognitiveFeature'`)
4. Push to the Branch (`git push origin feature/AmazingCognitiveFeature`)
5. Open a Pull Request

## License

ALLMA — Advanced Learning Local and Memory Architecture

Copyright © 2025–2026 Cristof Bano.

ALLMA is free and open-source software licensed under
the GNU General Public License, Version 3 (GPLv3).

Original Author: Cristof Bano
Original Repository: https://github.com/jokenji19/ALLMA

You may use, study, modify, and redistribute ALLMA under
the terms of the GNU GPLv3.

Redistributions must preserve the applicable copyright
and license notices. Modified versions distributed under
the GPLv3 must comply with its corresponding source code
requirements.

Third-party components retain their respective licenses.

See [LICENSE](LICENSE) for the full license text.

## Acknowledgments

- **Qwen (Alibaba Cloud)** - For the highly capable lightweight LLM foundations
- **Kivy Framework** - For enabling python-based mobile UI deployments
- **llama.cpp** - For providing the highly optimized C++ inference engine for GGUF models
