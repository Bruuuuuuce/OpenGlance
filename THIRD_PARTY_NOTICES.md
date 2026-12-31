# Third-Party Notices & Model Licenses

OpenGlance relies on the following open-source libraries, packaging tools, and pretrained models (models are fetched via `scripts/download_models.py` for source installations and pre-bundled in standalone portable Release packages):

| Component | Source | License |
| --- | --- | --- |
| **YuNet (`face_detection_yunet_2023mar.onnx`)** | [opencv/opencv_zoo](https://github.com/opencv/opencv_zoo) | MIT License |
| **SFace (`face_recognition_sface_2021dec.onnx`)** | [opencv/opencv_zoo](https://github.com/opencv/opencv_zoo) | Apache License 2.0 |
| **MediaPipe FaceLandmarker (`face_landmarker.onnx`)** | [google-ai-edge/mediapipe](https://github.com/google-ai-edge/mediapipe) / [yakhyo/uniface-weights](https://huggingface.co/yakhyo/uniface-weights) | Apache License 2.0 |
| **Canonical 3D Face Mesh Coordinates** | [google-ai-edge/mediapipe](https://github.com/google-ai-edge/mediapipe) (`canonical_face_model.obj`) | Apache License 2.0 |
| **6DRepNet-MobileNetV2 (`headpose_mobilenetv2.onnx`)** | [thohemp/6DRepNet](https://github.com/thohemp/6DRepNet) / [yakhyo/head-pose-estimation](https://github.com/yakhyo/head-pose-estimation) | MIT / BSD-3-Clause |
| **PySide6 (Qt for Python)** | The Qt Company | LGPL-3.0 |
| **OpenCV (`opencv-python`)** | OpenCV Team | Apache License 2.0 |
| **ONNX Runtime** | Microsoft | MIT License |
| **NumPy** | NumPy Developers | BSD-3-Clause |
| **Requests** | Python Software Foundation / Requests | Apache License 2.0 |
| **Inter Variable Font (`Inter-VF.ttf`)** | [rsms/inter](https://github.com/rsms/inter) / [google/fonts](https://github.com/google/fonts) | SIL Open Font License 1.1 |
| **PyInstaller** (Release packaging only) | PyInstaller Development Team | GPL-2.0 with Bootloader Exception |

> **Disclaimer:** OpenGlance is an independent open-source project and is not affiliated with, endorsed by, or derived from Mirametrix, Dell, Lenovo, or Microsoft. All trademarks belong to their respective owners.
