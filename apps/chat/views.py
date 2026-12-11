import json
from asgiref.sync import sync_to_async
from django.core.handlers.asgi import ASGIRequest
from django.shortcuts import render, get_object_or_404, redirect
from django.http import StreamingHttpResponse, JsonResponse
from django.contrib.auth.decorators import login_required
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
def delete_thread(request, thread_id):
    if request.method == 'POST':
        thread = get_object_or_404(ChatThread, id=thread_id, user=request.user)
        thread.delete()
    return redirect('profile')

@login_required
def chat_room(request, thread_id):
    thread = get_object_or_404(ChatThread, id=thread_id, user=request.user)
    threads = request.user.threads.all()
    return render(request, 'chat/room.html', {'thread': thread, 'threads': threads})

@login_required
def chat_stream(request, thread_id):
    if request.method != 'POST':
        return JsonResponse({'error': 'Method not allowed'}, status=405)
    
    thread = get_object_or_404(ChatThread, id=thread_id, user=request.user)
    data = json.loads(request.body)
    prompt = data.get('message', '')

    if not prompt:
        return JsonResponse({'error': 'Message is required'}, status=400)

    # 1. Guardar mensaje del usuario
    ChatMessage.objects.create(thread=thread, role='user', content=prompt)

    new_title = None
    if thread.title == "Nuevo Chat":
        thread.title = prompt[:30].strip() + ("..." if len(prompt) > 30 else "")
        thread.save()
        new_title = thread.title

    # 2. Preparar el backend
    BackendClass = registry.get_backend(settings.INFERENCE_BACKEND)
    backend = BackendClass()
    
    # Asegurarnos de que esté cargado
    if not backend.health().status == 'ok':
        try:
            backend.load(settings.LLM_MODEL_PATH)
        except Exception as e:
            return JsonResponse({'error': f'Failed to load model: {str(e)}'}, status=500)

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

        # 3. Stream tokens
        for token in backend.chat_stream(req):
            full_response += token
            # Formato SSE: data: <json>\n\n
            yield f"data: {json.dumps({'token': token})}\n\n"
        
        # 4. Guardar respuesta final
        ChatMessage.objects.create(thread=thread, role='assistant', content=full_response)
        yield f"data: {json.dumps({'done': True})}\n\n"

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
