"""Ponto de entrada do executável congelado; GUI ou worker no mesmo binário."""
import os
import sys
from portable_runtime import setup_native


def smoke_test():
    import ctypes
    import ctypes.util
    import subprocess
    import shutil
    import tempfile
    from pathlib import Path
    from PIL import Image
    import cairosvg
    from app_support import diagnostics, VERSION
    from gui import Window, QApplication
    from converter import crc64_we
    for name, value, ok in diagnostics():
        print(f'{"OK" if ok else "FALHA"}: {name}: {value}', flush=True)
        if not ok:
            return 1
    assert crc64_we('123456789') == 0x62EC59E3F1A4F00A
    if getattr(sys, 'frozen', False):
        for lib in ('archive', 'cairo'):
            assert Path(ctypes.util.find_library(lib)).is_relative_to(Path(sys._MEIPASS)), f'{lib} não incorporada'
        for exe in ('ffmpeg', 'ffprobe'):
            assert Path(shutil.which(exe)).parent == Path(sys.executable).parent.parent / 'media' / 'bin', f'{exe} não incorporado'
    assert ctypes.CDLL(ctypes.util.find_library('archive')).archive_read_new
    assert cairosvg.svg2png(bytestring=b'<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"><rect width="8" height="8" fill="red"/></svg>').startswith(b'\x89PNG')
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / 'test.mp3'
        subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','sine=frequency=440:duration=0.1','-c:a','libmp3lame',str(target)], check=True, timeout=30)
        subprocess.run(['ffprobe','-v','error',str(target)], check=True, timeout=30)
        assert target.stat().st_size > 0
    from reportlab.pdfgen import canvas
    from io import BytesIO
    b=BytesIO(); c=canvas.Canvas(b); c.drawString(20,20,'Prezi');c.save();assert b.getvalue().startswith(b'%PDF')
    app = QApplication([])
    window = Window(); app.processEvents(); assert window.windowTitle() == f"PresenConvert {VERSION}"
    from parallel_tasks import available_profiles
    assert window.performance_workers in available_profiles(bool(getattr(sys, 'frozen', False)))
    assert window.performance_btn.isEnabled()
    assert window.select_all_formats.isEnabled()
    from PySide6.QtWidgets import QFrame
    separator = window.format_separator
    assert separator.frameShape() == QFrame.Shape.HLine
    options_layout = separator.parentWidget().layout()
    assert options_layout.getItemPosition(options_layout.indexOf(separator)) == (3,0,1,2)
    for option in (window.cover, window.strict, window.videozip):
        assert options_layout.getItemPosition(options_layout.indexOf(option))[0] > 3
    assert window.performance_status.text()
    window.deleteLater(); app.processEvents()
    cmd = [sys.executable, '--worker', '--help'] if getattr(sys,'frozen',False) else [sys.executable, __file__, '--worker', '--help']
    subprocess.run(cmd, check=True, timeout=60, stdout=subprocess.DEVNULL)
    print('SELF-TEST OK', flush=True)
    return 0


