USE ong_aurorapet;

-- ============================================================================
-- AURORAPET v2.1 — AUTENTICAÇÃO POR PERFIL, FAUNA SILVESTRE & RASTREABILIDADE
-- Evolução da branch `heuristicas`:
-- 1. Contas separadas para Cidadão/Adotante e Perfil Institucional ONG (`Usuario`);
-- 2. Órgãos Ambientais Competentes para triagem de Fauna Silvestre (`Orgao_Ambiental`);
-- 3. Campanhas e Doações vinculadas diretamente às ONGs criadoras (`id_ong`);
-- 4. Cadeia completa de rastreabilidade do animal (Cidadão -> ONG/Órgão -> Tutor);
-- 5. Mini rede social com postagens pelo perfil do Usuário, da ONG ou do Pet.
-- ============================================================================

CREATE TABLE IF NOT EXISTS Usuario (
    id_usuario INT AUTO_INCREMENT PRIMARY KEY,
    nome VARCHAR(120) NOT NULL,
    email VARCHAR(190) NOT NULL UNIQUE,
    senha_hash VARCHAR(255) NOT NULL,
    tipo ENUM('CIDADAO', 'ONG') NOT NULL,
    id_ong INT NULL,
    ativo TINYINT(1) NOT NULL DEFAULT 1,
    criado_em DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (id_ong) REFERENCES Ong(id_ong) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS Orgao_Ambiental (
    id_orgao INT AUTO_INCREMENT PRIMARY KEY,
    nome VARCHAR(160) NOT NULL,
    sigla VARCHAR(30) NOT NULL,
    telefone VARCHAR(40) NOT NULL,
    endereco VARCHAR(255) NOT NULL,
    cidade VARCHAR(80) NOT NULL DEFAULT 'Recife - PE',
    latitude DECIMAL(10, 7) NOT NULL,
    longitude DECIMAL(10, 7) NOT NULL,
    cobertura VARCHAR(80) NOT NULL,
    atribuicao VARCHAR(255) NOT NULL,
    site VARCHAR(255) NULL,
    observacao VARCHAR(255) NULL
);

CREATE TABLE IF NOT EXISTS Mural_Curtida (
    id_postagem INT NOT NULL,
    id_usuario INT NOT NULL,
    PRIMARY KEY (id_postagem, id_usuario),
    FOREIGN KEY (id_postagem) REFERENCES Mural_Postagem(id_postagem) ON DELETE CASCADE,
    FOREIGN KEY (id_usuario) REFERENCES Usuario(id_usuario) ON DELETE CASCADE
);

ALTER TABLE Campanha
    ADD COLUMN id_ong INT NULL,
    ADD CONSTRAINT fk_campanha_ong FOREIGN KEY (id_ong) REFERENCES Ong(id_ong) ON DELETE SET NULL;

ALTER TABLE Doacao
    ADD COLUMN id_ong INT NULL,
    ADD CONSTRAINT fk_doacao_ong FOREIGN KEY (id_ong) REFERENCES Ong(id_ong) ON DELETE SET NULL;

ALTER TABLE Pet
    ADD COLUMN categoria VARCHAR(20) NOT NULL DEFAULT 'DOMESTICO',
    ADD COLUMN id_usuario_tutor INT NULL,
    ADD CONSTRAINT fk_pet_usuario_tutor FOREIGN KEY (id_usuario_tutor) REFERENCES Usuario(id_usuario) ON DELETE SET NULL;

ALTER TABLE Sinalizacao_Rua
    ADD COLUMN id_usuario INT NULL,
    ADD COLUMN categoria VARCHAR(20) NOT NULL DEFAULT 'DOMESTICO',
    ADD COLUMN id_orgao_sugerido INT NULL,
    ADD CONSTRAINT fk_sinalizacao_usuario FOREIGN KEY (id_usuario) REFERENCES Usuario(id_usuario) ON DELETE SET NULL,
    ADD CONSTRAINT fk_sinalizacao_orgao FOREIGN KEY (id_orgao_sugerido) REFERENCES Orgao_Ambiental(id_orgao) ON DELETE SET NULL;

ALTER TABLE Interesse_Adocao
    ADD COLUMN id_usuario INT NULL,
    ADD CONSTRAINT fk_interesse_usuario FOREIGN KEY (id_usuario) REFERENCES Usuario(id_usuario) ON DELETE SET NULL;

ALTER TABLE Mural_Postagem
    ADD COLUMN id_usuario INT NULL,
    ADD COLUMN publicado_como VARCHAR(20) NOT NULL DEFAULT 'USUARIO',
    ADD CONSTRAINT fk_mural_usuario FOREIGN KEY (id_usuario) REFERENCES Usuario(id_usuario) ON DELETE SET NULL;

CREATE INDEX idx_pet_categoria ON Pet(categoria, status_adocao);
CREATE INDEX idx_sinalizacao_categoria ON Sinalizacao_Rua(categoria, status_resgate);
CREATE INDEX idx_campanha_ong ON Campanha(id_ong);

-- Views Analíticas v2.1
CREATE OR REPLACE VIEW vw_mapa_pontos_rua_por_bairro AS
SELECT
    s.bairro,
    s.cidade,
    COUNT(*) AS total_sinalizacoes,
    SUM(CASE WHEN s.status_resgate NOT IN ('Recolhido pela ONG', 'Resgatado por Órgão Ambiental') THEN 1 ELSE 0 END) AS aguardando_resgate,
    SUM(CASE WHEN s.status_resgate = 'Recolhido pela ONG' THEN 1 ELSE 0 END) AS acolhidos_por_ong,
    SUM(CASE WHEN p.status_adocao = 'Adotado' THEN 1 ELSE 0 END) AS adotados,
    SUM(CASE WHEN s.categoria = 'SILVESTRE' THEN 1 ELSE 0 END) AS silvestres
FROM Sinalizacao_Rua s
JOIN Pet p ON p.id_pet = s.id_pet
GROUP BY s.bairro, s.cidade;

CREATE OR REPLACE VIEW vw_campanhas_por_ong AS
SELECT
    c.id_campanha,
    c.titulo,
    c.status_campanha,
    c.id_ong,
    o.nome AS ong_nome,
    c.meta_financeira,
    ROUND(COALESCE(SUM(d.valor), 0.00), 2) AS total_arrecadado,
    ROUND((COALESCE(SUM(d.valor), 0.00) / c.meta_financeira) * 100.0, 1) AS percentual_meta
FROM Campanha c
LEFT JOIN Ong o ON o.id_ong = c.id_ong
LEFT JOIN Doacao d ON d.id_campanha = c.id_campanha
GROUP BY c.id_campanha, c.titulo, c.status_campanha, c.id_ong, o.nome, c.meta_financeira;

CREATE OR REPLACE VIEW vw_rastreabilidade_pet AS
SELECT
    p.id_pet,
    p.nome AS pet,
    p.categoria,
    p.especie,
    p.origem_cadastro,
    s.bairro AS bairro_origem,
    SUBSTRING_INDEX(s.reportado_por, ' ', 1) AS sinalizado_por,
    o.nome AS ong_responsavel,
    oa.sigla AS orgao_acionado,
    SUBSTRING_INDEX(COALESCE(u.nome, a.nome_completo), ' ', 1) AS tutor_atual,
    p.status_adocao
FROM Pet p
LEFT JOIN Sinalizacao_Rua s
       ON s.id_sinalizacao = (SELECT MAX(s2.id_sinalizacao) FROM Sinalizacao_Rua s2 WHERE s2.id_pet = p.id_pet)
LEFT JOIN Ong o ON o.id_ong = p.id_ong
LEFT JOIN Orgao_Ambiental oa ON oa.id_orgao = s.id_orgao_sugerido
LEFT JOIN Adotante a ON a.id_adotante = p.id_adotante
LEFT JOIN Usuario u ON u.id_usuario = p.id_usuario_tutor;
