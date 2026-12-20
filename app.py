"""무손실 동영상 편집기 - 미리보기를 보며 자르고 합치기 (재인코딩 없음)"""
import bisect
import os
import sys

from PySide6.QtCore import QRectF, QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import (QColor, QIcon, QImageReader, QKeySequence, QPainter, QPen, QPixmap,
                           QShortcut)
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox,
                               QDialog, QDoubleSpinBox, QFileDialog, QGroupBox, QHBoxLayout, QInputDialog, QLabel,
                               QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
                               QProgressDialog, QPushButton, QRadioButton, QSlider,
                               QVBoxLayout, QWidget)

import engine
from engine import fmt_time, human

VIDEO_FILTER = "동영상 (*.mp4 *.mov *.mkv *.avi *.ts *.m4v *.webm *.flv *.wmv);;모든 파일 (*.*)"


# ============================================================ 타임라인
class Timeline(QWidget):
    seek = Signal(float)

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(70)
        self.dur = 0.0
        self.pos = 0.0
        self.in_s = 0.0
        self.out_s = 0.0
        self.segs = []   # 현재 파일에서 이미 추가된 구간 [(a, b)]
        self.keys = []

    def _t(self, x):
        return max(0.0, min(self.dur, x / max(1, self.width()) * self.dur))

    def mousePressEvent(self, e):
        if self.dur > 0:
            self.seek.emit(self._t(e.position().x()))

    def mouseMoveEvent(self, e):
        if self.dur > 0 and e.buttons() & Qt.LeftButton:
            self.seek.emit(self._t(e.position().x()))

    def paintEvent(self, _):
        p = QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(28, 28, 32))
        if self.dur <= 0:
            p.setPen(QColor(130, 130, 140))
            p.drawText(self.rect(), Qt.AlignCenter, "영상을 열거나 이곳으로 끌어다 놓으세요")
            return
        sx = lambda t: t / self.dur * w
        # 키프레임 눈금
        if 0 < len(self.keys) < w / 3:
            p.setPen(QColor(85, 85, 100))
            for k in self.keys:
                x = int(sx(k))
                p.drawLine(x, h - 12, x, h - 2)
        # 이미 추가된 구간 (초록)
        for a, b in self.segs:
            p.fillRect(QRectF(sx(a), 4, max(2.0, sx(b) - sx(a)), 14), QColor(60, 170, 100, 220))
        # 현재 선택 구간 (파랑)
        p.fillRect(QRectF(sx(self.in_s), 22, max(2.0, sx(self.out_s) - sx(self.in_s)), h - 38),
                   QColor(70, 130, 255, 110))
        pen = QPen(QColor(255, 210, 60), 2)
        p.setPen(pen)
        for t in (self.in_s, self.out_s):
            p.drawLine(int(sx(t)), 20, int(sx(t)), h - 14)
        p.setPen(QPen(QColor(255, 70, 70), 2))
        p.drawLine(int(sx(self.pos)), 0, int(sx(self.pos)), h)


# ============================================================ 백그라운드 작업
class Worker(QThread):
    done = Signal(object, str)
    msg = Signal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn(self.msg.emit), "")
        except Exception as ex:  # noqa: BLE001
            self.done.emit(None, str(ex))



# ============================================================ 스톱모션 (사진 -> 영상)
def load_scaled(path, w, h):
    r = QImageReader(path)
    r.setAutoTransform(True)
    sz = r.size()
    if sz.isValid():
        sz.scale(w, h, Qt.KeepAspectRatio)
        r.setScaledSize(sz)
    return QPixmap.fromImage(r.read())


