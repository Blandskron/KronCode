import asyncio
import json
from contextlib import closing
from uuid import uuid4

from asgiref.sync import sync_to_async
from django.contrib import messages
from django.core.handlers.asgi import ASGIRequest
from django.shortcuts import render, get_object_or_404, redirect
from django.http import StreamingHttpResponse, JsonResponse
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_http_methods, require_POST
from django.utils import timezone
from .forms import ThreadSettingsForm
from .models import ChatThread, ChatMessage
from .services import DEFAULT_SYSTEM, cancel_key, stream_reply
from apps.inference.cancellation import cancellations
from apps.inference.exceptions import ContextOverflowError
from apps.projects.context_engine.inputs import ContextInput
from apps.models_registry.selection import available_models, current_model, select_model

@login_required
def chat_list(request):
    threads = request.user.threads.all()
    return render(request, 'chat/list.html', {'threads': threads})

@login_required
def create_thread(request):
    if request.method == 'POST':
        system_prompt = request.POST.get('system_prompt', '')
        workspace = None
        workspace_id = (request.POST.get('workspace_id') or '').strip()
        if workspace_id.isdigit():
            from apps.projects.models import Workspace
            workspace = Workspace.objects.filter(pk=int(workspace_id), user=request.user).first()
        thread = ChatThread.objects.create(
            user=request.user,
            workspace=workspace,
            title="Nuevo Chat",
            system_prompt=system_prompt,
        )
        return redirect('chat_room', thread_id=thread.id)
    return redirect('chat_list')

@login_required
@require_POST
def delete_thread(request, thread_id):
    thread = get_object_or_404(ChatThread, id=thread_id, user=request.user)
    thread.delete()
    messages.success(request, 'Conversación eliminada.')
    origin = request.POST.get('origin', '')
    if origin == 'profile':
        return redirect('profile')
    if origin.isascii() and origin.isdecimal() and len(origin) <= 19:
        if request.user.threads.filter(pk=int(origin)).exists():
            return redirect('chat_room', thread_id=int(origin))
    return redirect('chat_list')


@login_required
@require_POST
def edit_thread(request, thread_id):
    thread = get_object_or_404(ChatThread, id=thread_id, user=request.user)
    form = ThreadSettingsForm(request.POST, instance=thread)
    if form.is_valid():
        fields = [*form.changed_data, 'updated_at']
        if 'title' in form.changed_data:
            thread.auto_title = False
            fields.append('auto_title')
        thread.save(update_fields=fields)
        messages.success(request, 'Conversación actualizada.')
        return redirect('chat_room', thread_id=thread.pk)
    thread.refresh_from_db()
    return render_room(request, thread, form, status=400)


@login_required
@require_POST
def delete_message(request, thread_id):
    message_id = request.POST.get('message_id', '')
    if not message_id.isascii() or not message_id.isdecimal() or len(message_id) > 19:
        return JsonResponse({'error': 'Mensaje no válido.'}, status=400)
    message = get_object_or_404(
        ChatMessage, thread_id=thread_id, thread__user=request.user, pk=int(message_id),
    )
    message.delete()
    messages.success(request, 'Mensaje eliminado.')
    return redirect('chat_room', thread_id=thread_id)

@login_required
def chat_room(request, thread_id):
    thread = get_object_or_404(ChatThread, id=thread_id, user=request.user)
    return render_room(request, thread, ThreadSettingsForm(instance=thread))


def render_room(request, thread, form, status=200):
    threads = request.user.threads.all()
    return render(request, 'chat/room.html', {
        'thread': thread, 'threads': threads, 'thread_settings_form': form,
        'active_model': current_model(request.user),
        'workspaces': request.user.workspaces.order_by('name'),
    }, status=status)

@login_required
def chat_stream(request, thread_id):
    if request.method != 'POST':
        return JsonResponse({'error': 'Método no permitido.'}, status=405)
    
    thread = get_object_or_404(ChatThread, id=thread_id, user=request.user)
    try:
        data = json.loads(request.body)
    except (ValueError, UnicodeError):
        data = None
    prompt = data.get('message') if isinstance(data, dict) else None

    if not isinstance(prompt, str) or not prompt.strip():
        return JsonResponse({'error': 'Escribe un mensaje válido.'}, status=400)

    context_options = {}
    if thread.workspace_id:
        try:
            context_options = ContextInput.model_validate(
                {key: value for key, value in data.items() if key != "message"}
            ).assembly_options()
        except ValueError:
            return JsonResponse({"error": "Revisa el contexto del mensaje."}, status=400)

    user_message = ChatMessage.objects.create(thread=thread, role='user', content=prompt)

    new_title = None
    if thread.auto_title and thread.title == "Nuevo Chat":
        title = prompt.strip()
        title = title[:30] + ("..." if len(title) > 30 else "")
        updated = ChatThread.objects.filter(pk=thread.pk, auto_title=True, title=thread.title).update(
            title=title, auto_title=False, updated_at=timezone.now(),
        )
        if updated:
            new_title = title

    request_id = uuid4()
    first = {'user_message_id': user_message.pk}
    if new_title:
        first['title'] = new_title
    frames = sse_frames(stream_reply(thread, request_id, first, context_options=context_options))
    stream = async_frames(frames, cancel_key(thread.pk, request_id)) if isinstance(request, ASGIRequest) else frames
    response = StreamingHttpResponse(stream, content_type='text/event-stream')
    response['Cache-Control'] = 'no-cache'
    return response


