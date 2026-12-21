"""Relanzamiento del guardián POSIX desde el código fuente y desde el bundle."""

import os
import sys
from unittest import skipIf
from unittest.mock import patch

from django.test import SimpleTestCase

import kroncode_app
from apps.runtime import posix_group


class GuardCommandTests(SimpleTestCase):
    def test_source_runs_the_script_and_the_bundle_runs_itself(self):
        self.assertEqual(posix_group._command("guard", "/bin/x"),
                         [sys.executable, posix_group._HELPER, "guard", "/bin/x"])
        with patch.object(sys, "frozen", True, create=True):
            self.assertEqual(posix_group._command("exec", "12", "/bin/x"),
                             [sys.executable, "--process-guard", "exec", "12", "/bin/x"])

    def test_the_application_dispatches_before_parsing_its_options(self):
        # El comando custodiado puede llevar opciones que `argparse` interpretaría como propias.
        with patch.object(posix_group, "main", return_value=7) as guard:
            code = kroncode_app.main(["--process-guard", "guard", "/bin/x", "--headless-check"])
        self.assertEqual(code, 7)
        guard.assert_called_once_with(["guard", "/bin/x", "--headless-check"])

    def test_bundle_libraries_are_not_inherited(self):
        bundled = {"LD_LIBRARY_PATH": "/app/_internal", "_PYI_ARCHIVE_FILE": "x", "PATH": "/bin"}
        for extra, expected in (({}, {"PATH": "/bin"}),
                                ({"LD_LIBRARY_PATH_ORIG": "/opt"}, {"PATH": "/bin", "LD_LIBRARY_PATH": "/opt"})):
            with patch.dict(os.environ, {**bundled, **extra}, clear=True):
                posix_group._forget_bundle()
                self.assertEqual(dict(os.environ), expected)

    @skipIf(os.name == "nt", "El guardián sólo se usa en POSIX.")
    def test_guard_runs_through_the_application_entry(self):
        import subprocess

        code = "import sys, kroncode_app; raise SystemExit(kroncode_app.main(sys.argv[1:]))"
        # La entrada queda abierta: cerrarla ordena al guardián detenerse.
        with subprocess.Popen(
            [sys.executable, "-c", code, "--process-guard", "guard", "/bin/sh", "-c", "exit 7"],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, shell=False,
        ) as process:
            self.assertEqual(process.wait(timeout=30), 7)
