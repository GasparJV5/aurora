import csv
import html
import io
import os
import secrets
import sqlite3
import uuid
from datetime import date
from urllib.parse import quote_plus

from flask import (
    Flask,
    Response,
    g,
    jsonify,
    render_template,
    request,
    send_from_directory,
    session,
)

import security as sec
from db_engine import get_db, haversine_km, init_db, resolve_db_path, seed_demo_data
from security import ApiError

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

VERSION = "2.1.1"

DOMESTIC_SPECIES = ("Cão", "Gato", "Outro doméstico")
WILD_SPECIES = (
    "Ave silvestre",
    "Primata (sagui/macaco)",
    "Réptil (cobra/jabuti/iguana)",
    "Preguiça / Tamanduá",
    "Gambá / Timbu",
    "Outro silvestre",
)
WILD_EMOJI = {
    "Ave silvestre": "🦜",
    "Primata (sagui/macaco)": "🐒",
    "Réptil (cobra/jabuti/iguana)": "🦎",
    "Preguiça / Tamanduá": "🦥",
    "Gambá / Timbu": "🦡",
    "Outro silvestre": "🦉",
}
RESGATE_FINALIZADO = ("Recolhido pela ONG", "Resgatado por Órgão Ambiental")
STATUS_ONG_EDITAVEIS = ("Disponível", "Em Tratamento", "Triagem inicial", "Indisponível")
STATUS_SILVESTRE = ("Órgão Ambiental Acionado", "Resgatado por Órgão Ambiental")
STATUS_CAMPANHA = ("Planejada", "Ativa", "Concluída", "Encerrada")

PUBLIC_PREFIXES = ("/static/", "/uploads/", "/api/ilustracao-pet/", "/api/auth/")
PUBLIC_PATHS = ("/", "/health", "/favicon.ico")
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024  # 8 MB
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("AURORA_COOKIE_SECURE") == "1"
app.config["PERMANENT_SESSION_LIFETIME"] = 60 * 60 * 8  # 8 horas

login_throttle = sec.LoginThrottle()
DUMMY_HASH = sec.hash_password("aurora-dummy-password-1")


def _load_secret_key():
    env_key = os.environ.get("FLASK_SECRET_KEY")
    if env_key:
        return env_key
    key_path = os.path.join(BASE_DIR, ".secret_key")
    if os.path.exists(key_path):
        with open(key_path, "r", encoding="utf-8") as fh:
            value = fh.read().strip()
            if value:
                return value
    value = secrets.token_hex(32)
    with open(key_path, "w", encoding="utf-8") as fh:
        fh.write(value)
    return value


app.secret_key = _load_secret_key()

_READY_PATHS = set()


def ensure_ready():
    path = resolve_db_path()
    if path in _READY_PATHS:
        return
    init_db(path)
    seed_demo_data(path, force=False)
    _READY_PATHS.add(path)


def demo_enabled():
    return os.environ.get("AURORA_DEMO_MODE", "1") != "0"


# ---------------------------------------------------------------------------
# Utilitários de validação / permissão
# ---------------------------------------------------------------------------
def clean_text(value, max_len, label="Campo", required=False):
    text = (value or "").strip() if isinstance(value, str) or value is None else str(value).strip()
    if required and not text:
        raise ValueError(f"{label} é obrigatório.")
    if len(text) > max_len:
        raise ValueError(f"{label} deve ter no máximo {max_len} caracteres.")
    return text


def to_float(value, label, low=None, high=None):
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label} inválido.")
    if number != number or (low is not None and number < low) or (high is not None and number > high):
        raise ValueError(f"{label} fora do intervalo permitido.")
    return number


def to_int(value, label, low=None, high=None):
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label} inválido.")
    if (low is not None and number < low) or (high is not None and number > high):
        raise ValueError(f"{label} fora do intervalo permitido.")
    return number


def need_user():
    if not g.user:
        raise ApiError("Faça login para continuar.", 401)
    return g.user


def need_ong():
    user = need_user()
    if user["tipo"] != "ONG" or not user["id_ong"]:
        raise ApiError("Ação exclusiva para contas ONG.", 403)
    return user


def need_cidadao():
    user = need_user()
    if user["tipo"] != "CIDADAO":
        raise ApiError("Ação exclusiva para contas de cidadão/adotante.", 403)
    return user


def can_edit_pet(user, pet):
    if not user or not pet:
        return False
    if user["tipo"] == "ONG":
        return pet["id_ong"] is not None and pet["id_ong"] == user["id_ong"]
    return pet["id_usuario_tutor"] is not None and pet["id_usuario_tutor"] == user["id_usuario"]


def get_pet_or_404(conn, id_pet):
    pet = conn.execute("SELECT * FROM Pet WHERE id_pet = ?", (id_pet,)).fetchone()
    if not pet:
        raise ApiError("Pet não encontrado.", 404)
    return pet


def public_user(user):
    if not user:
        return None
    return {
        "id_usuario": user["id_usuario"],
        "nome": user["nome"],
        "email": user["email"],
        "tipo": user["tipo"],
        "id_ong": user["id_ong"],
        "ong_nome": user.get("ong_nome"),
    }


def build_maps_route_url(lat, lng, endereco=""):
    if lat is not None and lng is not None:
        return f"https://www.google.com/maps/dir/?api=1&destination={lat},{lng}"
    return f"https://www.google.com/maps/search/?api=1&query={quote_plus(endereco or '')}"


def tel_href(telefone):
    digits = sec.only_digits(telefone)
    if 2 <= len(digits) <= 13 and not any(ch.isalpha() for ch in (telefone or "")):
        return f"tel:{digits}"
    return None


def enrich_ong(row_dict, ref_lat=None, ref_lng=None):
    cap = max(int(row_dict.get("capacidade_maxima") or 1), 1)
    occ = max(int(row_dict.get("vagas_ocupadas") or 0), 0)
    row_dict["vagas_disponiveis"] = max(cap - occ, 0)
    row_dict["taxa_ocupacao_pct"] = round((occ / cap) * 100.0, 1)
    row_dict["rota_url"] = build_maps_route_url(
        row_dict.get("latitude"), row_dict.get("longitude"), row_dict.get("endereco", "")
    )
    if ref_lat is not None and ref_lng is not None:
        row_dict["distancia_km"] = haversine_km(
            ref_lat, ref_lng, row_dict["latitude"], row_dict["longitude"]
        )
    return row_dict


def enrich_orgao(row_dict, ref_lat=None, ref_lng=None):
    row_dict["rota_url"] = build_maps_route_url(
        row_dict.get("latitude"), row_dict.get("longitude"), row_dict.get("endereco", "")
    )
    row_dict["tel_href"] = tel_href(row_dict.get("telefone"))
    if ref_lat is not None and ref_lng is not None:
        row_dict["distancia_km"] = haversine_km(
            ref_lat, ref_lng, row_dict["latitude"], row_dict["longitude"]
        )
    return row_dict


def find_best_ong(conn, lat, lng):
    ongs = [
        enrich_ong(dict(r), lat, lng)
        for r in conn.execute("SELECT * FROM Ong ORDER BY id_ong").fetchall()
    ]
    if not ongs:
        return None, []
    ongs_sorted = sorted(ongs, key=lambda o: o.get("distancia_km", 999999))
    com_vaga = [o for o in ongs_sorted if o["vagas_disponiveis"] > 0]
    return (com_vaga[0] if com_vaga else ongs_sorted[0]), ongs_sorted


def find_orgaos(conn, lat, lng):
    orgaos = [
        enrich_orgao(dict(r), lat, lng)
        for r in conn.execute("SELECT * FROM Orgao_Ambiental ORDER BY id_orgao").fetchall()
    ]
    return sorted(orgaos, key=lambda o: o.get("distancia_km", 999999))


def pet_foto(row):
    return row.get("foto_url") or f"/api/ilustracao-pet/{row['id_pet']}.svg"


# ---------------------------------------------------------------------------
# Ciclo de requisição: sessão, autenticação, CSRF e cabeçalhos de segurança
# ---------------------------------------------------------------------------
def is_public(path):
    return path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES)


@app.before_request
def guard_request():
    ensure_ready()
    g.user = None
    uid = session.get("uid")
    if uid:
        with get_db() as conn:
            row = conn.execute(
                """
                SELECT u.*, o.nome AS ong_nome
                FROM Usuario u
                LEFT JOIN Ong o ON o.id_ong = u.id_ong
                WHERE u.id_usuario = ? AND u.ativo = 1
                """,
                (uid,),
            ).fetchone()
        if row:
            g.user = dict(row)
        else:
            session.clear()

    if request.path.startswith("/api/") and request.method not in SAFE_METHODS:
        sent = request.headers.get("X-CSRF-Token", "")
        expected = session.get("csrf", "")
        if not sent or not expected or not secrets.compare_digest(sent, expected):
            return jsonify({"erro": "Sessão expirada ou requisição inválida. Recarregue a página."}), 403

    if is_public(request.path):
        return None
    if g.user is None:
        return jsonify({"erro": "Faça login para continuar.", "login": True}), 401
    return None


@app.after_request
def security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "geolocation=(self), camera=(self)")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; "
        "img-src 'self' data: blob: https://tile.openstreetmap.org https://*.tile.openstreetmap.org https://*.basemaps.cartocdn.com; "
        "style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; "
        "frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
    )
    if request.path.startswith("/api/") and response.mimetype == "application/json":
        response.headers["Cache-Control"] = "no-store"
    return response


@app.errorhandler(ApiError)
def handle_api_error(exc):
    return jsonify({"erro": exc.message}), exc.status


@app.errorhandler(ValueError)
def handle_value_error(exc):
    return jsonify({"erro": str(exc)}), 400


@app.errorhandler(sqlite3.IntegrityError)
def handle_integrity_error(exc):
    return jsonify({"erro": "Registro duplicado ou inválido para esta operação."}), 409


@app.errorhandler(413)
def handle_too_large(exc):
    return jsonify({"erro": "Arquivo muito grande (máximo 8 MB)."}), 413


# ---------------------------------------------------------------------------
# Páginas, saúde e mídia
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/health")
def health():
    return jsonify({"status": "ok", "service": "aurorapet-ecossistema", "version": VERSION})


@app.route("/favicon.ico")
def favicon():
    return send_from_directory(os.path.join(BASE_DIR, "static", "img"), "favicon.svg", mimetype="image/svg+xml")


@app.route("/uploads/<path:filename>")
def serve_upload(filename):
    return send_from_directory(UPLOAD_DIR, filename)


@app.route("/api/upload", methods=["POST"])
def upload_photo():
    need_user()
    file = request.files.get("foto")
    if not file or not file.filename:
        raise ValueError("Selecione ou fotografe uma imagem válida.")
    head = file.stream.read(16)
    file.stream.seek(0)
    ext = sec.detect_image_ext(head)
    if not ext:
        raise ValueError("O arquivo não é uma imagem válida (use JPG, PNG, WEBP ou GIF).")
    safe_name = f"pet_{uuid.uuid4().hex[:16]}{ext}"
    file.save(os.path.join(UPLOAD_DIR, safe_name))
    return jsonify({"url": f"/uploads/{safe_name}", "filename": safe_name}), 201