class StopMotionDialog(QDialog):
    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.setWindowTitle("사진으로 스톱모션 영상 만들기")
        self.resize(900, 620)
        self.cache = {}
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.next_frame)

        self.lst = QListWidget()
        self.lst.setIconSize(QSize(72, 72))
        self.lst.setDragDropMode(QAbstractItemView.InternalMove)
        self.lst.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.lst.currentRowChanged.connect(self.show_row)
        self.lst.model().rowsMoved.connect(self.update_info)

        def btn(text, fn):
            b = QPushButton(text)
            b.clicked.connect(fn)
            return b
        row1 = QHBoxLayout()
        row1.addWidget(btn("사진 추가...", self.add_files))
        row1.addWidget(btn("폴더째 추가...", self.add_folder))
        row2 = QHBoxLayout()
        row2.addWidget(btn("선택 삭제", self.remove_sel))
        row2.addWidget(btn("이름순 정렬", self.sort_names))
        row2.addWidget(btn("순서 뒤집기", self.reverse))
        row2.addWidget(btn("비우기", self.lst_clear))
        left = QVBoxLayout()
        left.addWidget(QLabel("<b>사진 목록</b> (끌어서 순서 변경)"))
        left.addWidget(self.lst, 1)
        left.addLayout(row1)
        left.addLayout(row2)

        self.preview = QLabel("사진을 추가하세요")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(480, 300)
        self.preview.setStyleSheet("background:#111; color:#888;")
        self.b_play = btn("▶ 미리보기 재생", self.toggle_play)

        self.sp_fps = QDoubleSpinBox()
        self.sp_fps.setRange(1, 60)
        self.sp_fps.setValue(12)
        self.sp_fps.setSuffix(" 장/초")
        self.sp_fps.valueChanged.connect(self.on_fps)
        self.cb_res = QComboBox()
        for k, v in engine.RESOLUTIONS.items():
            self.cb_res.addItem(k, v)
        self.cb_q = QComboBox()
        for k, v in engine.QUALITY.items():
            self.cb_q.addItem(k, v)
        self.cb_q.setCurrentIndex(1)
        self.lbl_info = QLabel("")
        self.lbl_info.setStyleSheet("color:#6aa0ff;")
        go = QPushButton("🎬 영상 만들기")
        go.setStyleSheet("font-weight:bold; padding:8px;")
        go.clicked.connect(self.make)

        g = QGroupBox("영상 설정")
        gl = QVBoxLayout(g)
        for label, wdg in (("속도 (1초에 보여줄 사진 수)", self.sp_fps),
                           ("영상 크기", self.cb_res), ("화질", self.cb_q)):
            gl.addWidget(QLabel(label))
            gl.addWidget(wdg)
        gl.addWidget(self.lbl_info)
        note = QLabel("※ 사진→영상 변환은 새로 인코딩하는 작업이라\n   '무손실 자르기'와 달리 화질 설정이 있습니다.")
        note.setStyleSheet("color:#888;")
        right = QVBoxLayout()
        right.addWidget(self.preview, 1)
        right.addWidget(self.b_play)
        right.addWidget(g)
        right.addWidget(note)
        right.addWidget(go)

        root = QHBoxLayout(self)
        root.addLayout(left, 1)
        root.addLayout(right, 1)

    # ---- 목록
    def paths(self):
        return [self.lst.item(i).data(Qt.UserRole) for i in range(self.lst.count())]

    def add_paths(self, paths):
        for p in paths:
            it = QListWidgetItem(QIcon(load_scaled(p, 72, 72)), os.path.basename(p))
            it.setData(Qt.UserRole, p)
            self.lst.addItem(it)
        self.update_info()
        if self.lst.currentRow() < 0 and self.lst.count():
            self.lst.setCurrentRow(0)

    def add_files(self):
        fs, _ = QFileDialog.getOpenFileNames(self, "사진 선택", "",
                                             "사진 (*.jpg *.jpeg *.png *.bmp *.webp *.tif *.tiff)")
        self.add_paths(sorted(fs, key=engine.natural_key))

    def add_folder(self):
        d = QFileDialog.getExistingDirectory(self, "사진이 들어있는 폴더")
        if d:
            self.add_paths(engine.list_images(d))

    def remove_sel(self):
        for it in self.lst.selectedItems():
            self.lst.takeItem(self.lst.row(it))
        self.update_info()

    def lst_clear(self):
        self.timer.stop()
        self.lst.clear()
        self.update_info()

    def sort_names(self):
        ps = sorted(self.paths(), key=lambda p: engine.natural_key(os.path.basename(p)))
        self.lst.clear()
        self.add_paths(ps)

    def reverse(self):
        ps = self.paths()[::-1]
        self.lst.clear()
        self.add_paths(ps)

    def update_info(self, *_):
        n = self.lst.count()
        fps = self.sp_fps.value()
        self.lbl_info.setText(f"사진 {n}장 → 영상 길이 약 {n / fps:.1f}초" if n else "")

    def on_fps(self):
        self.update_info()
        if self.timer.isActive():
            self.timer.setInterval(int(1000 / self.sp_fps.value()))

    # ---- 미리보기
    def show_row(self, row):
        if row < 0 or row >= self.lst.count():
            return
        p = self.lst.item(row).data(Qt.UserRole)
        if p not in self.cache:
            if len(self.cache) > 60:
                self.cache.clear()
            self.cache[p] = load_scaled(p, 640, 400)
        self.preview.setPixmap(self.cache[p].scaled(self.preview.size(), Qt.KeepAspectRatio,
                                                    Qt.SmoothTransformation))

    def toggle_play(self):
        if self.timer.isActive():
            self.timer.stop()
            self.b_play.setText("▶ 미리보기 재생")
        elif self.lst.count():
            self.timer.start(int(1000 / self.sp_fps.value()))
            self.b_play.setText("⏸ 정지")

    def next_frame(self):
        r = (self.lst.currentRow() + 1) % max(1, self.lst.count())
        self.lst.setCurrentRow(r)

    # ---- 만들기
    def make(self):
        imgs = self.paths()
        if not imgs:
            return QMessageBox.information(self, "알림", "사진을 먼저 추가하세요.")
        self.timer.stop()
        self.b_play.setText("▶ 미리보기 재생")
        base = os.path.splitext(imgs[0])[0]
        out, _ = QFileDialog.getSaveFileName(self, "영상 저장", os.path.dirname(imgs[0]) + "/스톱모션.mp4",
                                             "MP4 (*.mp4)")
        if not out:
            return
        if not out.lower().endswith(".mp4"):
            out += ".mp4"
        fps, res, crf = self.sp_fps.value(), self.cb_res.currentData(), self.cb_q.currentData()

        def done(r, err):
            if err:
                return QMessageBox.critical(self, "실패", err)
            a = QMessageBox.question(self, "완료", f"영상 저장 완료\n{r}\n({human(os.path.getsize(r))})\n\n"
                                     "편집기에서 열어볼까요? (자르기/합치기 가능)")
            if a == QMessageBox.Yes:
                self.accept()
                self.main.open_file(r)
        self.main.run_bg(lambda log: engine.stopmotion(imgs, out, fps, res, crf, log), done)

    def closeEvent(self, e):
        self.timer.stop()
        super().closeEvent(e)


