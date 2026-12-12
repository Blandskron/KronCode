"""Herramientas para cualquier modelo: nativas, con esquema forzado o con texto etiquetado."""

import ast
import json
import re
from dataclasses import dataclass, field
from uuid import uuid4

from .contracts import (
    ChatTurn, NamedToolChoice, ResponseSchema, StreamEnd, StreamError, TextDelta, ToolCall, ToolCallEvent, UsageMetrics,
)
from .exceptions import InvalidToolCallError


NATIVE, GRAMMAR, TEXT = "native", "grammar", "text"
MAX_REPAIRS = 2
_MAX_PARSED = 256 * 1024
_NAME_KEYS = ("tool_name", "name", "tool", "function", "action")
_ARGUMENT_KEYS = ("tool_args", "arguments", "parameters", "args", "input", "action_input")
_TAGGED = re.compile(r"<(tool_call|function_call|tool_use|tool)>(.*?)(?:</\1>|(?=<\1>)|\Z)", re.DOTALL | re.IGNORECASE)
_FUNCTION = re.compile(r"<function[=:]\s*[\"']?([\w-]+)[\"']?\s*>(.*?)(?:</function>|\Z)", re.DOTALL | re.IGNORECASE)
_PARAMETER = re.compile(r"<parameter[=:]\s*([\w-]+)\s*>\n?(.*?)\n?</parameter>", re.DOTALL | re.IGNORECASE)
_MARKER = re.compile(r"(?:\[TOOL_CALLS\]|<\|python_tag\|>)(.*)", re.DOTALL)
_FENCED = re.compile(r"```[ \t]*(\w*)[^\n]*\n(.*?)(?:```|\Z)", re.DOTALL)
_STRING = re.compile(r'"(?:\\.|[^"\\])*"', re.DOTALL)
_TYPES = {
    "string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list, "object": dict,
    "null": type(None),
}


def choose_level(capabilities):
    if capabilities.supports_native_tools:
        return NATIVE
    return GRAMMAR if capabilities.supports_structured_output else TEXT


# ------------------------------------------------------------------ JSON imperfecto

def _outside_strings(text, change):
    """Aplicar `change` sólo fuera de las cadenas JSON."""
    result, position = [], 0
    for match in _STRING.finditer(text):
        result += [change(text[position:match.start()]), match.group()]
        position = match.end()
    return "".join(result) + change(text[position:])


def _clean(code):
    code = re.sub(r"//[^\n]*|/\*.*?\*/", "", code, flags=re.DOTALL)
    code = re.sub(r",(\s*[}\]])", r"\1", code)
    for word, value in (("True", "true"), ("False", "false"), ("None", "null")):
        code = re.sub(rf"\b{word}\b", value, code)
    return re.sub(r"([{,]\s*)([A-Za-z_]\w*)(\s*:)", r'\1"\2"\3', code)


def _close(text):
    """Cerrar las llaves que faltan al final. No completa una cadena cortada."""
    stack, quoted, escaped = [], False, False
    for character in text:
        if quoted:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                quoted = False
        elif character == '"':
            quoted = True
        elif character in "{[":
            stack.append("}" if character == "{" else "]")
        elif character in "}]" and stack:
            stack.pop()
    return None if quoted else text + "".join(reversed(stack))


def load_json(text):
    """Leer el primer valor JSON de `text`, tolerando los errores habituales. Lanza ValueError."""
    start = re.search(r"[{\[]", text)
    if start is None:
        raise ValueError("No hay ningún objeto JSON.")
    text = text[start.start():].strip()
    decoder = json.JSONDecoder(strict=False)
    straight = text if '"' in text else text.translate({0x201C: '"', 0x201D: '"', 0x2018: "'", 0x2019: "'"})
    cleaned = _outside_strings(straight, _clean)
    for candidate in filter(None, (text, cleaned, _close(cleaned))):
        try:
            return decoder.raw_decode(candidate)[0]
        except (ValueError, RecursionError):
            continue
    try:
        # Diccionario de Python con comillas simples. `literal_eval` no ejecuta código.
        return ast.literal_eval(straight[:max(straight.rfind("}"), straight.rfind("]")) + 1])
    except (ValueError, SyntaxError, RecursionError, MemoryError):
        raise ValueError("El JSON no se puede leer.") from None