@app.route("/api/ilustracao-pet/<int:id_pet>.svg")
def pet_svg_portrait(id_pet):
    with get_db() as conn:
        pet = conn.execute(
            "SELECT nome, especie, status_adocao, categoria FROM Pet WHERE id_pet = ?",
            (id_pet,),
        ).fetchone()

    nome = html.escape(pet["nome"] if pet else f"Pet #{id_pet}")
    especie = pet["especie"] if pet else "Cão"
    status = html.escape(pet["status_adocao"] if pet else "AuroraPet")
    categoria = pet["categoria"] if pet else "DOMESTICO"

    if categoria == "SILVESTRE" or especie not in ("Cão", "Gato"):
        emoji = WILD_EMOJI.get(especie, "🐰" if categoria != "SILVESTRE" else "🦉")
        bg_a, bg_b = ("#064E3B", "#0E7490") if categoria == "SILVESTRE" else ("#1E3A8A", "#6D28D9")
        svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 500 380" width="500" height="380">
      <defs><linearGradient id="w{id_pet}" x1="0" y1="0" x2="1" y2="1">
        <stop offset="0%" stop-color="{bg_a}"/><stop offset="100%" stop-color="{bg_b}"/></linearGradient></defs>
      <rect width="500" height="380" fill="url(#w{id_pet})"/>
      <circle cx="250" cy="170" r="118" fill="#FFFFFF" opacity="0.14"/>
      <text x="250" y="218" text-anchor="middle" font-size="150">{emoji}</text>
      <rect x="22" y="20" width="230" height="32" rx="16" fill="#020617" opacity="0.55"/>
      <text x="137" y="41" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="13" font-weight="700" fill="#FFFFFF">{status}</text>
      <text x="250" y="346" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="24" font-weight="800" fill="#F8FAFC">{nome}</text>
    </svg>"""
        return Response(svg, mimetype="image/svg+xml")

    is_cat = especie == "Gato"
    palettes = [
        ("#FFF3E0", "#D9822B", "#8C4A08", "#FFE0B2"),
        ("#E8F5E9", "#5C6BC0", "#283593", "#C5CAE9"),
        ("#F3E5F5", "#424242", "#1B1B1B", "#EEEEEE"),
        ("#E0F7FA", "#78909C", "#37474F", "#CFD8DC"),
        ("#FFF8E1", "#B87333", "#5D3A1A", "#F5CBA7"),
        ("#FCE4EC", "#F5F5F5", "#BDBDBD", "#FFFFFF"),
        ("#EDE7F6", "#D48B45", "#4E342E", "#FFE0B2"),
    ]
    bg, fur, dark, muzzle = palettes[(id_pet - 1) % len(palettes)]

    if is_cat:
        ears_svg = f"""
        <polygon points="135,140 160,72 205,122" fill="{fur}" stroke="{dark}" stroke-width="4" stroke-linejoin="round"/>
        <polygon points="365,140 340,72 295,122" fill="{fur}" stroke="{dark}" stroke-width="4" stroke-linejoin="round"/>
        <polygon points="150,130 165,88 192,120" fill="#F8BBD0"/>
        <polygon points="350,130 335,88 308,120" fill="#F8BBD0"/>
        """
        whiskers_svg = f"""
        <line x1="125" y1="205" x2="185" y2="212" stroke="{dark}" stroke-width="3" stroke-linecap="round"/>
        <line x1="122" y1="222" x2="185" y2="222" stroke="{dark}" stroke-width="3" stroke-linecap="round"/>
        <line x1="375" y1="205" x2="315" y2="212" stroke="{dark}" stroke-width="3" stroke-linecap="round"/>
        <line x1="378" y1="222" x2="315" y2="222" stroke="{dark}" stroke-width="3" stroke-linecap="round"/>
        """
    else:
        ears_svg = f"""
        <ellipse cx="145" cy="175" rx="34" ry="62" transform="rotate(16 145 175)" fill="{dark}"/>
        <ellipse cx="355" cy="175" rx="34" ry="62" transform="rotate(-16 355 175)" fill="{dark}"/>
        """
        whiskers_svg = '<path d="M 236 236 Q 250 256 264 236" fill="#F06292"/>'

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 500 380" width="500" height="380">
      <defs>
        <linearGradient id="g{id_pet}" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stop-color="{bg}"/>
          <stop offset="100%" stop-color="#FFFFFF"/>
        </linearGradient>
      </defs>
      <rect width="500" height="380" fill="url(#g{id_pet})"/>
      <circle cx="250" cy="195" r="138" fill="#FFFFFF" opacity="0.72"/>
      {ears_svg}
      <ellipse cx="250" cy="192" rx="102" ry="88" fill="{fur}" stroke="{dark}" stroke-width="4"/>
      <ellipse cx="250" cy="218" rx="52" ry="38" fill="{muzzle}"/>
      <circle cx="210" cy="175" r="11" fill="#1F2937"/>
      <circle cx="290" cy="175" r="11" fill="#1F2937"/>
      <circle cx="206" cy="171" r="3.8" fill="#FFFFFF"/>
      <circle cx="286" cy="171" r="3.8" fill="#FFFFFF"/>
      <ellipse cx="250" cy="204" rx="14" ry="10" fill="#263238"/>
      <path d="M 250 214 L 250 227 M 232 228 Q 250 242 268 228" stroke="#263238" stroke-width="4" fill="none" stroke-linecap="round"/>
      {whiskers_svg}
      <rect x="192" y="274" width="116" height="18" rx="9" fill="#0D9488"/>
      <circle cx="250" cy="296" r="11" fill="#F59E0B" stroke="#FFFFFF" stroke-width="2"/>
      <rect x="22" y="20" width="190" height="32" rx="16" fill="#0F766E" opacity="0.9"/>
      <text x="117" y="41" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="13" font-weight="700" fill="#FFFFFF">{status}</text>
      <text x="250" y="346" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="24" font-weight="800" fill="#1E293B">{nome}</text>
    </svg>"""
    return Response(svg, mimetype="image/svg+xml")


# ---------------------------------------------------------------------------
# Autenticação
# ---------------------------------------------------------------------------
def start_session(id_usuario):
    session.clear()
    session["uid"] = id_usuario
    session["csrf"] = secrets.token_urlsafe(32)
    session.permanent = True


def me_payload(user):
    token = session.get("csrf")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf"] = token
    return {
        "autenticado": bool(user),
        "csrf_token": token,
        "usuario": public_user(user),
        "demo_habilitado": demo_enabled(),
        "versao": VERSION,
    }


def load_user_by_id(conn, id_usuario):
    row = conn.execute(
        """
        SELECT u.*, o.nome AS ong_nome FROM Usuario u
        LEFT JOIN Ong o ON o.id_ong = u.id_ong WHERE u.id_usuario = ?
        """,
        (id_usuario,),
    ).fetchone()
    return dict(row) if row else None


@app.route("/api/auth/me")
def auth_me():
    return jsonify(me_payload(g.user))


@app.route("/api/auth/login", methods=["POST"])
def auth_login():
    data = request.get_json(silent=True) or {}
    email = sec.normalize_email(data.get("email"))
    senha = data.get("senha") or ""
    key = f"{request.remote_addr}|{email}"
    wait = login_throttle.remaining_lock(key)
    if wait:
        raise ApiError(f"Muitas tentativas. Aguarde {wait}s e tente novamente.", 429)

    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM Usuario WHERE email = ? AND ativo = 1", (email,)
        ).fetchone()
    stored_hash = row["senha_hash"] if row else DUMMY_HASH
    valid = sec.verify_password(stored_hash, senha)
    if not row or not valid:
        login_throttle.register_failure(key)
        raise ApiError("E-mail ou senha incorretos.", 401)

    login_throttle.register_success(key)
    start_session(row["id_usuario"])
    with get_db() as conn:
        user = load_user_by_id(conn, row["id_usuario"])
    return jsonify(me_payload(user))


@app.route("/api/auth/registro", methods=["POST"])
def auth_registro():
    data = request.get_json(silent=True) or {}
    tipo = (data.get("tipo") or "CIDADAO").strip().upper()
    if tipo not in ("CIDADAO", "ONG"):
        raise ValueError("Tipo de conta inválido.")
    nome = clean_text(data.get("nome"), 120, "Nome", required=True)
    if len(nome) < 2:
        raise ValueError("Informe seu nome completo.")
    email = sec.normalize_email(data.get("email"))
    senha = sec.validate_password(data.get("senha"))

    with get_db() as conn:
        if conn.execute("SELECT 1 FROM Usuario WHERE email = ?", (email,)).fetchone():
            raise ApiError("Este e-mail já possui cadastro.", 409)

        id_ong = None
        if tipo == "ONG":
            ong = data.get("ong") or {}
            cnpj_digits = sec.only_digits(ong.get("cnpj"))
            if len(cnpj_digits) != 14:
                raise ValueError("Informe um CNPJ válido com 14 dígitos.")
            cnpj = sec.format_cnpj(cnpj_digits)
            if conn.execute("SELECT 1 FROM Ong WHERE cnpj = ?", (cnpj,)).fetchone():
                raise ApiError("Já existe uma ONG cadastrada com este CNPJ.", 409)
            capacidade = to_int(ong.get("capacidade_maxima") or 20, "Capacidade", 1, 5000)
            cur = conn.execute(
                """
                INSERT INTO Ong (
                    nome, cnpj, bairro, cidade, endereco, latitude, longitude, telefone,
                    whatsapp, horario_recepcao, capacidade_maxima, vagas_ocupadas, status_recepcao,
                    chave_pix, como_doar, insumos_prioritarios, sobre
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 'Recepção Aberta', ?, ?, ?, ?)
                """,
                (
                    clean_text(ong.get("nome"), 150, "Nome da ONG", True),
                    cnpj,
                    clean_text(ong.get("bairro"), 80, "Bairro", True),
                    clean_text(ong.get("cidade") or "Recife - PE", 80, "Cidade"),
                    clean_text(ong.get("endereco"), 255, "Endereço", True),
                    to_float(ong.get("latitude", -8.0578), "Latitude", -90, 90),
                    to_float(ong.get("longitude", -34.8829), "Longitude", -180, 180),
                    clean_text(ong.get("telefone"), 25, "Telefone", True),
                    clean_text(ong.get("whatsapp"), 25, "WhatsApp"),
                    clean_text(ong.get("horario_recepcao") or "Seg a Sáb • 09h às 17h", 120, "Horário"),
                    capacidade,
                    clean_text(ong.get("chave_pix"), 120, "Chave PIX", True),
                    "PIX institucional e entrega presencial de insumos.",
                    "Ração, medicamentos e materiais de higiene",
                    clean_text(ong.get("sobre"), 1000, "Sobre a ONG"),
                ),
            )
            id_ong = cur.lastrowid

        cur_user = conn.execute(
            "INSERT INTO Usuario (nome, email, senha_hash, tipo, id_ong) VALUES (?, ?, ?, ?, ?)",
            (nome, email, sec.hash_password(senha), tipo, id_ong),
        )
        new_id = cur_user.lastrowid
        user = load_user_by_id(conn, new_id)

    start_session(new_id)
    return jsonify(me_payload(user)), 201


