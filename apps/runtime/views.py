import asyncio
import json
import time

from asgiref.sync import sync_to_async
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_GET, require_POST

from .downloader import DownloadError, downloads
from .models import DownloadTask


EVENT_INTERVAL = 0.5
HEARTBEAT = 15


@login_required
@require_GET
def download_list(request):
    return JsonResponse({'downloads': downloads.snapshot(request.user)})


@login_required
@require_GET
def download_events(request):
    """Avance de las descargas. Termina cuando ninguna está en curso."""
    response = StreamingHttpResponse(_progress(request.user), content_type='text/event-stream')
    response['Cache-Control'] = 'no-cache'
    return response


async def _progress(user):
    previous, sent = None, 0.0
    while True:
        current = await sync_to_async(downloads.snapshot)(user)
        if current != previous:
            yield f"event: downloads\ndata: {json.dumps({'downloads': current})}\n\n"
            previous, sent = current, time.monotonic()
        elif time.monotonic() - sent >= HEARTBEAT:
            # Permite detectar que el navegador cerró la conexión.
            yield ": \n\n"
            sent = time.monotonic()
        if not any(item['status'] in DownloadTask.ACTIVE for item in current):
            yield "event: done\ndata: {}\n\n"
            return
        await asyncio.sleep(EVENT_INTERVAL)


@login_required
@require_POST
def download_action(request, task_id, action):
    task = get_object_or_404(DownloadTask, pk=task_id, user=request.user)
    try:
        getattr(downloads, action)(task)
    except DownloadError as error:
        return JsonResponse({'error': str(error)}, status=409)
    task.refresh_from_db()
    return JsonResponse({'status': task.status, 'status_label': task.get_status_display()})
