# Matriz de Compatibilidad Multiplataforma y de Hardware — KronCode

> **Documento:** Matriz Verificable de Sistemas Operativos, Arquitecturas, Aceleradores de Inferencia y Niveles de Soporte
> **Versión:** 1.1 (estado actualizado al 2026-12-11)
> **Fecha:** 2026-12-10
> **Alcance:** Matriz objetivo de distribución. Las plataformas verificadas se documentan con evidencia en los archivos de fase del [roadmap](../roadmap/ROADMAP.md).
> **Declaración de Transparencia:** Conforme a las reglas de ingeniería de KronCode, **ninguna combinación se declara "Validada en Producción" antes de ejecutar su prueba real en el pipeline o hardware físico**. Esta matriz define el nivel de soporte arquitectónico diseñado y la etapa exacta en que cada combinación pasa por validación obligatoria.

---

## 1. Matriz de Sistemas Operativos y Arquitecturas Desktop

| Sistema Operativo | Arquitectura | Versión Mínima Soportada | WebView Nativo (`pywebview`) | Terminal Backend | Sandboxing `Autonomous Mode` | Formato de Distribución | Tier / Prioridad | Estado Actual → Etapa de Validación |
|---|---|---|---|---|---|---|---|---|
| **Windows** | `x64` (`AMD64`) | Windows 10 (21H2+) / Windows 11 | Microsoft Edge WebView2 | ConPTY (`pywinpty`) | Job Objects + Git Worktree *(comandos libres requieren aprobación)* | Instalador `.exe` (Inno Setup) + `.zip` | **Tier 1 (P0)** | En validación (**Etapa 2**): launcher, servidor, supervisor y ventana WebView2 probados en Windows 11 x64; instalador, bundle y ventana probados en el runner Windows Server 2025. Smart App Control bloquea el ejecutable sin firma |
| **Linux** | `x64` (`x86_64`) | Ubuntu 22.04+, Debian 12+, Fedora 39+ (`glibc >= 2.35`) | WebKitGTK 4.1 (`PyGObject`) | POSIX PTY (`ptyprocess`) | `bubblewrap` / Landlock + `--unshare-net` + Git Worktree | `.AppImage` y `.deb` | **Tier 1 (P0)** | En validación (**Etapa 2**): pruebas del launcher, servidor y supervisor aprobadas; `.deb`, AppImage y ventana probados en Ubuntu 22.04; arranque sin interfaz del `.deb` en Debian 12 y Ubuntu 24.04. Fedora sin probar |
| **macOS** | `arm64` (Apple Silicon M1–M4) | macOS 13 Ventura+ | Apple WKWebView (`pyobjc`) | POSIX PTY (`ptyprocess`) | Seatbelt (`sandbox-exec`) + Git Worktree | `.dmg` (`KronCode.app` firmado/notarizado) | **Tier 1 (P1)** | Planificado → **Etapa 2 / Etapa 12** (Runner `macos-14`/`15` ARM64 CI) |
| **Linux** | `arm64` (`aarch64`) | Ubuntu 22.04+ ARM64 / Debian 12+ ARM64 | WebKitGTK 4.1 | POSIX PTY (`ptyprocess`) | `bubblewrap` / Landlock + Git Worktree | `.AppImage` y `.deb` | **Tier 2 (P2)** | Planificado → **Etapa 12** (Runner `ubuntu-24.04-arm` CI) |
| **Windows** | `ARM64` | Windows 11 ARM64 (Snapdragon X / VM) | Edge WebView2 ARM64 | ConPTY (`pywinpty`) | Job Objects + Git Worktree | Instalador `.exe` | **Tier 2 (P2)** | Planificado → **Etapa 12** (Sujeto a disponibilidad de wheels nativos `pywinpty`/runtimes ARM64; fallback documentado x64 Prism si falta algún wheel) |
| **macOS** | `x86_64` (Intel) | macOS 13 Ventura+ | Apple WKWebView | POSIX PTY (`ptyprocess`) | Seatbelt + Git Worktree | `.dmg` (`x86_64`) | **Tier 3 (P3)** | Planificado → **Etapa 12** (Solo inferencia CPU local + Proveedores Remotos) |

---

## 2. Matriz de Motores de Aceleración de Hardware Local (GGUF)