@app.route("/api/auth/demo", methods=["POST"])
def auth_demo():
    if not demo_enabled():
        raise ApiError("O acesso de demonstração está desativado neste ambiente.", 403)
    data = request.get_json(silent=True) or {}
    perfil = (data.get("perfil") or "").strip().lower()
    if perfil == "adotante":
        email = "adotante@demo.aurorapet.org"
    elif perfil == "cidadao":
        email = "cidadao@demo.aurorapet.org"
    elif perfil == "ong":
        id_ong = to_int(data.get("id_ong") or 1, "ONG", 1, 4)
        email = f"ong{id_ong}@demo.aurorapet.org"
    else:
        raise ValueError("Perfil de demonstração inválido.")
    with get_db() as conn:
        row = conn.execute("SELECT id_usuario FROM Usuario WHERE email = ?", (email,)).fetchone()
        if not row:
            raise ApiError("Conta de demonstração indisponível.", 404)
        user = load_user_by_id(conn, row["id_usuario"])
    start_session(user["id_usuario"])
    return jsonify(me_payload(user))


@app.route("/api/auth/logout", methods=["POST"])
def auth_logout():
    session.clear()
    return jsonify({"mensagem": "Sessão encerrada."})


# ---------------------------------------------------------------------------
# Indicadores
# ---------------------------------------------------------------------------
@app.route("/api/resumo")
def api_resumo():
    with get_db() as conn:
        one = lambda sql, *p: conn.execute(sql, p).fetchone()["c"]  # noqa: E731
        ongs_stats = conn.execute(
            """
            SELECT COUNT(*) AS total_ongs,
                   COALESCE(SUM(capacidade_maxima), 0) AS cap_total,
                   COALESCE(SUM(vagas_ocupadas), 0) AS ocup_total
            FROM Ong
            """
        ).fetchone()
        payload = {
            "total_pets": one("SELECT COUNT(*) AS c FROM Pet"),
            "pets_disponiveis": one(
                "SELECT COUNT(*) AS c FROM Pet WHERE status_adocao = 'Disponível' AND categoria = 'DOMESTICO'"
            ),
            "pets_adotados": one("SELECT COUNT(*) AS c FROM Pet WHERE status_adocao = 'Adotado'"),
            "sinalizacoes_rua_total": one("SELECT COUNT(*) AS c FROM Sinalizacao_Rua"),
            "sinalizacoes_aguardando": one(
                """
                SELECT COUNT(*) AS c FROM Sinalizacao_Rua
                WHERE categoria = 'DOMESTICO' AND status_resgate NOT IN ('Recolhido pela ONG')
                """
            ),
            "silvestres_registrados": one(
                "SELECT COUNT(*) AS c FROM Sinalizacao_Rua WHERE categoria = 'SILVESTRE'"
            ),
            "total_ongs": ongs_stats["total_ongs"],
            "vagas_livres_rede": max(int(ongs_stats["cap_total"]) - int(ongs_stats["ocup_total"]), 0),
            "total_arrecadado": conn.execute(
                "SELECT ROUND(COALESCE(SUM(valor), 0), 2) AS total FROM Doacao"
            ).fetchone()["total"],
            "visitas_agendadas": one(
                "SELECT COUNT(*) AS c FROM Interesse_Adocao WHERE status_visita = 'Visita Agendada na ONG'"
            ),
        }
    return jsonify(payload)


# ---------------------------------------------------------------------------
# ONGs e órgãos ambientais
# ---------------------------------------------------------------------------
@app.route("/api/ongs")
def api_ongs():
    lat = request.args.get("lat", type=float)
    lng = request.args.get("lng", type=float)
    with get_db() as conn:
        rows = [
            enrich_ong(dict(r), lat, lng)
            for r in conn.execute("SELECT * FROM Ong ORDER BY id_ong").fetchall()
        ]
    if lat is not None and lng is not None:
        rows.sort(key=lambda o: o.get("distancia_km", 999999))
    com_vaga = [o for o in rows if o["vagas_disponiveis"] > 0]
    recomendada = com_vaga[0] if com_vaga else (rows[0] if rows else None)
    return jsonify({"ongs": rows, "ong_recomendada": recomendada})


@app.route("/api/ongs/<int:id_ong>", methods=["PUT"])
def api_update_ong(id_ong):
    user = need_ong()
    if user["id_ong"] != id_ong:
        raise ApiError("Você só pode editar a sua própria ONG.", 403)
    data = request.get_json(silent=True) or {}
    with get_db() as conn:
        current = conn.execute("SELECT * FROM Ong WHERE id_ong = ?", (id_ong,)).fetchone()
        if not current:
            raise ApiError("ONG não encontrada.", 404)

        cap = to_int(data.get("capacidade_maxima", current["capacidade_maxima"]), "Capacidade", 1, 5000)
        occ = to_int(data.get("vagas_ocupadas", current["vagas_ocupadas"]), "Vagas ocupadas", 0, 5000)
        status_rec = clean_text(data.get("status_recepcao") or current["status_recepcao"], 40, "Status")
        if "status_recepcao" not in data:
            status_rec = (
                "Lotação Máxima" if occ >= cap
                else "Capacidade em Atenção" if (occ / cap) >= 0.85
                else "Recepção Aberta"
            )

        def keep(field, label, size):
            if field in data and data[field] is not None:
                return clean_text(data[field], size, label)
            return current[field]

        conn.execute(
            """
            UPDATE Ong SET horario_recepcao = ?, capacidade_maxima = ?, vagas_ocupadas = ?,
                   status_recepcao = ?, telefone = ?, whatsapp = ?, chave_pix = ?, como_doar = ?,
                   insumos_prioritarios = ?, sobre = ?
             WHERE id_ong = ?
            """,
            (
                keep("horario_recepcao", "Horário", 120), cap, occ, status_rec,
                keep("telefone", "Telefone", 25), keep("whatsapp", "WhatsApp", 25),
                keep("chave_pix", "Chave PIX", 120), keep("como_doar", "Como doar", 255),
                keep("insumos_prioritarios", "Insumos", 255), keep("sobre", "Sobre", 1000),
                id_ong,
            ),
        )
        updated = conn.execute("SELECT * FROM Ong WHERE id_ong = ?", (id_ong,)).fetchone()
    return jsonify(enrich_ong(dict(updated)))


@app.route("/api/orgaos")
def api_orgaos():
    lat = request.args.get("lat", type=float)
    lng = request.args.get("lng", type=float)
    with get_db() as conn:
        if lat is not None and lng is not None:
            orgaos = find_orgaos(conn, lat, lng)
        else:
            orgaos = [
                enrich_orgao(dict(r))
                for r in conn.execute("SELECT * FROM Orgao_Ambiental ORDER BY id_orgao").fetchall()
            ]
    return jsonify({"orgaos": orgaos, "orgao_recomendado": orgaos[0] if orgaos else None})


# ---------------------------------------------------------------------------
# Pets (perfil, edição e carteira de vacinas)
# ---------------------------------------------------------------------------
PET_LIST_SQL = """
    SELECT p.*,
           o.nome AS ong_nome, o.bairro AS ong_bairro, o.cidade AS ong_cidade,
           o.endereco AS ong_endereco, o.telefone AS ong_telefone, o.whatsapp AS ong_whatsapp,
           o.horario_recepcao AS ong_horario, o.latitude AS ong_lat, o.longitude AS ong_lng,
           (SELECT COUNT(*) FROM Vacina_Registro_Pet v WHERE v.id_pet = p.id_pet) AS total_vacinas,
           (SELECT MIN(v.proxima_dose) FROM Vacina_Registro_Pet v
             WHERE v.id_pet = p.id_pet AND v.proxima_dose IS NOT NULL) AS proxima_vacina
    FROM Pet p
    LEFT JOIN Ong o ON o.id_ong = p.id_ong
"""


def pet_view(row, user):
    item = dict(row)
    item["foto_url"] = pet_foto(item)
    item["ong_rota_url"] = build_maps_route_url(
        item.get("ong_lat"), item.get("ong_lng"), item.get("ong_endereco") or ""
    )
    item["pode_editar"] = can_edit_pet(user, item)
    return item


