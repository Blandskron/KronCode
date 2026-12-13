import asyncio
import json
import time
from contextlib import contextmanager
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit
from uuid import uuid4

from asgiref.sync import sync_to_async
from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import AsyncRequestFactory, Client, SimpleTestCase, TestCase
from django.templatetags.static import static
from django.urls import reverse
from django.utils import timezone

from apps.inference import gateway as gateway_module
from apps.inference.cancellation import cancellations
from apps.inference.contracts import (
    ChatRequest, ContextWindowSpec, GenerationResult, HealthResult, ModelCapabilities, StreamEnd, TextDelta,
    UsageMetrics,
)
from apps.inference.backends.base import EventBackend, InferenceBackend
from apps.inference.exceptions import OutOfMemoryInferenceError
from apps.inference.gateway import LocalEngine
from apps.models_registry.models import ModelRoleAssignment, ProviderConfig

from .models import ChatMessage, ChatThread
from .services import TURN_OVERHEAD, cancel_key
from .views import chat_stream


class VendorIntegrityTests(SimpleTestCase):
    def test_local_vendor_assets_match_manifest(self):
        manifest = Path(finders.find('vendor/manifest.json'))
        vendors = json.loads(manifest.read_text(encoding='utf-8'))['libraries']
        self.assertEqual({entry['name'] for entry in vendors}, {
            'DOMPurify', 'marked', 'highlight.js', 'Inter', 'JetBrains Mono', 'Lucide', 'Monaco Editor',
            'xterm.js', 'xterm.js FitAddon', 'xterm.js SearchAddon',
        })
        for entry in vendors:
            files = entry['files']
            self.assertGreaterEqual(len(files), 2)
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


@contextmanager
def local_engine(backend_class):
    """Usar `backend_class` como motor local, sin nada cargado de otra prueba."""
    with patch.object(gateway_module, 'registry') as registry, patch.object(gateway_module, 'engine', LocalEngine()):
        registry.get_backend.return_value = backend_class
        yield


