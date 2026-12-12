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
from .services import cancel_key, stream_reply
from apps.inference.cancellation import cancellations
from apps.models_registry.selection import available_models, current_model, select_model

@login_required
def chat_list(request):
    threads = request.user.threads.all()
    return render(request, 'chat/list.html', {'threads': threads})

@login_required
def create_thread(request):
    if request.method == 'POST':
        system_prompt = request.POST.get('system_prompt', '')
        thread = ChatThread.objects.create(user=request.user, title="Nuevo Chat", system_prompt=system_prompt)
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
    frames = sse_frames(stream_reply(thread, request_id, first))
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