@app.route("/api/pets", methods=["GET", "POST"])
def api_pets():
    user = need_user()
    if request.method == "GET":
        clauses, params = [], []
        for arg, column in (
            ("status_adocao", "p.status_adocao"),
            ("especie", "p.especie"),
            ("categoria", "p.categoria"),
        ):
            value = request.args.get(arg, "").strip()
            if value:
                clauses.append(f"{column} = ?")
                params.append(value)
        emocional = request.args.get("perfil_emocional", "").strip()
        if emocional:
            clauses.append("p.perfil_emocional LIKE ?")
            params.append(f"%{emocional}%")
        busca = request.args.get("busca", "").strip()
        if busca:
            clauses.append("(p.nome LIKE ? OR p.microchip_registro LIKE ? OR p.raca LIKE ? OR p.especie LIKE ?)")
            params.extend([f"%{busca}%"] * 4)
        if request.args.get("editaveis") == "1":
            if user["tipo"] == "ONG":
                clauses.append("p.id_ong = ?")
                params.append(user["id_ong"])
            else:
                clauses.append("p.id_usuario_tutor = ?")
                params.append(user["id_usuario"])
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with get_db() as conn:
            rows = conn.execute(f"{PET_LIST_SQL} {where_sql} ORDER BY p.id_pet DESC", params).fetchall()
        return jsonify({"pets": [pet_view(r, user) for r in rows]})

    data = request.get_json(silent=True) or {}
    nome = clean_text(data.get("nome"), 100, "Nome do pet", required=True)
    especie = (data.get("especie") or "Cão").strip()
    if especie not in DOMESTIC_SPECIES:
        raise ValueError("Perfis criados aqui são de animais domésticos (Cão, Gato ou Outro doméstico).")
    hoje = date.today().isoformat()
    data_resgate = (data.get("data_resgate") or hoje).strip()
    if data_resgate > hoje:
        raise ValueError("A data de registro não pode ser futura.")

    if user["tipo"] == "ONG":
        origem, id_ong, tutor = "ONG", user["id_ong"], None
        status_adocao = (data.get("status_adocao") or "Disponível").strip()
        if status_adocao not in STATUS_ONG_EDITAVEIS:
            status_adocao = "Disponível"
    else:
        origem, id_ong, tutor = "TUTOR", None, user["id_usuario"]
        status_adocao = "Acompanhamento Tutor"

    with get_db() as conn:
        next_num = conn.execute("SELECT COALESCE(MAX(id_pet), 0) + 1 AS n FROM Pet").fetchone()["n"]
        registro = clean_text(data.get("microchip_registro"), 60, "Registro") or f"AUR-2026-{next_num:04d}"
        cur = conn.execute(
            """
            INSERT INTO Pet (
                nome, especie, data_resgate, status_saude, status_adocao, id_ong, porte, sexo,
                idade_estimada, raca, castrado, microchip_registro, temperamento,
                perfil_emocional, historia, foto_url, origem_cadastro, categoria, id_usuario_tutor
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'DOMESTICO', ?)
            """,
            (
                nome, especie, data_resgate,
                clean_text(data.get("status_saude") or "Saudável • Em acompanhamento", 100, "Saúde"),
                status_adocao, id_ong,
                clean_text(data.get("porte") or "Médio", 30, "Porte"),
                clean_text(data.get("sexo") or "Não informado", 20, "Sexo"),
                clean_text(data.get("idade_estimada") or "Adulto jovem", 40, "Idade"),
                clean_text(data.get("raca") or "SRD (Sem Raça Definida)", 80, "Raça"),
                1 if data.get("castrado") else 0, registro,
                clean_text(data.get("temperamento") or "Dócil e companheiro", 120, "Temperamento"),
                clean_text(data.get("perfil_emocional") or "Companhia calma (Ansiedade & Rotina)", 120, "Perfil"),
                clean_text(
                    data.get("historia")
                    or "Perfil cadastrado no AuroraPet para acompanhamento integral de saúde e vacinação.",
                    2000, "História",
                ),
                sec.clean_media_url(data.get("foto_url")), origem, tutor,
            ),
        )
        pet_id = cur.lastrowid
        conn.execute(
            "UPDATE Pet SET foto_url = COALESCE(foto_url, ?) WHERE id_pet = ?",
            (f"/api/ilustracao-pet/{pet_id}.svg", pet_id),
        )
        vacina = clean_text(data.get("vacina_inicial"), 120, "Vacina")
        if vacina:
            conn.execute(
                """
                INSERT INTO Vacina_Registro_Pet (
                    id_pet, tipo_registro, nome_item, lote_ou_clinica, data_aplicacao, proxima_dose, observacoes
                ) VALUES (?, 'Vacina', ?, ?, ?, ?, ?)
                """,
                (
                    pet_id, vacina,
                    clean_text(data.get("clinica_vacina") or "Registro inicial AuroraPet", 120, "Clínica"),
                    hoje, (data.get("proxima_dose") or "").strip() or None,
                    "Registrado na criação do perfil do pet.",
                ),
            )
        created = conn.execute(f"{PET_LIST_SQL} WHERE p.id_pet = ?", (pet_id,)).fetchone()
    return jsonify(pet_view(created, user)), 201


def first_name_of(value):
    return sec.first_name(value)


def build_rastreabilidade(conn, pet):
    """Linha do tempo de origem do animal: quem avistou → órgão/ONG → tutor."""
    etapas = []
    sin = conn.execute(
        """
        SELECT s.*, u.nome AS usuario_nome, oa.nome AS orgao_nome, oa.sigla AS orgao_sigla,
               oa.telefone AS orgao_telefone, o.nome AS ong_sugerida_nome
        FROM Sinalizacao_Rua s
        LEFT JOIN Usuario u ON u.id_usuario = s.id_usuario
        LEFT JOIN Orgao_Ambiental oa ON oa.id_orgao = s.id_orgao_sugerido
        LEFT JOIN Ong o ON o.id_ong = s.id_ong_sugerida
        WHERE s.id_pet = ? ORDER BY s.id_sinalizacao DESC LIMIT 1
        """,
        (pet["id_pet"],),
    ).fetchone()

    ong_nome = None
    if pet["id_ong"]:
        row = conn.execute("SELECT nome FROM Ong WHERE id_ong = ?", (pet["id_ong"],)).fetchone()
        ong_nome = row["nome"] if row else None

    origem = pet["origem_cadastro"]
    if sin:
        quem = first_name_of(sin["usuario_nome"] or sin["reportado_por"]) or "Um cidadão"
        etapas.append(
            {
                "icone": "📸", "titulo": "Avistado e registrado",
                "detalhe": f"{quem} registrou o animal em {sin['bairro']} ({sin['endereco_referencia']}).",
                "data": sin["criado_em"],
            }
        )
        if sin["categoria"] == "SILVESTRE":
            orgao = sin["orgao_sigla"] or "órgão competente"
            if sin["status_resgate"] == "Resgatado por Órgão Ambiental":
                detalhe = f"Resgatado por órgão ambiental ({orgao})."
            elif sin["status_resgate"] == "Órgão Ambiental Acionado":
                detalhe = f"Órgão ambiental acionado ({orgao}) — aguardando atendimento."
            else:
                detalhe = f"Fauna silvestre: encaminhar ao órgão competente ({orgao})."
            etapas.append({"icone": "🌿", "titulo": "Fauna silvestre", "detalhe": detalhe, "data": None})
        elif sin["status_resgate"] == "Recolhido pela ONG":
            etapas.append(
                {
                    "icone": "🏥", "titulo": "Acolhido por ONG",
                    "detalhe": f"Acolhido por {ong_nome or sin['ong_sugerida_nome'] or 'uma ONG parceira'}.",
                    "data": None,
                }
            )
        else:
            etapas.append(
                {
                    "icone": "🚑", "titulo": "Aguardando resgate",
                    "detalhe": f"Resgate solicitado — ONG sugerida: {sin['ong_sugerida_nome'] or 'a definir'}.",
                    "data": None,
                }
            )
    elif origem == "ONG":
        etapas.append(
            {
                "icone": "🏥", "titulo": "Cadastrado pela ONG",
                "detalhe": f"Perfil criado por {ong_nome or 'uma ONG parceira'}.",
                "data": pet["data_resgate"],
            }
        )
    else:
        etapas.append(
            {"icone": "🏠", "titulo": "Perfil do tutor",
             "detalhe": "Perfil criado pelo tutor para acompanhar saúde e vacinas.", "data": pet["data_resgate"]}
        )

    n_vac = conn.execute(
        "SELECT COUNT(*) AS c FROM Vacina_Registro_Pet WHERE id_pet = ?", (pet["id_pet"],)
    ).fetchone()["c"]
    etapas.append(
        {"icone": "💉", "titulo": "Carteira de saúde", "detalhe": f"{n_vac} registro(s) de vacina/atendimento.", "data": None}
    )

    tutor_nome = None
    if pet["id_usuario_tutor"]:
        row = conn.execute("SELECT nome FROM Usuario WHERE id_usuario = ?", (pet["id_usuario_tutor"],)).fetchone()
        tutor_nome = row["nome"] if row else None
    if not tutor_nome and pet["id_adotante"]:
        row = conn.execute(
            "SELECT nome_completo FROM Adotante WHERE id_adotante = ?", (pet["id_adotante"],)
        ).fetchone()
        tutor_nome = row["nome_completo"] if row else None
    if tutor_nome and pet["status_adocao"] in ("Adotado", "Acompanhamento Tutor"):
        etapas.append(
            {
                "icone": "💚",
                "titulo": "Tutor atual" if pet["status_adocao"] == "Adotado" else "Tutor",
                "detalhe": f"{first_name_of(tutor_nome)} cuida do {pet['nome']}.",
                "data": None,
            }
        )
    return {
        "origem": origem,
        "etapas": etapas,
        "ong_nome": ong_nome,
        "tutor_primeiro_nome": first_name_of(tutor_nome) if tutor_nome else None,
        "sinalizacao_status": sin["status_resgate"] if sin else None,
        "bairro_origem": sin["bairro"] if sin else None,
    }


@app.route("/api/pets/<int:id_pet>", methods=["GET", "PUT"])
def api_pet_detalhe(id_pet):
    user = need_user()
    if request.method == "PUT":
        return update_pet(user, id_pet)

    with get_db() as conn:
        pet = conn.execute(f"{PET_LIST_SQL} WHERE p.id_pet = ?", (id_pet,)).fetchone()
        if not pet:
            raise ApiError("Pet não encontrado.", 404)
        vacinas = [
            dict(r) for r in conn.execute(
                "SELECT * FROM Vacina_Registro_Pet WHERE id_pet = ? ORDER BY data_aplicacao DESC, id_vacina DESC",
                (id_pet,),
            ).fetchall()
        ]
        cuidados = [
            dict(r) for r in conn.execute(
                """
                SELECT cp.*, v.nome_completo AS voluntario_nome, v.especialidade
                FROM Cuidado_Pet cp JOIN Voluntario v ON v.id_voluntario = cp.id_voluntario
                WHERE cp.id_pet = ? ORDER BY cp.data_atendimento DESC
                """,
                (id_pet,),
            ).fetchall()
        ]
        rastro = build_rastreabilidade(conn, dict(pet))
        postagens = mural_query(conn, user, id_pet=id_pet)
    item = pet_view(pet, user)
    item["vacinas"] = vacinas
    item["cuidados"] = cuidados
    item["rastreabilidade"] = rastro
    item["postagens"] = postagens
    for campo in ("id_usuario_tutor", "id_adotante"):
        item.pop(campo, None)
    return jsonify(item)


def update_pet(user, id_pet):
    data = request.get_json(silent=True) or {}
    with get_db() as conn:
        pet = get_pet_or_404(conn, id_pet)
        if not can_edit_pet(user, pet):
            raise ApiError("Somente a ONG responsável ou o tutor adotante pode editar este perfil.", 403)

        limits = {
            "nome": ("Nome", 100), "status_saude": ("Saúde", 100), "porte": ("Porte", 30),
            "sexo": ("Sexo", 20), "idade_estimada": ("Idade", 40), "raca": ("Raça", 80),
            "temperamento": ("Temperamento", 120), "perfil_emocional": ("Perfil", 120),
            "historia": ("História", 2000),
        }
        updates = {}
        for field, (label, size) in limits.items():
            if field in data:
                value = clean_text(data[field], size, label, required=(field == "nome"))
                updates[field] = value
        if "castrado" in data:
            updates["castrado"] = 1 if data["castrado"] else 0
        if "foto_url" in data:
            media = sec.clean_media_url(data["foto_url"])
            if media:
                updates["foto_url"] = media
        if user["tipo"] == "ONG":
            if "microchip_registro" in data:
                updates["microchip_registro"] = clean_text(data["microchip_registro"], 60, "Registro")
            novo_status = data.get("status_adocao")
            if novo_status and pet["status_adocao"] != "Adotado" and pet["categoria"] == "DOMESTICO":
                if novo_status not in STATUS_ONG_EDITAVEIS:
                    raise ValueError("Status de adoção não permitido para edição direta.")
                updates["status_adocao"] = novo_status
        if not updates:
            raise ValueError("Nenhuma alteração informada.")
        sets = ", ".join(f"{col} = ?" for col in updates)
        conn.execute(f"UPDATE Pet SET {sets} WHERE id_pet = ?", [*updates.values(), id_pet])
        updated = conn.execute(f"{PET_LIST_SQL} WHERE p.id_pet = ?", (id_pet,)).fetchone()
    return jsonify(pet_view(updated, user))