def read_frames(body):
    return [json.loads(frame.removeprefix('data: ')) for frame in body.strip().split('\n\n')]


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
        with local_engine(RecordingBackend):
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
        with local_engine(RecordingBackend):
            response = await sync_to_async(chat_stream)(request, self.thread.id)
            self.assertTrue(response.is_async)
            frames = [frame async for frame in response.streaming_content]
        self.assertEqual(len(frames), 6)
        self.assertIn(b'"request_id"', frames[0])
        self.assertIn(b'"token": "Hola, "', frames[1])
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
        frames = read_frames(body)
        self.assertEqual(frames[0]['user_message_id'], self.thread.messages.get(role='user').pk)
        self.assertEqual(frames[-1], {
            'done': True, 'finish_reason': 'stop', 'assistant_message_id': self.thread.messages.get(role='assistant').pk,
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


class ScriptedBackend(EventBackend):
    """Emite `script` y cuenta un token por palabra. Una excepción del guion se lanza en ese punto."""
    script = []
    window = None
    request = None
    closed = False

    def capabilities(self):
        return ModelCapabilities(context_window=self.window and ContextWindowSpec(trained=self.window))

    def health(self):
        return HealthResult(status='ok', model_name='/privado/cargado.gguf', memory_usage_mb=512.4)

    def count_tokens(self, text):
        return len(text.split())

    def _events(self, request, token):
        type(self).request = request
        try:
            for item in self.script:
                if item == 'esperar':
                    token.wait(10)
                    token.raise_if_cancelled()
                elif isinstance(item, Exception):
                    raise item
                else:
                    yield item
        finally:
            type(self).closed = True


def scripted(*script, window=None):
    return type('Scripted', (ScriptedBackend,), {'script': script, 'window': window})


class ChatReplyTests(TestCase):
    def setUp(self):
        self.client = Client(headers={'host': 'localhost', 'origin': 'http://localhost'})
        self.user = get_user_model().objects.create_user(username='persona')
        self.client.force_login(self.user)
        self.thread = ChatThread.objects.create(user=self.user, title='Hilo', system_prompt='breve')

    def add(self, role, content):
        return ChatMessage.objects.create(thread=self.thread, role=role, content=content)

    def send(self, backend, message='hola'):
        with local_engine(backend):
            response = self.client.post(
                reverse('chat_stream', args=[self.thread.pk]), {'message': message}, content_type='application/json')
            return read_frames(b''.join(response.streaming_content).decode())

    def answer(self):
        return self.thread.messages.filter(role='assistant').last()

    async def open_stream(self):
        request = AsyncRequestFactory().post(
            reverse('chat_stream', args=[self.thread.pk]), {'message': 'hola'}, content_type='application/json')
        request.user = self.user
        response = await sync_to_async(chat_stream)(request, self.thread.pk)
        return aiter(response.streaming_content)

    def test_load_notice_is_sent_once_before_the_answer(self):
        backend = scripted(TextDelta(delta='Hola'), TextDelta(delta='!'), StreamEnd(finish_reason='stop'))
        with patch.object(backend, 'take_notice', return_value='La gráfica falló.'):
            frames = self.send(backend)
        keys = [next(iter(frame)) for frame in frames]
        self.assertEqual(keys[1:4], ['notice', 'token', 'token'])
        self.assertEqual(frames[1], {'notice': 'La gráfica falló.'})
        self.assertFalse(any('notice' in frame for frame in self.send(backend)))

    def test_metrics_are_sent_saved_and_rendered(self):
        usage = UsageMetrics(prompt_tokens=20, completion_tokens=5, ttft_ms=250, tokens_per_second=12.34)
        with self.settings(LLM_MODEL_PATH='/privado/modelo.gguf'):
            frames = self.send(scripted(TextDelta(delta='Hola'), usage, StreamEnd(finish_reason='length')))
        message = self.answer()
        self.assertEqual([key for frame in frames for key in frame if key in ('token', 'metrics', 'done')],
                         ['token', 'metrics', 'done'])
        self.assertEqual(frames[-1]['finish_reason'], 'length')
        self.assertEqual(message.summary,
                         'modelo (Local) · 20 + 5 tokens · 12,3 tok/s · primer token en 0,25 s · Cortada por longitud')
        self.assertEqual(frames[-2]['metrics']['summary'], message.summary)
        self.assertEqual(
            (message.prompt_tokens, message.completion_tokens, message.ttft_ms, message.tokens_per_sec,
             message.finish_reason, message.tokens_estimated, message.estimated_cost_usd, message.is_local),
            (20, 5, 250, 12.34, 'length', False, None, True))
        self.add('assistant', 'Anterior a las métricas')
        page = self.client.get(reverse('chat_room', args=[self.thread.pk]))
        self.assertContains(page, message.summary)
        self.assertContains(page, 'class="turn__metrics"', count=1)
        self.assertNotContains(page, '/privado/')

    def test_error_in_the_middle_keeps_the_partial_text(self):
        frames = self.send(scripted(TextDelta(delta='Empie'), OutOfMemoryInferenceError()))
        error = next(frame for frame in frames if 'error' in frame)
        self.assertEqual((error['code'], error['error']), ('out_of_memory', OutOfMemoryInferenceError.default_message))
        self.assertEqual(frames[-1], {'done': True, 'finish_reason': 'error', 'assistant_message_id': self.answer().pk})
        self.assertEqual((self.answer().content, self.answer().finish_reason), ('Empie', 'error'))
        self.assertTrue(self.answer().tokens_estimated)

    def test_error_before_any_text_saves_no_answer(self):
        frames = self.send(scripted(RuntimeError('clave sk-secreta')))
        self.assertIsNone(self.answer())
        self.assertNotIn('assistant_message_id', frames[-1])
        self.assertNotIn('sk-secreta', json.dumps(frames))
        with self.settings(INFERENCE_BACKEND='llama_server', LLM_MODEL_PATH='/no/existe.gguf'), \
                patch.object(gateway_module, 'engine', LocalEngine()):
            response = self.client.post(
                reverse('chat_stream', args=[self.thread.pk]), {'message': 'x'}, content_type='application/json')
            frames = read_frames(b''.join(response.streaming_content).decode())
        self.assertEqual((frames[1]['code'], frames[-1]['finish_reason']), ('model_not_loaded', 'error'))

    async def test_cancelling_stops_the_model_and_keeps_the_partial_text(self):
        backend = scripted(TextDelta(delta='Parcial'), 'esperar', TextDelta(delta=' nunca'))
        with local_engine(backend):
            stream = await self.open_stream()
            first = read_frames((await anext(stream)).decode())[0]
            self.assertIn('Parcial', (await anext(stream)).decode())
            waiting = asyncio.ensure_future(anext(stream))
            await asyncio.sleep(0.05)
            started = time.monotonic()
            # En producción cada petición usa su propio hilo; aquí la prueba comparte uno.
            self.assertTrue(cancellations.cancel(cancel_key(self.thread.pk, first['request_id'])))
            frames = read_frames((await waiting).decode())
            self.assertLess(time.monotonic() - started, 0.5)
            frames += [read_frames(frame.decode())[0] async for frame in stream]
        self.assertEqual([frame.get('finish_reason') for frame in frames], [None, 'cancelled'])
        message = await self.thread.messages.aget(role='assistant')
        self.assertEqual((message.content, message.finish_reason), ('Parcial', 'cancelled'))
        self.assertTrue(backend.closed)

    async def test_closing_the_page_stops_the_model_and_keeps_the_partial_text(self):
        backend = scripted(TextDelta(delta='Parcial'), 'esperar')
        with local_engine(backend):
            stream = await self.open_stream()
            first = read_frames((await anext(stream)).decode())[0]
            await anext(stream)
            waiting = asyncio.ensure_future(anext(stream))
            await asyncio.sleep(0.05)
            started = time.monotonic()
            waiting.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await waiting
            self.assertLess(time.monotonic() - started, 0.5)
        message = await self.thread.messages.aget(role='assistant')
        self.assertEqual((message.content, message.finish_reason), ('Parcial', 'cancelled'))
        self.assertTrue(backend.closed)
        self.assertFalse(cancellations.cancel(cancel_key(self.thread.pk, first['request_id'])))

    def test_only_the_owner_can_cancel_a_request(self):
        request_id = uuid4()
        url = reverse('cancel_reply', args=[self.thread.pk, request_id])
        stranger = Client(headers={'host': 'localhost', 'origin': 'http://localhost'})
        stranger.force_login(get_user_model().objects.create_user(username='ajena'))
        other = ChatThread.objects.create(user=get_user_model().objects.get(username='ajena'))
        with cancellations.track(cancel_key(self.thread.pk, request_id)) as token:
            self.assertEqual(stranger.post(url).status_code, 404)
            # Conocer el identificador no basta: pertenece a otra conversación.
            own = stranger.post(reverse('cancel_reply', args=[other.pk, request_id]))
            self.assertEqual(own.json(), {'cancelled': False})
            self.assertEqual(Client(headers={'host': 'localhost', 'origin': 'http://localhost'}).post(url).status_code, 302)
            self.assertEqual(self.client.get(url).status_code, 405)
            csrf = Client(enforce_csrf_checks=True, headers={'host': 'localhost', 'origin': 'http://localhost'})
            csrf.force_login(self.user)
            self.assertEqual(csrf.post(url).status_code, 403)
            self.assertFalse(token.cancelled)
            self.assertEqual(self.client.post(url).json(), {'cancelled': True})
            self.assertTrue(token.cancelled)
        self.assertEqual(self.client.post(url).json(), {'cancelled': False})

    def test_history_is_trimmed_exactly_to_the_token_budget(self):
        # Ventana de 600: 300 para la respuesta y 300 para el historial.
        for number in range(6):
            self.add('user' if number % 2 == 0 else 'assistant', f'm{number} ' + 'x ' * 41)
        turn, system, last = 42 + TURN_OVERHEAD, 1 + TURN_OVERHEAD, 1 + TURN_OVERHEAD
        self.assertLessEqual(system + last + 5 * turn, 300)
        self.assertGreater(system + last + 6 * turn, 300)
        backend = scripted(TextDelta(delta='ok'), window=600)
        frames = self.send(backend)
        # Caben cinco, pero el primero sería una respuesta sin su pregunta.
        self.assertEqual([item.text.split()[0] for item in backend.request.messages], ['breve', 'm2', 'm3', 'm4', 'm5', 'hola'])
        self.assertEqual(frames[-2]['metrics']['omitted_messages'], 2)
        self.assertEqual(frames[-2]['metrics']['prompt_tokens'], system + last + 4 * turn)
        self.assertEqual(backend.request.max_tokens, 300)

    def test_a_message_larger_than_the_window_is_rejected(self):
        backend = scripted(TextDelta(delta='no'), window=600)
        frames = self.send(backend, 'x ' * 600)
        self.assertEqual(frames[1]['code'], 'context_overflow')
        self.assertIsNone(backend.request)

    def test_consecutive_turns_of_the_same_role_are_merged(self):
        self.add('user', 'sin respuesta')
        backend = scripted(TextDelta(delta='ok'))
        self.assertEqual(self.send(backend)[-2]['metrics']['omitted_messages'], 0)
        self.assertEqual([(item.role, item.text) for item in backend.request.messages],
                         [('system', 'breve'), ('user', 'sin respuesta\n\nhola')])

    def test_deleting_the_thread_while_it_answers_saves_nothing(self):
        with local_engine(scripted(TextDelta(delta='a'), TextDelta(delta='b'))):
            response = self.client.post(
                reverse('chat_stream', args=[self.thread.pk]), {'message': 'x'}, content_type='application/json')
            frames = iter(response.streaming_content)
            next(frames), next(frames)
            ChatThread.objects.all().delete()
            self.assertNotIn(b'assistant_message_id', b''.join(frames))
        self.assertFalse(ChatMessage.objects.exists())

    def test_health_describes_the_chat_model_without_paths(self):
        url = reverse('health_check')
        with local_engine(scripted()), self.settings(LLM_MODEL_PATH='/privado/modelo.gguf'):
            idle = self.client.get(url).json()['inference']
            self.assertEqual((idle['status'], idle['model'], idle['memory_mb']), ('error', 'modelo', None))
            self.send_within_engine()
            loaded = self.client.get(url)
        self.assertEqual(loaded.json()['inference'], {
            'status': 'ok', 'model': 'cargado', 'provider': 'Local', 'is_local': True, 'memory_mb': 512, 'detail': '',
        })
        self.assertNotIn('/privado', loaded.content.decode())

    def send_within_engine(self):
        response = self.client.post(
            reverse('chat_stream', args=[self.thread.pk]), {'message': 'x'}, content_type='application/json')
        b''.join(response.streaming_content)


class ChatModelSelectorTests(TestCase):
    def setUp(self):
        self.client = Client(headers={'host': 'localhost', 'origin': 'http://localhost'})
        self.user = get_user_model().objects.create_user(username='persona')
        self.client.force_login(self.user)
        self.url = reverse('chat_models')
        patcher = patch.object(gateway_module, '_clients', {})
        patcher.start()
        self.addCleanup(patcher.stop)

    def choose(self, source, model=''):
        return self.client.post(self.url, {'source': source, 'model': model}, content_type='application/json')

    def test_lists_local_servers_and_remote_models_in_use_without_contacting_them(self):
        remote = ProviderConfig.objects.create(user=self.user, name='Mi Claude', kind='anthropic')
        ModelRoleAssignment.objects.create(user=self.user, role='agent', provider=remote, model='claude')
        asked = []

        def list_models(adapter, timeout=10):
            asked.append(adapter.base_url)
            return ['qwen', 'gpt-oss:120b-cloud'] if adapter.profile_name == 'ollama' else []

        with patch('apps.inference.backends.openai_compatible.OpenAICompatibleAdapter.list_models', list_models), \
                self.settings(LLM_MODEL_PATH='/privado/modelo.gguf'):
            response = self.client.get(self.url)
        self.assertEqual(
            [(item['source'], item['label'], item['is_local']) for item in response.json()['models']],
            [('default', 'modelo', True), ('ollama', 'qwen', True), ('ollama', 'gpt-oss:120b-cloud', False),
             (str(remote.pk), 'claude', False)])
        self.assertNotIn('/privado', response.content.decode())
        self.assertEqual(sorted(asked), ['http://127.0.0.1:11434/v1', 'http://127.0.0.1:1234/v1'])
        self.assertEqual(ProviderConfig.objects.count(), 1)

    def test_choosing_a_model_assigns_it_to_the_chat_only(self):
        ProviderConfig.objects.create(user=self.user, name='Ollama', kind='anthropic')
        self.assertEqual(self.choose('ollama', 'qwen').json()['current'],
                         {'model': 'qwen', 'provider': 'Ollama 2', 'is_local': True, 'error': ''})
        self.choose('ollama', 'llama')
        role = ModelRoleAssignment.objects.get()
        self.assertEqual((role.role, role.model, ProviderConfig.objects.filter(kind='ollama').count()), ('chat', 'llama', 1))
        thread = ChatThread.objects.create(user=self.user)
        self.assertContains(self.client.get(reverse('chat_room', args=[thread.pk])), '>llama</span>')
        self.assertEqual(self.choose('default').json()['current']['provider'], 'Local')
        self.assertFalse(ModelRoleAssignment.objects.exists())

    def test_invalid_or_foreign_choices_are_rejected(self):
        foreign = ProviderConfig.objects.create(
            user=get_user_model().objects.create_user(username='ajena'), name='x', kind='ollama')
        disabled = ProviderConfig.objects.create(user=self.user, name='y', kind='openai', is_enabled=False)
        for source, model in (
            (str(foreign.pk), 'm'), (str(disabled.pk), 'm'), ('openai', 'm'), ('ollama', ' '), ('ollama', 'a\nb'),
            ('ollama', 'x' * 501), (None, 'm'), (foreign.pk, 'm'),
        ):
            with self.subTest(source=source, model=model[:5]):
                self.assertEqual(self.choose(source, model).status_code, 400)
        for body in ('[]', 'no', '3'):
            self.assertEqual(self.client.post(self.url, body, content_type='application/json').status_code, 400)
        self.assertFalse(ModelRoleAssignment.objects.exists())
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)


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
