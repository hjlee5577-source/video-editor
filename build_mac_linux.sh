#!/bin/sh
# 사전 준비: ffmpeg 설치 (brew install ffmpeg / sudo apt install ffmpeg)
cd "$(dirname "$0")"
python3 -m pip install -r requirements.txt
python3 -m PyInstaller --noconfirm --windowed --name LosslessVideoEditor app.py
echo "완료: dist/LosslessVideoEditor  (ffmpeg 는 시스템 PATH 의 것을 사용)"