@app.route("/api/pets/<int:id_pet>/vacinas", methods=["POST"])
def api_add_vacina(id_pet):
    user = need_user()
    data = request.get_json(silent=True) or {}
    nome_item = clean_text(data.get("nome_item"), 120, "Vacina/atendimento", required=True)
    data_aplicacao = (data.get("data_aplicacao") or date.today().isoformat()).strip()
    proxima_dose = (data.get("proxima_dose") or "").strip() or None
    tipo = (data.get("tipo_registro") or "Vacina").strip()
    if tipo not in ("Vacina", "Vermífugo", "Exame/Consulta", "Castração"):
        raise ValueError("Tipo de registro inválido.")
    with get_db() as conn:
        pet = get_pet_or_404(conn, id_pet)
        if not can_edit_pet(user, pet):
            raise ApiError("Somente a ONG responsável ou o tutor adotante pode alterar a carteira.", 403)
        cur = conn.execute(
            """
            INSERT INTO Vacina_Registro_Pet (
                id_pet, tipo_registro, nome_item, lote_ou_clinica, data_aplicacao, proxima_dose, observacoes
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                id_pet, tipo, nome_item,
                clean_text(data.get("lote_ou_clinica") or "Registro Carteira Digital", 120, "Clínica/Lote"),
                data_aplicacao, proxima_dose, clean_text(data.get("observacoes"), 255, "Observações"),
            ),
        )
        rec = conn.execute("SELECT * FROM Vacina_Registro_Pet WHERE id_vacina = ?", (cur.lastrowid,)).fetchone()
    return jsonify(dict(rec)), 201


# ---------------------------------------------------------------------------
# Rua, mapa comunitário e silvestres
# ---------------------------------------------------------------------------
@app.route("/api/rua/sinalizacoes", methods=["GET", "POST"])
def api_rua_sinalizacoes():
    user = need_user()
    if request.method == "GET":
        with get_db() as conn:
            sinalizacoes = []
            for r in conn.execute(
                """
                SELECT s.*, p.nome AS pet_nome, p.especie AS pet_especie, p.porte AS pet_porte,
                       p.status_adocao AS pet_status_adocao, p.microchip_registro,
                       o.nome AS ong_nome, o.telefone AS ong_telefone, o.endereco AS ong_endereco,
                       o.latitude AS ong_lat, o.longitude AS ong_lng,
                       oa.nome AS orgao_nome, oa.sigla AS orgao_sigla, oa.telefone AS orgao_telefone
                FROM Sinalizacao_Rua s
                JOIN Pet p ON p.id_pet = s.id_pet
                LEFT JOIN Ong o ON o.id_ong = s.id_ong_sugerida
                LEFT JOIN Orgao_Ambiental oa ON oa.id_orgao = s.id_orgao_sugerido
                ORDER BY s.id_sinalizacao DESC
                """
            ).fetchall():
                d = dict(r)
                d["foto_url"] = d.get("foto_url") or f"/api/ilustracao-pet/{d['id_pet']}.svg"
                d["ong_rota_url"] = build_maps_route_url(d.get("ong_lat"), d.get("ong_lng"), d.get("ong_endereco") or "")
                d["adotado"] = d["pet_status_adocao"] == "Adotado"
                d["reportado_por"] = first_name_of(d.get("reportado_por"))
                d["telefone_contato"] = None
                d["minha"] = d.get("id_usuario") == user["id_usuario"]
                sinalizacoes.append(d)
            por_bairro = [
                dict(r) for r in conn.execute(
                    "SELECT * FROM vw_mapa_pontos_rua_por_bairro ORDER BY total_sinalizacoes DESC, bairro ASC"
                ).fetchall()
            ]
        return jsonify({"sinalizacoes": sinalizacoes, "relatorio_bairros": por_bairro})

    data = request.get_json(silent=True) or {}
    bairro = clean_text(data.get("bairro"), 80, "Bairro", required=True)
    endereco_ref = clean_text(data.get("endereco_referencia"), 255, "Ponto de referência", required=True)
    condicao = clean_text(data.get("condicao_aparente") or "Animal avistado na rua", 100, "Condição")
    especie = (data.get("especie") or "Cão").strip()
    if especie not in DOMESTIC_SPECIES + WILD_SPECIES:
        raise ValueError("Espécie inválida.")
    categoria = "SILVESTRE" if especie in WILD_SPECIES else "DOMESTICO"
    lat = to_float(data.get("latitude", -8.0578), "Latitude", -90, 90)
    lng = to_float(data.get("longitude", -34.8829), "Longitude", -180, 180)
    porte = clean_text(data.get("porte") or "Médio", 30, "Porte")
    solicitar = 1 if data.get("solicitar_resgate", True) else 0
    cidade = clean_text(data.get("cidade") or "Recife - PE", 80, "Cidade")
    apelido_padrao = f"{especie.split(' ')[0]} — {bairro}" if categoria == "SILVESTRE" else f"Resgate {bairro}"
    apelido = clean_text(data.get("nome_pet") or apelido_padrao, 100, "Identificação")
    foto = sec.clean_media_url(data.get("foto_url"))
    hoje = date.today().isoformat()

    with get_db() as conn:
        next_num = conn.execute("SELECT COALESCE(MAX(id_pet), 0) + 1 AS n FROM Pet").fetchone()["n"]
        ong_rec, orgao_rec, id_ong, id_orgao = None, None, None, None
        if categoria == "SILVESTRE":
            orgaos = find_orgaos(conn, lat, lng)
            orgao_rec = orgaos[0] if orgaos else None
            id_orgao = orgao_rec["id_orgao"] if orgao_rec else None
            registro = f"SILV-2026-{next_num:04d}"
            status_pet = "Encaminhado a Órgão Ambiental"
            status_resgate = "Órgão Competente Indicado" if solicitar else "Sinalizado no Mapa"
            status_saude = f"Silvestre • {condicao}"
            historia = (
                f"Fauna silvestre registrada em {bairro} ({endereco_ref}). "
                "Não manuseie o animal: o caso deve ser encaminhado ao órgão ambiental competente."
            )
        else:
            ong_rec, _ = find_best_ong(conn, lat, lng)
            id_ong = (ong_rec["id_ong"] if ong_rec else None)
            registro = f"RUA-2026-{next_num:04d}"
            status_pet = "Aguardando Resgate" if solicitar else "Sinalizado na Rua"
            status_resgate = "Resgate Solicitado" if solicitar else "Sinalizado no Mapa"
            status_saude = f"Na rua • {condicao}"
            historia = f"Perfil criado a partir de registro cidadão em {bairro} ({endereco_ref})."

        cur_pet = conn.execute(
            """
            INSERT INTO Pet (
                nome, especie, data_resgate, status_saude, status_adocao, id_ong, porte, sexo,
                idade_estimada, raca, castrado, microchip_registro, temperamento, perfil_emocional,
                historia, foto_url, origem_cadastro, categoria
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, 'RUA', ?)
            """,
            (
                apelido, especie, hoje, status_saude, status_pet, id_ong, porte,
                clean_text(data.get("sexo") or "Não informado", 20, "Sexo"),
                clean_text(data.get("idade_estimada") or "A avaliar na triagem", 40, "Idade"),
                "Fauna silvestre" if categoria == "SILVESTRE" else "SRD (Avistado na rua)",
                registro,
                "Silvestre — não manusear" if categoria == "SILVESTRE"
                else clean_text(data.get("temperamento") or "Observado em via pública", 120, "Temperamento"),
                "Não se aplica (fauna silvestre)" if categoria == "SILVESTRE"
                else "Acolhimento afetivo (Solidão & Luto)",
                historia, foto, categoria,
            ),
        )
        pet_id = cur_pet.lastrowid
        foto_final = foto or f"/api/ilustracao-pet/{pet_id}.svg"
        conn.execute("UPDATE Pet SET foto_url = ? WHERE id_pet = ?", (foto_final, pet_id))

        cur_sin = conn.execute(
            """
            INSERT INTO Sinalizacao_Rua (
                id_pet, id_ong_sugerida, id_usuario, reportado_por, telefone_contato, bairro, cidade,
                endereco_referencia, latitude, longitude, condicao_aparente, observacoes, foto_url,
                solicitar_resgate, status_resgate, categoria, id_orgao_sugerido
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                pet_id, id_ong, user["id_usuario"], user["nome"],
                clean_text(data.get("telefone_contato"), 25, "Telefone"), bairro, cidade, endereco_ref,
                lat, lng, condicao, clean_text(data.get("observacoes"), 500, "Observações"), foto_final,
                solicitar, status_resgate, categoria, id_orgao,
            ),
        )
        sinalizacao = dict(
            conn.execute("SELECT * FROM Sinalizacao_Rua WHERE id_sinalizacao = ?", (cur_sin.lastrowid,)).fetchone()
        )

    mensagem = (
        "Fauna silvestre registrada! Acione o órgão ambiental indicado — não manuseie o animal."
        if categoria == "SILVESTRE"
        else "Perfil do pet criado e ponto registrado no mapa comunitário!"
    )
    return (
        jsonify(
            {
                "mensagem": mensagem, "categoria": categoria, "sinalizacao": sinalizacao,
                "id_pet": pet_id, "registro_pet": registro,
                "ong_mais_proxima": ong_rec, "orgao_mais_proximo": orgao_rec,
            }
        ),
        201,
    )


@app.route("/api/rua/sinalizacoes/<int:id_sinalizacao>/acolher", methods=["POST"])
def api_acolher_resgate(id_sinalizacao):
    user = need_ong()
    data = request.get_json(silent=True) or {}
    with get_db() as conn:
        sin = conn.execute("SELECT * FROM Sinalizacao_Rua WHERE id_sinalizacao = ?", (id_sinalizacao,)).fetchone()
        if not sin:
            raise ApiError("Sinalização não encontrada.", 404)
        if sin["categoria"] == "SILVESTRE":
            raise ValueError("Fauna silvestre deve ser encaminhada ao órgão ambiental competente, não a uma ONG.")
        if sin["status_resgate"] == "Recolhido pela ONG":
            raise ValueError("Este animal já foi recolhido por uma ONG.")

        ong = conn.execute("SELECT * FROM Ong WHERE id_ong = ?", (user["id_ong"],)).fetchone()
        if ong["vagas_ocupadas"] >= ong["capacidade_maxima"]:
            raise ValueError(
                f"A {ong['nome']} está com lotação máxima ({ong['vagas_ocupadas']}/{ong['capacidade_maxima']}). "
                "Atualize a capacidade ou direcione para outra ONG com vaga."
            )
        novo_ocup = ong["vagas_ocupadas"] + 1
        cap = ong["capacidade_maxima"]
        novo_status_ong = (
            "Lotação Máxima" if novo_ocup >= cap
            else "Capacidade em Atenção" if (novo_ocup / cap) >= 0.85 else "Recepção Aberta"
        )
        conn.execute(
            "UPDATE Sinalizacao_Rua SET status_resgate = 'Recolhido pela ONG', id_ong_sugerida = ? WHERE id_sinalizacao = ?",
            (ong["id_ong"], id_sinalizacao),
        )
        conn.execute(
            "UPDATE Pet SET id_ong = ?, status_adocao = 'Disponível', status_saude = ? WHERE id_pet = ?",
            (
                ong["id_ong"],
                clean_text(data.get("status_saude") or "Acolhido pela ONG • Em triagem e vacinação", 100, "Saúde"),
                sin["id_pet"],
            ),
        )
        conn.execute(
            "UPDATE Ong SET vagas_ocupadas = ?, status_recepcao = ? WHERE id_ong = ?",
            (novo_ocup, novo_status_ong, ong["id_ong"]),
        )
    return jsonify({"mensagem": "Animal acolhido pela ONG e capacidade atualizada com sucesso!"})


