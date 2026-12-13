import math
import os
import secrets
import sqlite3
from contextlib import contextmanager

import security as sec

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.environ.get("AURORA_DB_PATH", os.path.join(BASE_DIR, "aurora.db"))


def resolve_db_path(db_path=None):
    return db_path or os.environ.get("AURORA_DB_PATH", DEFAULT_DB_PATH)


@contextmanager
def get_db(db_path=None):
    target = resolve_db_path(db_path)
    conn = sqlite3.connect(target)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    phi1 = math.radians(float(lat1))
    phi2 = math.radians(float(lat2))
    d_phi = math.radians(float(lat2) - float(lat1))
    d_lam = math.radians(float(lon2) - float(lon1))
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2.0) ** 2
    )
    return round(r * (2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))), 2)


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS Ong (
    id_ong INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL,
    cnpj TEXT UNIQUE NOT NULL,
    bairro TEXT NOT NULL,
    cidade TEXT NOT NULL DEFAULT 'Recife - PE',
    endereco TEXT NOT NULL,
    latitude REAL NOT NULL,
    longitude REAL NOT NULL,
    telefone TEXT NOT NULL,
    whatsapp TEXT,
    horario_recepcao TEXT NOT NULL,
    capacidade_maxima INTEGER NOT NULL CHECK (capacidade_maxima > 0),
    vagas_ocupadas INTEGER NOT NULL DEFAULT 0 CHECK (vagas_ocupadas >= 0),
    status_recepcao TEXT NOT NULL DEFAULT 'Recepção Aberta',
    chave_pix TEXT NOT NULL,
    como_doar TEXT NOT NULL,
    insumos_prioritarios TEXT,
    sobre TEXT
);

CREATE TABLE IF NOT EXISTS Doador (
    id_doador INTEGER PRIMARY KEY AUTOINCREMENT,
    nome_completo_ou_razao TEXT NOT NULL,
    cpf_cnpj TEXT UNIQUE NOT NULL,
    email TEXT,
    historico_total_doado REAL DEFAULT 0.00
);

CREATE TABLE IF NOT EXISTS Voluntario (
    id_voluntario INTEGER PRIMARY KEY AUTOINCREMENT,
    nome_completo TEXT NOT NULL,
    especialidade TEXT NOT NULL,
    horas_acumuladas INTEGER DEFAULT 0 CHECK (horas_acumuladas >= 0)
);