# --------------------------------------------------------------- Llamadas en el texto

@dataclass
class Parsed:
    text: str = ""
    calls: list = field(default_factory=list)
    error: str = ""


def _as_calls(value, names):
    """Extraer pares (nombre, argumentos) de las formas que usan los distintos modelos."""
    if isinstance(value, list):
        return [pair for item in value for pair in _as_calls(item, names)]
    if not isinstance(value, dict):
        return []
    if isinstance(value.get("tool_calls"), list):
        return _as_calls(value["tool_calls"], names)
    if isinstance(value.get("function"), dict):
        return _as_calls(value["function"], names)
    for key in _NAME_KEYS:
        if isinstance(value.get(key), str):
            argument_key = next((other for other in _ARGUMENT_KEYS if other in value), None)
            if argument_key:
                arguments = value[argument_key]
            else:
                arguments = {name: item for name, item in value.items() if name not in {key, "id", "type"}}
            return [(value[key].strip(), arguments)]
    if len(value) == 1:
        name, arguments = next(iter(value.items()))
        if name in names and isinstance(arguments, dict):
            return [(name, arguments)]
    return []


def _matches(value, kind):
    if isinstance(value, bool) and kind in {"integer", "number"}:
        return False
    return isinstance(value, _TYPES.get(kind, object))


def _coerce(value, kind):
    """Convertir un valor escrito como texto, si el esquema pide otro tipo."""
    if isinstance(value, str) and kind in {"integer", "number", "boolean", "array", "object"}:
        text = value.strip()
        try:
            converted = json.loads(text.lower() if kind == "boolean" else text)
        except ValueError:
            return value
        return converted if _matches(converted, kind) else value
    return int(value) if kind == "integer" and isinstance(value, float) and value.is_integer() else value


def check_call(name, arguments, tools):
    """Validar una llamada contra la herramienta. Lanza ValueError con un texto útil para el modelo."""
    tool = next((tool for tool in tools if tool.name == name), None)
    if tool is None:
        raise ValueError(f"La herramienta `{name[:64]}` no existe. Usa una de: {', '.join(tool.name for tool in tools)}.")
    if isinstance(arguments, str):
        arguments = load_json(arguments) if arguments.strip() else {}
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        raise ValueError("Los argumentos deben ser un objeto JSON.")
    properties = tool.parameters.get("properties") or {}
    missing = [key for key in tool.parameters.get("required") or [] if key not in arguments]
    if missing:
        raise ValueError(f"Faltan argumentos en `{name}`: {', '.join(missing)}.")
    checked = {}
    for key, value in arguments.items():
        schema = properties.get(key)
        kind = schema.get("type") if isinstance(schema, dict) else None
        if isinstance(kind, str):
            value = _coerce(value, kind)
            if not _matches(value, kind):
                raise ValueError(f"El argumento `{key}` debe ser de tipo {kind}.")
        checked[str(key)] = value
    return ToolCall(id=f"call_{uuid4().hex[:12]}", name=name, arguments=checked)


def _bare_json(text, names):
    """Buscar una llamada en JSON sin etiqueta. Devuelve (llamadas, inicio, fin)."""
    for match in list(re.finditer(r"\{", text))[:50]:
        start = match.start()
        if text[:start].endswith("["):
            start -= 1
        try:
            value = load_json(text[start:])
        except ValueError:
            continue
        pairs = [pair for pair in _as_calls(value, names) if pair[0] in names]
        return pairs, start, max(text.rfind("}"), text.rfind("]")) + 1
    return [], 0, 0


