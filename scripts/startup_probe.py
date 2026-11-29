"""Accept the report's temporary sheets directory and mark packaged startup phases."""

import os
from time import monotonic_ns


def mark(name: str) -> None:
    print(f"CALCULON_STARTUP {name} {monotonic_ns()}", flush=True)


def accept_directory() -> None:
    directory = os.environ.get("CALCULON_BENCHMARK_SHEETS")
    if directory is None:
        return

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QDialog

    exec_dialog = QDialog.exec

    def run_directory_dialog(dialog: QDialog) -> int:
        if type(dialog).__name__ == "DirectoryDialog":
            dialog.directory.setText(directory)
            QTimer.singleShot(0, dialog.try_directory)
        return exec_dialog(dialog)

    QDialog.exec = run_directory_dialog


_painted = False


def record_answers(editor) -> None:
    global _painted
    if not _painted and editor.result and any(line.text for line in editor.result.lines):
        _painted = True
        mark("painted")


if __name__ == "sitecustomize":
    accept_directory()
