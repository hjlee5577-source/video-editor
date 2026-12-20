@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [1/4] 필요한 패키지 설치...
python -m pip install -r requirements.txt || goto :err

echo [2/4] ffmpeg 준비...
if not exist bin\ffmpeg.exe (
  powershell -NoProfile -Command "$ProgressPreference='SilentlyContinue'; Invoke-WebRequest -Uri 'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip' -OutFile ffmpeg.zip; Expand-Archive -Force ffmpeg.zip ffdl; New-Item -ItemType Directory -Force bin | Out-Null; Get-ChildItem ffdl -Recurse -Include ffmpeg.exe,ffprobe.exe | Copy-Item -Destination bin; Remove-Item ffmpeg.zip,ffdl -Recurse -Force" || goto :err
)

echo [3/4] 실행 파일 빌드...
python -m PyInstaller --noconfirm --windowed --name LosslessVideoEditor app.py || goto :err

echo [4/4] ffmpeg 복사...
copy /y bin\ffmpeg.exe dist\LosslessVideoEditor\ >nul
copy /y bin\ffprobe.exe dist\LosslessVideoEditor\ >nul

echo.
echo 완료! dist\LosslessVideoEditor\LosslessVideoEditor.exe 를 실행하세요.
echo (dist\LosslessVideoEditor 폴더 전체를 압축/복사해서 배포하면 됩니다)
pause
exit /b 0
:err
echo 빌드 실패. 위 메시지를 확인하세요.
pause
exit /b 1