def parse_reply(text, tools):
    """Separar la explicación y las llamadas de una respuesta en texto libre.

    Una etiqueta explícita siempre es una llamada, aunque esté mal formada. Un bloque JSON
    sin etiqueta sólo lo es si nombra una herramienta que existe.
    """
    if len(text) > _MAX_PARSED:
        return Parsed(text)
    names = {tool.name for tool in tools}
    found, errors, spans = [], [], []

    def read(body, span, explicit):
        try:
            pairs = _as_calls(load_json(body), names)
        except ValueError as error:
            pairs = []
            problem = str(error)
        else:
            problem = "La llamada no indica el nombre de la herramienta."
        if not explicit:
            pairs = [pair for pair in pairs if pair[0] in names]
        if pairs:
            found.extend(pairs)
            spans.append(span)
        elif explicit:
            errors.append(problem)
            spans.append(span)

    for match in _FUNCTION.finditer(text):
        body = match.group(2)
        parameters = dict(_PARAMETER.findall(body))
        found.append((match.group(1), parameters or body.strip()))
        spans.append(match.span())
    for pattern, group in ((_TAGGED, 2), (_MARKER, 1)):
        if not spans:
            for match in pattern.finditer(text):
                read(match.group(group), match.span(), True)
    if not spans:
        for match in _FENCED.finditer(text):
            read(match.group(2), match.span(), match.group(1).lower() in {"tool_call", "function_call"})
    if not spans:
        pairs, start, end = _bare_json(text, names)
        if pairs:
            found.extend(pairs)
            spans.append((start, max(end, start)))

    calls = []
    for name, arguments in found:
        try:
            calls.append(check_call(name, arguments, tools))
        except ValueError as error:
            errors.append(str(error))
    for start, end in sorted(spans, reverse=True):
        text = text[:start] + text[end:]
    text = re.sub(r"</?tool_call>", "", text).strip() if spans else text.strip()
    # Si una llamada es errónea se repiten todas: ejecutar sólo una parte cambiaría el plan del modelo.
    return Parsed(text, [] if errors else calls, errors[0] if errors else "")


# ------------------------------------------------------------------------ Peticiones

def _dump(value):
    return json.dumps(value, ensure_ascii=False)


def _history(turns):
    """Escribir como texto las llamadas y los resultados anteriores."""
    result = []
    for turn in turns:
        if turn.role == "tool":
            result.append(ChatTurn(role="user", content=f"<tool_result>\n{turn.text}\n</tool_result>"))
        elif turn.tool_calls:
            calls = "\n".join(
                f"<tool_call>{_dump({'name': call.name, 'arguments': call.arguments})}</tool_call>"
                for call in turn.tool_calls
            )
            result.append(ChatTurn(role="assistant", content=f"{turn.text}\n{calls}".strip()))
        else:
            result.append(turn)
    return result


def _instruction(request, level):
    tools = "\n".join(
        _dump({"name": tool.name, "description": tool.description, "parameters": tool.parameters})
        for tool in request.tools
    )
    choice = request.tool_choice
    if isinstance(choice, NamedToolChoice):
        duty = f"Debes llamar a `{choice.name}`."
    else:
        duty = "Debes llamar a una herramienta." if choice == "required" else "Llama a una herramienta sólo si la necesitas."
    if level == GRAMMAR:
        form = 'Responde con un objeto JSON: {"name": …, "arguments": {…}} para usar una herramienta'
        form += ' o {"answer": "…"} para contestar.' if choice == "auto" else "."
    else:
        form = (
            "Para usar una herramienta escribe exactamente:\n"
            '<tool_call>{"name": "nombre", "arguments": {"clave": "valor"}}</tool_call>'
        )
    return f"Herramientas disponibles, una por línea:\n{tools}\n\n{duty}\n{form}"


def _grammar(request):
    choice = request.tool_choice
    options, definitions = [], {}
    for tool in request.tools:
        if isinstance(choice, NamedToolChoice) and tool.name != choice.name:
            continue
        parameters = dict(tool.parameters)
        definitions.update(parameters.pop("$defs", {}))
        options.append({
            "type": "object", "properties": {"name": {"const": tool.name}, "arguments": parameters},
            "required": ["name", "arguments"], "additionalProperties": False,
        })
    if choice == "auto":
        options.append({
            "type": "object", "properties": {"answer": {"type": "string"}},
            "required": ["answer"], "additionalProperties": False,
        })
    schema = {"anyOf": options}
    if definitions:
        schema["$defs"] = definitions
    return ResponseSchema(name="tool_or_answer", json_schema=schema)


