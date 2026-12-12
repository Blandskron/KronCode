import os
from dotenv import load_dotenv
from apps.core.paths import bundle_root, bundled_static_root, is_frozen, local_config_path, local_paths, model_path
from apps.core.secrets import django_secret_key

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = bundle_root()
FROZEN = is_frozen()

# Load environment variables. El bundle no lee un .env junto al ejecutable.
if not FROZEN:
    load_dotenv(BASE_DIR / '.env')
LOCAL_PATHS = local_paths()

SECRET_KEY = django_secret_key(local_config_path(), os.getenv('DJANGO_SECRET_KEY'))
DEBUG = os.getenv('DJANGO_DEBUG', 'False').lower() == 'true'
# Catálogo vivo del Design System: sólo en desarrollo, nunca en el bundle.
DESIGN_CATALOG = not FROZEN and (DEBUG or os.getenv('KRONCODE_DESIGN_CATALOG') == '1')
ALLOWED_HOSTS = [host.strip() for host in os.getenv('DJANGO_ALLOWED_HOSTS', 'localhost,127.0.0.1').split(',')]

# Inference Settings
INFERENCE_BACKEND = os.getenv('INFERENCE_BACKEND', 'llamacpp')
LLM_MODEL_PATH = str(model_path(LOCAL_PATHS, BASE_DIR))

# Application definition

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    
    # Local apps
    'apps.core',
    'apps.accounts',
    'apps.audit',
    'apps.inference',
    'apps.models_registry',
    'apps.runtime',
    'apps.chat',
    'apps.projects',
    'apps.tools',
    'apps.agents',
]

MIDDLEWARE = [
    'apps.core.middleware.SecurityHeadersAndHostMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

# Security Headers (Sprint 9.2)
SECURE_BROWSER_XSS_FILTER = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'
ASGI_APPLICATION = 'config.asgi.application'


# Database
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': LOCAL_PATHS.database,
    }
}


# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]


# Internationalization
LANGUAGE_CODE = 'es'
TIME_ZONE = os.getenv('KRONCODE_TIME_ZONE', 'UTC')
USE_I18N = True
USE_TZ = True


# Static files (CSS, JavaScript, Images)
STATIC_URL = '/static/'
# El bundle trae los estáticos ya recopilados en su carpeta de solo lectura.
STATIC_ROOT = bundled_static_root() if FROZEN else LOCAL_PATHS.static
STATICFILES_DIRS = [] if FROZEN else [BASE_DIR / 'static']

# Default primary key field type
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Custom User Model
AUTH_USER_MODEL = 'accounts.User'

# Auth Redirects
LOGIN_REDIRECT_URL = '/accounts/profile/'
LOGOUT_REDIRECT_URL = '/accounts/login/'

# Logging
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
        },
    },
    'root': {
        'handlers': ['console'],
        'level': 'INFO',
    },
}
