import os
from .models import Workspace

class FileSystemException(Exception):
    pass

class WorkspaceService:
    @staticmethod
    def is_safe_path(base_path: str, target_path: str) -> bool:
        """Verifica que target_path resuelva estrictamente dentro de base_path."""
        base_path = os.path.abspath(base_path)
        target_path = os.path.abspath(target_path)
        try:
            return os.path.commonpath([base_path, target_path]) == base_path
        except ValueError:
            return False

    @staticmethod
    def get_tree(workspace: Workspace, subpath: str = ""):
        """Devuelve la estructura de un directorio dentro de un workspace."""
        root = os.path.abspath(workspace.root_path)
        target = os.path.abspath(os.path.join(root, subpath))
        
        if not WorkspaceService.is_safe_path(root, target):
            raise FileSystemException("Path traversal detectado o ruta fuera del workspace.")
            
        if not os.path.exists(target):
            raise FileSystemException("Ruta no encontrada.")

        items = []
        try:
            for item in os.listdir(target):
                # Ocultar carpetas sensibles / ocultas comunes
                if item in ['.git', '__pycache__', 'venv', 'node_modules']:
                    continue
                
                item_path = os.path.join(target, item)
                is_dir = os.path.isdir(item_path)
                items.append({
                    'name': item,
                    'is_dir': is_dir,
                    'rel_path': os.path.relpath(item_path, root).replace('\\', '/')
                })
        except Exception as e:
            raise FileSystemException(f"No se pudo leer el directorio: {str(e)}")
            
        # Ordenar: Carpetas primero, luego archivos
        items.sort(key=lambda x: (not x['is_dir'], x['name'].lower()))
        return items

    @staticmethod
    def search_text(workspace: Workspace, query: str):
        """Búsqueda simple (Grep local) dentro del workspace."""
        root = os.path.abspath(workspace.root_path)
        results = []
        
        for dirpath, dirnames, filenames in os.walk(root):
            # Ignorar carpetas
            dirnames[:] = [d for d in dirnames if d not in ['.git', '__pycache__', 'venv', 'node_modules', '.env']]
            
            for file in filenames:
                file_path = os.path.join(dirpath, file)
                try:
                    with open(file_path, 'r', encoding='utf-8') as f:
                        lines = f.readlines()
                        for i, line in enumerate(lines):
                            if query.lower() in line.lower():
                                results.append({
                                    'file': os.path.relpath(file_path, root).replace('\\', '/'),
                                    'line_number': i + 1,
                                    'content': line.strip()[:200] # truncate
                                })
                                # Limitar matches por archivo a 5 para evitar desbordar
                                if len([r for r in results if r['file'] == file]) >= 5:
                                    break
                except UnicodeDecodeError:
                    pass # Ignorar binarios
                except Exception:
                    pass
                    
                if len(results) >= 50:
                    return results # Limitar total
                    
        return results
