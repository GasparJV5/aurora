import io
import os
import tempfile
import unittest

import app as aurora_app
from db_engine import get_db, seed_demo_data


class AuroraBase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_aurora.db")
        os.environ["AURORA_DB_PATH"] = self.db_path
        os.environ.pop("AURORA_DEMO_MODE", None)
        seed_demo_data(self.db_path, force=True)
        aurora_app.app.config["TESTING"] = True
        aurora_app.login_throttle = aurora_app.sec.LoginThrottle()
        self.client = aurora_app.app.test_client()
        self.csrf = self.client.get("/api/auth/me").get_json()["csrf_token"]

    def tearDown(self):
        self.tmpdir.cleanup()
        os.environ.pop("AURORA_DEMO_MODE", None)

    # -- helpers ----------------------------------------------------------
    def call(self, method, url, json=None, **kwargs):
        headers = kwargs.pop("headers", {})
        headers["X-CSRF-Token"] = self.csrf
        return getattr(self.client, method)(url, json=json, headers=headers, **kwargs)

    def post(self, url, json=None, **kw):
        return self.call("post", url, json=json, **kw)

    def put(self, url, json=None):
        return self.call("put", url, json=json)

    def get(self, url):
        return self.client.get(url)

    def demo(self, perfil, id_ong=None):
        body = {"perfil": perfil}
        if id_ong:
            body["id_ong"] = id_ong
        resp = self.post("/api/auth/demo", body)
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        self.csrf = resp.get_json()["csrf_token"]
        return resp.get_json()["usuario"]

    def logout(self):
        self.post("/api/auth/logout")
        self.csrf = self.client.get("/api/auth/me").get_json()["csrf_token"]


class AuthTests(AuroraBase):
    def test_publico_e_login_obrigatorio(self):
        self.assertEqual(self.get("/").status_code, 200)
        self.assertEqual(self.get("/health").get_json()["status"], "ok")
        self.assertEqual(self.get("/api/resumo").status_code, 401)
        self.assertEqual(self.get("/api/pets").status_code, 401)
        me = self.get("/api/auth/me").get_json()
        self.assertFalse(me["autenticado"])

    def test_cabecalhos_de_seguranca(self):
        resp = self.get("/")
        self.assertIn("default-src 'self'", resp.headers["Content-Security-Policy"])
        self.assertIn("https://tile.openstreetmap.org", resp.headers["Content-Security-Policy"])
        self.assertEqual(resp.headers["Referrer-Policy"], "strict-origin-when-cross-origin")
        self.assertEqual(resp.headers["X-Frame-Options"], "DENY")
        self.assertEqual(resp.headers["X-Content-Type-Options"], "nosniff")

    def test_csrf_obrigatorio(self):
        resp = self.client.post("/api/auth/login", json={"email": "a@b.com", "senha": "x"})
        self.assertEqual(resp.status_code, 403)

    def test_registro_cidadao_e_login(self):
        weak = self.post("/api/auth/registro", {"tipo": "CIDADAO", "nome": "Ana Lima", "email": "ana@ex.com", "senha": "abc"})
        self.assertEqual(weak.status_code, 400)
        ok = self.post(
            "/api/auth/registro",
            {"tipo": "CIDADAO", "nome": "Ana Lima", "email": "ANA@ex.com", "senha": "Senha123"},
        )
        self.assertEqual(ok.status_code, 201)
        self.assertEqual(ok.get_json()["usuario"]["tipo"], "CIDADAO")
        self.csrf = ok.get_json()["csrf_token"]
        self.assertEqual(self.get("/api/resumo").status_code, 200)
        self.logout()
        self.assertEqual(self.get("/api/resumo").status_code, 401)

        dup = self.post(
            "/api/auth/registro",
            {"tipo": "CIDADAO", "nome": "Ana Lima", "email": "ana@ex.com", "senha": "Senha123"},
        )
        self.assertEqual(dup.status_code, 409)

        login = self.post("/api/auth/login", {"email": "ana@ex.com", "senha": "Senha123"})
        self.assertEqual(login.status_code, 200)
        self.assertNotIn("senha_hash", login.get_data(as_text=True))

    def test_registro_ong_cria_instituicao(self):
        bad = self.post(
            "/api/auth/registro",
            {"tipo": "ONG", "nome": "Gestora", "email": "g@ong.org", "senha": "Senha123", "ong": {"nome": "X", "cnpj": "123"}},
        )
        self.assertEqual(bad.status_code, 400)
        ok = self.post(
            "/api/auth/registro",
            {
                "tipo": "ONG", "nome": "Gestora Maria", "email": "maria@ong.org", "senha": "Senha123",
                "ong": {
                    "nome": "ONG Nova Esperança", "cnpj": "55.444.333/0001-22", "bairro": "Boa Viagem",
                    "endereco": "Rua das Flores, 100", "telefone": "(81) 3000-0000", "chave_pix": "pix@nova.org",
                    "capacidade_maxima": 15,
                },
            },
        )
        self.assertEqual(ok.status_code, 201, ok.get_data(as_text=True))
        usuario = ok.get_json()["usuario"]
        self.assertEqual(usuario["tipo"], "ONG")
        self.assertEqual(usuario["ong_nome"], "ONG Nova Esperança")
        self.csrf = ok.get_json()["csrf_token"]
        ongs = self.get("/api/ongs").get_json()["ongs"]
        self.assertTrue(any(o["cnpj"] == "55.444.333/0001-22" for o in ongs))

    def test_bloqueio_apos_falhas_e_demo_desativado(self):
        for _ in range(5):
            r = self.post("/api/auth/login", {"email": "adotante@demo.aurorapet.org", "senha": "errada123"})
            self.assertEqual(r.status_code, 401)
        locked = self.post("/api/auth/login", {"email": "adotante@demo.aurorapet.org", "senha": "errada123"})
        self.assertEqual(locked.status_code, 429)

        os.environ["AURORA_DEMO_MODE"] = "0"
        self.assertEqual(self.post("/api/auth/demo", {"perfil": "adotante"}).status_code, 403)


