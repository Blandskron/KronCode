import time
from django.core.management.base import BaseCommand
from django.utils import timezone
from apps.runtime.models import InferenceJob
from apps.inference.registry import registry
from apps.inference.contracts import GenerationRequest

class Command(BaseCommand):
    help = 'Inicia el AI Task Worker para procesar trabajos de inferencia en background.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--backend', 
            type=str, 
            default='mock',
            help='Nombre del backend a cargar (ej. mock, llamacpp)'
        )
        parser.add_argument(
            '--model-path', 
            type=str, 
            default='mock-model.gguf',
            help='Ruta al modelo local'
        )

    def handle(self, *args, **options):
        backend_name = options['backend']
        model_path = options['model_path']
        
        self.stdout.write(self.style.SUCCESS(f'Inicializando AI Worker con backend: {backend_name}'))
        
        BackendClass = registry.get_backend(backend_name)
        backend_instance = BackendClass()
        
        self.stdout.write('Cargando modelo en memoria...')
        try:
            backend_instance.load(model_path)
            self.stdout.write(self.style.SUCCESS('Modelo cargado correctamente.'))
        except Exception as e:
            self.stderr.write(self.style.ERROR(f'Error al cargar el modelo: {e}'))
            return

        self.stdout.write('Worker escuchando trabajos...')
        
        try:
            while True:
                # Buscar el trabajo más antiguo pendiente
                job = InferenceJob.objects.filter(status='pending').order_by('created_at').first()
                
                if job:
                    self.process_job(job, backend_instance)
                else:
                    # Polling delay
                    time.sleep(2)
        except KeyboardInterrupt:
            self.stdout.write(self.style.WARNING('\nDeteniendo AI Worker...'))
            backend_instance.unload()
            self.stdout.write(self.style.SUCCESS('Worker detenido y modelo descargado.'))

    def process_job(self, job: InferenceJob, backend):
        self.stdout.write(f'Procesando trabajo {job.id}...')
        job.status = 'running'
        job.started_at = timezone.now()
        job.save()

        try:
            req = GenerationRequest(prompt=job.prompt)
            result = backend.generate(req)
            
            if result.finish_reason == 'error':
                job.status = 'failed'
                job.error_message = result.error_message
            else:
                job.status = 'completed'
                job.result_text = result.text
                
        except Exception as e:
            job.status = 'failed'
            job.error_message = str(e)
            
        job.completed_at = timezone.now()
        job.save()
        
        if job.status == 'completed':
            self.stdout.write(self.style.SUCCESS(f'Trabajo {job.id} completado con éxito.'))
        else:
            self.stderr.write(self.style.ERROR(f'Trabajo {job.id} falló: {job.error_message}'))
