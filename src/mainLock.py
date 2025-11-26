import sys
import threading
import pythoncom
import traceback
import screeninfo
import pyWinhook
import psutil
import subprocess
import random
import os
import time
import tempfile
from datetime import datetime
import ctypes
import wave
import json, base64, hashlib, hmac

from PyQt5.QtWidgets import QApplication, QWidget, QLineEdit, QLabel, QVBoxLayout
from PyQt5.QtCore import Qt, QTimer, pyqtSignal, QObject, QRect
from PyQt5.QtGui import QMovie
from win32api import GetMonitorInfo, MonitorFromPoint

import pyaudio

try:
    from pydub import AudioSegment
    HAVE_PYDUB = True
except Exception:
    HAVE_PYDUB = False

CONFIG_PATH = r"C:\ProgramData\SysLock\config.json"
LOG_FILENAME = "syslock_debug.log"

RESTORE_MARKER = os.path.join(tempfile.gettempdir(), "syslock_restore_done")

def resource_path(relative_path: str) -> str:
    bases = []
    try:
        bases.append(sys._MEIPASS)
    except Exception:
        pass
    bases.append(os.path.dirname(os.path.abspath(sys.argv[0])))
    bases.append(os.path.abspath("."))
    bases.append(r"C:\Lockdown")

    for b in bases:
        p = os.path.join(b, relative_path)
        if os.path.exists(p):
            return p

    return os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), relative_path)


def setup_logging() -> str:
    temp_dir = tempfile.gettempdir()
    log_path = os.path.join(temp_dir, LOG_FILENAME)
    try:
        with open(log_path, "a") as f:
            f.write(f"--- Lockdown started: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} ---\n")
    except Exception:
        pass
    return log_path

LOG_FILE_PATH = setup_logging()

def log_exception(exctype, value, tb):
    try:
        with open(LOG_FILE_PATH, "a") as f:
            f.write("CRITICAL EXCEPTION:\n")
            traceback.print_exception(exctype, value, tb, file=f)
    except Exception:
        pass
sys.excepthook = log_exception

def get_primary_monitor():
    primary = GetMonitorInfo(MonitorFromPoint((0, 0)))['Monitor']
    for m in screeninfo.get_monitors():
        if m.x == primary[0] and m.y == primary[1]:
            return m
    return screeninfo.get_monitors()[0]

def run_restore_exe():
    candidates = [
        resource_path("restoreSyslock.exe"),
        os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "restoreSyslock.exe"),
    ]
    for path in candidates:
        if os.path.exists(path):
            try:
                ctypes.windll.shell32.ShellExecuteW(None, "runas", path, None, None, 1)
                return True
            except Exception as e:
                try:
                    with open(LOG_FILE_PATH, "a") as f:
                        f.write(f"Failed to run restoreSyslock.exe: {e}\n")
                except Exception:
                    pass
                return False
    try:
        with open(LOG_FILE_PATH, "a") as f:
            f.write("restoreSyslock.exe not found.\n")
    except Exception:
        pass
    return False

def wait_for_restore_marker(timeout_sec=20) -> bool:
    try:
        if os.path.exists(RESTORE_MARKER):
            os.remove(RESTORE_MARKER)
    except Exception:
        pass

    start = time.time()
    while time.time() - start < timeout_sec:
        if os.path.exists(RESTORE_MARKER):
            return True
        time.sleep(0.2)
    return False