class RuaESilvestresTests(AuroraBase):
    def test_domestico_recomenda_ong_com_vaga_e_csv(self):
        self.demo("cidadao")
        payload = {
            "nome_pet": "Paçoca da Praia", "especie": "Cão", "porte": "Médio",
            "condicao_aparente": "Desnutrido / Com fome e sede", "bairro": "Janga", "cidade": "Paulista - PE",
            "endereco_referencia": "Orla do Janga", "latitude": -7.9360, "longitude": -34.8260,
            "solicitar_resgate": True,
        }
        resp = self.post("/api/rua/sinalizacoes", payload)
        self.assertEqual(resp.status_code, 201, resp.get_data(as_text=True))
        body = resp.get_json()
        self.assertEqual(body["categoria"], "DOMESTICO")
        self.assertTrue(body["registro_pet"].startswith("RUA-2026-"))
        self.assertGreater(body["ong_mais_proxima"]["vagas_disponiveis"], 0)
        self.assertNotEqual(body["ong_mais_proxima"]["id_ong"], 4)
        csv_resp = self.get("/relatorio/mapeamento-rua.csv")
        self.assertIn("Paçoca da Praia", csv_resp.get_data(as_text=True))

    def test_silvestre_vai_para_orgao_e_nao_para_adocao(self):
        self.demo("cidadao")
        resp = self.post(
            "/api/rua/sinalizacoes",
            {
                "nome_pet": "Sagui da Praça", "especie": "Primata (sagui/macaco)", "bairro": "Casa Forte",
                "endereco_referencia": "Praça de Casa Forte", "latitude": -8.0340, "longitude": -34.9190,
            },
        )
        self.assertEqual(resp.status_code, 201)
        body = resp.get_json()
        self.assertEqual(body["categoria"], "SILVESTRE")
        self.assertIsNone(body["ong_mais_proxima"])
        self.assertIsNotNone(body["orgao_mais_proximo"]["telefone"])
        id_sin = body["sinalizacao"]["id_sinalizacao"]

        deck = self.get("/api/pets?status_adocao=Disponível&categoria=DOMESTICO").get_json()["pets"]
        self.assertFalse(any(p["id_pet"] == body["id_pet"] for p in deck))
        adopt = self.post("/api/adocoes/interesses", {"id_pet": body["id_pet"], "telefone": "(81) 9"})
        self.assertEqual(adopt.status_code, 400)

        # Outro cidadão não altera o caso; quem registrou, sim.
        self.logout()
        self.demo("adotante")
        self.assertEqual(
            self.post(f"/api/rua/sinalizacoes/{id_sin}/status", {"status": "Órgão Ambiental Acionado"}).status_code, 403
        )
        self.logout()
        self.demo("cidadao")
        ok = self.post(f"/api/rua/sinalizacoes/{id_sin}/status", {"status": "Órgão Ambiental Acionado"})
        self.assertEqual(ok.status_code, 200)

        # ONG não acolhe silvestre
        self.logout()
        self.demo("ong", 1)
        self.assertEqual(self.post(f"/api/rua/sinalizacoes/{id_sin}/acolher", {}).status_code, 400)

    def test_ong_acolhe_e_respeita_lotacao_e_permissao(self):
        self.demo("cidadao")
        self.assertEqual(self.post("/api/rua/sinalizacoes/1/acolher", {}).status_code, 403)
        self.logout()

        self.demo("ong", 4)  # lotada (25/25)
        self.assertEqual(self.post("/api/rua/sinalizacoes/1/acolher", {}).status_code, 400)
        self.logout()

        self.demo("ong", 1)
        self.assertEqual(self.post("/api/rua/sinalizacoes/1/acolher", {}).status_code, 200)
        ong1 = next(o for o in self.get("/api/ongs").get_json()["ongs"] if o["id_ong"] == 1)
        self.assertEqual(ong1["vagas_ocupadas"], 37)

    def test_mapa_inclui_adotados_e_silvestres(self):
        self.demo("cidadao")
        data = self.get("/api/rua/sinalizacoes").get_json()
        self.assertTrue(any(s["adotado"] for s in data["sinalizacoes"]))
        self.assertTrue(any(s["categoria"] == "SILVESTRE" for s in data["sinalizacoes"]))
        self.assertTrue(all(s["telefone_contato"] is None for s in data["sinalizacoes"]))
        self.assertTrue(any(b["adotados"] > 0 for b in data["relatorio_bairros"]))


