import os
import subprocess
from pydantic import BaseModel, Field
from apps.projects.services import WorkspaceService, FileSystemException
from .registry import registry

class ListDirArgs(BaseModel):
    workspace_id: int = Field(..., description="ID del workspace")
    subpath: str = Field(default="", description="Ruta relativa a listar")

def list_dir(args: dict) -> str:
    from apps.projects.models import Workspace
    try:
        ws = Workspace.objects.get(id=args['workspace_id'])
        tree = WorkspaceService.get_tree(ws, args.get('subpath', ''))
        result = "Archivos:\n"
        for item in tree:
            prefix = "[DIR]" if item['is_dir'] else "[FILE]"
            result += f"{prefix} {item['rel_path']}\n"
        return result
    except Exception as e:
        return f"Error: {str(e)}"

class ReadFileArgs(BaseModel):
    workspace_id: int = Field(..., description="ID del workspace")
    filepath: str = Field(..., description="Ruta relativa del archivo a leer")
    max_lines: int = Field(default=200, description="Máximo de líneas a leer")

def read_file(args: dict) -> str:
    from apps.projects.models import Workspace
    try:
        ws = Workspace.objects.get(id=args['workspace_id'])
        root = os.path.abspath(ws.root_path)
        target = os.path.abspath(os.path.join(root, args['filepath']))
        
        if not WorkspaceService.is_safe_path(root, target):
            return "Error: Path traversal detectado."
            
        with open(target, 'r', encoding='utf-8') as f:
            lines = f.readlines()
            content = "".join(lines[:args.get('max_lines', 200)])
            if len(lines) > args.get('max_lines', 200):
                content += "\n... (truncado)"
            return content
    except Exception as e:
        return f"Error: {str(e)}"

class GrepSearchArgs(BaseModel):
    workspace_id: int = Field(..., description="ID del workspace")
    query: str = Field(..., description="Texto exacto a buscar")

def grep_search(args: dict) -> str:
    from apps.projects.models import Workspace
    try:
        ws = Workspace.objects.get(id=args['workspace_id'])
        results = WorkspaceService.search_text(ws, args['query'])
        if not results:
            return "No se encontraron coincidencias."
        
        output = ""
        for r in results:
            output += f"{r['file']}:{r['line_number']} -> {r['content']}\n"
        return output
    except Exception as e:
        return f"Error: {str(e)}"

class ReplaceContentArgs(BaseModel):
    workspace_id: int = Field(..., description="ID del workspace")
    filepath: str = Field(..., description="Ruta relativa del archivo a modificar")
    target_content: str = Field(..., description="Bloque de código exacto a reemplazar")
    replacement_content: str = Field(..., description="Nuevo bloque de código")
    dry_run: bool = Field(default=True, description="Si es True, solo devuelve el diff. Si es False, guarda en disco.")

def replace_file_content(args: dict) -> str:
    import difflib
    from apps.projects.models import Workspace
    try:
        ws = Workspace.objects.get(id=args['workspace_id'])
        root = os.path.abspath(ws.root_path)
        target = os.path.abspath(os.path.join(root, args['filepath']))
        
        if not WorkspaceService.is_safe_path(root, target):
            return "Error: Path traversal detectado."
            
        with open(target, 'r', encoding='utf-8') as f:
            content = f.read()
            
        if args['target_content'] not in content:
            return "Error: El `target_content` no se encontró exactamente en el archivo."
            
        new_content = content.replace(args['target_content'], args['replacement_content'])
        
        if args.get('dry_run', True):
            # Devolver diff visual
            diff = difflib.unified_diff(
                content.splitlines(keepends=True),
                new_content.splitlines(keepends=True),
                fromfile=f"a/{args['filepath']}",
                tofile=f"b/{args['filepath']}",
                n=3
            )
            return "".join(diff)
        else:
            # Escribir en disco
            with open(target, 'w', encoding='utf-8') as f:
                f.write(new_content)
            return "Éxito: Archivo guardado correctamente."
            
    except Exception as e:
        return f"Error al modificar archivo: {str(e)}"

class RunCommandArgs(BaseModel):
    workspace_id: int = Field(..., description="ID del workspace")
    command: str = Field(..., description="Comando a ejecutar (ej. 'ls -la' o 'python manage.py')")
    timeout: int = Field(default=30, description="Timeout en segundos (máximo sugerido 60)")

def run_command(args: dict) -> str:
    from apps.projects.models import Workspace
    try:
        ws = Workspace.objects.get(id=args['workspace_id'])
        root = os.path.abspath(ws.root_path)
        
        # Ejecución controlada con timeout y cwd restringido
        result = subprocess.run(
            args['command'],
            cwd=root,
            shell=True,
            capture_output=True,
            text=True,
            timeout=args.get('timeout', 30)
        )
        
        output = f"Exit code: {result.returncode}\n"
        if result.stdout:
            output += f"STDOUT:\n{result.stdout}\n"
        if result.stderr:
            output += f"STDERR:\n{result.stderr}\n"
            
        return output.strip()
    except subprocess.TimeoutExpired:
        return "Error: Timeout expirado durante la ejecución del comando."
    except Exception as e:
        return f"Error: {str(e)}"

