"""Backend unit tests. Run with `cd backend; python -m unittest discover -s tests -t .` (standard-library unittest).

The suite runs under `CHESS_TUTOR_LOCALE=ko`: most assertions and the unsuffixed golden fixtures are Korean, and the
`python -m tests.<golden> --write` scripts must regenerate them in Korean whatever the shell or `.env` says. Tests of
the default locale, of the fallback and of the other packs set or clear the variable inside
`mock.patch.dict(os.environ)`.
"""
import os

SUITE_LOCALE = "ko"
os.environ["CHESS_TUTOR_LOCALE"] = SUITE_LOCALE