class AdocaoEPerfilTests(AuroraBase):
    def test_fluxo_adocao_libera_edicao_para_tutor(self):
        self.demo("ong", 2)
        self.assertEqual(self.post("/api/adocoes/interesses", {"id_pet": 1, "telefone": "1"}).status_code, 403)
        self.logout()

        self.demo("cidadao")  # Fernanda: ainda não adotou o Caramelo
        resp = self.post(
            "/api/adocoes/interesses",
            {"id_pet": 1, "telefone": "(81) 99888-7766", "cpf": "12312312399", "data_visita_sugerida": "2026-06-20"},
        )
        self.assertEqual(resp.status_code, 201, resp.get_data(as_text=True))
        id_interesse = resp.get_json()["interesse"]["id_interesse"]
        dup = self.post("/api/adocoes/interesses", {"id_pet": 1, "telefone": "(81) 99888-7766"})
        self.assertEqual(dup.status_code, 400)
        self.assertEqual(self.put("/api/pets/1", {"nome": "Hack"}).status_code, 403)
        self.logout()

        # ONG de outra instituição não confirma
        self.demo("ong", 2)
        self.assertEqual(self.post(f"/api/adocoes/interesses/{id_interesse}/confirmar").status_code, 403)
        self.logout()

        self.demo("ong", 1)
        self.assertEqual(self.post(f"/api/adocoes/interesses/{id_interesse}/confirmar").status_code, 200)
        pet = self.get("/api/pets/1").get_json()
        self.assertEqual(pet["status_adocao"], "Adotado")
        self.logout()

        self.demo("cidadao")
        edit = self.put("/api/pets/1", {"historia": "Agora tenho um lar!", "nome": "Caramelo Feliz"})
        self.assertEqual(edit.status_code, 200)
        self.assertEqual(edit.get_json()["nome"], "Caramelo Feliz")
        vac = self.post("/api/pets/1/vacinas", {"nome_item": "Gripe canina", "data_aplicacao": "2026-07-01"})
        self.assertEqual(vac.status_code, 201)
        # tutor não altera status de adoção
        self.put("/api/pets/1", {"status_adocao": "Disponível"})
        self.assertEqual(self.get("/api/pets/1").get_json()["status_adocao"], "Adotado")

    def test_permissoes_de_edicao_por_perfil(self):
        self.demo("adotante")  # tutor do Tigrinho (pet 8)
        self.assertEqual(self.put("/api/pets/8", {"status_saude": "Saudável e feliz"}).status_code, 200)
        self.assertEqual(self.post("/api/pets/8/vacinas", {"nome_item": "V4 reforço"}).status_code, 201)
        self.assertEqual(self.put("/api/pets/1", {"nome": "X"}).status_code, 403)
        self.logout()

        self.demo("ong", 1)
        self.assertEqual(self.put("/api/pets/8", {"nome": "X"}).status_code, 403)
        self.assertEqual(self.put("/api/pets/1", {"status_saude": "Saudável"}).status_code, 200)
        self.logout()

        self.demo("ong", 2)
        self.assertEqual(self.put("/api/pets/8", {"status_saude": "Saudável"}).status_code, 200)

    def test_criar_perfil_por_papel(self):
        self.demo("cidadao")
        tutor = self.post("/api/pets", {"nome": "Bento", "especie": "Gato", "vacina_inicial": "V4"})
        self.assertEqual(tutor.status_code, 201)
        self.assertTrue(tutor.get_json()["pode_editar"])
        self.assertEqual(tutor.get_json()["status_adocao"], "Acompanhamento Tutor")
        self.assertEqual(self.post("/api/pets", {"nome": "Leão", "especie": "Ave silvestre"}).status_code, 400)
        self.logout()

        self.demo("ong", 3)
        ong_pet = self.post("/api/pets", {"nome": "Dom", "especie": "Cão"})
        self.assertEqual(ong_pet.status_code, 201)
        self.assertEqual(ong_pet.get_json()["id_ong"], 3)

    def test_rastreabilidade_sem_vazar_sobrenomes(self):
        self.demo("cidadao")
        detalhe = self.get("/api/pets/8")
        texto = detalhe.get_data(as_text=True)
        self.assertIn("Luciana", texto)
        self.assertNotIn("Luciana Barros", texto)
        titulos = [e["titulo"] for e in detalhe.get_json()["rastreabilidade"]["etapas"]]
        self.assertIn("Avistado e registrado", titulos)
        self.assertIn("Tutor atual", titulos)
        self.assertFalse(detalhe.get_json()["pode_editar"])


