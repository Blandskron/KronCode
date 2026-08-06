from django.test import TestCase
import os
from apps.projects.services import WorkspaceService

class TestWorkspaceService(TestCase):
    def test_is_safe_path_valid(self):
        base = "/app/workspace"
        target = "/app/workspace/src/main.py"
        self.assertTrue(WorkspaceService.is_safe_path(base, target))
        
    def test_is_safe_path_invalid_traversal(self):
        base = "/app/workspace"
        target = "/app/workspace/../secret.txt"
        self.assertFalse(WorkspaceService.is_safe_path(base, target))
        
    def test_is_safe_path_invalid_prefix(self):
        base = "/app/workspace"
        target = "/app/workspace_hacked/secret.txt"
        self.assertFalse(WorkspaceService.is_safe_path(base, target))
