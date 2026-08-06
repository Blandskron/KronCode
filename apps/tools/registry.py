from typing import Callable, Dict, Any, Type
from pydantic import BaseModel

class ToolRegistry:
    _tools: Dict[str, dict] = {}

    @classmethod
    def register(cls, name: str, func: Callable, schema: Type[BaseModel], description: str):
        cls._tools[name] = {
            'func': func,
            'schema': schema,
            'description': description
        }

    @classmethod
    def get_tool(cls, name: str):
        return cls._tools.get(name)

    @classmethod
    def execute_tool(cls, name: str, args: dict, user=None):
        tool = cls.get_tool(name)
        if not tool:
            raise ValueError(f"Tool {name} no encontrada")
        
        import json
        from apps.audit.utils import redact_secrets
        redacted_args = redact_secrets(json.dumps(args))
        
        mutating_tools = ['replace_file_content', 'run_command', 'git_commit', 'git_restore']
        if name in mutating_tools and user:
            from apps.audit.models import AuditEvent
            AuditEvent.objects.create(
                user=user,
                action='agent_action',
                description=f"Ejecutó {name} con argumentos: {redacted_args}"
            )
            
        result = tool['func'](args)
        return redact_secrets(str(result))

    @classmethod
    def get_all_schemas(cls) -> list:
        schemas = []
        for name, tool in cls._tools.items():
            schemas.append({
                "type": "function",
                "function": {
                    "name": name,
                    "description": tool['description'],
                    "parameters": tool['schema'].model_json_schema()
                }
            })
        return schemas

registry = ToolRegistry()
