"""Utilitários de segurança do AuroraPet (sem dependências externas além do Werkzeug/Flask).

- Hash de senha (scrypt via Werkzeug) e política mínima de senha.
- Limite de tentativas de login (proteção contra força bruta).
- Validação de imagens por assinatura binária (não confia só na extensão).
- Normalização/validação de e-mail, CNPJ e URLs de mídia.
"""
import re
import threading
import time

from werkzeug.security import check_password_hash, generate_password_hash


class ApiError(Exception):
    """Erro de negócio/permissão com status HTTP explícito."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,}$")
UPLOAD_URL_RE = re.compile(r"^/uploads/[A-Za-z0-9_\-]{1,80}\.(jpg|jpeg|png|webp|gif)$")
ILLUSTRATION_URL_RE = re.compile(r"^/api/ilustracao-pet/\d{1,9}\.svg$")


def hash_password(password):
    return generate_password_hash(password)


def verify_password(password_hash, password):
    try:
        return check_password_hash(password_hash, password or "")
    except Exception:
        return False


def validate_password(password):
    if not isinstance(password, str) or len(password) < 8:
        raise ValueError("A senha deve ter pelo menos 8 caracteres.")
    if len(password) > 128:
        raise ValueError("A senha pode ter no máximo 128 caracteres.")
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        raise ValueError("A senha deve combinar letras e números.")
    return password


def normalize_email(email):
    email = (email or "").strip().lower()
    if not EMAIL_RE.match(email):
        raise ValueError("Informe um e-mail válido.")
    return email


def only_digits(value):
    return "".join(ch for ch in str(value or "") if ch.isdigit())


def format_cnpj(digits):
    return f"{digits[:2]}.{digits[2:5]}.{digits[5:8]}/{digits[8:12]}-{digits[12:]}"


def first_name(full_name):
    parts = (full_name or "").strip().split()
    return parts[0] if parts else ""


def detect_image_ext(head):
    """Retorna a extensão real do arquivo a partir dos primeiros bytes, ou None."""
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head.startswith(b"GIF87a") or head.startswith(b"GIF89a"):
        return ".gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    return None


def clean_media_url(url):
    """Aceita somente mídia hospedada pelo próprio sistema (upload ou ilustração)."""
    url = (url or "").strip()
    if not url:
        return None
    if UPLOAD_URL_RE.match(url) or ILLUSTRATION_URL_RE.match(url):
        return url
    return None


def csv_safe(value):
    """Evita injeção de fórmulas ao abrir CSV no Excel."""
    text = "" if value is None else str(value)
    if text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


class LoginThrottle:
    """Bloqueio temporário após falhas consecutivas (em memória, por IP + e-mail)."""

    MAX_FAILS = 5
    LOCK_SECONDS = 60

    def __init__(self):
        self._lock = threading.Lock()
        self._data = {}

    def remaining_lock(self, key):
        with self._lock:
            record = self._data.get(key)
            if record and record[1] > time.time():
                return int(record[1] - time.time()) + 1
            return 0

    def register_failure(self, key):
        with self._lock:
            fails, locked_until = self._data.get(key, (0, 0))
            if locked_until and locked_until <= time.time():
                fails, locked_until = 0, 0
            fails += 1
            if fails >= self.MAX_FAILS:
                locked_until = time.time() + self.LOCK_SECONDS
                fails = 0
            self._data[key] = (fails, locked_until)

    def register_success(self, key):
        with self._lock:
            self._data.pop(key, None)