def restart_explorer_user_ctx():
    try:
        subprocess.run(
            ["taskkill", "/f", "/im", "explorer.exe"],
            shell=True, check=False,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
    except Exception:
        pass
    time.sleep(0.3)
    try:
        subprocess.Popen(["explorer.exe"], shell=True)
    except Exception:
        pass

def verify_password_scrypt(entered: str) -> bool:
    try:
        with open(CONFIG_PATH, "r") as f:
            cfg = json.load(f)

        if cfg.get("kdf") != "scrypt":
            return False

        salt = base64.b64decode(cfg["salt"])
        expected = base64.b64decode(cfg["hash"])
        p = cfg["params"]
        derived = hashlib.scrypt(
            entered.encode("utf-8"),
            salt=salt,
            n=int(p["n"]), r=int(p["r"]), p=int(p["p"]),
            dklen=len(expected),
        )
        return hmac.compare_digest(derived, expected)
    except Exception as e:
        try:
            with open(LOG_FILE_PATH, "a") as f:
                f.write(f"verify_password_scrypt error: {e}\n")
        except Exception:
            pass
        return False

class KeyboardBlocker(QObject):
    def __init__(self):
        super().__init__()
        self.hm = pyWinhook.HookManager()
        self.hm.KeyDown = self.on_event

    def start(self):
        self.hm.HookKeyboard()
        threading.Thread(target=pythoncom.PumpMessages, daemon=True).start()

    def stop(self):
        try:
            self.hm.UnhookKeyboard()
        except Exception:
            pass

    def on_event(self, event):
        if event.KeyID in (91, 92):  # Win keys
            return False
        if event.Alt and event.KeyID in (115, 9):  # Alt+F4/Tab
            return False
        if event.Control and event.KeyID == 27:  # Ctrl+Esc
            return False
        if event.Control and event.Shift and event.KeyID == 27:  # Ctrl+Shift+Esc
            return False
        return True

class LockScreen(QWidget):
    password_correct = pyqtSignal()

    audio_thread = None
    audio_thread_lock = threading.Lock()
    audio_playing_flag = False

    def __init__(self, monitor, is_main=False):
        super().__init__()
        self.monitor = monitor
        self.is_main = is_main

        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setGeometry(monitor.x, monitor.y, monitor.width, monitor.height)
        self.setStyleSheet("background-color: black;")

        self.gif_file = resource_path("eye.gif")

        self.spawned_rects = []
        self.spawn_interval = 2000
        self.spawn_timer = QTimer()
        self.spawn_timer.timeout.connect(self.spawn_gif)
        self.safe_area = QRect()
        self.input = None
        self.label = None
        self.safe_ready = False

        self.initUI()
        self.showFullScreen()
        QTimer.singleShot(500, self.update_safe_area)

    def initUI(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addStretch()

        if self.is_main:
            self.label = QLabel("Enter Password:", self)
            self.label.setStyleSheet("color: white; font-size: 24px;")
            self.label.setAlignment(Qt.AlignCenter)
            layout.addWidget(self.label)

            self.input = QLineEdit(self)
            self.input.setEchoMode(QLineEdit.Password)
            self.input.setStyleSheet("""
                font-size: 20px;
                padding: 15px;
                background: black;
                color: white;
                border: 1px solid #333;
                outline: none;
            """)
            self.input.returnPressed.connect(self.check_password)
            layout.addWidget(self.input)

        layout.addStretch()

    def update_safe_area(self):
        if self.is_main and self.label and self.input:
            self.label.repaint()
            self.input.repaint()
            self.repaint()
            QApplication.processEvents()

            label_rect = self.label.geometry()
            input_rect = self.input.geometry()

            combined_width = max(label_rect.right(), input_rect.right()) - min(label_rect.left(), input_rect.left())
            combined_height = input_rect.bottom() - label_rect.top()

            center_x = self.monitor.width // 2
            center_y = self.monitor.height // 2
            padding = 50

            self.safe_area = QRect(
                center_x - (combined_width // 2) - padding,
                center_y - (combined_height // 2) - padding,
                combined_width + 2 * padding,
                combined_height + 2 * padding
            )

            self.label.move(center_x - (label_rect.width() // 2), center_y - (combined_height // 2))
            self.input.move(center_x - (input_rect.width() // 2), center_y - (combined_height // 2) + label_rect.height())

            self.safe_ready = True

    def check_password(self):
        if verify_password_scrypt(self.input.text()):
            self.password_correct.emit()
        else:
            self.input.clear()
            self.input.setPlaceholderText("Wrong password")
            self.update_safe_area()
            for screen in QApplication.topLevelWidgets():
                if isinstance(screen, LockScreen):
                    screen.wrong_password()

    def wrong_password(self):
        if not self.spawn_timer.isActive():
            self.spawn_timer.start(self.spawn_interval)
        else:
            self.spawn_interval = max(100, self.spawn_interval - 300)
            self.spawn_timer.setInterval(self.spawn_interval)

        with LockScreen.audio_thread_lock:
            if not LockScreen.audio_playing_flag:
                LockScreen.audio_playing_flag = True
                LockScreen.audio_thread = threading.Thread(target=self.play_audio_loop, daemon=True)
                LockScreen.audio_thread.start()

    def play_audio_loop(self):
        audio_file = resource_path("audio.wav")
        try:
            with open(LOG_FILE_PATH, "a") as f:
                f.write(f"[audio] looking for: {audio_file}\n")
                f.write(f"[audio] exists? {os.path.exists(audio_file)}\n")
        except Exception:
            pass

        if not os.path.exists(audio_file):
            LockScreen.audio_playing_flag = False
            return

        p = None
        stream = None
        try:
            if HAVE_PYDUB:
                from pydub import AudioSegment
                seg = AudioSegment.from_file(audio_file)
                seg = seg.set_frame_rate(44100).set_channels(2).set_sample_width(2)
                raw = seg.raw_data
                sample_width = 2
                channels = 2
                frame_rate = 44100
            else:
                import wave
                wf = wave.open(audio_file, 'rb')
                sample_width = wf.getsampwidth()
                channels = wf.getnchannels()
                frame_rate = wf.getframerate()
                raw = wf.readframes(wf.getnframes())
                wf.close()

            import pyaudio
            p = pyaudio.PyAudio()
            fmt = p.get_format_from_width(sample_width)
            chunk = 4096

            while LockScreen.audio_playing_flag:
                try:
                    try:
                        default_index = p.get_default_output_device_info().get('index', None)
                    except Exception:
                        default_index = None

                    try:
                        stream = p.open(format=fmt, channels=channels, rate=frame_rate,
                                        output=True,
                                        output_device_index=default_index if default_index is not None else None)
                    except Exception:
                        stream = p.open(format=fmt, channels=channels, rate=frame_rate,
                                        output=True)

                    for i in range(0, len(raw), chunk):
                        if not LockScreen.audio_playing_flag:
                            break
                        stream.write(raw[i:i+chunk])

                    stream.stop_stream()
                    stream.close()
                    stream = None
                    time.sleep(0.1)
                except Exception as e:
                    try:
                        with open(LOG_FILE_PATH, "a") as f:
                            f.write(f"[audio] PyAudio stream error, will fallback: {e}\n")
                    except Exception:
                        pass
                    break
            else:
                return

        except Exception as e:
            try:
                with open(LOG_FILE_PATH, "a") as f:
                    f.write(f"[audio] PyAudio path error, will fallback: {e}\n")
            except Exception:
                pass
        finally:
            try:
                if stream:
                    stream.stop_stream()
                    stream.close()
            except Exception:
                pass
            try:
                if p:
                    p.terminate()
            except Exception:
                pass

        try:
            import winsound
            winsound.PlaySound(audio_file, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_LOOP)
            while LockScreen.audio_playing_flag:
                time.sleep(0.2)
        except Exception as e:
            try:
                with open(LOG_FILE_PATH, "a") as f:
                    f.write(f"[audio] winsound fallback failed: {e}\n")
            except Exception:
                pass
        finally:
            try:
                import winsound
                winsound.PlaySound(None, 0)
            except Exception:
                pass
            LockScreen.audio_playing_flag = False



    def spawn_gif(self):
        if self.is_main and not self.safe_ready:
            return

        width = self.width()
        height = self.height()

        movie = QMovie(self.gif_file)
        if not movie.isValid():
            return
        movie.start()
        movie.jumpToFrame(0)
        frame_size = movie.currentImage().size()
        frame_width = frame_size.width()
        frame_height = frame_size.height()

        if width - frame_width <= 0 or height - frame_height <= 0:
            return

        max_attempts = 100
        for _ in range(max_attempts):
            x = random.randint(0, width - frame_width)
            y = random.randint(0, height - frame_height)
            gif_rect = QRect(x, y, frame_width, frame_height)

            if self.is_main and self.safe_area.intersects(gif_rect):
                continue
            if any(gif_rect.intersects(existing) for existing in self.spawned_rects):
                continue

            gif_label = QLabel(self)
            gif_label.setFixedSize(frame_size)
            gif_label.move(x, y)
            gif_label.setStyleSheet("background-color: transparent;")
            gif_label.setMovie(movie)
            movie.start()
            gif_label.show()

            self.spawned_rects.append(gif_rect)
            return

        self.spawn_timer.stop()

    def closeEvent(self, event):
        event.ignore()

class LockdownApp(QObject):
    def __init__(self):
        super().__init__()
        self.app = QApplication(sys.argv)
        self.screens = []
        self.keyboard_blocker = KeyboardBlocker()
        self.timer = QTimer()
        self.timer.timeout.connect(self.refresh_monitors)
        self.timer.start(1000)
        self.active_monitors = {}
        self.keyboard_blocker.start()

    def refresh_monitors(self):
        current_monitors = {(m.x, m.y, m.width, m.height): m for m in screeninfo.get_monitors()}

        for key, mon in current_monitors.items():
            if key not in self.active_monitors:
                is_main = self.is_primary_monitor(mon)
                lock = LockScreen(mon, is_main=is_main)
                lock.password_correct.connect(self.unlock)
                self.active_monitors[key] = lock
                self.screens.append(lock)

        missing = [key for key in self.active_monitors if key not in current_monitors]
        for key in missing:
            lock = self.active_monitors.pop(key)
            if lock:
                lock.close()
                self.screens.remove(lock)

    def is_primary_monitor(self, m):
        primary = GetMonitorInfo(MonitorFromPoint((0, 0)))['Monitor']
        return m.x == primary[0] and m.y == primary[1]

    def unlock(self):
        self.keyboard_blocker.stop()
        LockScreen.audio_playing_flag = False
        for lock in list(self.screens):
            try:
                lock.close()
            except Exception:
                pass
        self.screens.clear()
        self.active_monitors.clear()

        launched = run_restore_exe()

        if launched and wait_for_restore_marker(timeout_sec=20):
            restart_explorer_user_ctx()
        else:
            restart_explorer_user_ctx()

        self.app.quit()

    def run(self):
        self.refresh_monitors()
        sys.exit(self.app.exec_())

if __name__ == "__main__":
    app = LockdownApp()
    app.run()
