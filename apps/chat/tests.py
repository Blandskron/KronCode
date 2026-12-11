import json
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from asgiref.sync import sync_to_async
from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import AsyncRequestFactory, Client, SimpleTestCase, TestCase
from django.templatetags.static import static
from django.urls import reverse
from django.utils import timezone

from apps.inference.contracts import ChatRequest, GenerationResult, HealthResult
from apps.inference.backends.base import InferenceBackend

from .models import ChatMessage, ChatThread
from .views import chat_stream


class VendorIntegrityTests(SimpleTestCase):
    def test_local_vendor_assets_match_manifest(self):
        manifest = Path(finders.find('vendor/manifest.json'))
        vendors = json.loads(manifest.read_text(encoding='utf-8'))['libraries']
        self.assertEqual({entry['name'] for entry in vendors}, {'DOMPurify', 'marked', 'highlight.js'})
        for entry in vendors:
            files = entry['files']
            self.assertEqual(len(files), 2)
            self.assertTrue(any(path.endswith('/LICENSE') for path in files))
            for name, checksum in files.items():
                with self.subTest(name=name):
                    path = Path(finders.find(f'vendor/{name}'))
                    self.assertEqual(sha256(path.read_bytes()).hexdigest(), checksum)


class RecordingBackend(InferenceBackend):
    """
    Backend de prueba que captura la petición recibida y emite un guion de
    conversación falso, imitando lo que hacía un modelo instruct cuando se le
    pasaba un transcript de texto plano en lugar de turnos con rol.
    """
    last_request = None

    def load(self, model_path, **kwargs):
        pass

    def unload(self):
        pass

    def health(self):
        return HealthResult(status='ok', model_name='recording')

    def generate(self, request):
        return GenerationResult(text='', finish_reason='stop')

    def stream(self, request):
        yield ''

    def chat(self, request: ChatRequest) -> GenerationResult:
        RecordingBackend.last_request = request
        return GenerationResult(text='Hola, ¿en qué puedo ayudarte?', finish_reason='stop')

    def chat_stream(self, request: ChatRequest):
        RecordingBackend.last_request = request
        for piece in ['Hola, ', '¿en qué ', 'puedo ayudarte?']:
            yield piece

    def count_tokens(self, text):
        return len(text.split())


