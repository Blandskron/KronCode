import json
from django.shortcuts import render, get_object_or_404, redirect
from django.http import StreamingHttpResponse, JsonResponse
from django.contrib.auth.decorators import login_required
from .models import ChatThread, ChatMessage
from django.conf import settings
from apps.inference.registry import registry
from apps.inference.contracts import GenerationRequest

@login_required
def chat_list(request):
    threads = request.user.threads.all()
    return render(request, 'chat/list.html', {'threads': threads})

@login_required
def create_thread(request):
    if request.method == 'POST':
        thread = ChatThread.objects.create(user=request.user, title="Nuevo Chat")
        return redirect('chat_room', thread_id=thread.id)
    return redirect('chat_list')

@login_required
def chat_room(request, thread_id):
    thread = get_object_or_404(ChatThread, id=thread_id, user=request.user)
    return render(request, 'chat/room.html', {'thread': thread})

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

    # 2. Preparar el backend
    # Nota: En un entorno de producción avanzado, usaríamos Celery o el AI Worker.
    # Para SSE directo en la vista, usaremos el backend registrado (ej. Mock) de forma síncrona.
    BackendClass = registry.get_backend(settings.INFERENCE_BACKEND)
    backend = BackendClass()
    
    # Asegurarnos de que esté cargado
    if not backend.health().status == 'ok':
        try:
            backend.load(settings.LLM_MODEL_PATH)
        except Exception as e:
            return JsonResponse({'error': f'Failed to load model: {str(e)}'}, status=500)

    def event_stream():
        req = GenerationRequest(prompt=prompt, stream=True)
        full_response = ""
        
        # 3. Stream tokens
        for token in backend.stream(req):
            full_response += token
            # Formato SSE: data: <json>\n\n
            yield f"data: {json.dumps({'token': token})}\n\n"
        
        # 4. Guardar respuesta final
        ChatMessage.objects.create(thread=thread, role='assistant', content=full_response)
        yield f"data: {json.dumps({'done': True})}\n\n"

    response = StreamingHttpResponse(event_stream(), content_type='text/event-stream')
    response['Cache-Control'] = 'no-cache'
    return response