def parallel_smoke_test():
    """Exercise the real spawn pool and its failure cleanup in the packaged binary."""
    import multiprocessing as mp
    import tempfile
    from pathlib import Path
    from parallel_tasks import worker_count, render_parallel
    from render_swf import render
    # Minimal uncompressed, one-frame SWF with a white background.
    import struct
    fields = ((16, 5), (0, 16), (2000, 16), (0, 16), (1125, 16))
    bits = ''.join(format(v, f'0{n}b') for v, n in fields)
    bits += '0' * (-len(bits) % 8)
    body = (int(bits, 2).to_bytes(len(bits)//8, 'big')
            + struct.pack('<HH', 24 << 8, 1)
            + struct.pack('<H', (9 << 6) | 3) + b'\xff\xff\xff'
            + struct.pack('<HH', 1 << 6, 0))
    assert worker_count(2) == 2, 'Two workers and sufficient resources required'
    before = {p.pid for p in mp.active_children()}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = root / 'sample.swf'
        source.write_bytes(b'FWS\x08' + struct.pack('<I', len(body)+8) + body)
        serial = root / 'serial.png'
        render(str(source), str(serial))
        jobs = [(str(source), str(root / f'parallel-{i}.png')) for i in range(2)]
        render_parallel(jobs, 2, 32*1024**2)
        assert all(Path(out).read_bytes() == serial.read_bytes() for _, out in jobs)
        assert {p.pid for p in mp.active_children()} == before
        bad = root / 'bad.swf'
        bad.write_bytes(b'bad')
        try:
            render_parallel([(str(bad), str(root / 'bad.png'))], 2, 32*1024**2)
        except ValueError:
            pass
        else:
            raise AssertionError('Invalid SWF accepted')
        assert {p.pid for p in mp.active_children()} == before
        try:
            render_parallel(jobs, 2, 1)
        except ValueError:
            pass
        else:
            raise AssertionError('Output limit ignored')
        assert {p.pid for p in mp.active_children()} == before
    print('PARALLEL SELF-TEST OK', flush=True)
    return 0


def gui_cancel_smoke_test(source):
    """Real GUI buttons and QProcess; private input supplied by the operator."""
    import signal
    import tempfile
    import time
    from pathlib import Path
    from unittest.mock import patch
    from PySide6.QtCore import QSettings, QProcess
    from PySide6.QtWidgets import QMessageBox
    from gui import Window, QApplication
    from app_support import read_history

    source = Path(source).resolve(strict=True)
    if not source.is_file() or source.suffix.lower() != '.exe':
        raise ValueError('Expected a real EXE presentation')

    def group(pid):
        result = {}
        for entry in Path('/proc').iterdir():
            if not entry.name.isdecimal():
                continue
            try:
                fields = (entry / 'stat').read_text().rsplit(')', 1)[1].split()
                if int(fields[2]) == pid:
                    result[int(entry.name)] = (
                        fields[19], (entry / 'cmdline').read_bytes())
            except (OSError, ValueError, IndexError):
                continue
        return result

    with tempfile.TemporaryDirectory(prefix='prezi-gui-cancel-') as tmp:
        root = Path(tmp)
        # QSettings must be isolated before Window reads or writes preferences.
        QSettings.setDefaultFormat(QSettings.Format.IniFormat)
        for scope in (QSettings.Scope.UserScope, QSettings.Scope.SystemScope):
            QSettings.setPath(QSettings.Format.IniFormat, scope, str(root / 'settings'))
        app = QApplication([])
        window = Window()
        window.logdir = root / 'logs'
        window.history_path = root / 'history.jsonl'
        window.performance_workers = '2'
        window.beside.setChecked(False)
        window.select_all_formats.click()
        window.strict.setChecked(False)
        window.videozip.setChecked(False)
        window.add_files([str(source)])
        dest = root / 'cancel'
        dest.mkdir()
        window.dest.setText(str(dest))
        window.show()
        app.processEvents()

        def wait_until(predicate, seconds, label):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                app.processEvents()
                value = predicate()
                if value:
                    return value
                time.sleep(.025)
            raise AssertionError('Timed out: ' + label)

        pid = 0
        try:
            window.start.click()
            assert window.active and window.cancel.isEnabled()
            pid = wait_until(lambda: int(window.process.processId()), 15, 'worker PID')

            def render_workers():
                if not window.active:
                    raise AssertionError('Conversion finished before cancellation trigger')
                members = group(pid)
                workers = [p for p, (_, cmd) in members.items()
                           if p != pid and (b'--multiprocessing-fork' in cmd or b'spawn_main' in cmd)
                           and b'resource_tracker' not in cmd]
                return members if len(workers) >= 2 and 'rasterização SWF com 2 trabalhadores' in window.log.toPlainText() else None

            observed = wait_until(render_workers, 120, 'two rendering workers')
            print(f'GUI cancellation: process group {pid}, {len(observed)} members', flush=True)
            # Only automate confirmation; the actual button and slot remain real.
            with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
                window.cancel.click()
            wait_until(lambda: not window.active, 15, 'GUI cancellation completion')
            wait_until(lambda: not group(pid), 5, 'process group cleanup')
            assert window.cancelled and window.success == 0 and window.failed == 0
            assert window.start.isEnabled() and not window.cancel.isEnabled()
            history = read_history(window.history_path)
            assert len(history) == 1 and history[0]['status'] == 'Cancelado' and history[0]['result'] is None
            assert not list(dest.iterdir()), 'Cancelled conversion left destination entries'
            pid = 0
            recovery = root / 'recovery'
            recovery.mkdir()
            window.dest.setText(str(recovery))
            window.start.click()
            pid = wait_until(lambda: int(window.process.processId()), 15, 'recovery worker PID')
            wait_until(lambda: not window.active, 600, 'recovery conversion')
            wait_until(lambda: not group(pid), 5, 'recovery process group cleanup')
            assert window.success == 1 and window.failed == 0 and not window.cancelled
            assert window.last_output and window.last_output.is_relative_to(recovery)
            history = read_history(window.history_path)
            assert len(history) == 2 and [r['status'] for r in history] == ['Sucesso', 'Cancelado']
            assert window.start.isEnabled() and not window.cancel.isEnabled()
            print('GUI CANCEL SELF-TEST OK', flush=True)
            return 0
        finally:
            if pid and group(pid):
                try:
                    os.killpg(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            if window.process.state() != QProcess.ProcessState.NotRunning:
                window.process.kill()
                window.process.waitForFinished(5000)
            window.deleteLater()
            app.processEvents()


def main():
    setup_native()
    if len(sys.argv) > 1 and sys.argv[1] in ('--worker', '--cli'):
        mode = sys.argv.pop(1)
        # QProcess envia o log em tempo real mesmo sem interpretador -u.
        for stream in (sys.stdout, sys.stderr):
            if stream and hasattr(stream, 'reconfigure'):
                stream.reconfigure(line_buffering=True, write_through=True)
        if mode == '--worker':
            from desktop_backend import main as run
        else:
            from converter import main as run
        from prezi_profile import run_profiled
        return run_profiled(run)
    if len(sys.argv) > 1 and sys.argv[1] == '--self-test-gui-cancel':
        if len(sys.argv) != 3:
            raise SystemExit('Usage: --self-test-gui-cancel presentation.exe')
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        return gui_cancel_smoke_test(sys.argv[2])
    if len(sys.argv) > 1 and sys.argv[1] == '--self-test-parallel':
        return parallel_smoke_test()
    if len(sys.argv) > 1 and sys.argv[1] == '--self-test':
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        return smoke_test()
    if len(sys.argv) > 1 and sys.argv[1] == '--version':
        from app_support import VERSION
        from prezi_profile import BUILD
        print(BUILD); return 0
    from gui import QApplication, Window
    app = QApplication(sys.argv)
    window = Window(); window.show()
    return app.exec()


if __name__ == '__main__':
    import multiprocessing
    multiprocessing.freeze_support()
    sys.exit(main())