class ChatPromptFormatTests(TestCase):
    """
    Regresión del bug en el que un simple "hola" devolvía la respuesta correcta
    y a continuación varios turnos inventados de `Usuario:` / `Asistente:`.
    """

    def setUp(self):
        self.client = Client(headers={'host': 'localhost', 'origin': 'http://localhost'})
        self.user = get_user_model().objects.create_user(
            username='prompt_tester', password='clave-de-prueba-123'
        )
        self.client.force_login(self.user)
        self.thread = ChatThread.objects.create(user=self.user, title='Hilo de prueba')
        RecordingBackend.last_request = None

    def _stream(self, message='hola'):
        with patch('apps.chat.views.registry') as registry:
            registry.get_backend.return_value = RecordingBackend
            response = self.client.post(
                reverse('chat_stream', args=[self.thread.id]),
                data=json.dumps({'message': message}),
                content_type='application/json',
            )
            body = b''.join(response.streaming_content).decode('utf-8')
        return response, body

    def test_chat_renders_local_scripts_in_dependency_order(self):
        response = self.client.get(reverse('chat_room', args=[self.thread.id]))
        rendered = response.content.decode()
        paths = [
            'vendor/dompurify/purify.min.js',
            'vendor/marked/marked.umd.js',
            'vendor/highlightjs/highlight.min.js',
            'js/chat.js',
        ]
        positions = [rendered.index(f'src="{static(path)}" defer') for path in paths]
        self.assertEqual(positions, sorted(positions))
        external_sources = []

        class ScriptParser(HTMLParser):
            def handle_starttag(self, tag, attrs):
                source = dict(attrs).get('src')
                if tag == 'script' and source:
                    url = urlsplit(source)
                    if url.scheme or url.netloc:
                        external_sources.append(source)

        parser = ScriptParser()
        parser.feed(rendered)
        self.assertEqual(external_sources, [])

    def test_stored_markdown_is_escaped_in_the_initial_document(self):
        content = '<strong title="nota">Texto</strong>'
        ChatMessage.objects.create(thread=self.thread, role='assistant', content=content)
        response = self.client.get(reverse('chat_room', args=[self.thread.id]))
        self.assertContains(response, 'data-md="&lt;strong title=&quot;nota&quot;&gt;Texto&lt;/strong&gt;"')
        self.assertNotContains(response, content)

    async def test_asgi_chat_sends_async_sse_frames(self):
        request = AsyncRequestFactory().post(
            reverse('chat_stream', args=[self.thread.id]),
            data=json.dumps({'message': 'hola'}),
            content_type='application/json',
        )
        request.user = self.user
        with patch('apps.chat.views.registry') as registry:
            registry.get_backend.return_value = RecordingBackend
            response = await sync_to_async(chat_stream)(request, self.thread.id)
            self.assertTrue(response.is_async)
            frames = [frame async for frame in response.streaming_content]
        self.assertEqual(len(frames), 4)
        self.assertIn(b'"token": "Hola, "', frames[0])
        self.assertIn(b'"done": true', frames[-1])

    def test_el_backend_recibe_turnos_con_rol_y_no_un_transcript(self):
        self._stream('hola')

        request = RecordingBackend.last_request
        self.assertIsNotNone(request, 'La vista no llegó a invocar el camino de chat.')
        self.assertIsInstance(request, ChatRequest)

        roles = [turn.role for turn in request.messages]
        self.assertEqual(roles, ['system', 'user'])
        self.assertEqual(request.messages[1].content, 'hola')

        # Ningún turno debe llevar el diálogo formateado a mano: eso es lo que
        # empujaba al modelo a completar el guion.
        for turn in request.messages:
            self.assertNotIn('Usuario:', turn.content)
            self.assertNotIn('Asistente:', turn.content)
            self.assertNotIn('Instrucciones:', turn.content)

    def test_el_system_prompt_del_hilo_viaja_como_turno_de_sistema(self):
        self.thread.system_prompt = 'Responde siempre en gallego.'
        self.thread.save()

        self._stream('hola')

        first = RecordingBackend.last_request.messages[0]
        self.assertEqual(first.role, 'system')
        self.assertEqual(first.content, 'Responde siempre en gallego.')

    def test_el_historial_se_envia_en_orden_cronologico(self):
        with patch('django.utils.timezone.now', return_value=timezone.now()):
            ChatMessage.objects.create(thread=self.thread, role='user', content='primero')
            ChatMessage.objects.create(thread=self.thread, role='assistant', content='segundo')
            self._stream('tercero')

        turns = RecordingBackend.last_request.messages
        self.assertEqual(
            [(t.role, t.content) for t in turns],
            [
                ('system', 'Eres un asistente útil. Responde en español.'),
                ('user', 'primero'),
                ('assistant', 'segundo'),
                ('user', 'tercero'),
            ],
        )

    def test_la_respuesta_guardada_no_contiene_turnos_inventados(self):
        self._stream('hola')

        answer = ChatMessage.objects.filter(thread=self.thread, role='assistant').latest('created_at')
        self.assertNotIn('Usuario:', answer.content)
        self.assertNotIn('Instrucciones:', answer.content)
        self.assertEqual(answer.content, 'Hola, ¿en qué puedo ayudarte?')

    def test_el_stream_sse_emite_los_tokens_y_cierra_con_done(self):
        response, body = self._stream('hola')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'text/event-stream')
        self.assertIn('"token"', body)
        frames = [json.loads(frame.removeprefix('data: ')) for frame in body.strip().split('\n\n')]
        self.assertEqual(frames[0]['user_message_id'], self.thread.messages.get(role='user').pk)
        self.assertEqual(frames[-1], {
            'done': True, 'assistant_message_id': self.thread.messages.get(role='assistant').pk,
        })

    def test_editing_a_thread_and_removing_a_message_updates_the_next_turn(self):
        edit = reverse('edit_thread', args=[self.thread.pk])
        invalid = self.client.post(edit, {'title': '', 'system_prompt': 'Conservar el texto'})
        self.assertContains(invalid, 'Conservar el texto', status_code=400)
        title = 'Nuevo Chat'
        room = reverse('chat_room', args=[self.thread.pk])
        response = self.client.post(edit, {'title': title, 'system_prompt': 'Responde en gallego.'})
        self.assertRedirects(response, room)
        removed = ChatMessage.objects.create(thread=self.thread, role='user', content='Texto eliminado')
        delete = reverse('delete_message', args=[self.thread.pk])
        self.assertRedirects(self.client.post(delete, {'message_id': removed.pk}), room)
        self._stream('Hola')
        self.thread.refresh_from_db()
        self.assertEqual(self.thread.title, title)
        self.assertEqual([turn.content for turn in RecordingBackend.last_request.messages], [
            'Responde en gallego.', 'Hola',
        ])
        self.assertRedirects(self.client.post(edit, {'title': title, 'system_prompt': ''}), room)
        self._stream('Otra pregunta')
        self.assertEqual(RecordingBackend.last_request.messages[0].content,
                         'Eres un asistente útil. Responde en español.')

    def test_thread_deletion_respects_the_origin(self):
        other = ChatThread.objects.create(user=self.user)
        self.assertRedirects(self.client.post(
            reverse('delete_thread', args=[other.pk]), {'origin': self.thread.pk},
        ), reverse('chat_room', args=[self.thread.pk]))
        self.assertRedirects(self.client.post(
            reverse('delete_thread', args=[self.thread.pk]), {'origin': self.thread.pk},
        ), reverse('chat_list'))

    def test_chat_mutations_require_post_csrf_and_ownership(self):
        outsider = get_user_model().objects.create_user(username='ajeno')
        foreign = ChatThread.objects.create(user=outsider)
        message = ChatMessage.objects.create(thread=foreign, role='user', content='Privado')
        checks = (
            ('edit_thread', {'title': 'Otro'}),
            ('delete_thread', {'origin': 'profile'}),
            ('delete_message', {'message_id': message.pk}),
        )
        csrf_client = Client(enforce_csrf_checks=True, headers={'host': 'localhost', 'origin': 'http://localhost'})
        csrf_client.force_login(self.user)
        for name, data in checks:
            with self.subTest(name=name):
                own_url = reverse(name, args=[self.thread.pk])
                self.assertEqual(self.client.get(own_url).status_code, 405)
                self.assertEqual(csrf_client.post(own_url, data).status_code, 403)
                self.assertEqual(self.client.post(reverse(name, args=[foreign.pk]), data).status_code, 404)
        self.assertEqual(self.client.post(reverse('delete_message', args=[self.thread.pk]), {
            'message_id': message.pk,
        }).status_code, 404)


