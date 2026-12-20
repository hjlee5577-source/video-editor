# GitHub로 실행파일(exe) 만들기 - 아주 쉬운 매뉴얼

**걸리는 시간:** 처음이면 약 30분 (빌드 대기 5~10분 포함) / **비용:** 무료
**필요한 것:** 인터넷, 이메일 주소, Windows PC (Python이나 다른 프로그램 설치 필요 없음)

> GitHub 화면은 영어로 나옵니다. 이 매뉴얼에 **영어 버튼 이름**을 같이 적어 두었으니 그대로 찾으면 됩니다.
> GitHub가 화면을 조금씩 바꾸기 때문에 모양이 약간 다를 수 있습니다.

---

## 0단계. 압축 파일 풀기

1. 받은 `vedit.zip` 파일을 마우스 오른쪽 버튼으로 클릭합니다.
2. **모두 압축 풀기**를 누르고 **압축 풀기**를 누릅니다.
3. `vedit` 폴더가 생깁니다. 안에 이런 파일들이 있어야 합니다.
   - `app.py`, `engine.py`, `requirements.txt` ← **꼭 필요한 3개**
   - `README.md`, `MANUAL.md`, `build_windows.bat` 등 (없어도 되지만 같이 올려도 됩니다)

## 1단계. GitHub 가입하기 (이미 계정이 있으면 2단계로)

1. 인터넷 주소창에 `github.com`을 입력해서 들어갑니다.
2. 오른쪽 위 **Sign up**을 누릅니다.
3. 이메일, 비밀번호, 사용자 이름(영어/숫자)을 차례로 입력합니다.
4. 퍼즐 같은 로봇 확인(Verify)이 나오면 안내대로 풉니다.
5. 이메일로 온 **인증 코드**(숫자 6~8자리)를 입력하면 가입이 끝납니다.

## 2단계. 저장소(파일 보관함) 만들기

1. GitHub 오른쪽 위 **+** 버튼 → **New repository**를 누릅니다.
2. **Repository name**에 `video-editor`라고 입력합니다.
3. 공개 여부를 고릅니다.
   - **Public**: 누구나 볼 수 있음. 빌드 시간 무제한 무료.
   - **Private**: 나만 볼 수 있음. 한 달에 Windows 빌드 약 1,000분까지 무료 (이 프로그램은 1번에 약 10분이라 충분합니다).
4. 다른 체크 상자는 **건드리지 말고** 맨 아래 초록색 **Create repository**를 누릅니다.

## 3단계. 파일 올리기

1. 새로 만든 저장소의 빈 화면에서 **uploading an existing file** 링크를 누릅니다.
   (안 보이면 **Add file → Upload files**)
2. 내 PC의 `vedit` 폴더를 열고, **폴더 안의 파일들**을 마우스로 끌어서 브라우저 점선 상자에 놓습니다.
   - 반드시 `app.py`, `engine.py`, `requirements.txt` 3개는 포함하세요.
   - `vedit` 폴더 자체를 끌어다 놓지 말고, **폴더 안의 파일들**을 선택하세요. (Ctrl+A 로 전체 선택 가능)
   - `.github` 폴더는 올리지 않아도 됩니다. 다음 단계에서 따로 만듭니다.
3. 파일 이름들이 목록에 보이면 아래쪽 초록색 **Commit changes**를 누릅니다.

## 4단계. 자동 빌드 설정 파일 만들기 (가장 중요!)

이 파일이 "GitHub야, 내 대신 exe를 만들어줘" 라는 지시서입니다.

1. 저장소 첫 화면에서 **Add file → Create new file**을 누릅니다.
2. 위쪽 이름 칸에 아래 글자를 **정확히** 입력합니다. (점, 소문자, 슬래시 모두 그대로)

   ```
   .github/workflows/build.yml
   ```

   `/` 를 입력하면 칸이 나뉘면서 폴더가 자동으로 만들어집니다. 정상입니다.
3. 아래 큰 입력칸에 다음 내용을 **전부 복사해서 붙여넣기** 합니다.
   (압축 안 `.github/workflows/build.yml` 파일을 메모장으로 열어 전체 복사해도 같습니다)

   ```yaml
   name: build-windows-exe
   on:
     workflow_dispatch:
     push:
   jobs:
     build:
       runs-on: windows-latest
       steps:
         - uses: actions/checkout@v4

         - uses: actions/setup-python@v5
           with:
             python-version: '3.12'

         - name: Install packages
           run: python -m pip install -r requirements.txt

         - name: Download ffmpeg
           shell: pwsh
           run: |
             $ProgressPreference = 'SilentlyContinue'
             Invoke-WebRequest -Uri 'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip' -OutFile ffmpeg.zip
             Expand-Archive -Force ffmpeg.zip ffdl
             New-Item -ItemType Directory -Force bin | Out-Null
             Get-ChildItem ffdl -Recurse -Include ffmpeg.exe,ffprobe.exe | Copy-Item -Destination bin
             if (-not (Test-Path bin/ffmpeg.exe) -or -not (Test-Path bin/ffprobe.exe)) { throw 'ffmpeg not found' }

         - name: Build exe
           run: python -m PyInstaller --noconfirm --windowed --name LosslessVideoEditor app.py

         - name: Copy ffmpeg next to exe
           shell: pwsh
           run: |
             Copy-Item bin/ffmpeg.exe dist/LosslessVideoEditor/
             Copy-Item bin/ffprobe.exe dist/LosslessVideoEditor/

         - uses: actions/upload-artifact@v4
           with:
             name: LosslessVideoEditor-windows
             path: dist/LosslessVideoEditor
   ```

