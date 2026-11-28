"""Accept the temporary sheets directory during the report's first-launch check."""

import os

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QDialog


def install() -> None:
    exec_dialog = QDialog.exec

    def run_directory_dialog(dialog: QDialog) -> int:
        if type(dialog).__name__ == "DirectoryDialog":
            dialog.directory.setText(os.environ["CALCULON_BENCHMARK_SHEETS"])
            QTimer.singleShot(0, dialog.try_directory)
        return exec_dialog(dialog)

    QDialog.exec = run_directory_dialog


if __name__ == "sitecustomize":
    install()