class LlamaCppStopSequenceTests(TestCase):
    """
    El camino de completion cruda debe cortar en los tokens de fin de turno de
    Llama 3, que llama.cpp no trata como EOS por sí solo.
    """

    def test_las_paradas_del_motor_se_anaden_sin_duplicar(self):
        from apps.inference.backends.llamacpp import LlamaCppBackend, RAW_COMPLETION_STOPS

        stops = LlamaCppBackend._stops(['Usuario:'], RAW_COMPLETION_STOPS)
        self.assertEqual(stops[0], 'Usuario:')
        for token in RAW_COMPLETION_STOPS:
            self.assertIn(token, stops)

        repetido = LlamaCppBackend._stops(['<|eot_id|>'], RAW_COMPLETION_STOPS)
        self.assertEqual(repetido.count('<|eot_id|>'), 1)

    def test_sin_paradas_devuelve_none_y_no_una_lista_vacia(self):
        from apps.inference.backends.llamacpp import LlamaCppBackend

        self.assertIsNone(LlamaCppBackend._stops([]))

    def test_finish_reason_desconocido_se_normaliza(self):
        from apps.inference.backends.llamacpp import LlamaCppBackend

        self.assertEqual(LlamaCppBackend._finish_reason('length'), 'length')
        self.assertEqual(LlamaCppBackend._finish_reason(None), 'stop')
        self.assertEqual(LlamaCppBackend._finish_reason('vaya'), 'stop')