| Backend de Aceleración | Hardware Objetivo | Sistemas Operativos Aplicables | Requisitos del Host | Mecanismo de Entrega en KronCode | Estrategia de Fallback | Estado de Validación |
|---|---|---|---|---|---|---|
| **CPU (SIMD: AVX2 / AVX-512 / ARM NEON)** | Cualquier procesador moderno 64-bit | Windows, Linux, macOS | Mínimo 8 GB RAM (recomendado 16+ GB RAM) | **Incluido de base** (`llama-server` CPU + `mmap`) | Nivel base universal (si falta AVX2, binario genérico x86-64/NEON) | Verificada con `llama-cpp-python` en Windows. El adaptador de `llama-server` está implementado y probado sólo con un servidor simulado |
| **Vulkan 1.2+** | GPUs NVIDIA, AMD Radeon e Intel Arc / Iris Xe | Windows (`x64`/`ARM64`), Linux (`x64`/`arm64`) | Driver gráfico estándar con soporte Vulkan 1.2+ (sin exigir CUDA Toolkit ni ROCm gigante) | Pack ligero prioritario multi-GPU (~20 MB) | Si `llama-server` Vulkan falla al iniciar o falta VRAM → **Fallback automático a CPU** | Detección probada con una Intel Iris Xe en Windows; inferencia sin probar |
| **NVIDIA CUDA (12.x)** | NVIDIA RTX serie 20/30/40/50 y GTX 16xx+ (Compute >= 6.1) | Windows `x64`, Linux `x64` | Driver NVIDIA actualizado compatible con CUDA 12 | Runtime Pack descargable bajo demanda en `user_data_dir/runtimes/cuda12` | Si driver < CUDA 12 → Prueba Vulkan → **Fallback a CPU** | Detección implementada, sin probar con una tarjeta real. El pack descargable sigue planificado |
| **Apple Metal** | Apple Silicon M1, M2, M3, M4 (Memoria Unificada) | macOS `arm64` | macOS 13+ | **Incluido de serie** en el bundle `KronCode.app` ARM64 | Si falla shader Metal → **Fallback a CPU ARM NEON** | Detección implementada, sin probar en un Mac. Inclusión en el bundle → **Etapa 12** |
| **AMD ROCm (HIP)** | GPUs AMD Radeon / Instinct soportadas oficialmente por ROCm | Linux `x64` (y Windows HIP en GPUs soportadas) | Runtime ROCm 6.x instalado en el sistema | Runtime Pack opcional `rocm` (en Windows/GPUs Radeon de consumo se recomienda **Vulkan** por mayor cobertura de modelos) | Si ROCm no soporta la tarjeta (`gfx` no listado) → **Vulkan** → **CPU** | Detección implementada, sin probar con una tarjeta real. Pack → **Etapa 12** |
| **Intel SYCL** | Intel Arc / Data Center GPU Max | Windows `x64`, Linux `x64` | Requiere Intel oneAPI Base Toolkit preinstalado por el usuario | Experimental / BYOE; para usuarios finales con GPU Intel se recomienda **Vulkan** de fábrica | **Vulkan** → **CPU** | Evaluado (Opcional en **Etapa 13**, solo se habilita si oneAPI está presente y validado) |

---

## 3. Guía de Recomendación Automática de Modelos por Recursos Reales (`Hardware Manager`)

Orientación para elegir un modelo. KronCode no aplica esta tabla: calcula el ajuste de cada modelo con la memoria libre (`apps/inference/optimizer.py`).

| Perfil Detectado en el Equipo | Memoria Disponible para IA | Recomendación Local GGUF Predeterminada | `n_ctx` Seguro Sugerido | Advertencia del Sistema |
|---|---|---|---|---|
| **Equipo Ligero (< 8 GB RAM total, sin GPU dedicada)** | < 4.5 GB libres | Modelos **1.5B – 3B** (`Q4_K_M`, ~1.1–2.0 GB) o **Proveedores Remotos BYOK** | `4096` | Bloquea carga directa de modelos >= 7B y sugiere modelo ligero o conexión remota explícita. |
| **Laptop Estándar (16 GB RAM, CPU / iGPU)** | ~8–10 GB RAM libres | Modelos **7B – 8B** (`Q4_K_M`, ~4.7 GB) | `8192` | Advierte latencia moderada en prompts largos; activa *Repo-Map* compacto en `Context Engine`. |
| **Workstation GPU Media (16–32 GB RAM + 8 GB VRAM)** | 8 GB VRAM + RAM host | Modelos **7B – 8B (`Q5_K_M`/`Q6_K` 100 % en VRAM)** o **14B (`Q4_K_M` híbrido GPU+CPU)** | `8192` – `16384` | Ajusta `n_gpu_layers` al 100 % para 7B–8B (máxima velocidad > 40 tok/s) o reparto parcial para 14B. |
| **Workstation Alta / Apple Silicon (32–64+ GB RAM Unificada o >= 16–24 GB VRAM)** | >= 16–48 GB para IA | Modelos **14B – 32B+** (`Q4_K_M` / `Q5_K_M`, ej. Qwen2.5-Coder-32B) + Modelo Embeddings local activo | `16384` – `32768` | Habilita perfiles multiagente locales completos y caché KV extendida. |
