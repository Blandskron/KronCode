import random
import struct
import time
import tracemalloc
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import SimpleTestCase

from apps.models_registry import gguf_inspector
from apps.models_registry.gguf_inspector import (
    GGUFError, UnsafeTemplateError, inspect_folder, inspect_header, inspect_model, require_loadable,
    scan_chat_template,
)

# Publicado con CVE-2024-34359.
CVE_PAYLOAD = (
    "{% for x in ().__class__.__base__.__subclasses__() %}{% if \"warning\" in x.__name__ %}"
    "{{x()._module.__builtins__['__import__']('os').popen(\"id\").read()}}{%endif%}{% endfor %}"
)
CHATML = (
    "{%- if tools %}{{- '<|im_start|>system\\n# Tools\\n' }}{%- for tool in tools %}{{- tool | tojson }}"
    "{%- endfor %}{%- endif %}{%- for message in messages %}{{- '<|im_start|>' + message.role + '\\n' "
    "+ message['content'] | trim + '<|im_end|>' + '\\n' }}{%- endfor %}"
    "{%- if add_generation_prompt %}{{- '<|im_start|>assistant\\n' }}{%- endif %}"
)
FORMATS = {0: "<B", 2: "<H", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q"}


def text(value):
    data = value if isinstance(value, bytes) else value.encode()
    return struct.pack("<Q", len(data)) + data


def entry(key, kind, value):
    if kind == 8:
        body = text(value)
    elif kind == 9:
        inner, items = value
        body = struct.pack("<IQ", inner, len(items)) + b"".join(
            text(item) if inner == 8 else struct.pack(FORMATS[inner], item) for item in items)
    else:
        body = struct.pack(FORMATS[kind], value)
    return text(key) + struct.pack("<I", kind) + body


def gguf(entries, tensors=((64, 32),), version=3, kind=12, body=4096):
    """GGUF mínimo. `tensors` son las dimensiones de cada tensor."""
    infos = b"".join(
        text(f"blk.{index}.weight") + struct.pack(f"<I{len(dims)}Q", len(dims), *dims)
        + struct.pack("<IQ", kind, index * 32) for index, dims in enumerate(tensors))
    return (b"GGUF" + struct.pack("<IQQ", version, len(tensors), len(entries))
            + b"".join(entry(*item) for item in entries) + infos + bytes(body))


def base(template=CHATML, **extra):
    return [
        ("general.architecture", 8, "qwen2"), ("general.name", 8, "Modelo  de\nprueba"),
        ("general.license", 8, "apache-2.0"), ("general.size_label", 8, "1.5B"),
        ("general.file_type", 4, 15), ("qwen2.context_length", 4, 32768), ("qwen2.block_count", 4, 28),
        ("qwen2.embedding_length", 4, 1536), ("qwen2.attention.head_count", 4, 12),
        ("qwen2.attention.head_count_kv", 4, 2), ("qwen2.rope.freq_base", 6, 1e6),
        ("tokenizer.ggml.add_bos_token", 7, False),
        ("tokenizer.ggml.tokens", 9, (8, ["a", "ñ", ""])), ("tokenizer.ggml.token_type", 9, (5, [1, 1, 3])),
        ("tokenizer.chat_template", 8, template),
        *[(key.replace("__", "."), *value) for key, value in extra.items()],
    ]


class FolderCase(SimpleTestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def write(self, data, name="modelo.gguf"):
        path = self.root / name
        path.write_bytes(data)
        return path

    def rejected(self, data, message):
        with self.assertRaisesRegex(GGUFError, message):
            inspect_header(self.write(data))


class HeaderTests(FolderCase):
    def test_reads_the_metadata_of_both_versions(self):
        for version in (2, 3):
            header = inspect_header(self.write(gguf(base(), tensors=((64, 32), (10,)), version=version)))
            self.assertEqual(
                (header.version, header.name, header.architecture, header.license, header.size_label),
                (version, "Modelo de prueba", "qwen2", "apache-2.0", "1.5B"))
            self.assertEqual(
                (header.quantization, header.parameter_count, header.tensor_count), ("Q4_K_M", 2058, 2))
            self.assertEqual(
                (header.context_length, header.block_count, header.embedding_length,
                 header.head_count, header.head_count_kv), (32768, 28, 1536, 12, 2))
            self.assertEqual(header.chat_template, CHATML)
            self.assertTrue(header.declares_tools)
            self.assertFalse(header.declares_vision)
            self.assertEqual(header.status, "ok")

    def test_missing_data_is_not_invented(self):
        header = inspect_header(self.write(gguf([("general.architecture", 8, "llama")], kind=999)))
        self.assertEqual((header.name, header.license, header.quantization, header.chat_template), ("",) * 4)
        self.assertIsNone(header.context_length)
        self.assertFalse(header.declares_tools)

    def test_quantization_falls_back_to_the_dominant_tensor(self):
        arch = [("general.architecture", 8, "llama")]
        self.assertEqual(inspect_header(self.write(gguf(arch, kind=14))).quantization, "Q6_K")
        guessed = [*arch, ("general.file_type", 4, 1024 + 7)]
        self.assertEqual(inspect_header(self.write(gguf(guessed, kind=14))).quantization, "Q8_0")

    def test_vision_is_declared_by_the_projector_or_the_template(self):
        projector = [("general.architecture", 8, "clip"), ("clip.has_vision_encoder", 7, True)]
        self.assertTrue(inspect_header(self.write(gguf(projector))).declares_vision)
        template = "{% if part.type == 'image' %}<image>{% endif %}"
        self.assertTrue(inspect_header(self.write(gguf(base(template)))).declares_vision)

    def test_large_vocabulary_is_fast_and_tensors_are_not_loaded(self):
        tokens = [f"token{index}" for index in range(150_000)]
        merges = [f"to ken{index}" for index in range(150_000)]
        entries = [("tokenizer.ggml.tokens", 9, (8, tokens)), ("tokenizer.ggml.merges", 9, (8, merges))]
        path = self.write(gguf([*entries, *base()[:12], base()[-1]], body=64 * 2**20))
        self.assertEqual(inspect_header(path).context_length, 32768)
        # El límite de 100 ms se mide con un modelo real; aquí sólo se detecta una regresión grave.
        self.assertLess(min(self.elapsed(path) for _ in range(3)), 0.5)
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        inspect_header(path)
        self.assertLess(tracemalloc.get_traced_memory()[1], 8 * 2**20)

    @staticmethod
    def elapsed(path):
        start = time.perf_counter()
        inspect_header(path)
        return time.perf_counter() - start


class HostileHeaderTests(FolderCase):
    def test_foreign_files_and_versions(self):
        self.rejected(b"", "formato GGUF")
        self.rejected(b"GGU", "formato GGUF")
        self.rejected(b"PK\x03\x04" + bytes(64), "formato GGUF")
        for version in (0, 1, 4):
            self.rejected(gguf(base(), version=version), f"versión {version}")
        self.rejected(b"GGUF" + struct.pack(">IQQ", 3, 0, 0), "big-endian")
        with self.assertRaisesRegex(GGUFError, "No se encontró"):
            inspect_header(self.root)

    def test_every_truncated_header_is_rejected(self):
        data = gguf(base(), body=0)
        for size in range(len(data) + 1):
            with self.assertRaises(GGUFError, msg=size):
                inspect_header(self.write(data[:size]))

    def test_missing_tensor_data_is_rejected(self):
        tensors = ((8,),) * 100
        self.assertTrue(inspect_header(self.write(gguf(base(), tensors=tensors))))
        self.rejected(gguf(base(), tensors=tensors, body=1024), "faltan datos")

    def test_giant_counters_fail_without_reserving_memory(self):
        huge = 2**64 - 1
        head = b"GGUF" + struct.pack("<I", 3)
        one = head + struct.pack("<QQ", 0, 1)
        cases = {
            "metadatos": head + struct.pack("<QQ", 0, huge),
            "tensores": head + struct.pack("<QQ", huge, 0),
            "clave": one + struct.pack("<Q", huge),
            "texto": one + text("general.name") + struct.pack("<IQ", 8, huge),
            "texto omitido": one + text("otra.clave") + struct.pack("<IQ", 8, huge),
            "lista de números": one + text("x") + struct.pack("<IIQ", 9, 10, huge),
            "lista de textos": one + text("x") + struct.pack("<IIQ", 9, 8, huge),
            "texto en lista": one + text("x") + struct.pack("<IIQ", 9, 8, 4) + struct.pack("<Q", huge),
            "último texto en lista": one + text("x") + struct.pack("<IIQ", 9, 8, 8) + text("a") * 7 + struct.pack("<Q", 2**40),
            "lista anidada": one + text("x") + struct.pack("<IIQ", 9, 9, 1),
            "tipo desconocido": one + text("x") + struct.pack("<I", 13),
        }
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        for name, data in cases.items():
            path = self.write(data + bytes(4096))
            tracemalloc.reset_peak()
            with self.subTest(name), self.assertRaises(GGUFError):
                inspect_header(path)
            self.assertLess(tracemalloc.get_traced_memory()[1], 2**22, name)

    def test_header_size_limit(self):
        with patch.object(gguf_inspector, "MAX_HEADER_BYTES", 4096):
            self.rejected(gguf([("x", 9, (8, ["abc"] * 1000)), *base()]), "tamaño permitido")
            self.rejected(gguf([("x", 8, "a" * 5000), *base()]), "tamaño permitido")

    def test_ambiguous_metadata_is_rejected(self):
        self.rejected(gguf([*base(), ("tokenizer.chat_template", 8, CVE_PAYLOAD)]), "repite")
        self.rejected(gguf([*base()[:-1], ("tokenizer.chat_template", 4, 1)]), "no es texto")
        self.rejected(gguf(base(b"\xff\xfe")), "texto válido")
        self.rejected(gguf(base(general__alignment=(4, 0))), "alineación")
        self.rejected(gguf([("general.name", 8, "x")]), "arquitectura")
        for dims in ((), (1,) * 5, (0,), (2**40, 2**40)):
            self.rejected(gguf(base(), tensors=(dims,)), "tensor no válido")

    def test_corrupt_bytes_only_raise_gguf_errors(self):
        rng = random.Random(4)
        original = gguf(base(), tensors=((64, 32), (10,)), body=64)
        path = self.root / "fuzz.gguf"
        for _ in range(1500):
            data = bytearray(original)
            for _ in range(rng.randint(1, 6)):
                data[rng.randrange(4, len(data))] = rng.choice((0, 1, 255, rng.randrange(256)))
            path.write_bytes(data[:rng.randint(8, len(data))] if rng.random() < 0.2 else data)
            try:
                inspect_header(path)
            except GGUFError:
                pass


class TemplateTests(FolderCase):
    def test_public_payload_is_quarantined(self):
        path = self.write(gguf(base(CVE_PAYLOAD)))
        self.assertEqual(inspect_model(path).status, "unsafe_template")
        with self.assertRaisesRegex(UnsafeTemplateError, "ejecución de procesos"):
            require_loadable(path)

    def test_secondary_templates_are_also_scanned(self):
        path = self.write(gguf([*base(), ("tokenizer.chat_template.tool_use", 8, CVE_PAYLOAD)]))
        self.assertEqual(inspect_header(path).status, "unsafe_template")

    def test_hidden_payloads(self):
        for template in (
            "{{ ''.__class__ }}", "{{ x.__subclasses__() }}", "{{ f.__globals__ }}", "{{ x['__builtins__'] }}",
            r"{{ ''['\x5f\x5fclass\x5f\x5f'] }}", r"{{ ''['\u005f\u005fclass'] }}", r"{{ ''['\137\137class'] }}",
            r"{{ ''['\N{LOW LINE}\N{LOW LINE}class'] }}", "{{ ''['_' ~ '_cla' + 'ss_' \"_\"] }}",
            "{{ ''[('_' ~ '_cla') ~ ('ss__')] }}", "{{ ''[('_'*2) ~ 'class'] }}", "{% set u = '_' %}{{ ''[u~u~'class'] }}",
            "{{ ''['%c%cclass'|format(95, 95)] }}", "{{ x | attr(y) }}", "{{ x|attr(y) }}", "{{ x.po\uff50en }}",
            "{{ '{0.x}'.format_map(y) }}", "{{ lipsum }}", "{{ g.gi_frame.f_back }}",
            "{% include 'x' %}", "{%- from 'x' import y %}", "{% raw %}{{ ' {% endraw %}{{ ''.__class__ }}",
        ):
            with self.subTest(template):
                self.assertTrue(scan_chat_template(template))

    def test_ordinary_templates_are_accepted(self):
        for template in (
            "", CHATML,
            "{% macro render(x) %}{{ x['function']['name'] | replace('_', ' ') }}{% endmacro %}",
            "{% set ns = namespace(found=false) %}{{ messages | selectattr('role', 'equalto', 'system') | list }}",
            "{{ raise_exception('Roles must alternate') }}{{ strftime_now('%d %b %Y') }}{{ '%s: %s' | format(a, b) }}",
            "{% if role == '_' %}{{ 'tool_call_id' + x.get('id') }}{% endif %}{{ message.content.split('</think>')[-1] }}",
        ):
            with self.subTest(template):
                self.assertEqual(scan_chat_template(template), ())

    def test_scan_time_is_bounded(self):
        for filler in ("'" + " " * 2**18, "'+" * 2**17, "_" * 2**18, "\\" * 2**18, "{%" + "-" * 2**18, "= " * 2**17):
            start = time.perf_counter()
            scan_chat_template(filler)
            self.assertLess(time.perf_counter() - start, 5, filler[:4])


class ShardTests(FolderCase):
    def shards(self, total=3, skip=(), template=CHATML):
        for index in range(total):
            split = [("split.no", 2, index), ("split.count", 2, total), ("split.tensors.count", 5, total)]
            if index + 1 not in skip:
                self.write(gguf([*(base(template) if index == 0 else []), *split]),
                           f"grande-{index + 1:05d}-of-{total:05d}.gguf")
        return self.root / f"grande-{total:05d}-of-{total:05d}.gguf"

    def test_any_part_leads_to_the_whole_model(self):
        model = require_loadable(self.shards())
        self.assertEqual((model.status, len(model.files), model.parameter_count), ("ok", 3, 3 * 2048))
        self.assertEqual(model.entry_point.name, "grande-00001-of-00003.gguf")
        self.assertEqual(model.header.architecture, "qwen2")
        self.assertEqual(model.file_size, sum(path.stat().st_size for path in self.root.iterdir()))

    def test_missing_part_is_named(self):
        path = self.shards(skip=(2,))
        model = inspect_model(path)
        self.assertEqual((model.status, model.missing_files), ("incomplete", ("grande-00002-of-00003.gguf",)))
        with self.assertRaisesRegex(GGUFError, "grande-00002-of-00003.gguf"):
            require_loadable(path)

    def test_missing_first_part(self):
        model = inspect_model(self.shards(skip=(1,)))
        self.assertEqual((model.status, model.header.architecture), ("incomplete", ""))

    def test_name_and_content_must_agree(self):
        self.shards()
        (self.root / "grande-00002-of-00003.gguf").write_bytes(
            (self.root / "grande-00003-of-00003.gguf").read_bytes())
        with self.assertRaisesRegex(GGUFError, "no corresponde"):
            inspect_model(self.root / "grande-00001-of-00003.gguf")
        renamed = self.write((self.root / "grande-00003-of-00003.gguf").read_bytes(), "otro.gguf")
        with self.assertRaisesRegex(GGUFError, "modelo dividido"):
            inspect_model(renamed)
        with self.assertRaisesRegex(GGUFError, "parte válida"):
            inspect_model(self.write(gguf(base()), "x-00004-of-00003.gguf"))

    def test_folder_groups_parts_and_reports_errors(self):
        self.shards()
        self.write(gguf(base()), "suelto.GGUF")
        self.write(gguf(base(CVE_PAYLOAD)), "malicioso.gguf")
        bad = self.write(b"GGUF", "roto.gguf")
        self.write(b"", "descarga.gguf.part")
        models, errors = inspect_folder(self.root)
        self.assertEqual([(len(model.files), model.status) for model in models],
                         [(3, "ok"), (1, "unsafe_template"), (1, "ok")])
        self.assertEqual(list(errors), [bad])