CREATE TABLE IF NOT EXISTS Adotante (
    id_adotante INTEGER PRIMARY KEY AUTOINCREMENT,
    nome_completo TEXT NOT NULL,
    cpf TEXT UNIQUE NOT NULL,
    telefone TEXT,
    endereco TEXT,
    termo_responsabilidade_assinado INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS Campanha (
    id_campanha INTEGER PRIMARY KEY AUTOINCREMENT,
    titulo TEXT NOT NULL,
    meta_financeira REAL NOT NULL CHECK (meta_financeira > 0),
    status_campanha TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS Pet (
    id_pet INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL,
    especie TEXT NOT NULL,
    data_resgate TEXT NOT NULL,
    status_saude TEXT NOT NULL,
    status_adocao TEXT NOT NULL,
    id_adotante INTEGER NULL,
    id_ong INTEGER NULL,
    porte TEXT DEFAULT 'Médio',
    sexo TEXT DEFAULT 'Não informado',
    idade_estimada TEXT DEFAULT 'Adulto jovem',
    raca TEXT DEFAULT 'SRD (Sem Raça Definida)',
    castrado INTEGER DEFAULT 0,
    microchip_registro TEXT,
    temperamento TEXT DEFAULT 'Dócil e sociável',
    perfil_emocional TEXT DEFAULT 'Companhia afetuosa para o dia a dia',
    historia TEXT,
    foto_url TEXT,
    origem_cadastro TEXT DEFAULT 'ONG',
    FOREIGN KEY (id_adotante) REFERENCES Adotante(id_adotante) ON DELETE SET NULL,
    FOREIGN KEY (id_ong) REFERENCES Ong(id_ong) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS Doacao (
    id_doacao INTEGER PRIMARY KEY AUTOINCREMENT,
    valor REAL NOT NULL CHECK (valor >= 0),
    data_doacao TEXT NOT NULL,
    forma_pagamento TEXT NOT NULL,
    id_doador INTEGER NOT NULL,
    id_campanha INTEGER NULL,
    FOREIGN KEY (id_doador) REFERENCES Doador(id_doador) ON DELETE RESTRICT,
    FOREIGN KEY (id_campanha) REFERENCES Campanha(id_campanha) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS Cuidado_Pet (
    id_voluntario INTEGER NOT NULL,
    id_pet INTEGER NOT NULL,
    data_atendimento TEXT NOT NULL,
    descricao_atividade TEXT NOT NULL,
    PRIMARY KEY (id_voluntario, id_pet, data_atendimento),
    FOREIGN KEY (id_voluntario) REFERENCES Voluntario(id_voluntario) ON DELETE RESTRICT,
    FOREIGN KEY (id_pet) REFERENCES Pet(id_pet) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS Sinalizacao_Rua (
    id_sinalizacao INTEGER PRIMARY KEY AUTOINCREMENT,
    id_pet INTEGER NOT NULL,
    id_ong_sugerida INTEGER NULL,
    reportado_por TEXT NOT NULL,
    telefone_contato TEXT,
    bairro TEXT NOT NULL,
    cidade TEXT NOT NULL DEFAULT 'Recife - PE',
    endereco_referencia TEXT NOT NULL,
    latitude REAL NOT NULL,
    longitude REAL NOT NULL,
    condicao_aparente TEXT NOT NULL,
    observacoes TEXT,
    foto_url TEXT,
    solicitar_resgate INTEGER DEFAULT 1,
    status_resgate TEXT NOT NULL DEFAULT 'Resgate Solicitado',
    criado_em TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (id_pet) REFERENCES Pet(id_pet) ON DELETE CASCADE,
    FOREIGN KEY (id_ong_sugerida) REFERENCES Ong(id_ong) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS Vacina_Registro_Pet (
    id_vacina INTEGER PRIMARY KEY AUTOINCREMENT,
    id_pet INTEGER NOT NULL,
    tipo_registro TEXT NOT NULL DEFAULT 'Vacina',
    nome_item TEXT NOT NULL,
    lote_ou_clinica TEXT,
    data_aplicacao TEXT NOT NULL,
    proxima_dose TEXT NULL,
    observacoes TEXT,
    FOREIGN KEY (id_pet) REFERENCES Pet(id_pet) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS Interesse_Adocao (
    id_interesse INTEGER PRIMARY KEY AUTOINCREMENT,
    id_pet INTEGER NOT NULL,
    id_ong INTEGER NULL,
    nome_interessado TEXT NOT NULL,
    cpf TEXT,
    telefone TEXT NOT NULL,
    motivo_busca TEXT NOT NULL,
    acompanhamento_medico_ciente INTEGER DEFAULT 1,
    data_visita_sugerida TEXT NOT NULL,
    observacoes TEXT,
    status_visita TEXT NOT NULL DEFAULT 'Visita Agendada na ONG',
    criado_em TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (id_pet) REFERENCES Pet(id_pet) ON DELETE CASCADE,
    FOREIGN KEY (id_ong) REFERENCES Ong(id_ong) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS Mural_Postagem (
    id_postagem INTEGER PRIMARY KEY AUTOINCREMENT,
    id_ong INTEGER NULL,
    id_pet INTEGER NULL,
    autor_nome TEXT NOT NULL,
    autor_tipo TEXT NOT NULL DEFAULT 'Comunidade',
    legenda TEXT NOT NULL,
    foto_url TEXT,
    curtidas INTEGER NOT NULL DEFAULT 0,
    criado_em TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (id_ong) REFERENCES Ong(id_ong) ON DELETE SET NULL,
    FOREIGN KEY (id_pet) REFERENCES Pet(id_pet) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS Mural_Comentario (
    id_comentario INTEGER PRIMARY KEY AUTOINCREMENT,
    id_postagem INTEGER NOT NULL,
    autor_nome TEXT NOT NULL,
    autor_tipo TEXT NOT NULL DEFAULT 'Comunidade',
    texto TEXT NOT NULL,
    criado_em TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (id_postagem) REFERENCES Mural_Postagem(id_postagem) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS Relato_Saude_Emocional (
    id_relato INTEGER PRIMARY KEY AUTOINCREMENT,
    nome_profissional TEXT NOT NULL,
    especialidade TEXT NOT NULL,
    registro_conselho TEXT NOT NULL,
    titulo TEXT NOT NULL,
    depoimento TEXT NOT NULL,
    aviso_clinico TEXT NOT NULL,
    status_publicacao TEXT NOT NULL DEFAULT 'Espaço Preparado'
);

-- v2.1: contas de acesso (Cidadão/Adotante e ONG), órgãos ambientais e curtidas únicas
CREATE TABLE IF NOT EXISTS Usuario (
    id_usuario INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    senha_hash TEXT NOT NULL,
    tipo TEXT NOT NULL CHECK (tipo IN ('CIDADAO', 'ONG')),
    id_ong INTEGER NULL,
    ativo INTEGER NOT NULL DEFAULT 1,
    criado_em TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (id_ong) REFERENCES Ong(id_ong) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS Orgao_Ambiental (
    id_orgao INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL,
    sigla TEXT NOT NULL,
    telefone TEXT NOT NULL,
    endereco TEXT NOT NULL,
    cidade TEXT NOT NULL DEFAULT 'Recife - PE',
    latitude REAL NOT NULL,
    longitude REAL NOT NULL,
    cobertura TEXT NOT NULL,
    atribuicao TEXT NOT NULL,
    site TEXT,
    observacao TEXT
);

CREATE TABLE IF NOT EXISTS Mural_Curtida (
    id_postagem INTEGER NOT NULL,
    id_usuario INTEGER NOT NULL,
    PRIMARY KEY (id_postagem, id_usuario),
    FOREIGN KEY (id_postagem) REFERENCES Mural_Postagem(id_postagem) ON DELETE CASCADE,
    FOREIGN KEY (id_usuario) REFERENCES Usuario(id_usuario) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_pet_status_busca ON Pet(status_adocao, especie);
CREATE INDEX IF NOT EXISTS idx_doacao_cronologia ON Doacao(data_doacao);
CREATE INDEX IF NOT EXISTS idx_cuidado_pet_data ON Cuidado_Pet(data_atendimento);
CREATE INDEX IF NOT EXISTS idx_sinalizacao_bairro_status ON Sinalizacao_Rua(bairro, status_resgate);
CREATE INDEX IF NOT EXISTS idx_vacina_pet_proxima ON Vacina_Registro_Pet(id_pet, proxima_dose);

CREATE TRIGGER IF NOT EXISTS trg_atualiza_historico_doador
AFTER INSERT ON Doacao
BEGIN
    UPDATE Doador
       SET historico_total_doado = ROUND(COALESCE(historico_total_doado, 0) + NEW.valor, 2)
     WHERE id_doador = NEW.id_doador;
END;

CREATE VIEW IF NOT EXISTS vw_dashboard_campanhas AS
SELECT
    c.id_campanha,
    c.titulo,
    c.meta_financeira,
    c.status_campanha,
    ROUND(COALESCE(SUM(d.valor), 0.00), 2) AS total_arrecadado,
    ROUND(c.meta_financeira - COALESCE(SUM(d.valor), 0.00), 2) AS saldo_restante
FROM Campanha c
LEFT JOIN Doacao d ON d.id_campanha = c.id_campanha
GROUP BY c.id_campanha, c.titulo, c.meta_financeira, c.status_campanha;

CREATE VIEW IF NOT EXISTS vw_dashboard_impacto AS
SELECT
    p.especie,
    p.status_adocao,
    COUNT(*) AS total_pets
FROM Pet p
GROUP BY p.especie, p.status_adocao;

CREATE VIEW IF NOT EXISTS vw_lotacao_ongs AS
SELECT
    o.id_ong,
    o.nome,
    o.bairro,
    o.cidade,
    o.capacidade_maxima,
    o.vagas_ocupadas,
    MAX(o.capacidade_maxima - o.vagas_ocupadas, 0) AS vagas_disponiveis,
    ROUND((CAST(o.vagas_ocupadas AS REAL) / o.capacidade_maxima) * 100.0, 1) AS taxa_ocupacao_pct,
    o.status_recepcao
FROM Ong o;
"""


# Evolução v2.1 (espelha sql/06_evolucao_login_rastreabilidade_v21.sql no MySQL):
# colunas acrescentadas sobre o modelo v2 sem perder dados já existentes.
MIGRATIONS = [
    ("Campanha", "id_ong", "INTEGER REFERENCES Ong(id_ong) ON DELETE SET NULL"),
    ("Doacao", "id_ong", "INTEGER REFERENCES Ong(id_ong) ON DELETE SET NULL"),
    ("Pet", "categoria", "TEXT NOT NULL DEFAULT 'DOMESTICO'"),
    ("Pet", "id_usuario_tutor", "INTEGER REFERENCES Usuario(id_usuario) ON DELETE SET NULL"),
    ("Sinalizacao_Rua", "id_usuario", "INTEGER REFERENCES Usuario(id_usuario) ON DELETE SET NULL"),
    ("Sinalizacao_Rua", "categoria", "TEXT NOT NULL DEFAULT 'DOMESTICO'"),
    (
        "Sinalizacao_Rua",
        "id_orgao_sugerido",
        "INTEGER REFERENCES Orgao_Ambiental(id_orgao) ON DELETE SET NULL",
    ),
    ("Interesse_Adocao", "id_usuario", "INTEGER REFERENCES Usuario(id_usuario) ON DELETE SET NULL"),
    ("Mural_Postagem", "id_usuario", "INTEGER REFERENCES Usuario(id_usuario) ON DELETE SET NULL"),
    ("Mural_Postagem", "publicado_como", "TEXT NOT NULL DEFAULT 'USUARIO'"),
]

VIEWS_SQL = """
DROP VIEW IF EXISTS vw_mapa_pontos_rua_por_bairro;
CREATE VIEW vw_mapa_pontos_rua_por_bairro AS
SELECT
    s.bairro,
    s.cidade,
    COUNT(*) AS total_sinalizacoes,
    SUM(CASE WHEN s.status_resgate NOT IN ('Recolhido pela ONG', 'Resgatado por Órgão Ambiental')
             THEN 1 ELSE 0 END) AS aguardando_resgate,
    SUM(CASE WHEN s.status_resgate = 'Recolhido pela ONG' THEN 1 ELSE 0 END) AS acolhidos_por_ong,
    SUM(CASE WHEN p.status_adocao = 'Adotado' THEN 1 ELSE 0 END) AS adotados,
    SUM(CASE WHEN s.categoria = 'SILVESTRE' THEN 1 ELSE 0 END) AS silvestres
FROM Sinalizacao_Rua s
JOIN Pet p ON p.id_pet = s.id_pet
GROUP BY s.bairro, s.cidade;

DROP VIEW IF EXISTS vw_campanhas_por_ong;
CREATE VIEW vw_campanhas_por_ong AS
SELECT
    c.id_campanha,
    c.titulo,
    c.status_campanha,
    c.id_ong,
    o.nome AS ong_nome,
    c.meta_financeira,
    ROUND(COALESCE(SUM(d.valor), 0.00), 2) AS total_arrecadado,
    ROUND(COALESCE(SUM(d.valor), 0.00) / c.meta_financeira * 100.0, 1) AS percentual_meta
FROM Campanha c
LEFT JOIN Ong o ON o.id_ong = c.id_ong
LEFT JOIN Doacao d ON d.id_campanha = c.id_campanha
GROUP BY c.id_campanha, c.titulo, c.status_campanha, c.id_ong, o.nome, c.meta_financeira;

DROP VIEW IF EXISTS vw_rastreabilidade_pet;
CREATE VIEW vw_rastreabilidade_pet AS
SELECT
    p.id_pet,
    p.nome AS pet,
    p.categoria,
    p.especie,
    p.origem_cadastro,
    s.bairro AS bairro_origem,
    SUBSTR(s.reportado_por, 1, INSTR(s.reportado_por || ' ', ' ') - 1) AS sinalizado_por,
    o.nome AS ong_responsavel,
    oa.sigla AS orgao_acionado,
    SUBSTR(COALESCE(u.nome, a.nome_completo), 1,
           INSTR(COALESCE(u.nome, a.nome_completo) || ' ', ' ') - 1) AS tutor_atual,
    p.status_adocao
FROM Pet p
LEFT JOIN Sinalizacao_Rua s
       ON s.id_sinalizacao = (SELECT MAX(id_sinalizacao) FROM Sinalizacao_Rua WHERE id_pet = p.id_pet)
LEFT JOIN Ong o ON o.id_ong = p.id_ong
LEFT JOIN Orgao_Ambiental oa ON oa.id_orgao = s.id_orgao_sugerido
LEFT JOIN Adotante a ON a.id_adotante = p.id_adotante
LEFT JOIN Usuario u ON u.id_usuario = p.id_usuario_tutor;
"""


def _ensure_column(conn, table, column, ddl):
    cols = [row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()]
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")


def init_db(db_path=None):
    with get_db(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        for table, column, ddl in MIGRATIONS:
            _ensure_column(conn, table, column, ddl)
        conn.executescript(VIEWS_SQL)
        conn.executescript(
            """
            CREATE INDEX IF NOT EXISTS idx_pet_categoria ON Pet(categoria, status_adocao);
            CREATE INDEX IF NOT EXISTS idx_sinalizacao_categoria ON Sinalizacao_Rua(categoria, status_resgate);
            CREATE INDEX IF NOT EXISTS idx_campanha_ong ON Campanha(id_ong);
            """
        )


DEMO_CAMPANHA_ONG = {1: 1, 2: 2, 3: 2, 4: 1, 5: 3, 6: 4}


def _seed_v21(conn):
    """Dados de demonstração da v2.1 (idempotente): contas, órgãos, vínculos e rastreabilidade."""
    if conn.execute("SELECT COUNT(*) AS c FROM Orgao_Ambiental").fetchone()["c"] == 0:
        conn.executemany(
            """
            INSERT INTO Orgao_Ambiental (
                id_orgao, nome, sigla, telefone, endereco, cidade, latitude, longitude,
                cobertura, atribuicao, site, observacao
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    1, "Polícia Militar Ambiental — CIPOMA (PMPE)", "CIPOMA", "190",
                    "Acione pelo 190 — a guarnição é direcionada ao local", "Recife - PE",
                    -8.0476, -34.8770, "Pernambuco",
                    "Resgate e proteção de fauna silvestre, combate a maus-tratos e crimes ambientais",
                    None, "Ligue 190 e informe que se trata de fauna silvestre em risco.",
                ),
                (
                    2, "Corpo de Bombeiros Militar de PE — Resgate de animais", "CBMPE", "193",
                    "Acione pelo 193 — a equipe é enviada ao local", "Recife - PE",
                    -8.0630, -34.8713, "Pernambuco",
                    "Captura e resgate de animais silvestres em área urbana (serpentes, aves em risco) e animais em perigo",
                    None, "Indicado para serpentes, animais presos ou risco imediato a pessoas.",
                ),
                (
                    3, "IBAMA — Linha Verde", "IBAMA", "0800 061 8080",
                    "Atendimento telefônico nacional", "Recife - PE",
                    -8.0522, -34.8947, "Nacional",
                    "Denúncias e orientações sobre fauna silvestre, tráfico de animais e crimes ambientais",
                    "https://www.gov.br/ibama", "Canal nacional de denúncias ambientais.",
                ),
                (
                    4, "CPRH — Agência Estadual de Meio Ambiente", "CPRH", "Canal oficial: cprh.pe.gov.br",
                    "Consulte o site oficial para unidades e canais de denúncia", "Recife - PE",
                    -8.0599, -34.8803, "Pernambuco",
                    "Fiscalização ambiental e orientação sobre fauna silvestre no estado",
                    "https://www.cprh.pe.gov.br", "Confirme no site oficial o canal mais atual para fauna.",
                ),
            ],
        )

    if conn.execute("SELECT COUNT(*) AS c FROM Usuario").fetchone()["c"] == 0:
        contas = [
            (1, "ONG AuroraPet — Sede Recife", "ong1@demo.aurorapet.org", "ONG", 1),
            (2, "Abrigo Patinhas de Olinda", "ong2@demo.aurorapet.org", "ONG", 2),
            (3, "Instituto Vida Animal Sul", "ong3@demo.aurorapet.org", "ONG", 3),
            (4, "Refúgio São Francisco Norte", "ong4@demo.aurorapet.org", "ONG", 4),
            (5, "Mariana Souza Santos", "adotante@demo.aurorapet.org", "CIDADAO", None),
            (6, "Fernanda Albuquerque", "cidadao@demo.aurorapet.org", "CIDADAO", None),
        ]
        for id_usuario, nome, email, tipo, id_ong in contas:
            # Senha aleatória descartada: contas demo só entram pelo botão de acesso demonstração.
            conn.execute(
                "INSERT INTO Usuario (id_usuario, nome, email, senha_hash, tipo, id_ong) VALUES (?, ?, ?, ?, ?, ?)",
                (id_usuario, nome, email, sec.hash_password(secrets.token_urlsafe(24)), tipo, id_ong),
            )

    # Campanhas e doações passam a pertencer a uma ONG
    for id_campanha, id_ong in DEMO_CAMPANHA_ONG.items():
        conn.execute(
            "UPDATE Campanha SET id_ong = ? WHERE id_campanha = ? AND id_ong IS NULL",
            (id_ong, id_campanha),
        )
    conn.execute(
        """
        UPDATE Doacao
           SET id_ong = (SELECT c.id_ong FROM Campanha c WHERE c.id_campanha = Doacao.id_campanha)
         WHERE id_ong IS NULL AND id_campanha IS NOT NULL
        """
    )
    conn.execute("UPDATE Doacao SET id_ong = 1 WHERE id_ong IS NULL AND id_campanha IS NULL")

    # Vínculos de conta demo (tutor e sinalizador)
    conn.execute(
        """
        UPDATE Pet SET id_usuario_tutor = 5
         WHERE id_pet = 8 AND id_usuario_tutor IS NULL
           AND EXISTS (SELECT 1 FROM Usuario WHERE id_usuario = 5)
        """
    )
    conn.execute(
        """
        UPDATE Sinalizacao_Rua SET id_usuario = 6
         WHERE id_sinalizacao = 1 AND id_usuario IS NULL
           AND EXISTS (SELECT 1 FROM Usuario WHERE id_usuario = 6)
        """
    )

    # Origem de resgate dos pets já adotados (pontos "Adotados" no mapa)
    origens = [
        (5, 3, "Paulo Henrique Lima", "Piedade", "Jaboatão dos Guararapes - PE",
         "Av. Bernardo Vieira de Melo, próximo ao posto", -8.1752, -34.9175,
         "Abandonado adulto dócil", "2026-04-05 09:10:00"),
        (8, 2, "Luciana Barros", "Casa Caiada", "Olinda - PE",
         "Rua do Sol, próximo à praça", -7.9981, -34.8402,
         "Filhote desacompanhado", "2026-05-11 17:30:00"),
        (11, 1, "Rodrigo Tavares", "Santo Amaro", "Recife - PE",
         "Av. Cruz Cabugá, em frente ao mercado", -8.0412, -34.8788,
         "Fêmea abandonada em caixa", "2026-06-02 08:05:00"),
        (3, 2, "Sandra Cavalcanti", "Varadouro", "Olinda - PE",
         "Rua Bispo Coutinho, próximo ao Alto da Sé", -8.0136, -34.8515,
         "Filhote magro", "2026-03-01 11:40:00"),
    ]
    for (id_pet, id_ong, quem, bairro, cidade, ref, lat, lng, cond, quando) in origens:
        pet_existe = conn.execute("SELECT 1 FROM Pet WHERE id_pet = ?", (id_pet,)).fetchone()
        ja_tem = conn.execute("SELECT 1 FROM Sinalizacao_Rua WHERE id_pet = ?", (id_pet,)).fetchone()
        if pet_existe and not ja_tem:
            conn.execute(
                """
                INSERT INTO Sinalizacao_Rua (
                    id_pet, id_ong_sugerida, reportado_por, bairro, cidade, endereco_referencia,
                    latitude, longitude, condicao_aparente, foto_url, solicitar_resgate,
                    status_resgate, criado_em, categoria
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 'Recolhido pela ONG', ?, 'DOMESTICO')
                """,
                (id_pet, id_ong, quem, bairro, cidade, ref, lat, lng, cond,
                 f"/api/ilustracao-pet/{id_pet}.svg", quando),
            )

    # Fauna silvestre de demonstração
    silvestres = [
        ("SILV-DEMO-0001", "Sagui — Dois Irmãos", "Primata (sagui/macaco)", "2026-06-09",
         "Avistado em árvore • Aparenta bom estado", "Encaminhado a Órgão Ambiental",
         "Primata silvestre", 1, "Dois Irmãos", "Mata ao lado da Av. Dois Irmãos",
         -8.0178, -34.9500, "Silvestre • Primata em árvore", "Órgão Ambiental Acionado",
         "2026-06-09 10:20:00"),
        ("SILV-DEMO-0002", "Jiboia — Casa Forte", "Réptil (cobra/jabuti/iguana)", "2026-06-05",
         "Serpente no quintal • Sem lesões aparentes", "Resgatado por Órgão Ambiental",
         "Serpente não peçonhenta (identificação pelo órgão)", 2, "Casa Forte",
         "Quintal de residência na Rua Dr. Carlos Chagas",
         -8.0345, -34.9186, "Silvestre • Serpente em residência", "Resgatado por Órgão Ambiental",
         "2026-06-05 15:45:00"),
    ]
    pet_silvestre_ids = {}
    for (reg, nome, especie, data_res, saude, status, raca, id_orgao, bairro, ref, lat, lng,
         cond, status_sin, quando) in silvestres:
        existente = conn.execute(
            "SELECT id_pet FROM Pet WHERE microchip_registro = ?", (reg,)
        ).fetchone()
        if existente:
            pet_silvestre_ids[reg] = existente["id_pet"]
            continue
        cur = conn.execute(
            """
            INSERT INTO Pet (
                nome, especie, data_resgate, status_saude, status_adocao, porte, sexo,
                idade_estimada, raca, castrado, microchip_registro, temperamento,
                perfil_emocional, historia, origem_cadastro, categoria
            ) VALUES (?, ?, ?, ?, ?, 'Pequeno', 'Não informado', 'A avaliar', ?, 0, ?,
                      'Silvestre — não manusear', 'Não se aplica (fauna silvestre)', ?, 'RUA', 'SILVESTRE')
            """,
            (nome, especie, data_res, saude, status, raca, reg,
             f"Registro cidadão em {bairro}. Fauna silvestre não é adotável: o caso é encaminhado ao órgão competente."),
        )
        id_pet = cur.lastrowid
        pet_silvestre_ids[reg] = id_pet
        conn.execute(
            "UPDATE Pet SET foto_url = ? WHERE id_pet = ?",
            (f"/api/ilustracao-pet/{id_pet}.svg", id_pet),
        )
        conn.execute(
            """
            INSERT INTO Sinalizacao_Rua (
                id_pet, id_ong_sugerida, id_usuario, reportado_por, bairro, cidade,
                endereco_referencia, latitude, longitude, condicao_aparente, foto_url,
                solicitar_resgate, status_resgate, criado_em, categoria, id_orgao_sugerido
            ) VALUES (?, NULL, 6, 'Fernanda Albuquerque', ?, 'Recife - PE', ?, ?, ?, ?, ?, 1, ?, ?,
                      'SILVESTRE', ?)
            """,
            (id_pet, bairro, ref, lat, lng, cond, f"/api/ilustracao-pet/{id_pet}.svg",
             status_sin, quando, id_orgao),
        )

    # Mini rede social: postagens "como pet" e vínculo de autoria
    conn.execute(
        "UPDATE Mural_Postagem SET publicado_como = 'ONG' WHERE autor_tipo = 'ONG' AND publicado_como = 'USUARIO'"
    )

    def _post(legenda, id_pet, id_usuario, id_ong, autor_nome, autor_tipo, como, curtidas, quando):
        if id_pet is None:
            return None
        if not conn.execute("SELECT 1 FROM Pet WHERE id_pet = ?", (id_pet,)).fetchone():
            return None
        if conn.execute("SELECT 1 FROM Mural_Postagem WHERE legenda = ?", (legenda,)).fetchone():
            return None
        cur = conn.execute(
            """
            INSERT INTO Mural_Postagem (
                id_ong, id_pet, id_usuario, autor_nome, autor_tipo, publicado_como,
                legenda, foto_url, curtidas, criado_em
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (id_ong, id_pet, id_usuario, autor_nome, autor_tipo, como, legenda,
             f"/api/ilustracao-pet/{id_pet}.svg", curtidas, quando),
        )
        return cur.lastrowid

    post_tigrinho = _post(
        "Primeira semana de casa nova! Tomei meu reforço de vacina e já durmo nos pés da cama. 😸",
        8, 5, None, "Tigrinho", "Pet", "PET", 12, "2026-06-13 08:15:00",
    )
    if post_tigrinho:
        conn.execute(
            "INSERT INTO Mural_Comentario (id_postagem, autor_nome, autor_tipo, texto, criado_em) VALUES (?, ?, ?, ?, ?)",
            (post_tigrinho, "Abrigo Patinhas de Olinda", "ONG",
             "Que alegria te ver tão bem, Tigrinho! Obrigado pela adoção responsável.", "2026-06-13 09:02:00"),
        )
    _post(
        "Hoje foi dia de passeio no parque com a equipe! Sigo sereno, esperando a visita de quem vai ser meu humano. 🐶💚",
        1, 1, 1, "Caramelo", "Pet", "PET", 18, "2026-06-12 16:40:00",
    )
    jiboia = pet_silvestre_ids.get("SILV-DEMO-0002")
    _post(
        "Obrigada à equipe do órgão ambiental que veio rápido buscar a jiboia aqui em casa. Ela foi solta em área adequada!",
        jiboia, 6, None, "Fernanda Albuquerque", "Cidadão", "USUARIO", 9, "2026-06-05 19:10:00",
    )


def seed_demo_data(db_path=None, force=False):
    init_db(db_path)
    with get_db(db_path) as conn:
        existing = conn.execute("SELECT COUNT(*) AS c FROM Ong").fetchone()["c"]
        if existing > 0 and not force:
            _seed_v21(conn)
            return False

        if force:
            for tbl in [
                "Mural_Comentario",
                "Mural_Curtida",
                "Mural_Postagem",
                "Interesse_Adocao",
                "Vacina_Registro_Pet",
                "Sinalizacao_Rua",
                "Cuidado_Pet",
                "Doacao",
                "Pet",
                "Campanha",
                "Adotante",
                "Voluntario",
                "Doador",
                "Usuario",
                "Ong",
                "Orgao_Ambiental",
                "Relato_Saude_Emocional",
            ]:
                conn.execute(f"DELETE FROM {tbl}")

        # 1. ONGs Parceiras em Recife e RMR
        conn.executemany(
            """
            INSERT INTO Ong (
                id_ong, nome, cnpj, bairro, cidade, endereco, latitude, longitude,
                telefone, whatsapp, horario_recepcao, capacidade_maxima, vagas_ocupadas,
                status_recepcao, chave_pix, como_doar, insumos_prioritarios, sobre
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    1,
                    "ONG AuroraPet — Sede Recife",
                    "41.200.100/0001-10",
                    "Boa Vista",
                    "Recife - PE",
                    "Rua da Aurora, 485 - Boa Vista, Recife - PE",
                    -8.0578,
                    -34.8829,
                    "(81) 3222-4010",
                    "5581991104010",
                    "Seg a Sáb • 08h30 às 17h30 (Visitas de adoção com acolhimento)",
                    45,
                    36,
                    "Recepção Aberta",
                    "pix@aurorapet.org.br",
                    "PIX direto (CNPJ/E-mail), entrega presencial de ração/medicamentos ou apadrinhamento mensal.",
                    "Ração filhote e adulto, Doxiciclina, Sachês úmidos, Tapetes higiênicos",
                    "Sede central dedicada ao resgate responsável, reabilitação clínica e adoção consciente como elo de saúde e afeto.",
                ),
                (
                    2,
                    "Abrigo Patinhas de Olinda",
                    "42.310.220/0001-55",
                    "Casa Caiada",
                    "Olinda - PE",
                    "Av. José Augusto Moreira, 1120 - Casa Caiada, Olinda - PE",
                    -7.9942,
                    -34.8425,
                    "(81) 3431-8820",
                    "5581992208820",
                    "Ter a Dom • 09h00 às 16h30",
                    30,
                    27,
                    "Capacidade em Atenção",
                    "doacoes@patinhasolinda.org.br",
                    "PIX institucional ou ponto de coleta na recepção do abrigo em Casa Caiada.",
                    "Areia higiênica para gatos, Vacina V4/V10, Antipulgas e mantas",
                    "Referência na Zona Norte e Olinda no acolhimento de felinos e cães idosos resgatados das ruas.",
                ),
                (
                    3,
                    "Instituto Vida Animal Sul",
                    "43.550.330/0001-89",
                    "Piedade",
                    "Jaboatão dos Guararapes - PE",
                    "Av. Bernardo Vieira de Melo, 2340 - Piedade, Jaboatão - PE",
                    -8.1745,
                    -34.9189,
                    "(81) 3361-5509",
                    "5581993305509",
                    "Seg a Sáb • 09h00 às 17h00",
                    40,
                    28,
                    "Recepção Aberta",
                    "43.550.330/0001-89",
                    "PIX CNPJ, transferência para campanhas de castração ou doação de insumos cirúrgicos.",
                    "Ração sênior, Vermífugos amplo espectro, Gaze e soro fisiológico",
                    "Atuação integrada no litoral sul da RMR com foco em triagem veterinária, castração e feiras presenciais.",
                ),
                (
                    4,
                    "Refúgio São Francisco Norte",
                    "44.890.440/0001-21",
                    "Janga",
                    "Paulista - PE",
                    "Av. Dr. Cláudio José Gueiros Leite, 1890 - Janga, Paulista - PE",
                    -7.9351,
                    -34.8258,
                    "(81) 3434-7712",
                    "5581994407712",
                    "Qua a Dom • 10h00 às 16h00 (Somente adoções — vagas de entrada lotadas)",
                    25,
                    25,
                    "Lotação Máxima",
                    "apoio@refugiosaofrancisco.org.br",
                    "PIX para ampliação de baias e custeio de exames hematológicos.",
                    "Ração cães porte médio/grande, Produtos de limpeza veterinária",
                    "Abrigo comunitário no litoral norte; prioriza adoções responsáveis para abrir novas vagas de resgate.",
                ),
            ],
        )

        # 2. Massa Base da Parte 3 (57 registros originais com nomes fictícios)
        conn.executemany(
            "INSERT INTO Doador (id_doador, nome_completo_ou_razao, cpf_cnpj, email, historico_total_doado) VALUES (?, ?, ?, ?, ?)",
            [
                (1, "Lucas Almeida Ferreira", "11111111111", "lucas.ferreira@exemplo.com", 0.00),
                (2, "Clara Maria Cavalcanti", "22222222222", "clara.cavalcanti@exemplo.com", 0.00),
                (3, "Empresa Alimentos Recife S.A.", "12345678000100", "corporativo@recifealimentos.exemplo.com", 0.00),
                (4, "Instituto Amigos dos Animais", "22334455000122", "contato@amigosanimais.exemplo.org", 0.00),
                (5, "Carlos Eduardo Lins", "55555555555", "carlos.lins@exemplo.com", 0.00),
                (6, "Mariana Souza Santos", "66666666666", "mariana.santos@exemplo.com", 0.00),
                (7, "Farmácia Vida Animal Ltda.", "33445566000133", "parcerias@vidaanimal.exemplo.com", 0.00),
                (8, "Juliana Mendes Cruz", "77777777777", "juliana.cruz@exemplo.com", 0.00),
            ],
        )

        conn.executemany(
            "INSERT INTO Voluntario (id_voluntario, nome_completo, especialidade, horas_acumuladas) VALUES (?, ?, ?, ?)",
            [
                (1, "Bruno Henrique Costa", "Resgate de Campo", 45),
                (2, "Gabriel Nogueira Lima", "Auxílio Operacional", 30),
                (3, "Dra. Helena Azevedo Melo", "Apoio Veterinário", 60),
                (4, "Rafael Teixeira Dias", "Feiras de Adoção", 18),
                (5, "Matheus Ribeiro Gomes", "Logística de Insumos", 22),
                (6, "Amanda Oliveira Rocha", "Triagem Clínica", 36),
                (7, "Rafaela Moura Santos", "Banho e Higiene", 14),
                (8, "Carlos Augusto Menezes", "Atendimento e Acolhimento", 27),
            ],
        )

        conn.executemany(
            "INSERT INTO Adotante (id_adotante, nome_completo, cpf, telefone, endereco, termo_responsabilidade_assinado) VALUES (?, ?, ?, ?, ?, ?)",
            [
                (1, "Rafael Teixeira Dias", "33333333333", "(81) 90000-2222", "Recife - PE", 1),
                (2, "Matheus Ribeiro Gomes", "44444444444", "(81) 90000-3333", "Jaboatão dos Guararapes - PE", 1),
                (3, "Mariana Souza Santos", "88888888888", "(81) 90000-8888", "Olinda - PE", 1),
                (4, "Carlos Eduardo Lins", "99999999999", "(81) 90000-9999", "Recife - PE", 1),
                (5, "Juliana Mendes Cruz", "12121212121", "(81) 90000-4444", "Paulista - PE", 1),
                (6, "Rafaela Moura Santos", "34343434343", "(81) 90000-5555", "Recife - PE", 1),
                (7, "Amanda Oliveira Rocha", "56565656565", "(81) 90000-6666", "Camaragibe - PE", 1),
                (8, "Carlos Augusto Menezes", "78787878787", "(81) 90000-7777", "Recife - PE", 1),
            ],
        )

        conn.executemany(
            "INSERT INTO Campanha (id_campanha, titulo, meta_financeira, status_campanha) VALUES (?, ?, ?, ?)",
            [
                (1, "Mutirão do Resgate - Caso Canil Clandestino", 8000.00, "Ativa"),
                (2, "Inverno Aquecido para Patinhas", 3000.00, "Planejada"),
                (3, "Campanha de Castração Zona Norte", 15000.00, "Concluída"),
                (4, "Ração para o Abrigo Central", 5000.00, "Ativa"),
                (5, "Vacinação Solidária", 7000.00, "Ativa"),
                (6, "Lar Temporário para Filhotes", 4500.00, "Planejada"),
            ],
        )

        # 12 Pets originais enriquecidos + 3 Pets criados a partir de sinalizações fotográficas na rua
        conn.executemany(
            """
            INSERT INTO Pet (
                id_pet, nome, especie, data_resgate, status_saude, status_adocao, id_adotante,
                id_ong, porte, sexo, idade_estimada, raca, castrado, microchip_registro,
                temperamento, perfil_emocional, historia, foto_url, origem_cadastro
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    1, "Caramelo", "Cão", "2026-01-15", "Saudável e vacinado", "Disponível", None,
                    1, "Médio", "Macho", "2 anos", "SRD Caramelo", 1, "AUR-2026-0001",
                    "Afetuoso, calmo e adora companhia no sofá",
                    "Companhia calma (Ansiedade & Rotina)",
                    "Resgatado próximo ao centro do Recife; extremamente carinhoso, cria vínculo rápido e traz serenidade para a rotina da casa.",
                    "/api/ilustracao-pet/1.svg", "ONG",
                ),
                (
                    2, "Bolinha", "Cão", "2026-02-10", "Tratamento de Erliquiose", "Em Tratamento", None,
                    1, "Pequeno", "Macho", "1 ano e 6 meses", "SRD Pelo Curto", 0, "AUR-2026-0002",
                    "Meigo, silencioso e muito grato ao cuidado",
                    "Acolhimento afetivo (Solidão & Luto)",
                    "Em reta final do protocolo de doxiciclina na sede Boa Vista; responde super bem ao carinho da equipe.",
                    "/api/ilustracao-pet/2.svg", "ONG",
                ),
                (
                    3, "Frajola", "Gato", "2026-03-01", "Saudável", "Adotado", 1,
                    2, "Pequeno", "Macho", "1 ano", "SRD Bicolor", 1, "AUR-2026-0003",
                    "Brincalhão e ronronador",
                    "Acolhimento afetivo (Solidão & Luto)",
                    "Encontrou uma família amorosa em Recife após acompanhamento completo de vacinas.",
                    "/api/ilustracao-pet/3.svg", "ONG",
                ),
                (
                    4, "Luna", "Gato", "2026-03-12", "Recuperação cirúrgica", "Em Tratamento", None,
                    2, "Pequeno", "Fêmea", "8 meses", "SRD Cinza", 1, "AUR-2026-0004",
                    "Tranquila, observadora e delicada",
                    "Companhia calma (Ansiedade & Rotina)",
                    "Passou por castração e recuperação ortopédica leve em Olinda; logo estará liberada para adoção.",
                    "/api/ilustracao-pet/4.svg", "ONG",
                ),
                (
                    5, "Rex", "Cão", "2026-04-05", "Saudável", "Adotado", 2,
                    3, "Grande", "Macho", "3 anos", "SRD Mestiço Pastor", 1, "AUR-2026-0005",
                    "Protetor, leal e adora passeios",
                    "Energia & Caminhadas (Estímulo ao ar livre)",
                    "Adotado presencialmente em Jaboatão com termo de responsabilidade assinado e retorno vacinal em dia.",
                    "/api/ilustracao-pet/5.svg", "ONG",
                ),
                (
                    6, "Pipoca", "Cão", "2026-04-22", "Saudável e castrada", "Disponível", None,
                    1, "Pequeno", "Fêmea", "1 ano", "SRD Branca", 1, "AUR-2026-0006",
                    "Alegre, dócil com idosos e apartamentos",
                    "Acolhimento afetivo (Solidão & Luto)",
                    "Ideal para quem mora só ou perdeu um ente querido e busca presença alegre, leve e constante dentro de casa.",
                    "/api/ilustracao-pet/6.svg", "ONG",
                ),
                (
                    7, "Mimi", "Gato", "2026-05-03", "Nutrição recuperada e vacinada", "Disponível", None,
                    2, "Pequeno", "Fêmea", "1 ano e 2 meses", "SRD Tricolor", 1, "AUR-2026-0007",
                    "Serena, adora colo durante leitura ou trabalho",
                    "Companhia calma (Ansiedade & Rotina)",
                    "Chegou com desnutrição leve, ganhou peso com acompanhamento voluntário e hoje ronrona no colo de quem chega.",
                    "/api/ilustracao-pet/7.svg", "ONG",
                ),
                (
                    8, "Tigrinho", "Gato", "2026-05-11", "Saudável", "Adotado", 3,
                    2, "Pequeno", "Macho", "9 meses", "SRD Rajado", 1, "AUR-2026-0008",
                    "Curioso e carinhoso",
                    "Companhia calma (Ansiedade & Rotina)",
                    "Adotado em Olinda; segue com carteira vacinal acompanhada pela plataforma.",
                    "/api/ilustracao-pet/8.svg", "ONG",
                ),
                (
                    9, "Nina", "Cão", "2026-05-18", "Recuperação pós-resgate", "Em Tratamento", None,
                    3, "Médio", "Fêmea", "2 anos", "SRD", 0, "AUR-2026-0009",
                    "Doce e resiliente",
                    "Companhia calma (Ansiedade & Rotina)",
                    "Resgatada após sinalização comunitária em Piedade; recebendo suplementação e socialização.",
                    "/api/ilustracao-pet/9.svg", "RUA",
                ),
                (
                    10, "Thor", "Cão", "2026-05-25", "Saudável, vacinado e castrado", "Disponível", None,
                    3, "Médio", "Macho", "2 anos e 4 meses", "SRD Dourado", 1, "AUR-2026-0010",
                    "Sociável, companheiro de caminhada matinal",
                    "Energia & Caminhadas (Estímulo ao ar livre)",
                    "Excelente parceiro para incentivar caminhadas diárias ao ar livre, exposição solar e rotina ativa.",
                    "/api/ilustracao-pet/10.svg", "ONG",
                ),
                (
                    11, "Mel", "Gato", "2026-06-02", "Saudável", "Adotado", 4,
                    1, "Pequeno", "Fêmea", "1 ano", "SRD Amarela", 1, "AUR-2026-0011",
                    "Calma e afetuosa",
                    "Acolhimento afetivo (Solidão & Luto)",
                    "Adotada na sede Recife com acompanhamento pós-adoção positivo.",
                    "/api/ilustracao-pet/11.svg", "ONG",
                ),
                (
                    12, "Bidu", "Cão", "2026-06-08", "Triagem concluída • 1ª dose V10", "Disponível", None,
                    4, "Pequeno", "Macho", "10 meses", "SRD Felpudo", 0, "AUR-2026-0012",
                    "Simpático, atento e muito apegado a pessoas",
                    "Acolhimento afetivo (Solidão & Luto)",
                    "Acolhido no Refúgio Norte; sua adoção também ajuda a liberar vaga para novos resgates urgentes!",
                    "/api/ilustracao-pet/12.svg", "ONG",
                ),
                (
                    13, "Sol", "Cão", "2026-06-11", "Avistada na rua • Dócil e faminta", "Aguardando Resgate", None,
                    1, "Médio", "Fêmea", "Adulta (~2 anos)", "SRD Amarela", 0, "RUA-2026-0013",
                    "Aproxima-se abanando o rabo em busca de água",
                    "Companhia calma (Ansiedade & Rotina)",
                    "Perfil criado por moradora ao fotografar próximo à Praça do Derby; aguarda equipe da ONG mais próxima.",
                    "/api/ilustracao-pet/13.svg", "RUA",
                ),
                (
                    14, "Chico", "Gato", "2026-06-12", "Avistado na rua • Filhote assustado", "Aguardando Resgate", None,
                    2, "Pequeno", "Macho", "Filhote (~4 meses)", "SRD Cinza e Branco", 0, "RUA-2026-0014",
                    "Escondido sob marquise, permite aproximação com sachê",
                    "Companhia calma (Ansiedade & Rotina)",
                    "Fotografado por comerciante no Varadouro em Olinda; encaminhado para fila do Abrigo Patinhas.",
                    "/api/ilustracao-pet/14.svg", "RUA",
                ),
                (
                    15, "Amora", "Cão", "2026-06-12", "Pata traseira mancando leve", "Aguardando Resgate", None,
                    3, "Pequeno", "Fêmea", "Jovem (~1 ano)", "SRD Preta e Caramelo", 0, "RUA-2026-0015",
                    "Calma, aceitou água e abrigo provisório na portaria",
                    "Acolhimento afetivo (Solidão & Luto)",
                    "Sinalizada na orla de Boa Viagem/Piedade; moradores aguardam recolhimento pelo Instituto Vida Animal Sul.",
                    "/api/ilustracao-pet/15.svg", "RUA",
                ),
            ],
        )

        conn.executemany(
            "INSERT INTO Cuidado_Pet (id_voluntario, id_pet, data_atendimento, descricao_atividade) VALUES (?, ?, ?, ?)",
            [
                (1, 1, "2026-01-16", "Resgate e transporte inicial"),
                (3, 2, "2026-02-11", "Acompanhamento clínico e hemograma"),
                (2, 3, "2026-03-02", "Organização de adoção responsável"),
                (4, 4, "2026-03-15", "Monitoramento pós-cirúrgico e curativo"),
                (6, 7, "2026-05-05", "Triagem clínica inicial e suporte nutricional"),
                (7, 6, "2026-05-08", "Banho terapêutico, higiene e socialização"),
                (8, 10, "2026-05-26", "Avaliação comportamental para caminhadas"),
            ],
        )

        conn.executemany(
            "INSERT INTO Doacao (id_doacao, valor, data_doacao, forma_pagamento, id_doador, id_campanha) VALUES (?, ?, ?, ?, ?, ?)",
            [
                (1, 350.00, "2026-01-20", "Pix", 1, 1),
                (2, 1500.00, "2026-03-10", "Transferência", 2, 3),
                (3, 200.00, "2026-04-15", "Pix", 1, None),
                (4, 5000.00, "2026-05-05", "Transferência", 3, 1),
                (5, 850.00, "2026-05-12", "Pix", 5, 4),
                (6, 1200.00, "2026-05-20", "Cartão", 6, 5),
                (7, 3000.00, "2026-06-01", "Transferência", 4, 5),
                (8, 450.00, "2026-06-10", "Pix", 8, 6),
            ],
        )

        # 3. Sinalizações de Animais na Rua (Mapa & Relatório Territorial)
        conn.executemany(
            """
            INSERT INTO Sinalizacao_Rua (
                id_sinalizacao, id_pet, id_ong_sugerida, reportado_por, telefone_contato,
                bairro, cidade, endereco_referencia, latitude, longitude,
                condicao_aparente, observacoes, foto_url, solicitar_resgate, status_resgate, criado_em
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    1, 13, 1, "Fernanda Albuquerque", "(81) 99710-1122",
                    "Derby", "Recife - PE", "Praça do Derby, próximo ao ponto de táxi",
                    -8.0544, -34.8979, "Desnutrido / Com fome",
                    "Coloquei água e ração; muito dócil, permite colocar guia.",
                    "/api/ilustracao-pet/13.svg", 1, "Resgate Solicitado", "2026-06-11 08:40:00",
                ),
                (
                    2, 14, 2, "Roberto Cavalcanti", "(81) 99622-3344",
                    "Varadouro", "Olinda - PE", "Av. Presidente Kennedy, próximo à padaria central",
                    -8.0178, -34.8551, "Filhote desacompanhado",
                    "Filhote miando embaixo da marquise desde ontem à noite.",
                    "/api/ilustracao-pet/14.svg", 1, "Resgate Solicitado", "2026-06-12 07:15:00",
                ),
                (
                    3, 15, 3, "Camila Vasconcelos", "(81) 99833-7788",
                    "Boa Viagem", "Recife - PE", "Rua Setúbal, altura do nº 900",
                    -8.1364, -34.9042, "Ferido / Mancando",
                    "Portaria do prédio está guardando ela em local seguro até a ONG chegar.",
                    "/api/ilustracao-pet/15.svg", 1, "Resgate Solicitado", "2026-06-12 10:05:00",
                ),
                (
                    4, 1, 1, "Paulo Sérgio", "(81) 99120-4545",
                    "Boa Vista", "Recife - PE", "Av. Conde da Boa Vista, esquina com Rua da Soledade",
                    -8.0589, -34.8891, "Abandonado adulto dócil",
                    "Resgatado pela equipe da sede AuroraPet e já vacinado!",
                    "/api/ilustracao-pet/1.svg", 1, "Recolhido pela ONG", "2026-01-15 14:20:00",
                ),
                (
                    5, 9, 3, "Eduarda Melo", "(81) 99411-9090",
                    "Boa Viagem", "Recife - PE", "Pracinha de Boa Viagem, lateral da igreja",
                    -8.1311, -34.9010, "Desgaste físico pós-chuva",
                    "Acolhida pelo Instituto Vida Animal Sul para reabilitação.",
                    "/api/ilustracao-pet/9.svg", 1, "Recolhido pela ONG", "2026-05-18 16:50:00",
                ),
            ],
        )

        # 4. Carteira Digital de Vacinas & Registros Clínicos
        conn.executemany(
            """
            INSERT INTO Vacina_Registro_Pet (
                id_pet, tipo_registro, nome_item, lote_ou_clinica, data_aplicacao, proxima_dose, observacoes
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (1, "Vacina", "Polivalente V10 (1ª e Reforço)", "Clínica Solidária Aurora • Lote V10-882", "2026-02-01", "2027-02-01", "Imunização anual completa"),
                (1, "Vacina", "Antirrábica", "Campanha Municipal Recife • Lote AR-410", "2026-02-15", "2027-02-15", "Sem reações adversas"),
                (1, "Vermífugo", "Drontal Plus", "ONG AuroraPet", "2026-05-10", "2026-11-10", "Dose conforme 14 kg"),
                (2, "Exame/Consulta", "Hemograma + PCR Erliquiose", "Dra. Helena Azevedo", "2026-02-11", "2026-06-25", "Retorno para alta clínica"),
                (6, "Vacina", "Polivalente V10 + Antirrábica", "ONG AuroraPet • Lote V10-915", "2026-05-02", "2027-05-02", "Apta para convivência domiciliar"),
                (6, "Castração", "Ovariohisterectomia eletiva", "Mutirão Zona Norte", "2026-05-12", None, "Cicatrização 100% concluída"),
                (7, "Vacina", "Quádrupla Felina (V4)", "Abrigo Patinhas Olinda", "2026-05-20", "2027-05-20", "Teste FIV/FeLV negativo"),
                (10, "Vacina", "Polivalente V10 + Antirrábica", "Instituto Vida Animal Sul", "2026-05-28", "2027-05-28", "Carteira pronta para entrega na adoção"),
                (12, "Vacina", "Polivalente V10 (1ª dose)", "Refúgio São Francisco", "2026-06-09", "2026-06-30", "Agendar reforço de 21 dias"),
            ],
        )

        # 5. Visitas Presenciais de Adoção (geradas pelos Cards estilo Tinder)
        conn.executemany(
            """
            INSERT INTO Interesse_Adocao (
                id_interesse, id_pet, id_ong, nome_interessado, cpf, telefone,
                motivo_busca, acompanhamento_medico_ciente, data_visita_sugerida, observacoes, status_visita
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    1, 6, 1, "Beatriz Vasconcelos", "10928374655", "(81) 99540-1212",
                    "Companhia afetiva para rotina em home office e redução de ansiedade",
                    1, "2026-06-15", "Moro em apartamento telado na Boa Vista; quero conhecer a Pipoca pessoalmente.",
                    "Visita Agendada na ONG",
                ),
            ],
        )

        # 6. Mural Comunitário (Fotos e Comentários das ONGs e Usuários)
        conn.executemany(
            """
            INSERT INTO Mural_Postagem (
                id_postagem, id_ong, id_pet, autor_nome, autor_tipo, legenda, foto_url, curtidas, criado_em
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    1, 1, 1, "ONG AuroraPet — Sede Recife", "ONG",
                    "Olhem o brilho no olhar do Caramelo após completar o ciclo vacinal! Ele é super sereno, adora ficar pertinho enquanto alguém lê ou trabalha e está esperando uma visita presencial na nossa sede da Boa Vista.",
                    "/api/ilustracao-pet/1.svg", 24, "2026-06-10 15:30:00",
                ),
                (
                    2, 2, 7, "Abrigo Patinhas de Olinda", "ONG",
                    "Evolução emocionante da Mimi: chegou com desnutrição leve em maio, ganhou peso, recebeu a vacina V4 e hoje é a gatinha mais carinhosa do gatil. Obrigado a todos os doadores da campanha de ração!",
                    "/api/ilustracao-pet/7.svg", 19, "2026-06-11 11:10:00",
                ),
                (
                    3, 3, 5, "Matheus Ribeiro (Adotante do Rex)", "Adotante",
                    "Passando para mostrar que o Rex já virou meu parceiro oficial de caminhada todo fim de tarde em Piedade! Adotar na ONG mudou completamente meu ânimo e minha rotina.",
                    "/api/ilustracao-pet/5.svg", 31, "2026-06-12 09:20:00",
                ),
            ],
        )

        conn.executemany(
            """
            INSERT INTO Mural_Comentario (
                id_postagem, autor_nome, autor_tipo, texto, criado_em
            ) VALUES (?, ?, ?, ?, ?)
            """,
            [
                (1, "Dra. Helena Azevedo", "Voluntário", "O Caramelo tem um temperamento incrível, super calmo e dócil no consultório!", "2026-06-10 16:05:00"),
                (1, "Clara Maria", "Comunidade", "Compartilhei no grupo do prédio aqui no Derby, ele merece muito um lar!", "2026-06-10 17:40:00"),
                (3, "Instituto Vida Animal Sul", "ONG", "Que alegria ver vocês dois tão bem, Matheus! Obrigado pela adoção responsável e por manter as vacinas em dia.", "2026-06-12 09:45:00"),
            ],
        )

        # 7. Saúde Emocional & Espaço para Relato Médico Convidado
        conn.executemany(
            """
            INSERT INTO Relato_Saude_Emocional (
                id_relato, nome_profissional, especialidade, registro_conselho,
                titulo, depoimento, aviso_clinico, status_publicacao
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    1,
                    "Espaço Reservado — Médico(a) Parceiro(a) Convidado(a)",
                    "Psiquiatria / Saúde Mental & Clínica Médica",
                    "CRM/CRP a vincular",
                    "O vínculo humano-animal como suporte complementar em quadros de solidão, luto, ansiedade e depressão",
                    "A convivência diária e responsável com um animal de estimação favorece a estruturação de rotina, o estímulo à atividade física leve, a redução da sensação de isolamento social e o acolhimento afetivo em momentos de perda familiar ou estresse emocional. Este espaço está estruturado para receber o parecer clínico assinado por médico parceiro do projeto AuroraPet.",
                    "IMPORTANTE: A adoção de um animal é um gesto de afeto e responsabilidade mútua e NÃO substitui diagnóstico, psicoterapia ou tratamento médico. Pessoas enfrentando depressão, ansiedade intensa ou luto devem manter acompanhamento regular com seu médico e equipe de saúde.",
                    "Espaço Preparado para Parecer Médico",
                ),
            ],
        )
        _seed_v21(conn)
        return True