@app.route("/api/rua/sinalizacoes/<int:id_sinalizacao>/status", methods=["POST"])
def api_status_silvestre(id_sinalizacao):
    user = need_user()
    data = request.get_json(silent=True) or {}
    novo = (data.get("status") or "").strip()
    if novo not in STATUS_SILVESTRE:
        raise ValueError("Status inválido para fauna silvestre.")
    with get_db() as conn:
        sin = conn.execute("SELECT * FROM Sinalizacao_Rua WHERE id_sinalizacao = ?", (id_sinalizacao,)).fetchone()
        if not sin:
            raise ApiError("Sinalização não encontrada.", 404)
        if sin["categoria"] != "SILVESTRE":
            raise ValueError("Este registro não é de fauna silvestre.")
        if user["tipo"] != "ONG" and sin["id_usuario"] != user["id_usuario"]:
            raise ApiError("Somente quem registrou o animal ou uma ONG pode atualizar este status.", 403)
        if sin["status_resgate"] == "Resgatado por Órgão Ambiental":
            raise ValueError("Este caso já foi concluído.")
        conn.execute(
            "UPDATE Sinalizacao_Rua SET status_resgate = ? WHERE id_sinalizacao = ?", (novo, id_sinalizacao)
        )
        status_pet = (
            "Resgatado por Órgão Ambiental" if novo == "Resgatado por Órgão Ambiental"
            else "Encaminhado a Órgão Ambiental"
        )
        conn.execute("UPDATE Pet SET status_adocao = ? WHERE id_pet = ?", (status_pet, sin["id_pet"]))
    return jsonify({"mensagem": "Status do caso atualizado."})


def _fmt_cell(value):
    return sec.csv_safe(value)


@app.route("/relatorio/mapeamento-rua.csv")
def export_mapeamento_csv():
    need_user()
    output = io.StringIO()
    output.write("\ufeff")
    writer = csv.writer(output, delimiter=";")
    writer.writerow(
        [
            "ID Sinalizacao", "Registro Pet", "Nome Pet", "Especie", "Categoria", "Porte", "Bairro",
            "Cidade", "Ponto de Referencia", "Latitude", "Longitude", "Condicao Aparente",
            "Status Resgate", "ONG Vinculada", "Orgao Indicado", "Data Registro",
        ]
    )
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT s.id_sinalizacao, p.microchip_registro, p.nome, p.especie, s.categoria, p.porte,
                   s.bairro, s.cidade, s.endereco_referencia, s.latitude, s.longitude,
                   s.condicao_aparente, s.status_resgate, COALESCE(o.nome, '-'),
                   COALESCE(oa.sigla, '-'), s.criado_em
            FROM Sinalizacao_Rua s
            JOIN Pet p ON p.id_pet = s.id_pet
            LEFT JOIN Ong o ON o.id_ong = s.id_ong_sugerida
            LEFT JOIN Orgao_Ambiental oa ON oa.id_orgao = s.id_orgao_sugerido
            ORDER BY s.bairro ASC, s.id_sinalizacao DESC
            """
        ).fetchall()
        for r in rows:
            writer.writerow([_fmt_cell(v) for v in list(r)])
    return Response(
        output.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=relatorio_mapeamento_animais.csv"},
    )


# ---------------------------------------------------------------------------
# Adoção presencial (cards)
# ---------------------------------------------------------------------------
@app.route("/api/adocoes/interesses", methods=["GET", "POST"])
def api_interesses_adocao():
    user = need_user()
    if request.method == "GET":
        if user["tipo"] == "ONG":
            where, params = "WHERE i.id_ong = ?", [user["id_ong"]]
        else:
            where, params = "WHERE i.id_usuario = ?", [user["id_usuario"]]
        with get_db() as conn:
            rows = [
                dict(r) for r in conn.execute(
                    f"""
                    SELECT i.*, p.nome AS pet_nome, p.especie AS pet_especie, p.foto_url AS pet_foto,
                           o.nome AS ong_nome, o.endereco AS ong_endereco, o.horario_recepcao AS ong_horario,
                           o.telefone AS ong_telefone, o.latitude AS ong_lat, o.longitude AS ong_lng
                    FROM Interesse_Adocao i
                    JOIN Pet p ON p.id_pet = i.id_pet
                    LEFT JOIN Ong o ON o.id_ong = i.id_ong
                    {where} ORDER BY i.id_interesse DESC
                    """,
                    params,
                ).fetchall()
            ]
        for row in rows:
            row["ong_rota_url"] = build_maps_route_url(row.get("ong_lat"), row.get("ong_lng"), row.get("ong_endereco") or "")
        return jsonify({"interesses": rows})

    need_cidadao()
    data = request.get_json(silent=True) or {}
    id_pet = to_int(data.get("id_pet"), "Pet", 1)
    nome = clean_text(data.get("nome_interessado") or user["nome"], 150, "Nome", required=True)
    telefone = clean_text(data.get("telefone"), 25, "Telefone", required=True)
    data_visita = (data.get("data_visita_sugerida") or date.today().isoformat()).strip()
    cpf = sec.only_digits(data.get("cpf"))
    if cpf and len(cpf) != 11:
        raise ValueError("CPF deve ter 11 dígitos (ou deixe em branco).")

    with get_db() as conn:
        pet = conn.execute(
            """
            SELECT p.*, o.nome AS ong_nome, o.endereco AS ong_endereco, o.telefone AS ong_telefone,
                   o.horario_recepcao AS ong_horario, o.latitude AS ong_lat, o.longitude AS ong_lng
            FROM Pet p LEFT JOIN Ong o ON o.id_ong = p.id_ong WHERE p.id_pet = ?
            """,
            (id_pet,),
        ).fetchone()
        if not pet:
            raise ApiError("Pet não encontrado.", 404)
        if pet["categoria"] != "DOMESTICO" or pet["status_adocao"] != "Disponível":
            raise ValueError("Este animal não está disponível para adoção no momento.")
        if conn.execute(
            "SELECT 1 FROM Interesse_Adocao WHERE id_pet = ? AND id_usuario = ? AND status_visita = 'Visita Agendada na ONG'",
            (id_pet, user["id_usuario"]),
        ).fetchone():
            raise ValueError("Você já tem uma visita agendada para este animal.")

        cur = conn.execute(
            """
            INSERT INTO Interesse_Adocao (
                id_pet, id_ong, id_usuario, nome_interessado, cpf, telefone, motivo_busca,
                acompanhamento_medico_ciente, data_visita_sugerida, observacoes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                id_pet, pet["id_ong"], user["id_usuario"], nome, cpf, telefone,
                clean_text(data.get("motivo_busca") or "Companhia afetiva e adoção responsável", 120, "Motivo"),
                1 if data.get("acompanhamento_medico_ciente", True) else 0, data_visita,
                clean_text(data.get("observacoes"), 255, "Observações"),
            ),
        )
        created = dict(conn.execute("SELECT * FROM Interesse_Adocao WHERE id_interesse = ?", (cur.lastrowid,)).fetchone())

    return (
        jsonify(
            {
                "mensagem": f"Visita presencial agendada! Vá conhecer {pet['nome']} na {pet['ong_nome'] or 'ONG parceira'}.",
                "interesse": created,
                "ong": {
                    "nome": pet["ong_nome"], "endereco": pet["ong_endereco"], "telefone": pet["ong_telefone"],
                    "horario": pet["ong_horario"],
                    "rota_url": build_maps_route_url(pet["ong_lat"], pet["ong_lng"], pet["ong_endereco"] or ""),
                },
            }
        ),
        201,
    )


@app.route("/api/adocoes/interesses/<int:id_interesse>/confirmar", methods=["POST"])
def api_confirmar_adocao_presencial(id_interesse):
    user = need_ong()
    with get_db() as conn:
        inter = conn.execute("SELECT * FROM Interesse_Adocao WHERE id_interesse = ?", (id_interesse,)).fetchone()
        if not inter:
            raise ApiError("Registro de visita não encontrado.", 404)
        if inter["id_ong"] != user["id_ong"]:
            raise ApiError("Esta visita pertence a outra ONG.", 403)
        if inter["status_visita"] != "Visita Agendada na ONG":
            raise ValueError("Esta visita não está mais pendente.")
        pet = get_pet_or_404(conn, inter["id_pet"])
        if pet["status_adocao"] == "Adotado":
            raise ValueError("Este animal já foi adotado.")

        cpf_limpo = sec.only_digits(inter["cpf"])
        if len(cpf_limpo) != 11:
            cpf_limpo = f"PEND{id_interesse:07d}"  # CPF pendente: coletar no termo presencial
        existente = conn.execute("SELECT id_adotante FROM Adotante WHERE cpf = ?", (cpf_limpo,)).fetchone()
        if existente:
            id_adotante = existente["id_adotante"]
            conn.execute(
                "UPDATE Adotante SET termo_responsabilidade_assinado = 1 WHERE id_adotante = ?", (id_adotante,)
            )
        else:
            cur_ad = conn.execute(
                """
                INSERT INTO Adotante (nome_completo, cpf, telefone, endereco, termo_responsabilidade_assinado)
                VALUES (?, ?, ?, 'Adoção presencial via AuroraPet', 1)
                """,
                (inter["nome_interessado"], cpf_limpo, inter["telefone"]),
            )
            id_adotante = cur_ad.lastrowid

        conn.execute(
            "UPDATE Pet SET status_adocao = 'Adotado', id_adotante = ?, id_usuario_tutor = ? WHERE id_pet = ?",
            (id_adotante, inter["id_usuario"], inter["id_pet"]),
        )
        conn.execute("UPDATE Interesse_Adocao SET status_visita = 'Adoção Concluída' WHERE id_interesse = ?", (id_interesse,))
        conn.execute(
            """
            UPDATE Interesse_Adocao SET status_visita = 'Encerrada — pet adotado'
             WHERE id_pet = ? AND id_interesse <> ? AND status_visita = 'Visita Agendada na ONG'
            """,
            (inter["id_pet"], id_interesse),
        )
        ong = conn.execute("SELECT * FROM Ong WHERE id_ong = ?", (user["id_ong"],)).fetchone()
        if ong and ong["vagas_ocupadas"] > 0:
            novo_occ = ong["vagas_ocupadas"] - 1
            cap = ong["capacidade_maxima"]
            status = "Capacidade em Atenção" if (novo_occ / cap) >= 0.85 else "Recepção Aberta"
            conn.execute(
                "UPDATE Ong SET vagas_ocupadas = ?, status_recepcao = ? WHERE id_ong = ?",
                (novo_occ, status, user["id_ong"]),
            )
    return jsonify({"mensagem": "Adoção confirmada com Termo de Responsabilidade! O tutor já pode editar o perfil do pet."})