class RunTestsArgs(BaseModel):
    workspace_id: int = Field(..., description="ID del workspace")
    test_path: str = Field(default="", description="Ruta o módulo de test a ejecutar, ej. 'apps/tests' (vacío corre todo)")
    timeout: int = Field(default=60, description="Timeout en segundos para los tests")

def run_tests(args: dict) -> str:
    from apps.projects.models import Workspace
    try:
        ws = Workspace.objects.get(id=args['workspace_id'])
        root = os.path.abspath(ws.root_path)
        
        test_path = args.get('test_path', '')
        # Detectar si hay pytest o si es un proyecto Django
        manage_py = os.path.join(root, 'manage.py')
        
        if os.path.exists(manage_py):
            cmd = f"python manage.py test {test_path}"
        else:
            cmd = f"pytest {test_path}"
            
        result = subprocess.run(
            cmd.strip(),
            cwd=root,
            shell=True,
            capture_output=True,
            text=True,
            timeout=args.get('timeout', 60)
        )
        
        output = f"Exit code: {result.returncode}\n"
        if result.stdout:
            output += f"STDOUT:\n{result.stdout}\n"
        if result.stderr:
            output += f"STDERR:\n{result.stderr}\n"
            
        return output.strip()
    except subprocess.TimeoutExpired:
        return "Error: Timeout expirado durante la ejecución de los tests."
    except Exception as e:
        return f"Error: {str(e)}"

class GitStatusArgs(BaseModel):
    workspace_id: int = Field(..., description="ID del workspace")

def git_status(args: dict) -> str:
    from apps.projects.models import Workspace
    try:
        ws = Workspace.objects.get(id=args['workspace_id'])
        root = os.path.abspath(ws.root_path)
        
        result = subprocess.run(
            "git status --short",
            cwd=root,
            shell=True,
            capture_output=True,
            text=True,
            timeout=10
        )
        if result.returncode != 0:
            return f"Error ({result.returncode}):\n{result.stderr.strip()}"
        
        output = result.stdout.strip()
        return output if output else "No hay cambios pendientes."
    except Exception as e:
        return f"Error: {str(e)}"

class GitCommitArgs(BaseModel):
    workspace_id: int = Field(..., description="ID del workspace")
    files: str = Field(default=".", description="Archivos a agregar (ej. '.', 'archivo.py')")
    message: str = Field(..., description="Mensaje del commit")

def git_commit(args: dict) -> str:
    from apps.projects.models import Workspace
    import shlex
    try:
        ws = Workspace.objects.get(id=args['workspace_id'])
        root = os.path.abspath(ws.root_path)
        
        # Primero git add
        subprocess.run(
            f"git add {args.get('files', '.')}",
            cwd=root,
            shell=True,
            capture_output=True,
            timeout=10
        )
        
        # Luego git commit
        msg = shlex.quote(args['message'])
        result = subprocess.run(
            f"git commit -m {msg}",
            cwd=root,
            shell=True,
            capture_output=True,
            text=True,
            timeout=10
        )
        
        if result.returncode != 0:
            return f"Error al hacer commit:\n{result.stdout.strip()}\n{result.stderr.strip()}"
            
        return f"Commit exitoso:\n{result.stdout.strip()}"
    except Exception as e:
        return f"Error: {str(e)}"

class GitRestoreArgs(BaseModel):
    workspace_id: int = Field(..., description="ID del workspace")
    target: str = Field(default=".", description="Archivo(s) a restaurar (ej. '.', 'archivo.py')")

def git_restore(args: dict) -> str:
    from apps.projects.models import Workspace
    try:
        ws = Workspace.objects.get(id=args['workspace_id'])
        root = os.path.abspath(ws.root_path)
        
        result = subprocess.run(
            f"git restore {args.get('target', '.')}",
            cwd=root,
            shell=True,
            capture_output=True,
            text=True,
            timeout=10
        )
        
        if result.returncode != 0:
            return f"Error al restaurar:\n{result.stderr.strip()}"
            
        return "Archivos restaurados exitosamente."
    except Exception as e:
        return f"Error: {str(e)}"

# Register tools
registry.register("list_dir", list_dir, ListDirArgs, "Lista el contenido de un directorio en el workspace.")
registry.register("read_file", read_file, ReadFileArgs, "Lee el contenido de un archivo.")
registry.register("grep_search", grep_search, GrepSearchArgs, "Busca un texto exacto en todos los archivos del workspace.")
registry.register("replace_file_content", replace_file_content, ReplaceContentArgs, "Reemplaza un bloque de texto exacto en un archivo (edición de código).")
registry.register("run_command", run_command, RunCommandArgs, "Ejecuta un comando en el sistema local restringido al directorio del workspace.")
registry.register("run_tests", run_tests, RunTestsArgs, "Ejecuta los tests (pytest o manage.py test) dentro del workspace.")
registry.register("git_status", git_status, GitStatusArgs, "Ejecuta 'git status --short' para ver los archivos modificados.")
registry.register("git_commit", git_commit, GitCommitArgs, "Agrega archivos y hace un commit con un mensaje en Git.")
registry.register("git_restore", git_restore, GitRestoreArgs, "Restaura archivos a su estado original (git restore).")