4. 오른쪽 위 초록색 **Commit changes...**를 누르고, 팝업에서 다시 **Commit changes**를 누릅니다.

이 순간부터 GitHub가 **자동으로 빌드를 시작**합니다.

## 5단계. 빌드 진행 확인하기

1. 저장소 위쪽 메뉴에서 **Actions** 탭을 누릅니다.
2. 목록에 `build-windows-exe`가 보입니다. 앞의 표시로 상태를 압니다.
   - 🟡 노란 점/원: 진행 중 (5~10분 기다리세요. 새로고침하면 갱신됩니다)
   - ✅ 초록 체크: 성공
   - ❌ 빨간 X: 실패 → 아래 "문제 해결" 참고
3. 처음에 **I understand my workflows, go ahead and enable them** 버튼이 보이면 눌러 주세요.

## 6단계. 완성된 파일 다운로드

1. Actions 탭에서 ✅ 초록 체크가 된 `build-windows-exe` 항목(가장 위)을 클릭합니다.
2. 화면을 **맨 아래로 내리면** **Artifacts** 칸이 있습니다.
3. **LosslessVideoEditor-windows**를 클릭하면 zip 파일이 내려받아집니다.
   (GitHub에 로그인된 상태여야 합니다)

## 7단계. 실행하기

1. 내려받은 `LosslessVideoEditor-windows.zip`을 마우스 오른쪽 → **모두 압축 풀기**.
2. 풀린 폴더 안의 **`LosslessVideoEditor.exe`**를 더블클릭합니다.
3. 파란 화면에 **"Windows의 PC 보호"** 가 뜨면 → **추가 정보** → **실행**을 누릅니다.
   (개인이 만든 프로그램은 인증서 서명이 없어서 누구나 한 번은 뜨는 정상 경고입니다)
4. 폴더 위치는 마음대로 옮겨도 되지만 **폴더 안 파일을 따로 빼지 마세요.**
   다른 PC에 줄 때도 폴더 전체를 zip으로 묶어서 주세요.

---

## 문제 해결

**❌ 빨간 X가 떴어요**
1. Actions 탭에서 빨간 X 항목 클릭 → 왼쪽 **build** 클릭.
2. 빨간 X 표시가 붙은 단계를 열어 **맨 아래 몇 줄**을 화면 캡처해 알려주세요. 원인을 바로 찾을 수 있습니다.

흔한 원인:
- `app.py`, `engine.py`, `requirements.txt` 중 빠진 파일이 있다 → 저장소 첫 화면에서 파일 3개가 보이는지 확인, 없으면 **Add file → Upload files**로 추가.
- 설정 파일 이름이 틀렸다 → 저장소에 `.github` → `workflows` → `build.yml` 순서로 있는지 확인 (점으로 시작, 소문자).
- 붙여넣기 내용의 들여쓰기(띄어쓰기)가 깨졌다 → `build.yml`을 열어 연필 모양(Edit) 아이콘으로 지우고 다시 붙여넣기.

**Artifacts 칸이 안 보여요** → 빌드가 아직 진행 중이거나 실패한 항목입니다. 초록 체크가 될 때까지 기다리세요.

**다운로드 파일이 사라졌어요** → 보관 기간은 90일입니다. Actions 탭 → 왼쪽 **build-windows-exe** → 오른쪽 **Run workflow** → 초록 **Run workflow**로 다시 빌드하면 됩니다.

**프로그램을 수정했어요(새 버전)** → 저장소에서 `app.py`나 `engine.py` 파일을 열고 연필 아이콘(Edit)으로 고쳐 **Commit changes** 하면 자동으로 다시 빌드됩니다.

---

## 프로그램 사용법 요약

**자르기/합치기 (무손실)**
1. 영상을 창에 끌어다 놓기 → 타임라인을 클릭해 이동
2. `I` 시작점 → `O` 끝점 → `Enter` 로 목록에 추가 (여러 구간 가능)
3. 다른 영상도 열어서 구간 추가 → 목록에서 끌어 순서 바꾸기
4. **내보내기**: 하나로 합쳐서 / 구간마다 따로

**스톱모션 (사진 → 영상)**
1. 메뉴 **도구 → 사진으로 스톱모션 영상 만들기**
2. **폴더째 추가**로 사진 폴더를 고르면 이름순(1, 2, 10 순서 정확히)으로 들어갑니다.
3. 속도(1초에 몇 장), 영상 크기, 화질을 고르고 **미리보기 재생**으로 확인
4. **영상 만들기** → mp4 저장 후 바로 편집기에서 열어 자르기/합치기 가능
   (사진 → 영상은 새로 만드는 작업이라 무손실 대상이 아니며, 휴대폰 사진의 회전은 자동 보정됩니다)

**단축키:** Space 재생 / ←→ 1프레임 / Shift+←→ 5초 / ↑↓ 이전·다음 키프레임 / I·O·Enter 구간 지정 / Del 삭제