@app.route("/api/adocoes/interesses/<int:id_interesse>/cancelar", methods=["POST"])
def api_cancelar_visita(id_interesse):
    user = need_user()
    with get_db() as conn:
        inter = conn.execute("SELECT * FROM Interesse_Adocao WHERE id_interesse = ?", (id_interesse,)).fetchone()
        if not inter:
            raise ApiError("Registro de visita não encontrado.", 404)
        dono = inter["id_usuario"] == user["id_usuario"]
        ong_dona = user["tipo"] == "ONG" and inter["id_ong"] == user["id_ong"]
        if not (dono or ong_dona):
            raise ApiError("Você não pode cancelar esta visita.", 403)
        if inter["status_visita"] != "Visita Agendada na ONG":
            raise ValueError("Esta visita não está mais pendente.")
        conn.execute("UPDATE Interesse_Adocao SET status_visita = 'Visita Cancelada' WHERE id_interesse = ?", (id_interesse,))
    return jsonify({"mensagem": "Visita cancelada."})


# ---------------------------------------------------------------------------
# Comunidade: mural social (usuário, ONG ou pet)
# ---------------------------------------------------------------------------
def mural_query(conn, user, id_pet=None, limite=60, id_post=None):
    clauses, params = [], [user["id_usuario"]]
    if id_pet:
        clauses.append("m.id_pet = ?")
        params.append(id_pet)
    if id_post:
        clauses.append("m.id_postagem = ?")
        params.append(id_post)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(limite)
    posts = []
    for r in conn.execute(
        f"""
        SELECT m.*, p.nome AS pet_nome, p.foto_url AS pet_foto, p.categoria AS pet_categoria,
               p.status_adocao AS pet_status, o.nome AS ong_nome,
               EXISTS (SELECT 1 FROM Mural_Curtida c
                        WHERE c.id_postagem = m.id_postagem AND c.id_usuario = ?) AS curtiu
        FROM Mural_Postagem m
        LEFT JOIN Pet p ON p.id_pet = m.id_pet
        LEFT JOIN Ong o ON o.id_ong = m.id_ong
        {where}
        ORDER BY m.criado_em DESC, m.id_postagem DESC
        LIMIT ?
        """,
        params,
    ).fetchall():
        d = dict(r)
        if d.get("id_pet"):
            d["pet_foto"] = d.get("pet_foto") or f"/api/ilustracao-pet/{d['id_pet']}.svg"
        d["curtiu"] = bool(d["curtiu"])
        d["comentarios"] = [
            dict(c) for c in conn.execute(
                "SELECT * FROM Mural_Comentario WHERE id_postagem = ? ORDER BY id_comentario ASC",
                (d["id_postagem"],),
            ).fetchall()
        ]
        posts.append(d)
    return posts