def sse_frames(payloads):
    with closing(payloads):
        for payload in payloads:
            yield f"data: {json.dumps(payload)}\n\n"


async def async_frames(frames, key):
    """Recorrer el generador en el hilo de la petición, sin bloquear el bucle de eventos."""
    pending = None
    try:
        while True:
            # `shield` permite enterarse al momento de que el navegador cerró la conexión.
            pending = asyncio.ensure_future(sync_to_async(next)(frames, None))
            frame = await asyncio.shield(pending)
            if frame is None:
                return
            yield frame
    finally:
        # Detiene el modelo si la respuesta seguía en curso. Si ya terminó, no hace nada.
        cancellations.cancel(key)
        if pending is not None and not pending.done():
            await asyncio.wait({pending})
        await sync_to_async(frames.close)()


@login_required
@require_POST
def cancel_reply(request, thread_id, request_id):
    thread = get_object_or_404(ChatThread, id=thread_id, user=request.user)
    return JsonResponse({'cancelled': cancellations.cancel(cancel_key(thread.pk, request_id))})


@login_required
@require_http_methods(['GET', 'POST'])
def chat_models(request):
    """Listar los modelos disponibles o elegir el que responde en el chat."""
    if request.method == 'GET':
        return JsonResponse({'current': current_model(request.user), 'models': available_models(request.user)})
    try:
        data = json.loads(request.body)
        if not isinstance(data, dict):
            raise ValueError('Elección no válida.')
        select_model(request.user, data.get('source'), data.get('model'))
    except (json.JSONDecodeError, UnicodeError):
        return JsonResponse({'error': 'Elección no válida.'}, status=400)
    except ValueError as error:
        return JsonResponse({'error': str(error)}, status=400)
    return JsonResponse({'current': current_model(request.user)})


@login_required
@require_http_methods(['GET'])
def chat_context_suggest(request, thread_id):
    thread = get_object_or_404(ChatThread, id=thread_id, user=request.user)
    if not thread.workspace_id or thread.workspace is None:
        return JsonResponse({'suggestions': []})
    from apps.projects.context_engine import suggest_mentions

    kind = (request.GET.get('kind') or 'all').strip().lower()
    if kind not in {'all', 'file', 'folder', 'symbol', 'selection'}:
        kind = 'all'
    try:
        limit = max(1, min(int(request.GET.get('limit', '20')), 50))
    except ValueError:
        limit = 20
    items = suggest_mentions(
        thread.workspace,
        request.GET.get('q', ''),
        kind=kind,
        active_file=(request.GET.get('active_file') or '').strip() or None,
        has_selection=request.GET.get('has_selection') in {'1', 'true'},
        limit=limit,
    )
    return JsonResponse({'suggestions': [item.to_dict() for item in items]})


@login_required
@require_http_methods(['POST'])
def chat_context_preview(request, thread_id):
    thread = get_object_or_404(ChatThread, id=thread_id, user=request.user)
    if not thread.workspace_id or thread.workspace is None:
        return JsonResponse({'error': 'Este chat no tiene un workspace vinculado.'}, status=400)
    try:
        data = json.loads(request.body)
        if not isinstance(data, dict):
            raise ValueError('Carga JSON no válida.')
    except (json.JSONDecodeError, UnicodeError, ValueError):
        return JsonResponse({'error': 'Carga JSON no válida.'}, status=400)

    from apps.projects.context_engine import assemble_context

    raw_msgs = list(thread.messages.order_by('created_at', 'pk').values_list('role', 'content'))
    history_turns = [{'role': role_name, 'content': content_text} for role_name, content_text in raw_msgs if content_text]
    try:
        context = ContextInput.model_validate(data)
    except ValueError:
        return JsonResponse({"error": "Revisa el contexto del mensaje."}, status=400)
    try:
        result = assemble_context(
            thread.workspace,
            context.query,
            user=request.user,
            role='chat',
            system_prompt=thread.system_prompt or DEFAULT_SYSTEM,
            history_turns=history_turns,
            **context.assembly_options(),
        )
    except ContextOverflowError as exc:
        return JsonResponse({"error": str(exc), "code": exc.code}, status=400)
    payload = result.to_inspector_dict()
    payload['workspace'] = {'id': thread.workspace_id, 'name': thread.workspace.name}
    return JsonResponse(payload)


@login_required
@require_http_methods(['POST'])
def chat_set_workspace(request, thread_id):
    thread = get_object_or_404(ChatThread, id=thread_id, user=request.user)
    raw_ws = (request.POST.get('workspace_id') or '').strip()
    if raw_ws:
        if not raw_ws.isdigit():
            return redirect('chat_room', thread_id=thread.id)
        from apps.projects.models import Workspace
        workspace = Workspace.objects.filter(pk=int(raw_ws), user=request.user).first()
        if workspace is None:
            return redirect('chat_room', thread_id=thread.id)
        thread.workspace = workspace
    else:
        thread.workspace = None
    thread.save(update_fields=['workspace', 'updated_at'])
    return redirect('chat_room', thread_id=thread.id)
