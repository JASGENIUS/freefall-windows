# Third-party software

Freefall for Windows and Mac installs these packages. Their code is not in this repository.

| Package | Licence | Used for |
|---|---|---|
| [Freefall](https://github.com/walidboulanouar/freefall) | MIT, Copyright (c) 2026 Freefall contributors | The brain: planning protocol, safety gate, capture and input |
| [PySide6-Essentials](https://pypi.org/project/PySide6-Essentials/) (Qt) | LGPL-3.0 | The windows, tray icon and pointer |
| [sounddevice](https://pypi.org/project/sounddevice/) | MIT | The microphone |
| [onnx-asr](https://pypi.org/project/onnx-asr/) | MIT | Running the speech model |
| [onnxruntime](https://pypi.org/project/onnxruntime/) | MIT | Speech on a Mac |
| [PyObjC](https://pypi.org/project/pyobjc-core/) | MIT | Calling macOS |
| [onnxruntime-directml](https://pypi.org/project/onnxruntime-directml/) | MIT | Speech on the processor or graphics card |
| [Segno](https://pypi.org/project/segno/) | BSD-3-Clause | The QR code for the phone |
| [NumPy](https://pypi.org/project/numpy/) | BSD-3-Clause | Audio arithmetic |

The speech models are OpenAI's Whisper, converted by [onnx-community](https://huggingface.co/onnx-community), and on a Mac also NVIDIA's Parakeet ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)), converted by [istupakov](https://huggingface.co/istupakov/parakeet-tdt-0.6b-v3-onnx). `freefall-win-setup` downloads them from Hugging Face when you ask for them.

`freefall_win/codex_win.py` follows the structure of the program check in Freefall's `src/freefall/providers/chatgpt.py`.