@app.route("/api/comunidade/mural", methods=["GET", "POST"])
def api_mural():
    user = need_user()
    if request.method == "GET":
        limite = min(max(request.args.get("limite", 60, type=int), 1), 200)
        with get_db() as conn:
            posts = mural_query(conn, user, request.args.get("id_pet", type=int), limite)
        return jsonify({"postagens": posts})

    data = request.get_json(silent=True) or {}
    legenda = clean_text(data.get("legenda"), 1500, "Mensagem", required=True)
    como = (data.get("publicar_como") or ("ONG" if user["tipo"] == "ONG" else "USUARIO")).strip().upper()
    if como not in ("USUARIO", "ONG", "PET"):
        raise ValueError("Forma de publicação inválida.")
    id_pet = to_int(data["id_pet"], "Pet", 1) if data.get("id_pet") else None
    foto = sec.clean_media_url(data.get("foto_url"))

    with get_db() as conn:
        pet = get_pet_or_404(conn, id_pet) if id_pet else None
        id_ong = None
        if como == "ONG":
            if user["tipo"] != "ONG":
                raise ApiError("Somente contas ONG publicam como ONG.", 403)
            autor_nome, autor_tipo, id_ong = user["ong_nome"], "ONG", user["id_ong"]
        elif como == "PET":
            if not pet:
                raise ValueError("Escolha o pet que vai publicar.")
            if not can_edit_pet(user, pet):
                raise ApiError("Você só pode publicar pelo perfil de pets sob sua responsabilidade.", 403)
            autor_nome, autor_tipo = pet["nome"], "Pet"
            id_ong = user["id_ong"] if user["tipo"] == "ONG" else None
        else:
            if user["tipo"] == "ONG":
                raise ApiError("Contas ONG publicam como ONG ou pelo perfil de um pet acolhido.", 403)
            autor_nome, autor_tipo = user["nome"], "Cidadão"

        cur = conn.execute(
            """
            INSERT INTO Mural_Postagem (
                id_ong, id_pet, id_usuario, autor_nome, autor_tipo, publicado_como, legenda, foto_url
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (id_ong, id_pet, user["id_usuario"], autor_nome, autor_tipo, como, legenda, foto),
        )
        post = mural_query(conn, user, id_post=cur.lastrowid, limite=1)
    return jsonify(post[0]), 201


@app.route("/api/comunidade/mural/<int:id_postagem>/curtir", methods=["POST"])
def api_curtir_post(id_postagem):
    user = need_user()
    with get_db() as conn:
        if not conn.execute("SELECT 1 FROM Mural_Postagem WHERE id_postagem = ?", (id_postagem,)).fetchone():
            raise ApiError("Postagem não encontrada.", 404)
        ja = conn.execute(
            "SELECT 1 FROM Mural_Curtida WHERE id_postagem = ? AND id_usuario = ?", (id_postagem, user["id_usuario"])
        ).fetchone()
        if ja:
            conn.execute(
                "DELETE FROM Mural_Curtida WHERE id_postagem = ? AND id_usuario = ?", (id_postagem, user["id_usuario"])
            )
            conn.execute("UPDATE Mural_Postagem SET curtidas = MAX(curtidas - 1, 0) WHERE id_postagem = ?", (id_postagem,))
            curtiu = False
        else:
            conn.execute(
                "INSERT INTO Mural_Curtida (id_postagem, id_usuario) VALUES (?, ?)", (id_postagem, user["id_usuario"])
            )
            conn.execute("UPDATE Mural_Postagem SET curtidas = curtidas + 1 WHERE id_postagem = ?", (id_postagem,))
            curtiu = True
        total = conn.execute("SELECT curtidas FROM Mural_Postagem WHERE id_postagem = ?", (id_postagem,)).fetchone()["curtidas"]
    return jsonify({"curtidas": total, "curtiu": curtiu})


@app.route("/api/comunidade/mural/<int:id_postagem>/comentarios", methods=["POST"])
def api_comentar_post(id_postagem):
    user = need_user()
    data = request.get_json(silent=True) or {}
    texto = clean_text(data.get("texto"), 500, "Comentário", required=True)
    autor = user["ong_nome"] if user["tipo"] == "ONG" else user["nome"]
    tipo = "ONG" if user["tipo"] == "ONG" else "Cidadão"
    with get_db() as conn:
        if not conn.execute("SELECT 1 FROM Mural_Postagem WHERE id_postagem = ?", (id_postagem,)).fetchone():
            raise ApiError("Postagem não encontrada.", 404)
        cur = conn.execute(
            "INSERT INTO Mural_Comentario (id_postagem, autor_nome, autor_tipo, texto) VALUES (?, ?, ?, ?)",
            (id_postagem, autor, tipo, texto),
        )
        created = conn.execute("SELECT * FROM Mural_Comentario WHERE id_comentario = ?", (cur.lastrowid,)).fetchone()
    return jsonify(dict(created)), 201


# ---------------------------------------------------------------------------
# Saúde emocional (parecer profissional)
# ---------------------------------------------------------------------------
@app.route("/api/saude-emocional", methods=["GET", "POST"])
def api_saude_emocional():
    if request.method == "GET":
        need_user()
        with get_db() as conn:
            relatos = [
                dict(r) for r in conn.execute("SELECT * FROM Relato_Saude_Emocional ORDER BY id_relato DESC").fetchall()
            ]
        return jsonify({"relatos": relatos})

    need_ong()
    data = request.get_json(silent=True) or {}
    nome = clean_text(data.get("nome_profissional"), 150, "Nome do profissional", True)
    especialidade = clean_text(data.get("especialidade"), 100, "Especialidade", True)
    conselho = clean_text(data.get("registro_conselho"), 40, "Registro profissional", True)
    depoimento = clean_text(data.get("depoimento"), 3000, "Relato clínico", True)
    aviso = (
        "A convivência assistida com animais é recurso complementar de qualidade de vida e não substitui "
        "consulta, diagnóstico e acompanhamento médico regular."
    )
    with get_db() as conn:
        cur = conn.execute(
            """
            INSERT INTO Relato_Saude_Emocional (
                nome_profissional, especialidade, registro_conselho, titulo, depoimento,
                aviso_clinico, status_publicacao
            ) VALUES (?, ?, ?, ?, ?, ?, 'Aguardando verificação do registro profissional')
            """,
            (
                nome, especialidade, conselho,
                clean_text(
                    data.get("titulo") or "Indicação clínica complementar sobre vínculo afetivo e bem-estar emocional",
                    160, "Título",
                ),
                depoimento, aviso,
            ),
        )
        created = conn.execute("SELECT * FROM Relato_Saude_Emocional WHERE id_relato = ?", (cur.lastrowid,)).fetchone()
    return jsonify(dict(created)), 201


# ---------------------------------------------------------------------------
# Campanhas (pertencem a uma ONG) e doações
# ---------------------------------------------------------------------------
@app.route("/api/campanhas", methods=["GET", "POST"])
def api_campanhas():
    user = need_user()
    if request.method == "GET":
        with get_db() as conn:
            campanhas = [
                dict(r) for r in conn.execute(
                    "SELECT * FROM vw_campanhas_por_ong ORDER BY ong_nome, id_campanha"
                ).fetchall()
            ]
        for c in campanhas:
            c["pode_gerenciar"] = user["tipo"] == "ONG" and user["id_ong"] == c["id_ong"]
        return jsonify({"campanhas": campanhas})

    ong = need_ong()
    data = request.get_json(silent=True) or {}
    titulo = clean_text(data.get("titulo"), 150, "Título", True)
    meta = to_float(data.get("meta_financeira"), "Meta financeira", 1, 10_000_000)
    status = (data.get("status_campanha") or "Ativa").strip()
    if status not in STATUS_CAMPANHA:
        raise ValueError("Status de campanha inválido.")
    with get_db() as conn:
        cur = conn.execute(
            "INSERT INTO Campanha (titulo, meta_financeira, status_campanha, id_ong) VALUES (?, ?, ?, ?)",
            (titulo, meta, status, ong["id_ong"]),
        )
        created = conn.execute("SELECT * FROM vw_campanhas_por_ong WHERE id_campanha = ?", (cur.lastrowid,)).fetchone()
    return jsonify(dict(created)), 201


@app.route("/api/campanhas/<int:id_campanha>", methods=["PUT"])
def api_update_campanha(id_campanha):
    ong = need_ong()
    data = request.get_json(silent=True) or {}
    with get_db() as conn:
        camp = conn.execute("SELECT * FROM Campanha WHERE id_campanha = ?", (id_campanha,)).fetchone()
        if not camp:
            raise ApiError("Campanha não encontrada.", 404)
        if camp["id_ong"] != ong["id_ong"]:
            raise ApiError("Somente a ONG criadora gerencia esta campanha.", 403)
        titulo = clean_text(data.get("titulo") or camp["titulo"], 150, "Título", True)
        meta = to_float(data.get("meta_financeira", camp["meta_financeira"]), "Meta financeira", 1, 10_000_000)
        status = (data.get("status_campanha") or camp["status_campanha"]).strip()
        if status not in STATUS_CAMPANHA:
            raise ValueError("Status de campanha inválido.")
        conn.execute(
            "UPDATE Campanha SET titulo = ?, meta_financeira = ?, status_campanha = ? WHERE id_campanha = ?",
            (titulo, meta, status, id_campanha),
        )
        updated = conn.execute("SELECT * FROM vw_campanhas_por_ong WHERE id_campanha = ?", (id_campanha,)).fetchone()
    return jsonify(dict(updated))


@app.route("/api/doacoes", methods=["POST"])
def api_registrar_doacao():
    user = need_user()
    data = request.get_json(silent=True) or {}
    valor = to_float(data.get("valor"), "Valor", 0.01, 1_000_000)
    forma = (data.get("forma_pagamento") or "Pix").strip()
    if forma not in ("Pix", "Transferência", "Cartão"):
        raise ValueError("Forma de pagamento inválida.")
    doc = sec.only_digits(data.get("cpf_cnpj"))
    if doc and len(doc) not in (11, 14):
        raise ValueError("CPF/CNPJ deve ter 11 ou 14 dígitos (ou deixe em branco).")
    if not doc:
        doc = f"U{user['id_usuario']:010d}"

    with get_db() as conn:
        id_campanha = to_int(data["id_campanha"], "Campanha", 1) if data.get("id_campanha") else None
        if id_campanha:
            camp = conn.execute("SELECT * FROM Campanha WHERE id_campanha = ?", (id_campanha,)).fetchone()
            if not camp:
                raise ApiError("Campanha não encontrada.", 404)
            if camp["status_campanha"] != "Ativa":
                raise ValueError("Esta campanha não está recebendo doações no momento.")
            id_ong = camp["id_ong"]
        else:
            id_ong = to_int(data.get("id_ong"), "ONG", 1) if data.get("id_ong") else None
            if not id_ong or not conn.execute("SELECT 1 FROM Ong WHERE id_ong = ?", (id_ong,)).fetchone():
                raise ValueError("Escolha a ONG ou a campanha que receberá o apoio.")

        doador = conn.execute("SELECT id_doador FROM Doador WHERE cpf_cnpj = ?", (doc,)).fetchone()
        if doador:
            id_doador = doador["id_doador"]
        else:
            id_doador = conn.execute(
                "INSERT INTO Doador (nome_completo_ou_razao, cpf_cnpj, email) VALUES (?, ?, ?)",
                (user["nome"], doc, user["email"]),
            ).lastrowid
        conn.execute(
            "INSERT INTO Doacao (valor, data_doacao, forma_pagamento, id_doador, id_campanha, id_ong) VALUES (?, ?, ?, ?, ?, ?)",
            (valor, date.today().isoformat(), forma, id_doador, id_campanha, id_ong),
        )
        historico = conn.execute(
            "SELECT historico_total_doado FROM Doador WHERE id_doador = ?", (id_doador,)
        ).fetchone()["historico_total_doado"]
    return (
        jsonify(
            {
                "mensagem": "Apoio registrado! O gatilho SQL atualizou o histórico do doador e a transparência da ONG.",
                "historico_total_doado": historico,
            }
        ),
        201,
    )


# ---------------------------------------------------------------------------
# Explorador de engenharia de dados
# ---------------------------------------------------------------------------
SQL_CATALOGO = [
    ("Q01", "Parte 3 — Impacto social", "Pets por espécie e status de adoção",
     "SELECT especie, status_adocao, COUNT(*) AS total FROM Pet GROUP BY especie, status_adocao"),
    ("Q02", "Parte 3 — Impacto social", "Ranking de doadores (histórico atualizado por trigger)",
     "SELECT nome_completo_ou_razao, ROUND(historico_total_doado, 2) AS historico_total_doado FROM Doador ORDER BY historico_total_doado DESC"),
    ("Q03", "Parte 3 — Impacto social", "Voluntários mais engajados por horas",
     "SELECT nome_completo, especialidade, horas_acumuladas FROM Voluntario ORDER BY horas_acumuladas DESC"),
    ("Q04", "Parte 3 — Impacto social", "Taxa percentual por status de adoção",
     "SELECT status_adocao, COUNT(*) AS quantidade, ROUND((CAST(COUNT(*) AS REAL)/(SELECT COUNT(*) FROM Pet))*100.0, 2) AS percentual FROM Pet GROUP BY status_adocao"),
    ("Q05", "Parte 3 — Impacto social", "Pets disponíveis para adoção",
     "SELECT nome, especie, porte, data_resgate, perfil_emocional FROM Pet WHERE status_adocao = 'Disponível'"),
    ("Q06", "Parte 3 — Impacto social", "Arrecadação por forma de pagamento",
     "SELECT forma_pagamento, ROUND(SUM(valor), 2) AS total_recebido FROM Doacao GROUP BY forma_pagamento"),
    ("Q07", "Parte 3 — Impacto social", "Campanhas com total arrecadado",
     "SELECT c.titulo, ROUND(COALESCE(SUM(d.valor), 0), 2) AS total_arrecadado FROM Campanha c LEFT JOIN Doacao d ON c.id_campanha = d.id_campanha GROUP BY c.id_campanha, c.titulo"),
    ("Q08", "Parte 3 — Impacto social", "Campanhas com 50% ou mais da meta (view)",
     "SELECT * FROM vw_dashboard_campanhas WHERE (total_arrecadado / meta_financeira) * 100 >= 50"),
    ("Q09", "Parte 3 — Impacto social", "Pets adotados e seus adotantes",
     "SELECT a.nome_completo AS nome_adotante, p.nome AS nome_pet, p.especie FROM Pet p JOIN Adotante a ON p.id_adotante = a.id_adotante WHERE p.status_adocao = 'Adotado'"),
    ("Q10", "Parte 3 — Impacto social", "Doadores e contribuições por campanha",
     "SELECT d.nome_completo_ou_razao, COALESCE(c.titulo, 'Doação Livre / Caixa Geral') AS campanha, doacao.valor FROM Doacao doacao JOIN Doador d ON d.id_doador = doacao.id_doador LEFT JOIN Campanha c ON c.id_campanha = doacao.id_campanha"),
    ("Q11", "Parte 3 — Impacto social", "Histórico cronológico de cuidados",
     "SELECT v.nome_completo AS voluntario, p.nome AS pet, cp.data_atendimento, cp.descricao_atividade FROM Cuidado_Pet cp JOIN Voluntario v ON v.id_voluntario = cp.id_voluntario JOIN Pet p ON p.id_pet = cp.id_pet ORDER BY cp.data_atendimento DESC"),
    ("Q12", "Parte 3 — Impacto social", "Voluntários clínicos ou veterinários",
     "SELECT nome_completo, especialidade, horas_acumuladas FROM Voluntario WHERE especialidade LIKE '%Veterin%' OR especialidade LIKE '%Clínic%'"),
    ("Q13", "Parte 3 — Impacto social", "Arrecadação mensal consolidada",
     "SELECT strftime('%Y-%m', data_doacao) AS periodo, ROUND(SUM(valor), 2) AS arrecadado FROM Doacao GROUP BY periodo ORDER BY periodo"),
    ("Q14", "Parte 3 — Impacto social", "Pets aguardando adoção há mais tempo que a média",
     "SELECT nome, especie, data_resgate FROM Pet WHERE status_adocao = 'Disponível' AND julianday(data_resgate) < (SELECT AVG(julianday(data_resgate)) FROM Pet)"),
    ("Q15", "Parte 3 — Impacto social", "Campanhas sem doações (prioridade de divulgação)",
     "SELECT c.titulo, c.meta_financeira, c.status_campanha FROM Campanha c LEFT JOIN Doacao d ON d.id_campanha = c.id_campanha WHERE d.id_doacao IS NULL"),
    ("V2_RUA", "v2 — Território e ONGs", "Mapeamento de animais por bairro (view territorial)",
     "SELECT * FROM vw_mapa_pontos_rua_por_bairro ORDER BY total_sinalizacoes DESC"),
    ("V2_ONG", "v2 — Território e ONGs", "Capacidade e ocupação das ONGs (view)",
     "SELECT * FROM vw_lotacao_ongs ORDER BY taxa_ocupacao_pct DESC"),
    ("V21_CAMP", "v2.1 — Rastreabilidade e governança", "Campanhas e arrecadação por ONG criadora",
     "SELECT ong_nome, titulo, status_campanha, meta_financeira, total_arrecadado, percentual_meta FROM vw_campanhas_por_ong ORDER BY ong_nome, total_arrecadado DESC"),
    ("V21_RASTRO", "v2.1 — Rastreabilidade e governança", "Rastreabilidade: quem avistou → ONG/órgão → tutor",
     "SELECT * FROM vw_rastreabilidade_pet ORDER BY id_pet"),
]


@app.route("/api/impacto-sql")
def api_impacto_sql():
    need_user()
    resultados = []
    with get_db() as conn:
        for codigo, categoria, titulo, sql in SQL_CATALOGO:
            rows = [dict(r) for r in conn.execute(sql).fetchall()]
            resultados.append(
                {
                    "codigo": codigo, "categoria": categoria, "titulo": titulo, "sql": sql,
                    "colunas": list(rows[0].keys()) if rows else [], "linhas": rows,
                }
            )
    return jsonify({"consultas": resultados})


if __name__ == "__main__":
    ensure_ready()
    port = int(os.environ.get("AURORA_PORT", "5080"))
    app.run(host="127.0.0.1", port=port, debug=False)
