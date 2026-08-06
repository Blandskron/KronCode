import os
import tempfile
from unittest.mock import patch, MagicMock
from django.test import TestCase
from apps.tools.builtins import run_command, run_tests, git_status, git_commit, git_restore

class TestRunCommand(TestCase):
    def setUp(self):
        # Usamos tempfile para tener un path real y seguro
        self.temp_dir = tempfile.gettempdir()
        
    @patch('apps.projects.models.Workspace.objects.get')
    def test_run_command_success(self, mock_get):
        mock_ws = MagicMock()
        mock_ws.root_path = self.temp_dir
        mock_get.return_value = mock_ws
        
        args = {
            'workspace_id': 1,
            'command': 'echo "hola mundo"',
            'timeout': 5
        }
        result = run_command(args)
        self.assertIn("hola mundo", result)
        self.assertIn("Exit code: 0", result)

    @patch('apps.projects.models.Workspace.objects.get')
    def test_run_command_error(self, mock_get):
        mock_ws = MagicMock()
        mock_ws.root_path = self.temp_dir
        mock_get.return_value = mock_ws
        
        args = {
            'workspace_id': 1,
            'command': 'comando_que_no_existe_123',
            'timeout': 5
        }
        result = run_command(args)
        self.assertNotEqual("Exit code: 0", result.split('\n')[0])
        self.assertIn("STDERR", result)

    @patch('apps.projects.models.Workspace.objects.get')
    @patch('subprocess.run')
    def test_run_command_timeout(self, mock_run, mock_get):
        import subprocess
        mock_ws = MagicMock()
        mock_ws.root_path = self.temp_dir
        mock_get.return_value = mock_ws
        
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="sleep", timeout=1)
        
        args = {
            'workspace_id': 1,
            'command': 'sleep 10',
            'timeout': 1
        }
        result = run_command(args)
        self.assertIn("Timeout expirado", result)

    @patch('apps.projects.models.Workspace.objects.get')
    def test_run_tests_fallback(self, mock_get):
        mock_ws = MagicMock()
        mock_ws.root_path = self.temp_dir
        mock_get.return_value = mock_ws
        
import os
import tempfile
from unittest.mock import patch, MagicMock
from django.test import TestCase
from apps.tools.builtins import run_command, run_tests, git_status, git_commit, git_restore

class TestRunCommand(TestCase):
    def setUp(self):
        # Usamos tempfile para tener un path real y seguro
        self.temp_dir = tempfile.gettempdir()
        
    @patch('apps.projects.models.Workspace.objects.get')
    def test_run_command_success(self, mock_get):
        mock_ws = MagicMock()
        mock_ws.root_path = self.temp_dir
        mock_get.return_value = mock_ws
        
        args = {
            'workspace_id': 1,
            'command': 'echo "hola mundo"',
            'timeout': 5
        }
        result = run_command(args)
        self.assertIn("hola mundo", result)
        self.assertIn("Exit code: 0", result)

    @patch('apps.projects.models.Workspace.objects.get')
    def test_run_command_error(self, mock_get):
        mock_ws = MagicMock()
        mock_ws.root_path = self.temp_dir
        mock_get.return_value = mock_ws
        
        args = {
            'workspace_id': 1,
            'command': 'comando_que_no_existe_123',
            'timeout': 5
        }
        result = run_command(args)
        self.assertNotEqual("Exit code: 0", result.split('\n')[0])
        self.assertIn("STDERR", result)

    @patch('apps.projects.models.Workspace.objects.get')
    @patch('subprocess.run')
    def test_run_command_timeout(self, mock_run, mock_get):
        import subprocess
        mock_ws = MagicMock()
        mock_ws.root_path = self.temp_dir
        mock_get.return_value = mock_ws
        
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="sleep", timeout=1)
        
        args = {
            'workspace_id': 1,
            'command': 'sleep 10',
            'timeout': 1
        }
        result = run_command(args)
        self.assertIn("Timeout expirado", result)

    @patch('apps.projects.models.Workspace.objects.get')
    def test_run_tests_fallback(self, mock_get):
        mock_ws = MagicMock()
        mock_ws.root_path = self.temp_dir
        mock_get.return_value = mock_ws
        
        args = {
            'workspace_id': 1,
            'test_path': '',
            'timeout': 5
        }
        # Solo verificamos que trate de correr algo y no falle catastroficamente
        # Como no hay tests ahi, pytest va a devolver exit code 4 (no tests found) o error 127
        result = run_tests(args)
        self.assertTrue(result.startswith("Exit code:") or result.startswith("Error:"))

class TestGitTools(TestCase):
    def setUp(self):
        self.temp_dir = tempfile.gettempdir()
        
    @patch('apps.projects.models.Workspace.objects.get')
    @patch('subprocess.run')
    def test_git_status_success(self, mock_run, mock_get):
        mock_ws = MagicMock()
        mock_ws.root_path = self.temp_dir
        mock_get.return_value = mock_ws
        
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = " M archivo.py"
        mock_run.return_value = mock_result
        
        args = {'workspace_id': 1}
        result = git_status(args)
        self.assertEqual(result, "M archivo.py")
        
    @patch('apps.projects.models.Workspace.objects.get')
    @patch('subprocess.run')
    def test_git_commit_success(self, mock_run, mock_get):
        mock_ws = MagicMock()
        mock_ws.root_path = self.temp_dir
        mock_get.return_value = mock_ws
        
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = "[main 12345] Mi mensaje"
        mock_run.return_value = mock_result
        
        args = {'workspace_id': 1, 'files': '.', 'message': 'Mi mensaje'}
        result = git_commit(args)
        self.assertIn("Commit exitoso", result)
        self.assertEqual(mock_run.call_count, 2)
        
    @patch('apps.projects.models.Workspace.objects.get')
    @patch('subprocess.run')
    def test_git_restore_success(self, mock_run, mock_get):
        mock_ws = MagicMock()
        mock_ws.root_path = self.temp_dir
        mock_get.return_value = mock_ws
        
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_run.return_value = mock_result
        
        args = {'workspace_id': 1, 'target': 'archivo.py'}
        result = git_restore(args)
        self.assertIn("restaurados exitosamente", result)