class ComunidadeECampanhasTests(AuroraBase):
    def test_mural_autoria_vem_da_sessao(self):
        self.demo("adotante")
        como_usuario = self.post("/api/comunidade/mural", {"legenda": "Olá, rede!", "autor_nome": "Falso"})
        self.assertEqual(como_usuario.status_code, 201)
        self.assertEqual(como_usuario.get_json()["autor_nome"], "Mariana Souza Santos")

        como_pet = self.post("/api/comunidade/mural", {"legenda": "Miau!", "publicar_como": "PET", "id_pet": 8})
        self.assertEqual(como_pet.status_code, 201)
        self.assertEqual(como_pet.get_json()["autor_nome"], "Tigrinho")
        self.assertEqual(como_pet.get_json()["pet_nome"], "Tigrinho")
        nao_pode = self.post("/api/comunidade/mural", {"legenda": "Au!", "publicar_como": "PET", "id_pet": 1})
        self.assertEqual(nao_pode.status_code, 403)
        self.assertEqual(
            self.post("/api/comunidade/mural", {"legenda": "x", "publicar_como": "ONG"}).status_code, 403
        )

        id_post = como_usuario.get_json()["id_postagem"]
        like = self.post(f"/api/comunidade/mural/{id_post}/curtir").get_json()
        self.assertTrue(like["curtiu"])
        self.assertEqual(self.post(f"/api/comunidade/mural/{id_post}/curtir").get_json()["curtidas"], like["curtidas"] - 1)
        com = self.post(f"/api/comunidade/mural/{id_post}/comentarios", {"texto": "Lindo!", "autor_nome": "Falso"})
        self.assertEqual(com.get_json()["autor_nome"], "Mariana Souza Santos")

        feed_pet = self.get("/api/pets/8").get_json()["postagens"]
        self.assertTrue(any(p["autor_nome"] == "Tigrinho" for p in feed_pet))

    def test_ong_publica_como_ong_ou_pet(self):
        self.demo("ong", 1)
        self.assertEqual(self.post("/api/comunidade/mural", {"legenda": "Aviso", "publicar_como": "USUARIO"}).status_code, 403)
        ong = self.post("/api/comunidade/mural", {"legenda": "Feira de adoção sábado!"})
        self.assertEqual(ong.get_json()["autor_tipo"], "ONG")
        pet = self.post("/api/comunidade/mural", {"legenda": "Sou o Thor", "publicar_como": "PET", "id_pet": 6})
        self.assertEqual(pet.status_code, 201)
        self.assertEqual(pet.get_json()["id_ong"], 1)

    def test_campanhas_pertencem_a_ong_e_doacao_aciona_trigger(self):
        self.demo("cidadao")
        self.assertEqual(self.post("/api/campanhas", {"titulo": "X", "meta_financeira": 100}).status_code, 403)
        camps = self.get("/api/campanhas").get_json()["campanhas"]
        self.assertTrue(all(c["id_ong"] for c in camps))
        self.assertEqual(self.post("/api/doacoes", {"valor": 10}).status_code, 400)
        planejada = next(c for c in camps if c["status_campanha"] == "Planejada")
        self.assertEqual(self.post("/api/doacoes", {"valor": 10, "id_campanha": planejada["id_campanha"]}).status_code, 400)
        ativa = next(c for c in camps if c["status_campanha"] == "Ativa")
        ok = self.post("/api/doacoes", {"valor": 100, "id_campanha": ativa["id_campanha"], "forma_pagamento": "Pix"})
        self.assertEqual(ok.status_code, 201)
        self.assertAlmostEqual(ok.get_json()["historico_total_doado"], 100.0)
        self.logout()

        self.demo("ong", 3)
        nova = self.post("/api/campanhas", {"titulo": "Castração Sul", "meta_financeira": 2500})
        self.assertEqual(nova.status_code, 201)
        self.assertEqual(nova.get_json()["id_ong"], 3)
        id_nova = nova.get_json()["id_campanha"]
        self.assertEqual(self.put(f"/api/campanhas/{id_nova}", {"status_campanha": "Encerrada"}).status_code, 200)
        self.logout()
        self.demo("ong", 1)
        self.assertEqual(self.put(f"/api/campanhas/{id_nova}", {"status_campanha": "Ativa"}).status_code, 403)

    def test_upload_valida_conteudo_real(self):
        self.assertEqual(
            self.post("/api/upload", data={"foto": (io.BytesIO(b"\x89PNG\r\n\x1a\nx"), "a.png")},
                      content_type="multipart/form-data").status_code, 401,
        )
        self.demo("cidadao")
        ok = self.post("/api/upload", data={"foto": (io.BytesIO(b"\x89PNG\r\n\x1a\nfake"), "a.png")},
                       content_type="multipart/form-data")
        self.assertEqual(ok.status_code, 201)
        os.remove(os.path.join(aurora_app.UPLOAD_DIR, ok.get_json()["filename"]))
        falso = self.post("/api/upload", data={"foto": (io.BytesIO(b"<script>alert(1)</script>"), "a.png")},
                          content_type="multipart/form-data")
        self.assertEqual(falso.status_code, 400)

    def test_parecer_medico_somente_ong_e_nao_verificado(self):
        body = {
            "nome_profissional": "Dr. Renato Silva", "especialidade": "Psiquiatria",
            "registro_conselho": "CRM-PE 19999", "depoimento": "O convívio complementa o tratamento médico.",
        }
        self.demo("cidadao")
        self.assertEqual(self.post("/api/saude-emocional", body).status_code, 403)
        self.logout()
        self.demo("ong", 1)
        resp = self.post("/api/saude-emocional", body)
        self.assertEqual(resp.status_code, 201)
        self.assertIn("Aguardando verificação", resp.get_json()["status_publicacao"])

    def test_explorador_sql_com_19_consultas_e_views_v21(self):
        self.demo("cidadao")
        consultas = self.get("/api/impacto-sql").get_json()["consultas"]
        self.assertEqual(len(consultas), 19)
        self.assertEqual({c["categoria"] for c in consultas}, {
            "Parte 3 — Impacto social", "v2 — Território e ONGs", "v2.1 — Rastreabilidade e governança",
        })
        rastro = next(c for c in consultas if c["codigo"] == "V21_RASTRO")
        self.assertTrue(any(l["tutor_atual"] == "Mariana" for l in rastro["linhas"]))

    def test_seed_idempotente(self):
        with get_db(self.db_path) as conn:
            antes = conn.execute("SELECT COUNT(*) AS c FROM Mural_Postagem").fetchone()["c"]
        seed_demo_data(self.db_path, force=False)
        with get_db(self.db_path) as conn:
            depois = conn.execute("SELECT COUNT(*) AS c FROM Mural_Postagem").fetchone()["c"]
        self.assertEqual(antes, depois)


if __name__ == "__main__":
    unittest.main()
