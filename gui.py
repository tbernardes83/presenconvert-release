"""Interface desktop do PresenConvert (Linux)."""
import codecs
import fcntl
from datetime import datetime
import os
from pathlib import Path
import re
import shutil
import subprocess
import signal
import sys
import time
from app_support import VERSION, diagnostics, append_history, read_history, clear_history, log_inventory, clear_logs
from parallel_tasks import available_profiles, resource_snapshot

from PySide6.QtCore import QProcess, QProcessEnvironment, QSettings, QTimer, QUrl, Qt
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QGroupBox,
    QLabel, QPushButton, QListWidget, QFileDialog, QCheckBox, QProgressBar,
    QPlainTextEdit, QMessageBox, QLineEdit, QAbstractItemView,
    QDialog, QTableWidget, QTableWidgetItem, QHeaderView, QComboBox, QDialogButtonBox, QFrame,
)

ROOT = Path(__file__).resolve().parent


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"PresenConvert {VERSION}")
        self.setWindowIcon(QIcon(str(ROOT / "presenconvert.svg")))
        self.resize(960, 820)
        self.setMinimumSize(720, 600)
        self.setAcceptDrops(True)
        self.settings = QSettings("PreziConverter", "Desktop")
        preference = os.environ.get("PREZI_WORKERS", self.settings.value("performance_workers", "auto", type=str))
        profiles = available_profiles(bool(getattr(sys, "frozen", False)))
        # Migrate an older four-worker preference to the validated portable ceiling.
        self.performance_workers = ("2" if preference == "4" and "4" not in profiles
                                    else preference if preference in profiles else "auto")
        self.logdir = Path.home() / ".local" / "state" / "prezi-converter" / "logs"
        self.history_path = self.logdir.parent / "history.jsonl"
        self.files = []
        self.active = False
        self.cancelled = False
        self.last_output = None
        self.logfile = None
        self.current_result = None
        self.generation = 0
        self.process = QProcess(self)
        self.process.setWorkingDirectory(str(ROOT))
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self.read_output)
        self.process.finished.connect(self.finish_job)
        self.process.errorOccurred.connect(self.process_error)
        self.build()

    def build(self):
        layout = QVBoxLayout(self)
        heading = QLabel("PresenConvert")
        heading.setStyleSheet("font-size: 26px; font-weight: 600;")
        layout.addWidget(heading)
        layout.addWidget(QLabel("Conversão local de apresentações portáteis • HTML5, PDF e mídias"))
        sources = QGroupBox("1. Apresentações de origem")
        sl = QVBoxLayout(sources)
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        sl.addWidget(self.list)
        sl.addWidget(QLabel("Arraste arquivos EXE para esta janela ou adicione-os abaixo."))
        row = QHBoxLayout()
        self.add = QPushButton("Adicionar arquivos…")
        self.remove = QPushButton("Remover")
        self.clear = QPushButton("Limpar")
        self.add.clicked.connect(self.pick_files)
        self.remove.clicked.connect(self.remove_files)
        self.clear.clicked.connect(self.clear_files)
        for widget in (self.add, self.remove, self.clear):
            row.addWidget(widget)
        sl.addLayout(row)
        layout.addWidget(sources, 1)

        options = QGroupBox("2. Formatos de saída")
        ol = QGridLayout(options)
        self.formats = {}
        for i, (key, label) in enumerate((
            ("html", "HTML5 interativo"), ("pdf", "Documento PDF"),
            ("video", "Vídeos originais"), ("audio", "Áudios originais + MP3 dos vídeos"),
            ("json", "Relatório técnico JSON"),
        )):
            box = QCheckBox(label)
            box.setChecked(self.settings.value("format_" + key, True, type=bool))
            self.formats[key] = box
            ol.addWidget(box, i // 2, i % 2)
        self.select_all_formats = QPushButton("Selecionar todos os formatos")
        self.select_all_formats.setToolTip("Marca os cinco formatos; não altera capa, revisão estrita ou ZIP adicional.")
        self.select_all_formats.clicked.connect(self.mark_all_formats)
        ol.addWidget(self.select_all_formats, 2, 1)
        self.formats["audio"].setToolTip("FFmpeg gera MP3 da primeira faixa de cada vídeo; áudios avulsos mantêm o formato original.")
        # Separação visual entre formatos e parâmetros complementares.
        self.format_separator = QFrame(options)
        self.format_separator.setFrameShape(QFrame.Shape.HLine)
        self.format_separator.setFrameShadow(QFrame.Shadow.Sunken)
        self.format_separator.setMinimumHeight(8)
        ol.addWidget(self.format_separator, 3, 0, 1, 2)
        self.cover = QCheckBox("Gerar capa automaticamente")
        self.strict = QCheckBox("Revisão estrita")
        self.videozip = QCheckBox("ZIP adicional de vídeos")
        for i, (key, box, default) in enumerate((
            ("cover", self.cover, True), ("strict", self.strict, False),
            ("videozip", self.videozip, False),
        )):
            box.setChecked(self.settings.value(key, default, type=bool))
            ol.addWidget(box, 4 + i // 2, i % 2)
        self.strict.setToolTip("Interrompe em caso de associação geométrica ambígua.")
        layout.addWidget(options)

        dest = QGroupBox("3. Destino")
        dl = QVBoxLayout(dest)
        self.beside = QCheckBox("Salvar ao lado de cada EXE")
        self.beside.setChecked(self.settings.value("beside", True, type=bool))
        dl.addWidget(self.beside)
        row = QHBoxLayout()
        self.dest = QLineEdit(self.settings.value("destination", str(Path.home())))
        self.browse = QPushButton("Selecionar pasta…")
        self.browse.clicked.connect(self.pick_destination)
        self.beside.toggled.connect(self.update_destination)
        row.addWidget(self.dest, 1)
        row.addWidget(self.browse)
        dl.addLayout(row)
        dl.addWidget(QLabel("Uma nova subpasta por apresentação; resultados anteriores são preservados."))
        layout.addWidget(dest)

        self.status = QLabel("Aguardando apresentações.")
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.batch = QProgressBar()
        self.batch.setRange(0, 1)
        self.batch.setFormat("%v / %m apresentações")
        layout.addWidget(self.status)
        layout.addWidget(self.progress)
        layout.addWidget(self.batch)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)
        layout.addWidget(self.log, 2)

        actions = QHBoxLayout()
        self.start = QPushButton("Converter apresentações")
        self.start.setMinimumHeight(40)
        self.cancel = QPushButton("Cancelar")
        self.open_output = QPushButton("Abrir último resultado")
        self.open_logs = QPushButton("Logs")
        self.history_btn = QPushButton("Histórico")
        self.diagnostics_btn = QPushButton("Diagnóstico")
        self.about_btn = QPushButton("Sobre")
        self.performance_btn = QPushButton("Desempenho…")
        self.performance_btn.clicked.connect(self.show_performance)
        self.start.clicked.connect(self.start_batch)
        self.cancel.clicked.connect(self.cancel_batch)
        self.open_output.clicked.connect(lambda: self.open_folder(self.last_output))
        self.open_logs.clicked.connect(self.show_logs)
        for widget in (self.start, self.cancel, self.open_output, self.open_logs):
            actions.addWidget(widget)
        layout.addLayout(actions)
        tools = QHBoxLayout()
        self.history_btn.clicked.connect(self.show_history)
        self.diagnostics_btn.clicked.connect(self.show_diagnostics)
        self.about_btn.clicked.connect(self.show_about)
        for button in (self.history_btn, self.diagnostics_btn, self.performance_btn, self.about_btn):
            tools.addWidget(button)
        tools.addStretch()
        layout.addLayout(tools)
        self.performance_status = QLabel()
        self.performance_status.setWordWrap(True)
        layout.addWidget(self.performance_status)
        self.refresh_performance()
        self.controls = [self.add, self.remove, self.clear, self.start, self.cover,
                         self.strict, self.videozip, self.beside, self.performance_btn, self.select_all_formats, *self.formats.values()]
        self.set_running(False)

    def mark_all_formats(self):
        if self.active:
            return
        for key, box in self.formats.items():
            box.setChecked(True)
            self.settings.setValue("format_" + key, True)
        self.settings.sync()

    def update_destination(self):
        enabled = not self.active and not self.beside.isChecked()
        self.dest.setEnabled(enabled)
        self.browse.setEnabled(enabled)

    def pick_destination(self):
        path = QFileDialog.getExistingDirectory(self, "Pasta de destino", self.dest.text())
        if path:
            self.dest.setText(path)

    def save(self):
        for key, box in self.formats.items():
            self.settings.setValue("format_" + key, box.isChecked())
        for key, box in (("cover", self.cover), ("strict", self.strict),
                         ("videozip", self.videozip), ("beside", self.beside)):
            self.settings.setValue(key, box.isChecked())
        self.settings.setValue("destination", self.dest.text())
        self.settings.setValue("performance_workers", self.performance_workers)
        self.settings.sync()

    def pick_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Selecionar apresentações",
            self.settings.value("directory", str(Path.home())), "Executáveis (*.exe *.EXE)")
        if paths:
            self.settings.setValue("directory", str(Path(paths[0]).parent))
            self.add_files(paths)

    def add_files(self, paths):
        if self.active:
            return
        for item in paths:
            p = Path(item).resolve()
            if p.is_file() and p.suffix.lower() == ".exe" and p not in self.files:
                self.files.append(p)
                self.list.addItem(str(p))
        self.status.setText(f"{len(self.files)} apresentação(ões) selecionada(s).")

    def remove_files(self):
        for i in sorted({self.list.row(x) for x in self.list.selectedItems()}, reverse=True):
            self.list.takeItem(i)
            self.files.pop(i)
        self.status.setText(f"{len(self.files)} apresentação(ões) selecionada(s).")

    def clear_files(self):
        self.files.clear()
        self.list.clear()
        self.status.setText("Aguardando apresentações.")

    def dragEnterEvent(self, event):
        if not self.active and event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        if not self.active:
            self.add_files([x.toLocalFile() for x in event.mimeData().urls() if x.isLocalFile()])
            event.acceptProposedAction()

    def set_running(self, value):
        self.active = value
        for widget in self.controls:
            widget.setEnabled(not value)
        self.cancel.setEnabled(value)
        self.open_output.setEnabled(not value and self.last_output is not None)
        self.update_destination()

    def start_batch(self):
        selected = [k for k, v in self.formats.items() if v.isChecked()]
        if not self.files or not selected:
            QMessageBox.warning(self, "Seleção incompleta", "Selecione ao menos um EXE e um formato.")
            return
        if "audio" in selected and not shutil.which("ffmpeg"):
            QMessageBox.critical(self, "Dependência ausente", "Instale FFmpeg para exportar áudios MP3.")
            return
        if not self.beside.isChecked() and not self.dest.text().strip():
            QMessageBox.warning(self, "Destino", "Informe uma pasta de destino.")
            return
        if "pdf" in selected and not {"html", "video"}.intersection(selected) and not self.videozip.isChecked():
            if QMessageBox.question(self, "PDF estático",
                "O PDF não reproduz vídeos. Continuar sem exportar HTML ou vídeos separados?") != QMessageBox.StandardButton.Yes:
                return
        self.save()
        self.queue = self.files.copy()
        self.selected = selected
        self.index = self.success = self.failed = 0
        self.cancelled = False
        self.last_output = None
        self.log.clear()
        self.batch.setRange(0, len(self.queue))
        self.batch.setValue(0)
        self.set_running(True)
        self.next_job()

    def next_job(self):
        if self.cancelled or self.index >= len(self.queue):
            self.end_batch()
            return
        p = self.queue[self.index]
        self.generation += 1
        self.job_started = time.monotonic()
        self.job_log_path = None
        self.job_done = False
        self.current_result = None
        self.decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self.buffer = ""
        try:
            self.logdir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            self.job_log_path = self.logdir / f"{stamp}_{p.stem[:100]}.log"
            self.logfile = self.job_log_path.open("x", encoding="utf-8")
            fcntl.flock(self.logfile.fileno(), fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as exc:
            if self.logfile:
                self.logfile.close()
                self.logfile=None
            self.append(f"AVISO: log em disco indisponível: {exc}")
        args = [str(ROOT / "desktop_backend.py"), str(p), "--formatos", ",".join(self.selected)]
        if not self.beside.isChecked():
            args += ["--destino", self.dest.text().strip()]
        if not self.cover.isChecked():
            args.append("--sem-capa")
        if self.strict.isChecked():
            args.append("--revisao-estrita")
        if self.videozip.isChecked():
            args.append("--zip-videos")
        self.status.setText(f"Convertendo {self.index + 1}/{len(self.queue)}: {p.name}")
        self.progress.setRange(0, 0)
        self.append(f"\n{'=' * 48}\nConvertendo: {p}")
        env=QProcessEnvironment.systemEnvironment()
        env.insert("PREZI_WORKERS", self.performance_workers)
        self.process.setProcessEnvironment(env)
        self.append(f"Desempenho: perfil {self.performance_workers}; limite reavaliado pelo motor.")
        if getattr(sys, "frozen", False):
            self.process.start(sys.executable, ["--worker", *args[1:]])
        else:
            self.process.start(sys.executable, ["-u", *args])

    def append(self, line):
        self.log.appendPlainText(line)
        if self.logfile:
            try:
                self.logfile.write(line + "\n")
                self.logfile.flush()
            except OSError:
                self.logfile.close()
                self.logfile = None
        match = re.match(r"^\[(\d+)/(\d+)\]", line)
        if match:
            n, total = map(int, match.groups())
            self.progress.setRange(0, total)
            self.progress.setValue(n)
            self.progress.setFormat("%v / %m recursos")
        elif line.startswith("MÍDIA:"):
            self.progress.setRange(0, 0)
            self.status.setText("Exportando mídias…")
        elif line.startswith("RESULTADO:"):
            self.current_result = Path(line.partition(":")[2].strip())

    def read_output(self):
        if not hasattr(self, "decoder"):
            return
        self.buffer += self.decoder.decode(bytes(self.process.readAllStandardOutput()))
        while "\n" in self.buffer:
            line, self.buffer = self.buffer.split("\n", 1)
            self.append(line.rstrip("\r"))

    def finish_job(self, code, status):
        if getattr(self, "job_done", True):
            return
        self.job_done = True
        self.read_output()
        self.buffer += self.decoder.decode(b"", final=True)
        if self.buffer:
            self.append(self.buffer)
            self.buffer = ""
        ok = code == 0 and status == QProcess.ExitStatus.NormalExit and self.current_result is not None and self.current_result.is_dir()
        if ok:
            self.success += 1
            self.last_output = self.current_result
            self.append("SUCESSO.")
        elif self.cancelled:
            self.append("CANCELADO.")
        else:
            self.failed += 1
            self.append(f"FALHA: código de saída {code}.")
        if self.logfile:
            self.logfile.close()
            self.logfile = None
        try:
            append_history(self.history_path, source=self.queue[self.index],
                formats=self.selected + (['videos_zip'] if self.videozip.isChecked() else []),
                result=self.current_result if ok else None,
                status='Sucesso' if ok else ('Cancelado' if self.cancelled else 'Falha'),
                log=self.job_log_path, seconds=time.monotonic()-self.job_started)
        except OSError as exc:
            self.append(f"AVISO: não foi possível gravar o histórico: {exc}")
        self.progress.setRange(0, 100)
        self.progress.setFormat("%p%")
        self.progress.setValue(100 if ok else 0)
        if ok or not self.cancelled:
            self.index += 1
            self.batch.setValue(self.index)
        QTimer.singleShot(0, self.next_job)

    def process_error(self, error):
        self.append("ERRO DE PROCESSO: " + self.process.errorString())
        if error == QProcess.ProcessError.FailedToStart:
            self.finish_job(-1, QProcess.ExitStatus.CrashExit)

    def cancel_batch(self):
        if not self.active or self.cancelled:
            return
        if QMessageBox.question(self, "Cancelar", "Interromper a conversão e o restante do lote?") != QMessageBox.StandardButton.Yes:
            return
        self.cancelled = True
        self.cancel.setEnabled(False)
        self.status.setText("Cancelando…")
        pid = int(self.process.processId())
        if pid:
            try:
                os.killpg(pid, signal.SIGTERM)
            except (OSError, AttributeError):
                self.process.terminate()
            gen = self.generation
            QTimer.singleShot(3000, lambda: self.force_stop(pid, gen))

    def force_stop(self, pid, gen):
        # Não afeta o próximo lote nem um PID que já não seja o nosso.
        if self.generation == gen and self.cancelled and self.process.processId() == pid:
            try:
                os.killpg(pid, signal.SIGKILL)
            except (OSError, AttributeError):
                self.process.kill()

    def end_batch(self):
        result = f"{'Lote cancelado' if self.cancelled else 'Lote concluído'}: {self.success} sucesso(s), {self.failed} falha(s)."
        self.status.setText(result)
        self.append(result)
        self.set_running(False)
        self.refresh_performance()

    def open_local(self, path):
        if getattr(sys, "frozen", False):
            from portable_runtime import host_environment
            try:
                subprocess.Popen(["xdg-open", str(path)], env=host_environment(),
                                 start_new_session=True)
                return True
            except OSError:
                return False
        return QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def open_folder(self, path):
        if path and path.is_dir():
            if not self.open_local(path):
                QMessageBox.warning(self, "Pasta", f"Não foi possível abrir {path}.")

    def show_logs(self):
        dialog=QDialog(self)
        dialog.setWindowTitle("Logs de conversão")
        dialog.resize(740,400)
        layout=QVBoxLayout(dialog)
        summary=QLabel()
        summary.setWordWrap(True)
        layout.addWidget(summary)
        listing=QListWidget()
        layout.addWidget(listing)
        actions=QHBoxLayout()
        open_folder=QPushButton("Abrir pasta de logs")
        open_selected=QPushButton("Abrir log selecionado")
        clear=QPushButton("Excluir todos os logs…")
        close=QPushButton("Fechar")
        for button in (open_folder,open_selected,clear,close):
            actions.addWidget(button)
        layout.addLayout(actions)
        names=[]
        def refresh():
            names.clear()
            listing.clear()
            try:
                rows=log_inventory(self.logdir)
                for name,size in rows:
                    names.append(name)
                    listing.addItem(f"{name}  ({size/1024:.1f} KiB)")
                summary.setText(f"{len(rows)} arquivo(s) de log • {sum(size for _,size in rows)/1024:.1f} KiB. "
                                "A limpeza não altera o histórico nem os arquivos convertidos.")
                clear.setEnabled(bool(rows) and not self.active)
            except OSError as exc:
                summary.setText(f"Não foi possível acessar os logs: {exc}")
                clear.setEnabled(False)
        def folder():
            try:
                self.logdir.mkdir(parents=True,exist_ok=True)
                self.open_folder(self.logdir)
            except OSError as exc:
                QMessageBox.warning(dialog,"Logs",str(exc))
        def selected():
            index=listing.currentRow()
            if 0<=index<len(names):
                path=self.logdir/names[index]
                if not path.is_symlink() and path.is_file():
                    self.open_local(path)
                else:
                    refresh()
        def erase():
            if self.active:
                return
            if QMessageBox.question(dialog,"Excluir logs",
                    "Excluir permanentemente todos os logs de conversão? "
                    "O histórico e os resultados serão preservados.",
                    QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:
                return
            try:
                removed,failed=clear_logs(self.logdir)
                refresh()
                if failed:
                    QMessageBox.warning(dialog,"Logs",f"{removed} log(s) excluído(s). "
                                        f"{len(failed)} não puderam ser excluídos (em uso ou inacessíveis).")
                else:
                    QMessageBox.information(dialog,"Logs",f"{removed} log(s) excluído(s).")
            except OSError as exc:
                QMessageBox.warning(dialog,"Logs",str(exc))
        open_folder.clicked.connect(folder)
        open_selected.clicked.connect(selected)
        clear.clicked.connect(erase)
        close.clicked.connect(dialog.accept)
        refresh()
        dialog.exec()

    def show_history(self):
        try:
            records = read_history(self.history_path)
        except OSError as exc:
            QMessageBox.warning(self, "Histórico", str(exc)); return
        dialog = QDialog(self)
        dialog.setWindowTitle("Histórico local de conversões")
        dialog.resize(950, 450)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Últimas 200 conversões registradas. Os logs antigos continuam disponíveis."))
        table = QTableWidget(len(records), 5)
        table.setHorizontalHeaderLabels(["Data", "Apresentação", "Formatos", "Resultado", "Tempo (s)"])
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for i, record in enumerate(records):
            source = str(record.get('source',''))
            fields = [str(record.get('date','')), Path(source).name,
                      ', '.join(record.get('formats',[])), str(record.get('status','')),
                      str(record.get('seconds',''))]
            for j, value in enumerate(fields):
                item=QTableWidgetItem(value)
                item.setToolTip(source if j==1 else value)
                table.setItem(i,j,item)
        layout.addWidget(table)
        row=QHBoxLayout()
        for label, key in (("Abrir resultado", "result"),("Abrir log", "log")):
            btn=QPushButton(label)
            def open_record(checked=False, key=key):
                index=table.currentRow()
                if index < 0: return
                value=records[index].get(key)
                if value and Path(value).exists():
                    self.open_local(value)
                else: QMessageBox.information(dialog,"Histórico","Arquivo ou pasta não disponível.")
            btn.clicked.connect(open_record);row.addWidget(btn)
        clear=QPushButton("Limpar histórico…")
        clear.setEnabled(not self.active and self.history_path.exists())
        def erase_history():
            if self.active:
                return
            if QMessageBox.question(dialog,"Limpar histórico",
                    "Excluir permanentemente todos os registros do histórico, inclusive os que não estão visíveis? "
                    "Os logs e resultados serão preservados.",
                    QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:
                return
            try:
                clear_history(self.history_path)
                records.clear()
                table.setRowCount(0)
                clear.setEnabled(False)
                QMessageBox.information(dialog,"Histórico","Histórico limpo.")
            except OSError as exc:
                QMessageBox.warning(dialog,"Histórico",str(exc))
        clear.clicked.connect(erase_history);row.addWidget(clear)
        close=QPushButton("Fechar");close.clicked.connect(dialog.accept);row.addWidget(close)
        layout.addLayout(row);dialog.exec()

    def refresh_performance(self):
        snapshot = resource_snapshot(self.performance_workers)
        label = "Automático" if self.performance_workers == "auto" else f"Limite {self.performance_workers}"
        self.performance_status.setText(
            f"Desempenho: {label} • até {snapshot['selected']} trabalhador(es) estimado(s) • Full HD")

    def show_performance(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Configurações de desempenho")
        dialog.resize(500, 320)
        layout = QVBoxLayout(dialog)
        details = QLabel()
        details.setWordWrap(True)
        layout.addWidget(details)
        combo = QComboBox()
        for key, label in (("auto","Automático (recomendado)"),("1","Econômico — 1 trabalhador"),
                           ("2","Equilibrado — até 2 trabalhadores"),("4","Desempenho — até 4 trabalhadores")):
            if key in available_profiles(bool(getattr(sys, "frozen", False))):
                combo.addItem(label, key)
        combo.setCurrentIndex(combo.findData(self.performance_workers))
        layout.addWidget(combo)
        note=QLabel()
        note.setWordWrap(True)
        layout.addWidget(note)
        def refresh():
            snap=resource_snapshot(combo.currentData())
            def gib(value):
                return f"{value/1024**3:.2f} GiB" if value is not None else "não identificada"
            details.setText(f"CPU: {snap['cpu_logical']} processadores lógicos; capacidade disponível: {snap['cpu_available']}\n"
                            f"RAM total: {gib(snap['total_memory'])}\nRAM disponível estimada: {gib(snap['available_memory'])}\n"
                            f"Recomendação automática: até {snap['recommended']} trabalhador(es).")
            note.setText(f"Perfil escolhido: até {snap['selected']} trabalhador(es) nas condições atuais. "
                         "O motor recalcula o limite por fase, conforme memória, CPU e quantidade de tarefas. "
                         "A resolução permanece 1920 × 1080." +
                         (" AppImage: máximo de dois trabalhadores." if snap['frozen'] else ""))
        combo.currentIndexChanged.connect(lambda _index: refresh())
        refresh_btn=QPushButton("Atualizar detecção")
        refresh_btn.clicked.connect(refresh)
        layout.addWidget(refresh_btn)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        refresh()
        if dialog.exec()==QDialog.DialogCode.Accepted:
            self.performance_workers=combo.currentData()
            self.save()
            self.refresh_performance()

    def show_diagnostics(self):
        details = "\n".join(f"{'OK' if ok else 'ATENÇÃO'} — {name}: {value}" for name,value,ok in diagnostics())
        QMessageBox.information(self, "Diagnóstico local", details)

    def show_about(self):
        QMessageBox.about(self, "Sobre o PresenConvert",
            f"PresenConvert {VERSION}\nMotor de associação v0.2.5 (CRC-64/WE)\n"
            "Conversão local de Prezi portátil para HTML5, PDF e mídias.\n"
            "Python • Qt/PySide6 • FFmpeg • CairoSVG • Pillow • ReportLab\n"
            "Concepção, gestão, orquestração e validação: Thiago Bernardes.\n"
            "Implementação, testes e documentação: ChatGPT (OpenAI), sob supervisão humana.\n"
            "Licença do código próprio: MIT. Distribuição ainda em validação.\n"
            "Projeto independente, sem vínculo institucional com a Prezi ou a OpenAI.")

    def closeEvent(self, event):
        if self.active:
            self.cancel_batch()
            event.ignore()
        else:
            self.save()
            event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = Window()
    window.show()
    sys.exit(app.exec())
