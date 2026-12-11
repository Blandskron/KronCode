import json
from asgiref.sync import sync_to_async
from django.contrib import messages
from django.core.handlers.asgi import ASGIRequest
from django.shortcuts import render, get_object_or_404, redirect
from django.http import StreamingHttpResponse, JsonResponse
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.utils import timezone
from .forms import ThreadSettingsForm
from .models import ChatThread, ChatMessage
from django.conf import settings
from apps.inference.registry import registry
from apps.inference.contracts import ChatRequest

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

    # 1. Guardar mensaje del usuario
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

    # 2. Preparar el backend
    BackendClass = registry.get_backend(settings.INFERENCE_BACKEND)
    backend = BackendClass()
    
    # Asegurarnos de que esté cargado
    if not backend.health().status == 'ok':
        try:
            backend.load(settings.LLM_MODEL_PATH)
        except Exception as e:
            return JsonResponse({'error': f'No se pudo cargar el modelo: {e}'}, status=500)

    # 3. Construir el historial como turnos con rol (últimos 10 mensajes).
    # El formateo lo hace el backend con la plantilla de chat del modelo: armar
    # aquí un transcript de texto plano hacía que el modelo completase el guion
    # en lugar de responder, inventando turnos de usuario que nadie escribió.
    history_msgs = thread.messages.order_by('-created_at', '-pk')[:10]

    system_instruction = thread.system_prompt if thread.system_prompt else "Eres un asistente útil. Responde en español."
    turns = [{'role': 'system', 'content': system_instruction}]

    for msg in reversed(history_msgs):
        turns.append({'role': msg.role, 'content': msg.content})

    def event_stream():
        if new_title:
            yield f"data: {json.dumps({'title': new_title})}\n\n"

        req = ChatRequest(messages=turns, stream=True)
        full_response = ""
        message_ids = {'user_message_id': user_message.pk}

        # 3. Stream tokens
        for token in backend.chat_stream(req):
            full_response += token
            # Formato SSE: data: <json>\n\n
            yield f"data: {json.dumps({'token': token, **message_ids})}\n\n"
            message_ids = {}
        
        # 4. Guardar respuesta final
        assistant_message = ChatMessage.objects.create(thread=thread, role='assistant', content=full_response)
        yield f"data: {json.dumps({'done': True, 'assistant_message_id': assistant_message.pk, **message_ids})}\n\n"

    async def async_event_stream():
        frames = event_stream()
        next_frame = sync_to_async(next)
        try:
            while (frame := await next_frame(frames, None)) is not None:
                yield frame
        finally:
            await sync_to_async(frames.close)()

    stream = async_event_stream() if isinstance(request, ASGIRequest) else event_stream()
    response = StreamingHttpResponse(stream, content_type='text/event-stream')
    response['Cache-Control'] = 'no-cache'
    return response