def _adapt(request, level):
    turns = _history(request.messages)
    changes = {"tools": [], "tool_choice": "auto"}
    if request.tools and request.tool_choice != "none":
        instruction = _instruction(request, level)
        if turns[0].role == "system":
            turns[0] = ChatTurn(role="system", content=f"{turns[0].text}\n\n{instruction}")
        else:
            turns.insert(0, ChatTurn(role="system", content=instruction))
        if level == GRAMMAR:
            changes["response_schema"] = _grammar(request)
    return request.model_copy(update={**changes, "messages": turns})


def _read(text, request, level):
    choice = request.tool_choice
    if level == GRAMMAR and choice == "auto":
        try:
            value = load_json(text)
        except ValueError:
            value = None
        if isinstance(value, dict) and set(value) == {"answer"}:
            return Parsed(str(value["answer"]))
    parsed = parse_reply(text, request.tools)
    if choice != "auto" and not parsed.calls and not parsed.error:
        parsed.error = "Falta la llamada a la herramienta."
    if isinstance(choice, NamedToolChoice) and any(call.name != choice.name for call in parsed.calls):
        return Parsed(parsed.text, [], f"Debes llamar a `{choice.name}`.")
    return parsed


def _add_usage(total, usage):
    if total is None:
        return usage
    costs = (total.estimated_cost_usd, usage.estimated_cost_usd)
    return UsageMetrics(
        prompt_tokens=total.prompt_tokens + usage.prompt_tokens,
        completion_tokens=total.completion_tokens + usage.completion_tokens,
        ttft_ms=total.ttft_ms, tokens_per_second=usage.tokens_per_second,
        estimated_cost_usd=None if None in costs else sum(costs), rate_limit=usage.rate_limit,
    )


def stream_with_tools(backend, request, token):
    """Emitir los eventos de `backend`, traduciendo las herramientas si no las admite.

    Sin herramientas nativas, el texto se entrega al final: hasta entonces no se sabe si
    contiene una llamada. Una llamada mal formada se corrige como máximo `MAX_REPAIRS` veces.
    """
    uses_tools = request.tools or any(turn.tool_calls or turn.role == "tool" for turn in request.messages)
    level = choose_level(backend.capabilities()) if uses_tools else NATIVE
    if level == NATIVE:
        yield from backend.stream_events(request, token)
        return
    adapted = _adapt(request, level)
    if not request.tools or request.tool_choice == "none":
        yield from backend.stream_events(adapted, token)
        return

    usage = None
    for remaining in range(MAX_REPAIRS, -1, -1):
        text, reason = "", "stop"
        for event in backend.stream_events(adapted, token):
            if isinstance(event, TextDelta):
                text += event.delta
            elif isinstance(event, UsageMetrics):
                usage = _add_usage(usage, event)
            elif isinstance(event, StreamEnd):
                reason = event.finish_reason
            else:
                yield event
        if reason != "stop":
            parsed = Parsed(text)
            break
        parsed = _read(text, request, level)
        if not parsed.error or not remaining:
            break
        adapted = adapted.model_copy(update={"messages": [
            *adapted.messages, ChatTurn(role="assistant", content=text),
            ChatTurn(role="user", content=f"{parsed.error} Repite la respuesta con el formato correcto."),
        ]})

    if parsed.text:
        yield TextDelta(delta=parsed.text)
    for call in parsed.calls:
        yield ToolCallEvent(call=call)
    if usage:
        yield usage
    if parsed.error:
        yield StreamError(code=InvalidToolCallError.code, message=InvalidToolCallError.default_message)
        reason = "error"
    yield StreamEnd(finish_reason="tool_calls" if parsed.calls else reason)
