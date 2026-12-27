import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def _lista(nome, padrao=""):
    return [v.strip() for v in os.environ.get(nome, padrao).split(",") if v.strip()]


DEBUG = os.environ.get("DEPURAR", "0") == "1"
SECRET_KEY = os.environ.get("CHAVE_SECRETA", "")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("Defina CHAVE_SECRETA no ambiente quando DEPURAR=0.")
    SECRET_KEY = "insegura-so-para-desenvolvimento"

# `localhost` vale sempre: é o nome usado pelas verificações de saúde.
ALLOWED_HOSTS = [*_lista("HOSTS_PERMITIDOS", "127.0.0.1"), "localhost"]
CSRF_TRUSTED_ORIGINS = _lista("ORIGENS_CONFIAVEIS")

# Só o Compose liga: lá o Caddy sobrescreve o cabeçalho que vier de fora.
if os.environ.get("ATRAS_DO_PROXY", "0") == "1":
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "contas",
    "cadastros",
    "refeicoes",
    "cardapios",
    "relatorios",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "contas.middleware.exige_troca_da_senha_provisoria",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "contas.menu.contexto",
            ],
        },
    },
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("BANCO_NOME", "refeitorio"),
        "USER": os.environ.get("BANCO_USUARIO", "refeitorio"),
        "PASSWORD": os.environ.get("BANCO_SENHA", ""),
        "HOST": os.environ.get("BANCO_HOST", "localhost"),
        "PORT": os.environ.get("BANCO_PORTA", "5432"),
        # Cada cópia de trabalho dos specs em paralelo usa o seu.
        "TEST": {"NAME": os.environ.get("BANCO_TESTE_NOME", "teste_refeitorio")},
    }
}

AUTH_USER_MODEL = "contas.Usuario"
LOGIN_URL = "/entrar/"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": f"django.contrib.auth.password_validation.{nome}"}
    for nome in (
        "UserAttributeSimilarityValidator",
        "MinimumLengthValidator",
        "CommonPasswordValidator",
        "NumericPasswordValidator",
    )
]

LANGUAGE_CODE = "pt-br"
TIME_ZONE = "America/Fortaleza"
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

# Fotos do cardápio. Sem MEDIA_URL: quem entrega é uma view, só para quem está logado.
MEDIA_ROOT = os.environ.get("PASTA_FOTOS") or BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# "Quase nunca almoça": menos que este percentual dos dias com refeição.
RELATORIO_LIMITE_QUASE_NUNCA = int(
    os.environ.get("RELATORIO_LIMITE_QUASE_NUNCA") or "20"
)

# Só acrescenta: cada exportação de dados de aluno sai no console. O resto é o do Django.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {
        "relatorios.views_dia": {"handlers": ["console"], "level": "INFO"},
        "relatorios.views": {"handlers": ["console"], "level": "INFO"},
    },
}