# ============================================================ 메인 창
class Main(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("무손실 동영상 편집기")
        self.resize(1200, 720)
        self.setAcceptDrops(True)

        self.path = None
        self.dur = 0.0
        self.fps = 30.0
        self.keys = []
        self.in_s = 0.0
        self.out_s = 0.0
        self.play_until = None
        self.info_cache = {}
        self._jobs = []

        # ---- 플레이어
        self.video = QVideoWidget()
        self.video.setMinimumSize(480, 270)
        self.player = QMediaPlayer()
        self.audio = QAudioOutput()
        self.player.setAudioOutput(self.audio)
        self.player.setVideoOutput(self.video)
        self.audio.setVolume(0.8)
        self.player.positionChanged.connect(self.on_position)
        self.player.errorOccurred.connect(
            lambda _e, s: self.statusBar().showMessage(f"미리보기 오류: {s} (편집/내보내기는 가능)", 8000))

        self.timeline = Timeline()
        self.timeline.seek.connect(self.seek)

        # ---- 재생 컨트롤
        def btn(text, tip, fn):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            return b
        self.b_play = btn("▶ 재생", "재생/일시정지 (Space)", self.toggle_play)
        transport = QHBoxLayout()
        transport.addWidget(btn("⏮", "이전 키프레임 (↑)", lambda: self.jump_key(-1)))
        transport.addWidget(btn("◀", "1프레임 뒤로 (←)", lambda: self.step(-1)))
        transport.addWidget(self.b_play)
        transport.addWidget(btn("▶", "1프레임 앞으로 (→)", lambda: self.step(1)))
        transport.addWidget(btn("⏭", "다음 키프레임 (↓)", lambda: self.jump_key(1)))
        self.lbl_time = QLabel("00:00:00.000 / 00:00:00.000")
        self.lbl_time.setStyleSheet("font-family: Consolas, monospace; font-size: 14px;")
        transport.addWidget(self.lbl_time)
        transport.addStretch()
        transport.addWidget(QLabel("배속"))
        self.cb_speed = QComboBox()
        for s in ("0.25", "0.5", "1.0", "1.5", "2.0", "4.0"):
            self.cb_speed.addItem(f"{s}x", float(s))
        self.cb_speed.setCurrentIndex(2)
        self.cb_speed.currentIndexChanged.connect(
            lambda: self.player.setPlaybackRate(self.cb_speed.currentData()))
        transport.addWidget(self.cb_speed)
        transport.addWidget(QLabel("음량"))
        self.sl_vol = QSlider(Qt.Horizontal)
        self.sl_vol.setRange(0, 100)
        self.sl_vol.setValue(80)
        self.sl_vol.setFixedWidth(90)
        self.sl_vol.valueChanged.connect(lambda v: self.audio.setVolume(v / 100))
        transport.addWidget(self.sl_vol)

        # ---- 구간 지정 컨트롤
        mark = QHBoxLayout()
        mark.addWidget(btn("[ 시작점 (I)", "현재 위치를 시작점으로", self.set_in))
        mark.addWidget(btn("끝점 ] (O)", "현재 위치를 끝점으로", self.set_out))
        mark.addWidget(btn("＋ 구간 추가 (Enter)", "선택 구간을 오른쪽 목록에 추가", self.add_segment))
        mark.addWidget(btn("＋ 전체 추가", "파일 전체를 목록에 추가", self.add_whole))
        self.chk_snap = QCheckBox("시작점을 키프레임에 맞춤")
        self.chk_snap.setChecked(True)
        self.chk_snap.setToolTip("무손실 자르기는 키프레임에서만 시작할 수 있어 실제 결과와 일치시킵니다")
        mark.addWidget(self.chk_snap)
        mark.addStretch()
        mark.addWidget(btn("📷 스냅샷", "현재 화면을 PNG로 저장", self.do_snapshot))
        self.lbl_sel = QLabel("")
        self.lbl_sel.setStyleSheet("color:#6aa0ff;")

        left = QVBoxLayout()
        left.addWidget(self.video, 1)
        left.addWidget(self.timeline)
        left.addLayout(transport)
        left.addLayout(mark)
        left.addWidget(self.lbl_sel)
        lw = QWidget()
        lw.setLayout(left)

        # ---- 오른쪽: 구간 목록 / 내보내기
        self.lst = QListWidget()
        self.lst.setDragDropMode(QAbstractItemView.InternalMove)
        self.lst.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.lst.model().rowsMoved.connect(self.refresh_summary)
        self.lst.itemDoubleClicked.connect(self.preview_segment)
        row = QHBoxLayout()
        row.addWidget(btn("선택 삭제 (Del)", "", self.remove_selected))
        row.addWidget(btn("모두 비우기", "", self.clear_all))
        self.lbl_total = QLabel("구간 0개")
        self.rb_merge = QRadioButton("하나로 합쳐서 저장")
        self.rb_sep = QRadioButton("구간마다 따로 저장")
        self.rb_merge.setChecked(True)
        exp = QPushButton("💾 내보내기 (무손실)")
        exp.setStyleSheet("font-weight:bold; padding:8px;")
        exp.clicked.connect(self.do_export)

        hint = QLabel("• 구간을 끌어서 순서 변경\n• 더블클릭: 해당 구간 미리보기\n"
                      "• 다른 파일도 열어 구간을 추가하면 합쳐짐")
        hint.setStyleSheet("color:#888;")
        rv = QVBoxLayout()
        rv.addWidget(QLabel("<b>편집 목록 (이 순서대로 이어집니다)</b>"))
        rv.addWidget(self.lst, 1)
        rv.addLayout(row)
        rv.addWidget(self.lbl_total)
        g = QGroupBox("내보내기")
        gl = QVBoxLayout(g)
        gl.addWidget(self.rb_merge)
        gl.addWidget(self.rb_sep)
        gl.addWidget(exp)
        rv.addWidget(g)
        rv.addWidget(hint)
        rw = QWidget()
        rw.setLayout(rv)
        rw.setFixedWidth(340)

        root = QHBoxLayout()
        root.addWidget(lw, 1)
        root.addWidget(rw)
        c = QWidget()
        c.setLayout(root)
        self.setCentralWidget(c)

        self.build_menu()
        self.build_shortcuts()
        self.statusBar().showMessage("영상을 열거나 창으로 끌어다 놓으세요.")

    # ------------------------------------------------------- 메뉴/단축키
    def build_menu(self):
        mb = self.menuBar()
        f = mb.addMenu("파일")
        f.addAction("영상 열기...", self.open_dialog, QKeySequence.Open)
        f.addAction("여러 영상 한꺼번에 전체 추가...", self.add_many)
        f.addSeparator()
        f.addAction("종료", self.close)
        t = mb.addMenu("도구")
        t.addAction("오디오 제거해서 저장... (무손실)", self.tool_mute)
        t.addAction("오디오만 추출... (무손실)", self.tool_extract_audio)
        t.addAction("회전 저장 90/180/270°... (무손실)", self.tool_rotate)
        t.addAction("파일 정보 보기", self.tool_info)
        t.addSeparator()
        t.addAction("🎞 사진으로 스톱모션 영상 만들기...", self.tool_stopmotion)

    def build_shortcuts(self):
        def sc(key, fn):
            s = QShortcut(QKeySequence(key), self)
            s.setContext(Qt.ApplicationShortcut)
            s.activated.connect(fn)
        sc("Space", self.toggle_play)
        sc("I", self.set_in)
        sc("O", self.set_out)
        sc("Return", self.add_segment)
        sc("Enter", self.add_segment)
        sc("Left", lambda: self.step(-1))
        sc("Right", lambda: self.step(1))
        sc("Shift+Left", lambda: self.seek(self.cur() - 5))
        sc("Shift+Right", lambda: self.seek(self.cur() + 5))
        sc("Up", lambda: self.jump_key(-1))
        sc("Down", lambda: self.jump_key(1))
        sc("Delete", self.remove_selected)

    # ------------------------------------------------------- 파일 열기
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        files = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if files:
            self.open_file(files[0])
            for f in files[1:]:
                self.add_whole_file(f)

    def open_dialog(self):
        f, _ = QFileDialog.getOpenFileName(self, "영상 열기", "", VIDEO_FILTER)
        if f:
            self.open_file(f)

    def add_many(self):
        fs, _ = QFileDialog.getOpenFileNames(self, "영상 선택 (선택한 순서가 아닌 이름 순)", "", VIDEO_FILTER)
        for f in sorted(fs):
            self.add_whole_file(f)
        if fs and not self.path:
            self.open_file(sorted(fs)[0])

    def info_of(self, path):
        if path not in self.info_cache:
            self.info_cache[path] = engine.media_info(path)
        return self.info_cache[path]

    def open_file(self, path):
        try:
            info = self.info_of(path)
        except Exception as ex:  # noqa: BLE001
            return QMessageBox.critical(self, "열기 실패", str(ex))
        self.path = path
        self.dur = info["duration"]
        self.fps = info["fps"]
        self.keys = []
        self.in_s, self.out_s = 0.0, self.dur
        self.timeline.dur = self.dur
        self.timeline.keys = []
        self.play_until = None
        self.player.setSource(QUrl.fromLocalFile(path))
        self.player.pause()
        self.setWindowTitle(f"무손실 동영상 편집기 - {os.path.basename(path)}")
        self.statusBar().showMessage("키프레임 분석 중...")
        self.run_bg(lambda log: engine.keyframes(path), self.on_keys, busy=False)
        self.sync_timeline()

    def on_keys(self, keys, err):
        if err:
            return self.statusBar().showMessage("키프레임 분석 실패: " + err, 6000)
        self.keys = keys
        self.timeline.keys = keys
        self.statusBar().showMessage(f"준비 완료 (키프레임 {len(keys)}개)", 4000)
        self.timeline.update()

    # ------------------------------------------------------- 재생/이동
    def cur(self):
        return self.player.position() / 1000.0

    def toggle_play(self):
        if not self.path:
            return
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
            self.b_play.setText("▶ 재생")
        else:
            self.play_until = None
            self.player.play()
            self.b_play.setText("⏸ 일시정지")

    def seek(self, t):
        if not self.path:
            return
        t = max(0.0, min(self.dur, t))
        self.player.setPosition(int(t * 1000))
        self.on_position(int(t * 1000))

    def step(self, n):
        self.player.pause()
        self.b_play.setText("▶ 재생")
        self.seek(self.cur() + n / self.fps)

    def jump_key(self, d):
        if not self.keys:
            return
        t = self.cur()
        if d < 0:
            i = bisect.bisect_left(self.keys, t - 0.01) - 1
        else:
            i = bisect.bisect_right(self.keys, t + 0.01)
        if 0 <= i < len(self.keys):
            self.seek(self.keys[i])

    def on_position(self, ms):
        t = ms / 1000.0
        self.timeline.pos = t
        self.timeline.update()
        self.lbl_time.setText(f"{fmt_time(t)} / {fmt_time(self.dur)}")
        if self.play_until is not None and t >= self.play_until:
            self.player.pause()
            self.play_until = None
            self.b_play.setText("▶ 재생")

    # ------------------------------------------------------- 구간 지정
    def snap_start(self, t):
        if self.chk_snap.isChecked() and self.keys:
            i = bisect.bisect_right(self.keys, t + 1e-3) - 1
            return self.keys[max(0, i)]
        return t

    def set_in(self):
        if not self.path:
            return
        self.in_s = self.snap_start(self.cur())
        if self.in_s >= self.out_s:
            self.out_s = self.dur
        self.sync_timeline()

    def set_out(self):
        if not self.path:
            return
        self.out_s = max(self.cur(), self.in_s + 0.05)
        self.sync_timeline()

    def sync_timeline(self):
        self.timeline.in_s, self.timeline.out_s = self.in_s, self.out_s
        self.timeline.segs = [(d["start"], d["end"]) for d in self.items_data()
                              if d["src"] == self.path]
        self.timeline.update()
        self.lbl_sel.setText(f"선택: {fmt_time(self.in_s)} ~ {fmt_time(self.out_s)}"
                             f"   (길이 {fmt_time(self.out_s - self.in_s)})")

    # ------------------------------------------------------- 편집 목록
    def items_data(self):
        return [self.lst.item(i).data(Qt.UserRole) for i in range(self.lst.count())]

    def add_item(self, src, a, b):
        info = self.info_of(src)
        d = {"src": src, "start": a, "end": b}
        it = QListWidgetItem(f"{os.path.basename(src)}\n   {fmt_time(a)} ~ {fmt_time(b)}  ({fmt_time(b - a)})")
        it.setData(Qt.UserRole, d)
        it.setToolTip(src)
        self.lst.addItem(it)
        self.refresh_summary()

    def add_segment(self):
        if not self.path:
            return
        if self.out_s - self.in_s < 0.05:
            return self.statusBar().showMessage("구간이 너무 짧습니다.", 3000)
        self.add_item(self.path, self.in_s, self.out_s)
        self.in_s, self.out_s = self.out_s, self.dur   # 이어서 다음 구간 지정 편하게
        if self.in_s >= self.dur - 0.05:
            self.in_s = 0.0
        self.sync_timeline()

    def add_whole(self):
        if self.path:
            self.add_item(self.path, 0.0, self.dur)
            self.sync_timeline()

    def add_whole_file(self, f):
        try:
            self.add_item(f, 0.0, self.info_of(f)["duration"])
        except Exception as ex:  # noqa: BLE001
            QMessageBox.warning(self, "추가 실패", f"{os.path.basename(f)}\n{ex}")

    def remove_selected(self):
        for it in self.lst.selectedItems():
            self.lst.takeItem(self.lst.row(it))
        self.refresh_summary()

    def clear_all(self):
        self.lst.clear()
        self.refresh_summary()

    def refresh_summary(self, *_):
        data = self.items_data()
        total = sum(d["end"] - d["start"] for d in data)
        est = 0.0
        for d in data:
            i = self.info_of(d["src"])
            if i["duration"] > 0:
                est += i["size"] * (d["end"] - d["start"]) / i["duration"]
        self.lbl_total.setText(f"구간 {len(data)}개 · 총 {fmt_time(total)} · 예상 용량 약 {human(est)}")
        if self.path:
            self.sync_timeline()

    def preview_segment(self, it):
        d = it.data(Qt.UserRole)
        if d["src"] != self.path:
            self.open_file(d["src"])
        self.seek(d["start"])
        self.play_until = d["end"]
        self.player.play()
        self.b_play.setText("⏸ 일시정지")

    # ------------------------------------------------------- 백그라운드 실행
    def run_bg(self, fn, on_done, title="처리 중...", busy=True):
        dlg = None
        if busy:
            dlg = QProgressDialog(title, None, 0, 0, self)
            dlg.setWindowTitle("잠시만요")
            dlg.setWindowModality(Qt.WindowModal)
            dlg.setMinimumDuration(0)
            dlg.show()
        w = Worker(fn)
        if dlg:
            w.msg.connect(dlg.setLabelText)

        def fin(res, err):
            if dlg:
                dlg.close()
            self._jobs.remove(w)
            on_done(res, err)
        w.done.connect(fin)
        self._jobs.append(w)
        w.start()

    def after(self, ok_text):
        def cb(res, err):
            if err:
                QMessageBox.critical(self, "실패", err)
            else:
                QMessageBox.information(self, "완료", ok_text(res))
        return cb

    # ------------------------------------------------------- 내보내기
    def do_export(self):
        data = self.items_data()
        if not data:
            return QMessageBox.information(self, "알림", "먼저 구간을 추가하세요.\n"
                                           "(I/O 로 구간 지정 후 Enter, 또는 '전체 추가')")
        segs = [(d["src"], d["start"], d["end"]) for d in data]
        est = sum(self.info_of(s)["size"] * (b - a) / self.info_of(s)["duration"] for s, a, b in segs)
        if self.rb_merge.isChecked():
            first = segs[0][0]
            base, ext = os.path.splitext(first)
            out, _ = QFileDialog.getSaveFileName(self, "저장", base + "_편집" + ext,
                                                 f"동영상 (*{ext})")
            if not out:
                return
            if not os.path.splitext(out)[1]:
                out += ext

            def ok(res):
                r = os.path.getsize(res)
                return (f"저장 완료\n{res}\n\n예상 용량: {human(est)}\n실제 용량: {human(r)}\n"
                        "(재인코딩 없이 복사했으므로 화질 손실 없음)")
            self.run_bg(lambda log: engine.export_merged(segs, out, log), self.after(ok))
        else:
            folder = QFileDialog.getExistingDirectory(self, "저장할 폴더 선택")
            if not folder:
                return
            self.run_bg(lambda log: engine.export_separate(segs, folder, log),
                        self.after(lambda r: f"{len(r)}개 파일 저장 완료\n{folder}"))

    # ------------------------------------------------------- 도구
    def need_file(self):
        if not self.path:
            QMessageBox.information(self, "알림", "먼저 영상을 여세요.")
            return False
        return True

    def tool_mute(self):
        if not self.need_file():
            return
        base, ext = os.path.splitext(self.path)
        out, _ = QFileDialog.getSaveFileName(self, "저장", base + "_무음" + ext)
        if out:
            src = self.path
            self.run_bg(lambda log: engine.remove_audio(src, out),
                        self.after(lambda r: f"저장 완료\n{r}"))

    def tool_extract_audio(self):
        if not self.need_file():
            return
        try:
            ext = engine.audio_ext(self.path)
        except Exception as ex:  # noqa: BLE001
            return QMessageBox.warning(self, "알림", str(ex))
        base = os.path.splitext(self.path)[0]
        out, _ = QFileDialog.getSaveFileName(self, "저장", f"{base}.{ext}")
        if out:
            src = self.path
            self.run_bg(lambda log: engine.extract_audio(src, out),
                        self.after(lambda r: f"저장 완료\n{r}"))

    def tool_rotate(self):
        if not self.need_file():
            return
        deg, ok = QInputDialog.getItem(self, "회전", "시계 방향 회전 각도 (재생 시 회전 정보만 변경):",
                                       ["90", "180", "270"], 0, False)
        if not ok:
            return
        base, ext = os.path.splitext(self.path)
        out, _ = QFileDialog.getSaveFileName(self, "저장", f"{base}_회전{deg}{ext}")
        if out:
            src = self.path
            self.run_bg(lambda log: engine.rotate(src, out, int(deg)),
                        self.after(lambda r: f"저장 완료\n{r}\n(mp4/mov 에서 가장 잘 동작합니다)"))

    def tool_stopmotion(self):
        self._sm = StopMotionDialog(self)
        self._sm.show()

    def tool_info(self):
        if self.need_file():
            QMessageBox.information(self, "파일 정보", engine.summary(self.path))

    def do_snapshot(self):
        if not self.need_file():
            return
        t = self.cur()
        base = os.path.splitext(self.path)[0]
        out, _ = QFileDialog.getSaveFileName(self, "스냅샷 저장", f"{base}_{t:.2f}s.png", "PNG (*.png)")
        if out:
            src = self.path
            self.run_bg(lambda log: engine.snapshot(src, t, out),
                        self.after(lambda r: f"저장 완료\n{r}"), busy=False)


def main():
    app = QApplication(sys.argv)
    w = Main()
    w.show()
    if len(sys.argv) > 1 and os.path.isfile(sys.argv[1]):
        w.open_file(sys.argv[1])
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
