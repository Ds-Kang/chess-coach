"""PyInstaller entry point. The logic lives in chess_tutor.desktop; this stays thin."""
import multiprocessing
import sys

from chess_tutor.desktop import main

if __name__ == "__main__":
    # Keeps child processes of the frozen Windows exe from re-running the whole app.
    multiprocessing.freeze_support()
    sys.exit(main())
