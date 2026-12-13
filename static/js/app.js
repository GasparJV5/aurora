"use strict";

/* ==========================================================================
   AuroraPet v2.1 — front-end
   Sessão/permissões vêm do servidor; aqui só adaptamos a interface ao perfil.
   ========================================================================== */

const state = {
  user: null,
  csrf: "",
  demo: false,
  ongs: [],
  orgaos: [],
  campanhas: [],
  pets: [],
  petsEditaveis: [],
  deck: [],
  deckIndex: 0,
  filtroEspecie: "",
  filtroPetsCat: "",
  sinalizacoes: [],
  consultasSql: [],
  fotoRua: "",
  fotoNovoPet: "",
  fotoEditPet: "",
  map: null,
  camadas: {},
  marcadorClique: null,
  petPerfil: null,
  petPerfilTab: "feed",
  appCarregado: false,
};

const WILD_SPECIES = [
  "Ave silvestre", "Primata (sagui/macaco)", "Réptil (cobra/jabuti/iguana)",
  "Preguiça / Tamanduá", "Gambá / Timbu", "Outro silvestre",
];

const $ = (id) => document.getElementById(id);

function esc(val) {
  if (val === null || val === undefined) return "";
  return String(val)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

const ehOng = () => state.user && state.user.tipo === "ONG";
const hojeISO = () => new Date().toISOString().slice(0, 10);
const moeda = (v) => `R$ ${Number(v || 0).toLocaleString("pt-BR", { minimumFractionDigits: 2 })}`;

function fmtData(valor) {
  if (!valor) return "";
  const s = String(valor);
  const m = s.match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (!m) return s;
  const hora = s.length > 10 ? s.slice(11, 16) : "";
  return `${m[3]}/${m[2]}/${m[1]}${hora ? " " + hora : ""}`;
}

function toast(msg, type = "ok") {
  const box = $("toastContainer");
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = msg;
  box.appendChild(el);
  setTimeout(() => el.remove(), 4800);
}

class SessaoExpirada extends Error {}

async function api(url, options = {}) {
  const opts = { credentials: "same-origin", ...options };
  opts.headers = { ...(opts.headers || {}) };
  if (state.csrf) opts.headers["X-CSRF-Token"] = state.csrf;
  if (opts.body && !(opts.body instanceof FormData) && typeof opts.body === "object") {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(opts.body);
  }
  const resp = await fetch(url, opts);
  const data = await resp.json().catch(() => ({}));
  if (resp.status === 401 && data.login) {
    state.user = null;
    mostrarLogin();
    throw new SessaoExpirada(data.erro || "Sessão expirada.");
  }
  if (!resp.ok) throw new Error(data.erro || `Erro HTTP ${resp.status}`);
  return data;
}

async function uploadImagem(file) {
  const fd = new FormData();
  fd.append("foto", file);
  const res = await api("/api/upload", { method: "POST", body: fd });
  return res.url;
}

function tratarErro(err) {
  if (err instanceof SessaoExpirada) return;
  toast(err.message || "Algo deu errado.", "err");
}

/* ==========================================================================
   AUTENTICAÇÃO
   ========================================================================== */
function mostrarLogin() {
  document.body.dataset.role = "anon";
  $("appShell").classList.add("hidden");
  $("authScreen").classList.remove("hidden");
  $("demoBox").classList.toggle("hidden", !state.demo);
  state.appCarregado = false;
}

function mostrarErroAuth(msg) {
  const el = $("authErro");
  el.textContent = msg;
  el.classList.toggle("hidden", !msg);
}

function alternarAuth(modo) {
  const entrar = modo === "entrar";
  $("btnAuthEntrar").classList.toggle("active", entrar);
  $("btnAuthCriar").classList.toggle("active", !entrar);
  $("formLogin").classList.toggle("hidden", !entrar);
  $("formRegistro").classList.toggle("hidden", entrar);
  mostrarErroAuth("");
}

async function aplicarSessao(me) {
  state.csrf = me.csrf_token || state.csrf;
  state.demo = !!me.demo_habilitado;
  if (me.autenticado) {
    state.user = me.usuario;
    entrarNoApp();
  } else {
    state.user = null;
    mostrarLogin();
  }
}

function entrarNoApp() {
  const u = state.user;
  document.body.dataset.role = u.tipo;
  $("authScreen").classList.add("hidden");
  $("appShell").classList.remove("hidden");
  $("userNome").textContent = u.tipo === "ONG" && u.ong_nome ? u.ong_nome : u.nome;
  $("userTipo").textContent = u.tipo === "ONG" ? "Perfil ONG" : "Cidadão / Adotante";
  $("userAvatar").textContent = (u.nome || "?").trim().charAt(0).toUpperCase();
  switchTab("tabAdotar");
  refreshTudo().catch(tratarErro);
}

async function iniciarSessao() {
  try {
    const me = await api("/api/auth/me");
    await aplicarSessao(me);
  } catch (err) {
    mostrarLogin();
    tratarErro(err);
  }
}

function lerOngDoRegistro() {
  return {
    nome: $("regOngNome").value,
    cnpj: $("regOngCnpj").value,
    bairro: $("regOngBairro").value,
    cidade: $("regOngCidade").value,
    endereco: $("regOngEndereco").value,
    telefone: $("regOngTelefone").value,
    chave_pix: $("regOngPix").value,
    capacidade_maxima: Number($("regOngCap").value || 20),
    latitude: Number($("regOngLat").value),
    longitude: Number($("regOngLng").value),
  };
}

function configurarAuth() {
  $("btnAuthEntrar").addEventListener("click", () => alternarAuth("entrar"));
  $("btnAuthCriar").addEventListener("click", () => alternarAuth("criar"));

  document.querySelectorAll('input[name="regTipo"]').forEach((radio) => {
    radio.addEventListener("change", () => {
      const ong = document.querySelector('input[name="regTipo"]:checked').value === "ONG";
      $("regOngCampos").classList.toggle("hidden", !ong);
    });
  });

  $("formLogin").addEventListener("submit", async (e) => {
    e.preventDefault();
    mostrarErroAuth("");
    try {
      const me = await api("/api/auth/login", {
        method: "POST",
        body: { email: $("loginEmail").value, senha: $("loginSenha").value },
      });
      $("loginSenha").value = "";
      await aplicarSessao(me);
    } catch (err) {
      mostrarErroAuth(err.message);
    }
  });

  $("formRegistro").addEventListener("submit", async (e) => {
    e.preventDefault();
    mostrarErroAuth("");
    const tipo = document.querySelector('input[name="regTipo"]:checked').value;
    const body = {
      tipo,
      nome: $("regNome").value,
      email: $("regEmail").value,
      senha: $("regSenha").value,
    };
    if (tipo === "ONG") body.ong = lerOngDoRegistro();
    try {
      const me = await api("/api/auth/registro", { method: "POST", body });
      $("regSenha").value = "";
      await aplicarSessao(me);
      toast("Conta criada! Bem-vindo(a) ao AuroraPet.");
    } catch (err) {
      mostrarErroAuth(err.message);
    }
  });

  document.querySelectorAll("[data-demo]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      mostrarErroAuth("");
      try {
        const body = { perfil: btn.dataset.demo };
        if (btn.dataset.demo === "ong") body.id_ong = Number($("demoOngSelect").value);
        const me = await api("/api/auth/demo", { method: "POST", body });
        await aplicarSessao(me);
      } catch (err) {
        mostrarErroAuth(err.message);
      }
    });
  });

  $("btnLogout").addEventListener("click", async () => {
    try {
      await api("/api/auth/logout", { method: "POST" });
    } catch (_) { /* sessão já encerrada */ }
    state.user = null;
    state.csrf = "";
    const me = await fetch("/api/auth/me", { credentials: "same-origin" }).then((r) => r.json());
    state.csrf = me.csrf_token;
    state.demo = !!me.demo_habilitado;
    mostrarLogin();
  });
}

/* ==========================================================================
   NAVEGAÇÃO
   ========================================================================== */
function switchTab(tabId) {
  document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tabId));
  document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === tabId));
  if (tabId === "tabRua") {
    requestAnimationFrame(() => {
      setTimeout(() => {
        iniciarMapa();
        if (state.map) {
          state.map.invalidateSize({ animate: false });
        }
      }, 60);
    });
  }
}

function switchSub(subId) {
  document.querySelectorAll(".subtab-btn").forEach((b) => b.classList.toggle("active", b.dataset.sub === subId));
  document.querySelectorAll(".sub-panel").forEach((p) => p.classList.toggle("active", p.id === subId));
}

/* ==========================================================================
   INDICADORES
   ========================================================================== */
async function carregarResumo() {
  const r = await api("/api/resumo");
  $("kpiDisponiveis").textContent = r.pets_disponiveis;
  $("kpiRuaAbertos").textContent = r.sinalizacoes_aguardando;
  $("kpiSilvestres").textContent = r.silvestres_registrados;
  $("kpiVagasOngs").textContent = r.vagas_livres_rede;
  $("kpiAdotados").textContent = r.pets_adotados;
  $("kpiArrecadado").textContent = moeda(r.total_arrecadado);
}

/* ==========================================================================
   ADOTAR (cards estilo Tinder — somente cães e gatos)
   ========================================================================== */
async function carregarDeck() {
  const params = new URLSearchParams({ status_adocao: "Disponível", categoria: "DOMESTICO" });
  if (state.filtroEspecie) params.set("especie", state.filtroEspecie);
  const data = await api(`/api/pets?${params.toString()}`);
  state.deck = (data.pets || []).filter((p) => p.especie === "Cão" || p.especie === "Gato");
  state.deckIndex = 0;
  renderCardAtual();
}

function renderCardAtual() {
  const deck = $("tinderDeck");
  const counter = $("deckCounter");
  if (!state.deck.length) {
    counter.textContent = "Nenhum pet disponível neste filtro.";
    deck.innerHTML = `<div class="subcard" style="margin:auto;text-align:center;"><h4>Nenhum pet encontrado</h4><p class="small-muted mt-sm">Tente outro filtro ou volte mais tarde — as ONGs atualizam a vitrine constantemente.</p></div>`;
    return;
  }
  if (state.deckIndex >= state.deck.length) {
    counter.textContent = `Você viu todos os ${state.deck.length} pets`;
    deck.innerHTML = `<div class="subcard" style="margin:auto;text-align:center;"><h4>🐾 Fim da pilha!</h4><p class="small-muted mt-sm">Toque em ↺ para rever os animais disponíveis.</p></div>`;
    return;
  }
  const pet = state.deck[state.deckIndex];
  counter.textContent = `Card ${state.deckIndex + 1} de ${state.deck.length}`;
  deck.innerHTML = `
    <article class="tinder-card" id="activeTinderCard">
      <div class="tinder-stamp stamp-love" id="stampLove">ADOTAR 💚</div>
      <div class="tinder-stamp stamp-skip" id="stampSkip">PRÓXIMO</div>
      <div class="tinder-photo-wrap">
        <img src="${esc(pet.foto_url)}" alt="Foto de ${esc(pet.nome)}" draggable="false" />
        <div class="emotional-tag-badge">💚 ${esc(pet.perfil_emocional || "Companhia afetiva")}</div>
      </div>
      <div class="tinder-body">
        <div class="tinder-title-row">
          <h3>${esc(pet.nome)}</h3>
          <span class="pet-code">${esc(pet.microchip_registro || `ID #${pet.id_pet}`)}</span>
        </div>
        <div class="pet-pills">
          <span class="pill">${esc(pet.especie)} • ${esc(pet.porte || "Médio")}</span>
          <span class="pill">${esc(pet.sexo || "")} • ${esc(pet.idade_estimada || "")}</span>
          <span class="pill">${pet.castrado ? "✂️ Castrado(a)" : "Castração a avaliar"}</span>
          <span class="pill pill-health">💉 ${pet.total_vacinas || 0} registros</span>
        </div>
        <p class="tinder-story">${esc(pet.historia || pet.temperamento || "")}</p>
        <div class="tinder-ong-box">
          <strong>🏥 ${esc(pet.ong_nome || "ONG parceira AuroraPet")}</strong><br />
          <span>📍 ${esc(pet.ong_endereco || pet.ong_bairro || "Recife - PE")}</span><br />
          <span>🕒 ${esc(pet.ong_horario || "Visitas presenciais")}</span>
        </div>
      </div>
    </article>`;
  ligarGestoSwipe($("activeTinderCard"), pet);
}

function ligarGestoSwipe(card, pet) {
  if (!card) return;
  let startX = 0, currentX = 0, dragging = false;
  const love = $("stampLove"), skip = $("stampSkip");

  card.addEventListener("pointerdown", (e) => {
    dragging = true; startX = e.clientX; currentX = 0;
    card.style.transition = "none";
    card.setPointerCapture(e.pointerId);
  });
  card.addEventListener("pointermove", (e) => {
    if (!dragging) return;
    currentX = e.clientX - startX;
    card.style.transform = `translateX(${currentX}px) rotate(${currentX * 0.05}deg)`;
    love.style.opacity = currentX > 25 ? Math.min(currentX / 110, 1) : 0;
    skip.style.opacity = currentX < -25 ? Math.min(Math.abs(currentX) / 110, 1) : 0;
  });
  const finish = () => {
    if (!dragging) return;
    dragging = false;
    card.style.transition = "transform 0.22s ease, opacity 0.22s ease";
    if (Math.abs(currentX) < 6) {
      abrirPerfilPet(pet.id_pet);
    } else if (currentX > 105) {
      acaoQueroAdotar(pet);
    } else if (currentX < -105) {
      card.style.transform = "translateX(-420px) rotate(-18deg)";
      card.style.opacity = "0";
      setTimeout(() => { state.deckIndex += 1; renderCardAtual(); }, 180);
      return;
    }
    card.style.transform = "translateX(0) rotate(0)";
    love.style.opacity = 0; skip.style.opacity = 0;
  };
  card.addEventListener("pointerup", finish);
  card.addEventListener("pointercancel", finish);
}

function acaoQueroAdotar(pet) {
  if (ehOng()) {
    toast("Contas ONG acompanham as adoções no painel da ONG. Abrindo o perfil do pet.");
    abrirPerfilPet(pet.id_pet);
    return;
  }
  abrirModalAdocao(pet);
}

function abrirModalAdocao(pet) {
  $("adocaoIdPet").value = pet.id_pet;
  $("modalAdotarTitulo").textContent = `💚 Visitar ${pet.nome} na ONG`;
  $("adocaoNome").value = state.user?.nome || "";
  $("adocaoDataVisita").value = hojeISO();
  $("modalAdotarResumoOng").innerHTML = `
    <strong>🏥 ${esc(pet.ong_nome || "ONG AuroraPet")}</strong><br />
    📍 ${esc(pet.ong_endereco || "Recife - PE")}<br />
    📞 ${esc(pet.ong_telefone || "-")} • 🕒 ${esc(pet.ong_horario || "")}<br />
    <a href="${esc(pet.ong_rota_url)}" target="_blank" rel="noopener noreferrer" class="btn btn-xs btn-primary mt-sm">🗺️ Abrir rota até a ONG</a>`;
  $("modalAdotar").showModal();
}

async function carregarMinhasVisitas() {
  if (ehOng()) return;
  const data = await api("/api/adocoes/interesses");
  const box = $("listaMinhasVisitas");
  const itens = data.interesses || [];
  box.innerHTML = itens.length
    ? itens.map((v) => `
      <div class="queue-item">
        <strong>${esc(v.pet_nome)} • ${esc(v.ong_nome || "ONG")}</strong>
        <span>📅 ${esc(fmtData(v.data_visita_sugerida))} • ${esc(v.ong_horario || "")}</span>
        <span class="pill">${esc(v.status_visita)}</span>
        <div class="head-btns">
          <a class="btn btn-xs btn-secondary" href="${esc(v.ong_rota_url)}" target="_blank" rel="noopener noreferrer">🗺️ Rota</a>
          ${v.status_visita === "Visita Agendada na ONG" ? `<button type="button" class="btn btn-xs btn-danger" data-cancelar-visita="${v.id_interesse}">Cancelar</button>` : ""}
        </div>
      </div>`).join("")
    : `<p class="empty-state">Você ainda não agendou visitas. Deslize os cards e escolha seu companheiro!</p>`;
}

async function carregarSaudeEmocional() {
  const data = await api("/api/saude-emocional");
  $("relatosMedicosList").innerHTML = (data.relatos || []).map((r) => `
    <div class="relato-item">
      <div class="relato-meta">${esc(r.nome_profissional)} • ${esc(r.especialidade)} (${esc(r.registro_conselho)})</div>
      <strong>${esc(r.titulo)}</strong>
      <p class="mt-sm">${esc(r.depoimento)}</p>
      <p class="mt-sm"><span class="pill">${esc(r.status_publicacao)}</span></p>
      <div class="relato-warn">⚠️ ${esc(r.aviso_clinico)}</div>
    </div>`).join("");
}

/* ==========================================================================
   RUA, SILVESTRES E MAPA
   ========================================================================== */
function especieEhSilvestre() {
  return WILD_SPECIES.includes($("ruaEspecie").value);
}

function atualizarTextosRua() {
  const wild = especieEhSilvestre();
  $("avisoSilvestre").classList.toggle("hidden", !wild);
  $("labelSolicitarResgate").innerHTML = wild
    ? "<strong>Registrar solicitação ao órgão ambiental</strong> (também entra no mapa)"
    : "<strong>Solicitar que a ONG vá buscar</strong> (também registra no mapa)";
  $("btnSubmitRua").textContent = wild ? "🌿 Registrar fauna silvestre & indicar órgão" : "🚨 Criar perfil & sinalizar no mapa";
}

async function atualizarDestinoResgate() {
  const lat = parseFloat($("ruaLat").value);
  const lng = parseFloat($("ruaLng").value);
  const box = $("boxDestinoResgate");
  if (Number.isNaN(lat) || Number.isNaN(lng)) return;
  try {
    if (especieEhSilvestre()) {
      const data = await api(`/api/orgaos?lat=${lat}&lng=${lng}`);
      box.classList.add("wild");
      box.innerHTML = `<strong>🌿 Órgãos competentes para fauna silvestre</strong>` +
        (data.orgaos || []).slice(0, 3).map((o, i) => `
          <div class="mt-sm">
            <strong>${i === 0 ? "★ " : ""}${esc(o.nome)}</strong> — ${o.distancia_km} km (ref.)<br />
            📞 ${o.tel_href ? `<a href="${esc(o.tel_href)}">${esc(o.telefone)}</a>` : esc(o.telefone)}
            • <a href="${esc(o.rota_url)}" target="_blank" rel="noopener noreferrer">rota</a><br />
            <span class="small-muted">${esc(o.atribuicao)}</span>
          </div>`).join("") +
        `<p class="small-muted mt-sm">Contatos de referência: confirme sempre o canal oficial vigente. Em risco imediato, ligue 190 ou 193.</p>`;
    } else {
      const data = await api(`/api/ongs?lat=${lat}&lng=${lng}`);
      const rec = data.ong_recomendada;
      box.classList.remove("wild");
      box.innerHTML = rec
        ? `<strong>🏥 ONG mais próxima com vaga:</strong><br /><strong>${esc(rec.nome)}</strong> — a <strong>${rec.distancia_km} km</strong><br />
           Vagas livres: <strong>${rec.vagas_disponiveis}</strong> (${rec.vagas_ocupadas}/${rec.capacidade_maxima}) • 📞 ${esc(rec.telefone)}
           <div class="mt-sm"><a class="btn btn-xs btn-secondary" href="${esc(rec.rota_url)}" target="_blank" rel="noopener noreferrer">🗺️ Ver rota</a></div>`
        : "Nenhuma ONG cadastrada.";
    }
  } catch (err) { tratarErro(err); }
}

function classificarSinalizacao(s) {
  if (s.categoria === "SILVESTRE") return "silvestre";
  if (s.adotado) return "adotado";
  if (s.status_resgate === "Recolhido pela ONG") return "acolhido";
  return "rua";
}

const COR_MARCADOR = {
  rua: ["#c2410c", "#f97316"], silvestre: ["#a16207", "#eab308"], acolhido: ["#1d4ed8", "#3b82f6"],
  adotado: ["#15803d", "#22c55e"], ong: ["#0f766e", "#14b8a6"], orgao: ["#7e22ce", "#a855f7"],
};

function iniciarMapa() {
  const container = $("mapaRua");
  if (!container) return;
  if (typeof L === "undefined") {
    container.innerHTML = `<div class="card-pad"><p class="small-muted">Mapa indisponível — os registros e cálculos de distância continuam funcionando.</p></div>`;
    return;
  }
  // Nunca inicializa o Leaflet enquanto a aba "Rua & Mapa" estiver oculta (0x0 px).
  const abaVisivel = $("tabRua")?.classList.contains("active") && container.clientWidth > 0;
  if (!state.map && !abaVisivel) {
    return;
  }
  if (!state.map) {
    L.Icon.Default.imagePath = "/static/vendor/leaflet/images/";
    state.map = L.map(container, { preferCanvas: true }).setView([-8.0578, -34.8829], 12);

    const osmUrl = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
    const fallbackUrl = "https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png";
    let fallbackAtivado = false;
    const baseTiles = L.tileLayer(osmUrl, {
      maxZoom: 19,
      attribution: "&copy; OpenStreetMap contributors",
    }).addTo(state.map);

    baseTiles.on("tileerror", () => {
      if (!fallbackAtivado && state.map) {
        fallbackAtivado = true;
        state.map.removeLayer(baseTiles);
        L.tileLayer(fallbackUrl, {
          maxZoom: 19,
          attribution: "&copy; OpenStreetMap &copy; CARTO",
        }).addTo(state.map);
      }
    });

    const nomes = {
      rua: "🟠 Na rua (domésticos)", silvestre: "🟡 Silvestres", acolhido: "🔵 Acolhidos em ONGs",
      adotado: "🟢 Adotados (ponto de origem)", ong: "🏥 ONGs", orgao: "🟣 Órgãos ambientais",
    };
    const overlays = {};
    Object.keys(nomes).forEach((k) => {
      state.camadas[k] = L.layerGroup().addTo(state.map);
      overlays[nomes[k]] = state.camadas[k];
    });
    L.control.layers(null, overlays, { collapsed: true }).addTo(state.map);

    state.map.on("click", (ev) => {
      $("ruaLat").value = ev.latlng.lat.toFixed(6);
      $("ruaLng").value = ev.latlng.lng.toFixed(6);
      if (state.marcadorClique) state.map.removeLayer(state.marcadorClique);
      state.marcadorClique = L.marker(ev.latlng).addTo(state.map).bindPopup("📍 Ponto selecionado").openPopup();
      atualizarDestinoResgate();
    });

    if (typeof ResizeObserver !== "undefined") {
      new ResizeObserver(() => {
        if (state.map && $("tabRua")?.classList.contains("active")) {
          state.map.invalidateSize({ animate: false });
        }
      }).observe(container);
    }
  }
  desenharMarcadores();
  if (abaVisivel) {
    state.map.invalidateSize({ animate: false });
  }
}

function marcador(lat, lng, tipo, html) {
  const [borda, fundo] = COR_MARCADOR[tipo];
  const raio = tipo === "ong" || tipo === "orgao" ? 10 : 8;
  return L.circleMarker([lat, lng], { radius: raio, color: borda, fillColor: fundo, fillOpacity: 0.92, weight: 2 })
    .bindPopup(html);
}

function desenharMarcadores() {
  if (!state.map) return;
  Object.values(state.camadas).forEach((g) => g.clearLayers());
  state.ongs.forEach((o) => {
    marcador(o.latitude, o.longitude, "ong", `
      <strong>🏥 ${esc(o.nome)}</strong><br />Lotação: ${o.vagas_ocupadas}/${o.capacidade_maxima} (${o.vagas_disponiveis} livres)<br />
      📞 ${esc(o.telefone)}<br /><a href="${esc(o.rota_url)}" target="_blank" rel="noopener noreferrer">Traçar rota</a>`)
      .addTo(state.camadas.ong);
  });
  state.orgaos.forEach((o) => {
    marcador(o.latitude, o.longitude, "orgao", `
      <strong>🌿 ${esc(o.nome)}</strong><br />📞 ${esc(o.telefone)}<br /><small>${esc(o.atribuicao)}</small><br />
      <small>Ponto de referência — confirme o canal oficial.</small>`).addTo(state.camadas.orgao);
  });
  state.sinalizacoes.forEach((s) => {
    const tipo = classificarSinalizacao(s);
    marcador(s.latitude, s.longitude, tipo, `
      <strong>🐾 ${esc(s.pet_nome)} (${esc(s.pet_especie)})</strong><br />Bairro: ${esc(s.bairro)}<br />
      Condição: ${esc(s.condicao_aparente)}<br />Status: <strong>${esc(s.status_resgate)}</strong>${s.adotado ? "<br />💚 Adotado!" : ""}`)
      .addTo(state.camadas[tipo]);
  });
}

function pilulaStatusSin(s) {
  if (s.adotado) return `<span class="pill pill-adopted">💚 Adotado</span>`;
  if (s.categoria === "SILVESTRE") return `<span class="pill pill-wild">🌿 ${esc(s.status_resgate)}</span>`;
  return `<span class="pill">${esc(s.status_resgate)}</span>`;
}

function sinalizacaoPassaFiltro(s, filtro) {
  switch (filtro) {
    case "DOMESTICO": return s.categoria === "DOMESTICO" && !s.adotado && s.status_resgate !== "Recolhido pela ONG";
    case "SILVESTRE": return s.categoria === "SILVESTRE";
    case "ACOLHIDO": return s.status_resgate === "Recolhido pela ONG" && !s.adotado;
    case "ADOTADO": return s.adotado;
    case "MINHAS": return s.minha;
    default: return true;
  }
}

function renderListaSinalizacoes() {
  const filtro = $("filtroSinalizacoes").value;
  const itens = state.sinalizacoes.filter((s) => sinalizacaoPassaFiltro(s, filtro));
  $("listaSinalizacoesRua").innerHTML = itens.length ? itens.map((s) => {
    const wild = s.categoria === "SILVESTRE";
    const podeAtualizarWild = wild && (ehOng() || s.minha) && s.status_resgate !== "Resgatado por Órgão Ambiental";
    const orgaoTel = wild && s.orgao_telefone ? `<span class="small-muted">📞 ${esc(s.orgao_sigla || "Órgão")}: ${esc(s.orgao_telefone)}</span>` : "";
    return `
    <article class="street-card">
      <img src="${esc(s.foto_url)}" alt="Animal registrado: ${esc(s.pet_nome)}" loading="lazy" />
      <div class="card-pad">
        <div class="tinder-title-row"><strong>${esc(s.pet_nome)}</strong><span class="pet-code">${esc(s.microchip_registro || "")}</span></div>
        <div class="pet-pills">${pilulaStatusSin(s)}<span class="pill">${esc(s.pet_especie)}</span></div>
        <p class="small-muted">📍 <strong>${esc(s.bairro)}</strong> — ${esc(s.endereco_referencia)}</p>
        <p class="small-muted">🩺 ${esc(s.condicao_aparente)} • por ${esc(s.reportado_por || "cidadão")}</p>
        ${wild ? orgaoTel : `<p class="small-muted">🏥 ONG: <strong>${esc(s.ong_nome || "-")}</strong></p>`}
        <div class="head-btns mt-sm">
          <button type="button" class="btn btn-xs btn-secondary" data-ver-pet="${s.id_pet}">Ver perfil</button>
          ${!wild && s.ong_rota_url ? `<a href="${esc(s.ong_rota_url)}" target="_blank" rel="noopener noreferrer" class="btn btn-xs btn-secondary">Rota ONG</a>` : ""}
          ${!wild && ehOng() && s.status_resgate !== "Recolhido pela ONG" ? `<button type="button" class="btn btn-xs btn-primary" data-acolher-rua="${s.id_sinalizacao}">🚑 Acolher</button>` : ""}
          ${podeAtualizarWild && s.status_resgate !== "Órgão Ambiental Acionado" ? `<button type="button" class="btn btn-xs btn-secondary" data-status-sin="${s.id_sinalizacao}" data-status="Órgão Ambiental Acionado">📞 Já acionei o órgão</button>` : ""}
          ${podeAtualizarWild ? `<button type="button" class="btn btn-xs btn-primary" data-status-sin="${s.id_sinalizacao}" data-status="Resgatado por Órgão Ambiental">✅ Resgatado</button>` : ""}
        </div>
      </div>
    </article>`;
  }).join("") : `<p class="empty-state">Nenhum registro neste filtro.</p>`;
}

async function carregarRuaEMapa() {
  const [data, orgaos] = await Promise.all([api("/api/rua/sinalizacoes"), api("/api/orgaos")]);
  state.sinalizacoes = data.sinalizacoes || [];
  state.orgaos = orgaos.orgaos || [];
  $("tabelaRelatorioBairros").querySelector("tbody").innerHTML = (data.relatorio_bairros || []).map((b) => `
    <tr><td><strong>${esc(b.bairro)}</strong><br /><small class="small-muted">${esc(b.cidade)}</small></td>
    <td>${b.total_sinalizacoes}</td><td>${b.aguardando_resgate}</td><td>${b.acolhidos_por_ong}</td>
    <td>${b.adotados}</td><td>${b.silvestres}</td></tr>`).join("");
  renderListaSinalizacoes();
  iniciarMapa();
  renderFilaResgates();
}

/* ==========================================================================
   ONGs, CAMPANHAS E PAINEL DA ONG
   ========================================================================== */
async function carregarOngsECampanhas() {
  const [ongs, camps] = await Promise.all([api("/api/ongs"), api("/api/campanhas")]);
  state.ongs = ongs.ongs || [];
  state.campanhas = camps.campanhas || [];
  renderOngs();
  preencherPainelOng();
  renderCampanhasOng();
}

function renderOngs() {
  $("gridOngs").innerHTML = state.ongs.map((o) => {
    const fill = o.taxa_ocupacao_pct >= 100 ? "full" : o.taxa_ocupacao_pct >= 85 ? "warn" : "";
    const whats = o.whatsapp ? `https://wa.me/${encodeURIComponent(o.whatsapp.replace(/\D/g, ""))}` : "";
    const camps = state.campanhas.filter((c) => c.id_ong === o.id_ong && c.status_campanha !== "Encerrada");
    return `
    <article class="ong-card">
      <div class="tinder-title-row"><h3>${esc(o.nome)}</h3><span class="pill">${esc(o.status_recepcao)}</span></div>
      <p class="small-muted">📍 ${esc(o.endereco)}</p>
      <p class="small-muted">🕒 ${esc(o.horario_recepcao)}</p>
      <p class="small-muted">📞 <strong>${esc(o.telefone)}</strong></p>
      <div>
        <div class="tinder-title-row" style="font-size:0.81rem;">
          <span>Capacidade: <strong>${o.vagas_ocupadas}/${o.capacidade_maxima}</strong></span>
          <span><strong>${o.vagas_disponiveis} vagas livres</strong> (${o.taxa_ocupacao_pct}%)</span>
        </div>
        <div class="cap-bar mt-sm"><div class="cap-fill ${fill}" style="width:${Math.min(o.taxa_ocupacao_pct, 100)}%"></div></div>
      </div>
      <div class="pix-box">
        <strong>💝 Como doar:</strong> ${esc(o.como_doar)}<br />
        Chave PIX: <code>${esc(o.chave_pix)}</code>
        <button type="button" class="btn btn-xs btn-secondary" data-copy-pix="${esc(o.chave_pix)}">Copiar</button><br />
        📦 Insumos urgentes: ${esc(o.insumos_prioritarios || "-")}
      </div>
      ${camps.length ? `<div class="stack-col">${camps.map((c) => `
        <div class="mini-campaign">
          <div class="tinder-title-row"><strong>${esc(c.titulo)}</strong><span class="pill">${esc(c.status_campanha)}</span></div>
          <span class="small-muted">${moeda(c.total_arrecadado)} de ${moeda(c.meta_financeira)} (${Math.min(c.percentual_meta, 999)}%)</span>
          <div class="cap-bar"><div class="cap-fill" style="width:${Math.min(c.percentual_meta, 100)}%"></div></div>
          ${c.status_campanha === "Ativa" ? `<button type="button" class="btn btn-xs btn-primary" data-doar-campanha="${c.id_campanha}">Apoiar campanha</button>` : ""}
        </div>`).join("")}</div>` : ""}
      <div class="head-btns mt-sm">
        <a href="${esc(o.rota_url)}" target="_blank" rel="noopener noreferrer" class="btn btn-sm btn-primary">🗺️ Traçar rota</a>
        ${whats ? `<a href="${whats}" target="_blank" rel="noopener noreferrer" class="btn btn-sm btn-secondary">💬 WhatsApp</a>` : ""}
        <button type="button" class="btn btn-sm btn-secondary" data-doar-ong="${o.id_ong}">💝 Apoiar</button>
      </div>
    </article>`;
  }).join("");
}

function minhaOng() {
  return state.ongs.find((o) => o.id_ong === state.user?.id_ong);
}

function preencherPainelOng() {
  if (!ehOng()) return;
  const ong = minhaOng();
  if (!ong) return;
  $("tituloPainelOng").textContent = `Gestão operacional — ${ong.nome}`;
  $("ongEditCap").value = ong.capacidade_maxima;
  $("ongEditOcup").value = ong.vagas_ocupadas;
  $("ongEditStatus").value = ong.status_recepcao;
  $("ongEditHorario").value = ong.horario_recepcao;
  $("ongEditTelefone").value = ong.telefone;
  $("ongEditPix").value = ong.chave_pix;
  $("ongEditInsumos").value = ong.insumos_prioritarios || "";
}

function renderFilaResgates() {
  if (!ehOng()) return;
  const pendentes = state.sinalizacoes.filter((s) => s.categoria === "DOMESTICO" && s.status_resgate !== "Recolhido pela ONG");
  $("filaResgatesOng").innerHTML = pendentes.length
    ? pendentes.map((s) => `
      <div class="queue-item">
        <strong>🐾 ${esc(s.pet_nome)} (${esc(s.pet_especie)}) — ${esc(s.bairro)}</strong>
        <span>${esc(s.condicao_aparente)} • ${esc(s.endereco_referencia)}</span>
        <div class="head-btns">
          <button type="button" class="btn btn-xs btn-primary" data-acolher-rua="${s.id_sinalizacao}">🚑 Acolher na minha ONG</button>
          <button type="button" class="btn btn-xs btn-secondary" data-ver-pet="${s.id_pet}">Ver perfil</button>
        </div>
      </div>`).join("")
    : `<p class="empty-state">Nenhum chamado de rua pendente.</p>`;
}

async function renderFilaVisitas() {
  if (!ehOng()) return;
  const data = await api("/api/adocoes/interesses");
  const itens = data.interesses || [];
  $("filaVisitasOng").innerHTML = itens.length
    ? itens.map((v) => `
      <div class="queue-item">
        <strong>💚 ${esc(v.pet_nome)} • ${esc(v.nome_interessado)}</strong>
        <span>📅 ${esc(fmtData(v.data_visita_sugerida))} • 📞 ${esc(v.telefone)}</span>
        <span>${esc(v.motivo_busca)}</span>
        <span class="pill">${esc(v.status_visita)}</span>
        ${v.status_visita === "Visita Agendada na ONG" ? `
          <div class="head-btns">
            <button type="button" class="btn btn-xs btn-primary" data-confirmar-adocao="${v.id_interesse}">✅ Confirmar adoção + termo</button>
            <button type="button" class="btn btn-xs btn-danger" data-cancelar-visita="${v.id_interesse}">Cancelar</button>
          </div>` : ""}
      </div>`).join("")
    : `<p class="empty-state">Nenhuma visita agendada.</p>`;
}

function renderCampanhasOng() {
  if (!ehOng()) return;
  const minhas = state.campanhas.filter((c) => c.id_ong === state.user.id_ong);
  $("listaCampanhasOng").innerHTML = minhas.length
    ? minhas.map((c) => `
      <div class="queue-item">
        <div class="tinder-title-row"><strong>${esc(c.titulo)}</strong><span class="pill">${esc(c.status_campanha)}</span></div>
        <span class="small-muted">${moeda(c.total_arrecadado)} de ${moeda(c.meta_financeira)} (${c.percentual_meta}%)</span>
        <div class="cap-bar"><div class="cap-fill" style="width:${Math.min(c.percentual_meta, 100)}%"></div></div>
        <div class="head-btns"><button type="button" class="btn btn-xs btn-secondary" data-editar-campanha="${c.id_campanha}">Editar / mudar status</button></div>
      </div>`).join("")
    : `<p class="empty-state">Sua ONG ainda não criou campanhas.</p>`;
}

function abrirModalCampanha(id) {
  const camp = id ? state.campanhas.find((c) => c.id_campanha === Number(id)) : null;
  $("tituloModalCampanha").textContent = camp ? "✏️ Editar campanha" : "🎯 Nova campanha";
  $("campanhaId").value = camp ? camp.id_campanha : "";
  $("campanhaTitulo").value = camp ? camp.titulo : "";
  $("campanhaMeta").value = camp ? camp.meta_financeira : "";
  $("campanhaStatus").value = camp ? camp.status_campanha : "Ativa";
  $("modalCampanha").showModal();
}

function abrirModalDoacao({ idOng = null, idCampanha = null } = {}) {
  const camp = idCampanha ? state.campanhas.find((c) => c.id_campanha === Number(idCampanha)) : null;
  const ongId = camp ? camp.id_ong : idOng || state.ongs[0]?.id_ong;
  $("doacaoOng").innerHTML = state.ongs.map((o) => `<option value="${o.id_ong}">${esc(o.nome)}</option>`).join("");
  $("doacaoOng").value = ongId;
  preencherDestinosDoacao(camp ? camp.id_campanha : "");
  $("modalDoacao").showModal();
}

function preencherDestinosDoacao(selecionada = "") {
  const ongId = Number($("doacaoOng").value);
  const ativas = state.campanhas.filter((c) => c.id_ong === ongId && c.status_campanha === "Ativa");
  $("doacaoCampanha").innerHTML = `<option value="">Caixa geral da ONG</option>` +
    ativas.map((c) => `<option value="${c.id_campanha}">${esc(c.titulo)}</option>`).join("");
  $("doacaoCampanha").value = selecionada ? String(selecionada) : "";
}

/* ==========================================================================
   COMUNIDADE: feed, perfis de pets e perfil social
   ========================================================================== */
function iniciaisDe(nome) {
  return (nome || "?").trim().charAt(0).toUpperCase();
}

function renderPost(post) {
  const temPet = !!post.id_pet;
  const avatar = temPet
    ? `<img class="post-avatar" src="${esc(post.pet_foto)}" alt="Abrir perfil de ${esc(post.pet_nome)}" title="Abrir perfil de ${esc(post.pet_nome)}" data-ver-pet="${post.id_pet}" />`
    : `<span class="post-avatar user" aria-hidden="true">${esc(iniciaisDe(post.autor_nome))}</span>`;
  const marcou = temPet && post.publicado_como !== "PET"
    ? `<button type="button" class="link-pet" data-ver-pet="${post.id_pet}">🐾 ${esc(post.pet_nome)}</button>` : "";
  const via = post.publicado_como === "PET" && post.ong_nome ? `<span class="small-muted">via ${esc(post.ong_nome)}</span>` : "";
  return `
  <article class="post-card" data-post="${post.id_postagem}">
    <div class="post-head">
      ${avatar}
      <div class="post-meta">
        <strong>${esc(post.autor_nome)}</strong>
        <span class="pet-pills"><span class="pill">${esc(post.autor_tipo)}</span>${marcou}${via}</span>
      </div>
      <span class="post-date">${esc(fmtData(post.criado_em))}</span>
    </div>
    <p class="post-body">${esc(post.legenda)}</p>
    ${post.foto_url ? `<div class="post-media"><img class="post-photo" src="${esc(post.foto_url)}" alt="Foto publicada" loading="lazy" /></div>` : ""}
    <button type="button" class="btn btn-xs btn-secondary like-btn ${post.curtiu ? "liked" : ""}" data-curtir-post="${post.id_postagem}">
      ${post.curtiu ? "💖" : "🤍"} Apoiar (${post.curtidas})
    </button>
    <div class="comments-box">
      ${(post.comentarios || []).map((c) => `<div class="comment-line"><strong>${esc(c.autor_nome)}</strong> <span class="small-muted">(${esc(c.autor_tipo)})</span>: ${esc(c.texto)}</div>`).join("")}
      <form class="comment-form" data-comentar-post="${post.id_postagem}">
        <input type="text" name="texto" maxlength="500" placeholder="Escreva um comentário..." required />
        <button type="submit" class="btn btn-xs btn-primary">Enviar</button>
      </form>
    </div>
  </article>`;
}

async function carregarFeed() {
  const data = await api("/api/comunidade/mural");
  $("feedMural").innerHTML = (data.postagens || []).map(renderPost).join("") ||
    `<p class="empty-state">Ainda não há publicações. Seja o primeiro!</p>`;
}

async function carregarPets() {
  const params = new URLSearchParams();
  const busca = $("buscaPetCarteira").value.trim();
  if (busca) params.set("busca", busca);
  const cat = state.filtroPetsCat;
  if (cat === "Cão" || cat === "Gato") params.set("especie", cat);
  if (cat === "SILVESTRE") params.set("categoria", "SILVESTRE");
  if (cat === "MEUS") params.set("editaveis", "1");
  const data = await api(`/api/pets?${params.toString()}`);
  state.pets = data.pets || [];
  $("gridTodosPets").innerHTML = state.pets.length ? state.pets.map((p) => `
    <article class="pet-mini-card">
      <img class="clickable" src="${esc(p.foto_url)}" alt="${esc(p.nome)}" data-ver-pet="${p.id_pet}" loading="lazy" />
      <div class="card-pad">
        <div class="tinder-title-row"><strong>${esc(p.nome)}</strong><span class="pet-code">${esc(p.microchip_registro || "")}</span></div>
        <div class="pet-pills">
          <span class="pill">${esc(p.especie)}</span>
          <span class="pill ${p.status_adocao === "Adotado" ? "pill-adopted" : p.categoria === "SILVESTRE" ? "pill-wild" : ""}">${esc(p.status_adocao)}</span>
          <span class="pill pill-health">💉 ${p.total_vacinas || 0}</span>
        </div>
        <p class="small-muted">🏥 ${esc(p.ong_nome || (p.origem_cadastro === "TUTOR" ? "Pet de tutor" : "Sem ONG vinculada"))}</p>
        ${p.proxima_vacina ? `<p class="small-muted">📅 Próxima dose: <strong>${esc(fmtData(p.proxima_vacina))}</strong></p>` : ""}
        <button type="button" class="btn btn-sm btn-primary mt-sm" data-ver-pet="${p.id_pet}">Abrir perfil social</button>
      </div>
    </article>`).join("") : `<p class="empty-state">Nenhum perfil encontrado.</p>`;
  renderDestaques();
}

function renderDestaques() {
  $("petsDestaque").innerHTML = state.pets.slice(0, 16).map((p) => `
    <button type="button" class="story-item" data-ver-pet="${p.id_pet}" title="${esc(p.nome)}">
      <span class="story-ring"><img src="${esc(p.foto_url)}" alt="" /></span>${esc(p.nome)}
    </button>`).join("");
}

async function prepararComposer() {
  const data = await api("/api/pets?editaveis=1");
  state.petsEditaveis = data.pets || [];
  const opcoes = [];
  if (ehOng()) {
    opcoes.push(`<option value="ONG">🏥 ${esc(state.user.ong_nome || "Minha ONG")} (perfil da ONG)</option>`);
  } else {
    opcoes.push(`<option value="USUARIO">👤 ${esc(state.user.nome)} (meu perfil)</option>`);
  }
  state.petsEditaveis.forEach((p) => opcoes.push(`<option value="PET:${p.id_pet}">🐾 ${esc(p.nome)} (perfil do pet)</option>`));
  $("muralPublicarComo").innerHTML = opcoes.join("");
  ajustarComposer();
}

function ajustarComposer() {
  const val = $("muralPublicarComo").value || "";
  const comoPet = val.startsWith("PET:");
  $("muralPetWrap").classList.toggle("hidden", comoPet);
  if (!comoPet) {
    $("muralPetId").innerHTML = `<option value="">Nenhum</option>` +
      state.pets.map((p) => `<option value="${p.id_pet}">${esc(p.nome)} (${esc(p.especie)})</option>`).join("");
  }
}

/* ---------- Perfil social do pet ---------- */
async function abrirPerfilPet(idPet, aba = null) {
  try {
    state.petPerfil = await api(`/api/pets/${idPet}`);
    if (aba) state.petPerfilTab = aba;
    renderPerfilPet();
    if (!$("modalPetPerfil").open) $("modalPetPerfil").showModal();
  } catch (err) { tratarErro(err); }
}

function renderPerfilPet() {
  const p = state.petPerfil;
  if (!p) return;
  const r = p.rastreabilidade || {};
  const wild = p.categoria === "SILVESTRE";
  const tab = state.petPerfilTab;
  const podeAdotar = !wild && p.status_adocao === "Disponível" && !ehOng();

  const vacinas = (p.vacinas || []).length
    ? `<div class="table-wrap"><table class="data-table zebra"><thead><tr><th>Tipo</th><th>Item</th><th>Clínica/Lote</th><th>Aplicação</th><th>Próxima dose</th></tr></thead><tbody>
        ${p.vacinas.map((v) => `<tr><td><span class="pill">${esc(v.tipo_registro)}</span></td><td><strong>${esc(v.nome_item)}</strong></td><td>${esc(v.lote_ou_clinica || "-")}</td><td>${esc(fmtData(v.data_aplicacao))}</td><td>${esc(v.proxima_dose ? fmtData(v.proxima_dose) : "Concluído")}</td></tr>`).join("")}
      </tbody></table></div>`
    : `<p class="empty-state">${wild ? "Fauna silvestre não possui carteira de vacinação." : "Nenhum registro na carteira ainda."}</p>`;

  const cuidados = (p.cuidados || []).length
    ? `<h4 class="mt-md">🤝 Cuidados voluntários</h4><ul class="steps-list mt-sm">${p.cuidados.map((c) => `<li><strong>${esc(fmtData(c.data_atendimento))}</strong> — ${esc(c.descricao_atividade)} <em>(${esc(c.voluntario_nome)})</em></li>`).join("")}</ul>` : "";

  const formVacina = p.pode_editar && !wild ? `
    <form class="subcard mt-md form-card" data-form-vacina="${p.id_pet}">
      <h4>➕ Registrar vacina, vermífugo ou consulta</h4>
      <div class="form-row">
        <div class="field"><label>Tipo</label>
          <select name="tipo"><option>Vacina</option><option>Vermífugo</option><option>Exame/Consulta</option><option>Castração</option></select></div>
        <div class="field"><label>Descrição *</label><input type="text" name="nome" maxlength="120" required placeholder="Ex.: V10, Antirrábica" /></div>
      </div>
      <div class="form-row">
        <div class="field"><label>Lote / clínica</label><input type="text" name="clinica" maxlength="120" /></div>
        <div class="field"><label>Data aplicada *</label><input type="date" name="data" value="${hojeISO()}" required /></div>
        <div class="field"><label>Próxima dose</label><input type="date" name="proxima" /></div>
      </div>
      <button type="submit" class="btn btn-primary btn-sm">Adicionar à carteira</button>
    </form>` : "";

  const formPost = p.pode_editar ? `
    <form class="subcard form-card" data-form-post-pet="${p.id_pet}">
      <h4>✍️ Publicar como ${esc(p.nome)}</h4>
      <textarea name="legenda" rows="2" maxlength="1500" required placeholder="O que ${esc(p.nome)} quer contar hoje?"></textarea>
      <input type="file" name="foto" accept="image/*" />
      <button type="submit" class="btn btn-primary btn-sm">Publicar pelo perfil do pet</button>
    </form>` : "";

  const feed = (p.postagens || []).length
    ? p.postagens.map(renderPost).join("") : `<p class="empty-state">Ainda não há publicações neste perfil.</p>`;

  const etapas = (r.etapas || []).map((e) => `
    <li data-icon="${esc(e.icone)}"><strong>${esc(e.titulo)}</strong>${e.data ? ` <small>${esc(fmtData(e.data))}</small>` : ""}<small>${esc(e.detalhe)}</small></li>`).join("");

  $("petPerfilConteudo").innerHTML = `
    <div class="pet-cover">
      <img class="avatar-xl" src="${esc(p.foto_url)}" alt="Foto de ${esc(p.nome)}" />
      <div>
        <h2>${esc(p.nome)}</h2>
        <p class="pet-code">${esc(p.microchip_registro || "")}</p>
        <div class="pet-pills mt-sm">
          <span class="pill">${esc(p.especie)}</span>
          ${wild ? `<span class="pill pill-wild">🌿 Fauna silvestre</span>` : `<span class="pill">${esc(p.porte)} • ${esc(p.sexo)}</span>`}
          <span class="pill ${p.status_adocao === "Adotado" ? "pill-adopted" : wild ? "pill-wild" : "pill-health"}">${esc(p.status_adocao)}</span>
          ${p.castrado ? `<span class="pill">✂️ Castrado</span>` : ""}
        </div>
        <p class="small-muted mt-sm">🏥 ${esc(r.ong_nome || (r.origem === "TUTOR" ? "Pet de tutor" : "Sem ONG vinculada"))}${r.tutor_primeiro_nome ? ` • 💚 Tutor: ${esc(r.tutor_primeiro_nome)}` : ""}</p>
        <div class="head-btns mt-sm">
          ${p.pode_editar ? `<button type="button" class="btn btn-sm btn-secondary" data-editar-pet="${p.id_pet}">✏️ Editar perfil</button>` : ""}
          ${podeAdotar ? `<button type="button" class="btn btn-sm btn-primary" data-adotar-pet="${p.id_pet}">💚 Quero adotar</button>` : ""}
        </div>
      </div>
    </div>

    <div class="pet-tabs" role="tablist">
      <button type="button" class="pet-tab ${tab === "feed" ? "active" : ""}" data-pet-tab="feed">📰 Feed</button>
      <button type="button" class="pet-tab ${tab === "historia" ? "active" : ""}" data-pet-tab="historia">📖 História &amp; status</button>
      <button type="button" class="pet-tab ${tab === "saude" ? "active" : ""}" data-pet-tab="saude">💉 Saiba mais: saúde &amp; rastreabilidade</button>
    </div>

    <div class="pet-pane ${tab === "feed" ? "active" : ""}" data-pane="feed"><div class="feed-stack">${formPost}${feed}</div></div>

    <div class="pet-pane ${tab === "historia" ? "active" : ""}" data-pane="historia">
      <p>${esc(p.historia || "Sem história cadastrada ainda.")}</p>
      <div class="info-grid">
        <div><span>Status atual</span>${esc(p.status_adocao)}</div>
        <div><span>Saúde</span>${esc(p.status_saude)}</div>
        <div><span>Temperamento</span>${esc(p.temperamento || "-")}</div>
        <div><span>Afinidade emocional</span>${esc(p.perfil_emocional || "-")}</div>
        <div><span>Idade estimada</span>${esc(p.idade_estimada || "-")}</div>
        <div><span>Raça / pelagem</span>${esc(p.raca || "-")}</div>
        <div><span>Registrado em</span>${esc(fmtData(p.data_resgate))}</div>
        <div><span>Origem</span>${esc(r.bairro_origem || (r.origem === "ONG" ? "Cadastro da ONG" : "Tutor"))}</div>
      </div>
      ${wild ? `<div class="wild-alert">🌿 Fauna silvestre não é adotável. O caso é acompanhado pelo órgão ambiental competente.</div>` : ""}
    </div>

    <div class="pet-pane ${tab === "saude" ? "active" : ""}" data-pane="saude">
      <h4>🧭 De onde veio — rastreabilidade</h4>
      <ul class="timeline mt-sm">${etapas}</ul>
      <h4 class="mt-md">📋 Carteira de vacinas e atendimentos</h4>
      ${vacinas}
      ${cuidados}
      ${formVacina}
    </div>`;
}

function abrirEditarPet() {
  const p = state.petPerfil;
  if (!p) return;
  state.fotoEditPet = "";
  $("editPetFotoStatus").textContent = "";
  $("editPetId").value = p.id_pet;
  $("editPetNome").value = p.nome;
  $("editPetSaude").value = p.status_saude || "";
  $("editPetPorte").value = p.porte || "Médio";
  $("editPetSexo").value = p.sexo || "Não informado";
  $("editPetIdade").value = p.idade_estimada || "";
  $("editPetRaca").value = p.raca || "";
  $("editPetTemperamento").value = p.temperamento || "";
  $("editPetPerfilEmocional").value = p.perfil_emocional || "Companhia calma (Ansiedade & Rotina)";
  $("editPetHistoria").value = p.historia || "";
  $("editPetCastrado").checked = !!p.castrado;
  const statusPermitido = ehOng() && p.status_adocao !== "Adotado" && p.categoria === "DOMESTICO";
  $("editPetStatusWrap").classList.toggle("hidden", !statusPermitido);
  if (statusPermitido) $("editPetStatus").value = ["Disponível", "Em Tratamento", "Triagem inicial", "Indisponível"].includes(p.status_adocao) ? p.status_adocao : "Disponível";
  $("modalEditarPet").showModal();
}

function abrirNovoPet() {
  $("tituloNovoPet").textContent = ehOng() ? "➕ Novo pet acolhido pela ONG" : "➕ Criar perfil do meu pet";
  $("dicaNovoPet").textContent = ehOng()
    ? "O pet será vinculado à sua ONG e poderá aparecer na vitrine de adoção."
    : "Perfil para acompanhar vacinas, saúde e histórico do seu animal. Só você poderá editá-lo.";
  state.fotoNovoPet = "";
  $("previewNovoPetWrap").classList.add("hidden");
  $("formNovoPet").reset();
  $("modalNovoPet").showModal();
}

/* ==========================================================================
   ENGENHARIA DE DADOS
   ========================================================================== */
async function carregarSql() {
  const data = await api("/api/impacto-sql");
  state.consultasSql = data.consultas || [];
  const grupos = {};
  state.consultasSql.forEach((q, idx) => {
    (grupos[q.categoria] = grupos[q.categoria] || []).push(`<option value="${idx}">${esc(q.titulo)}</option>`);
  });
  $("selectConsultaSql").innerHTML = Object.entries(grupos)
    .map(([cat, ops]) => `<optgroup label="${esc(cat)}">${ops.join("")}</optgroup>`).join("");
  renderConsultaSql(0);
}

function renderConsultaSql(idx) {
  const q = state.consultasSql[idx];
  if (!q) return;
  $("selectConsultaSql").value = String(idx);
  $("tituloConsultaSql").textContent = q.titulo;
  $("badgeCategoriaSql").textContent = q.categoria;
  $("contadorConsultaSql").textContent = `${q.linhas.length} linha(s)`;
  $("codigoConsultaSql").textContent = q.sql;
  const thead = $("tabelaConsultaSql").querySelector("thead");
  const tbody = $("tabelaConsultaSql").querySelector("tbody");
  if (!q.linhas.length) {
    thead.innerHTML = "";
    tbody.innerHTML = `<tr><td class="small-muted">Nenhum registro retornado.</td></tr>`;
    return;
  }
  thead.innerHTML = `<tr>${q.colunas.map((c) => `<th>${esc(c)}</th>`).join("")}</tr>`;
  tbody.innerHTML = q.linhas.map((row) => `<tr>${q.colunas.map((c) => `<td>${esc(row[c] ?? "—")}</td>`).join("")}</tr>`).join("");
}

function exportarConsultaAtual() {
  const q = state.consultasSql[Number($("selectConsultaSql").value)];
  if (!q || !q.linhas.length) { toast("Nada para exportar.", "err"); return; }
  const seguro = (v) => {
    let t = v === null || v === undefined ? "" : String(v);
    if (/^[=+\-@\t\r]/.test(t)) t = "'" + t;
    return `"${t.replace(/"/g, '""')}"`;
  };
  const linhas = [q.colunas.map(seguro).join(";"), ...q.linhas.map((r) => q.colunas.map((c) => seguro(r[c])).join(";"))];
  const blob = new Blob(["\ufeff" + linhas.join("\r\n")], { type: "text/csv;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `aurorapet_${q.codigo}.csv`;
  a.click();
  URL.revokeObjectURL(a.href);
}

/* ==========================================================================
   ORQUESTRAÇÃO
   ========================================================================== */
async function refreshTudo() {
  await carregarOngsECampanhas();
  await Promise.all([
    carregarResumo(), carregarDeck(), carregarSaudeEmocional(), carregarMinhasVisitas(),
    carregarRuaEMapa(), carregarPets(), carregarFeed(), carregarSql(), renderFilaVisitas(),
  ]);
  await prepararComposer();
  atualizarTextosRua();
  atualizarDestinoResgate();
  state.appCarregado = true;
}

async function recarregarPosts() {
  await carregarFeed();
  if ($("modalPetPerfil").open && state.petPerfil) await abrirPerfilPet(state.petPerfil.id_pet);
}

/* ==========================================================================
   EVENTOS
   ========================================================================== */
function configurarEventos() {
  document.querySelectorAll(".tab-btn").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));
  document.querySelectorAll(".subtab-btn").forEach((b) => b.addEventListener("click", () => switchSub(b.dataset.sub)));

  // Filtro Cães / Gatos
  $("filtroEspecieAdocao").addEventListener("click", (e) => {
    const chip = e.target.closest(".seg-chip");
    if (!chip) return;
    document.querySelectorAll("#filtroEspecieAdocao .seg-chip").forEach((c) => c.classList.toggle("active", c === chip));
    state.filtroEspecie = chip.dataset.especie || "";
    carregarDeck().catch(tratarErro);
  });
  $("btnRewindDeck").addEventListener("click", () => { state.deckIndex = 0; renderCardAtual(); });
  $("btnSkipCard").addEventListener("click", () => { if (state.deckIndex < state.deck.length) { state.deckIndex += 1; renderCardAtual(); } });
  $("btnInfoCard").addEventListener("click", () => { const p = state.deck[state.deckIndex]; if (p) abrirPerfilPet(p.id_pet); });
  $("btnLoveCard").addEventListener("click", () => { const p = state.deck[state.deckIndex]; if (p) acaoQueroAdotar(p); });

  // Parecer médico
  $("btnNovoRelatoMedico").addEventListener("click", () => $("modalRelatoMedico").showModal());
  $("formRelatoMedico").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/saude-emocional", { method: "POST", body: {
        nome_profissional: $("medNome").value, registro_conselho: $("medRegistro").value,
        especialidade: $("medEsp").value, titulo: $("medTitulo").value, depoimento: $("medDepoimento").value,
      } });
      $("modalRelatoMedico").close();
      e.target.reset();
      await carregarSaudeEmocional();
      toast("Parecer enviado e marcado como aguardando verificação.");
    } catch (err) { tratarErro(err); }
  });

  // Rua
  $("ruaEspecie").addEventListener("change", () => { atualizarTextosRua(); atualizarDestinoResgate(); });
  ["ruaLat", "ruaLng"].forEach((id) => $(id).addEventListener("change", atualizarDestinoResgate));
  $("filtroSinalizacoes").addEventListener("change", renderListaSinalizacoes);

  $("inputFotoRua").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    try {
      $("previewFotoRuaWrap").classList.remove("hidden");
      $("previewFotoRua").src = URL.createObjectURL(file);
      $("statusUploadRua").textContent = "Enviando foto...";
      state.fotoRua = await uploadImagem(file);
      $("statusUploadRua").textContent = "✅ Foto anexada ao perfil";
    } catch (err) { $("statusUploadRua").textContent = "Falha no envio"; tratarErro(err); }
  });

  $("btnUsarGps").addEventListener("click", () => {
    if (!navigator.geolocation) { toast("GPS indisponível; clique no mapa.", "err"); return; }
    navigator.geolocation.getCurrentPosition((pos) => {
      $("ruaLat").value = pos.coords.latitude.toFixed(6);
      $("ruaLng").value = pos.coords.longitude.toFixed(6);
      if (state.map) state.map.setView([pos.coords.latitude, pos.coords.longitude], 15);
      atualizarDestinoResgate();
      toast("Localização capturada!");
    }, () => toast("Permissão de GPS negada; clique no mapa.", "err"));
  });

  $("formRua").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await api("/api/rua/sinalizacoes", { method: "POST", body: {
        nome_pet: $("ruaNomePet").value, especie: $("ruaEspecie").value, porte: $("ruaPorte").value,
        condicao_aparente: $("ruaCondicao").value, bairro: $("ruaBairro").value, cidade: $("ruaCidade").value,
        endereco_referencia: $("ruaReferencia").value, latitude: parseFloat($("ruaLat").value),
        longitude: parseFloat($("ruaLng").value), telefone_contato: $("ruaTelefone").value,
        observacoes: $("ruaObs").value, solicitar_resgate: $("ruaSolicitarResgate").checked, foto_url: state.fotoRua,
      } });
      state.fotoRua = "";
      $("previewFotoRuaWrap").classList.add("hidden");
      e.target.reset();
      $("ruaCidade").value = "Recife - PE";
      $("ruaLat").value = "-8.0578";
      $("ruaLng").value = "-34.8829";
      await refreshTudo();
      toast(`${res.mensagem} (${res.registro_pet})`);
    } catch (err) { tratarErro(err); }
  });

  // Painel da ONG
  $("formGestaoOng").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api(`/api/ongs/${state.user.id_ong}`, { method: "PUT", body: {
        capacidade_maxima: Number($("ongEditCap").value), vagas_ocupadas: Number($("ongEditOcup").value),
        status_recepcao: $("ongEditStatus").value, horario_recepcao: $("ongEditHorario").value,
        telefone: $("ongEditTelefone").value, chave_pix: $("ongEditPix").value,
        insumos_prioritarios: $("ongEditInsumos").value,
      } });
      await refreshTudo();
      toast("Dados da ONG atualizados!");
    } catch (err) { tratarErro(err); }
  });
  $("btnNovaCampanha").addEventListener("click", () => abrirModalCampanha(null));
  $("formCampanha").addEventListener("submit", async (e) => {
    e.preventDefault();
    const id = $("campanhaId").value;
    const body = { titulo: $("campanhaTitulo").value, meta_financeira: Number($("campanhaMeta").value), status_campanha: $("campanhaStatus").value };
    try {
      await api(id ? `/api/campanhas/${id}` : "/api/campanhas", { method: id ? "PUT" : "POST", body });
      $("modalCampanha").close();
      await carregarOngsECampanhas();
      toast(id ? "Campanha atualizada!" : "Campanha criada e vinculada à sua ONG!");
    } catch (err) { tratarErro(err); }
  });

  // Doações
  $("btnAbrirModalDoacao").addEventListener("click", () => abrirModalDoacao());
  $("doacaoOng").addEventListener("change", () => preencherDestinosDoacao());
  $("formDoacao").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await api("/api/doacoes", { method: "POST", body: {
        id_ong: Number($("doacaoOng").value), id_campanha: $("doacaoCampanha").value || null,
        valor: parseFloat($("doacaoValor").value), forma_pagamento: $("doacaoForma").value, cpf_cnpj: $("doacaoDoc").value,
      } });
      $("modalDoacao").close();
      await Promise.all([carregarOngsECampanhas(), carregarResumo()]);
      toast(res.mensagem);
    } catch (err) { tratarErro(err); }
  });

  // Adoção
  $("formInteresseAdocao").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await api("/api/adocoes/interesses", { method: "POST", body: {
        id_pet: Number($("adocaoIdPet").value), nome_interessado: $("adocaoNome").value,
        telefone: $("adocaoTelefone").value, cpf: $("adocaoCpf").value,
        data_visita_sugerida: $("adocaoDataVisita").value, motivo_busca: $("adocaoMotivo").value,
        observacoes: $("adocaoObs").value, acompanhamento_medico_ciente: $("adocaoCienteMedico").checked,
      } });
      $("modalAdotar").close();
      e.target.reset();
      await Promise.all([carregarMinhasVisitas(), carregarResumo()]);
      toast(res.mensagem);
    } catch (err) { tratarErro(err); }
  });

  // Comunidade
  $("muralPublicarComo").addEventListener("change", ajustarComposer);
  $("formPostMural").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      let foto = "";
      const file = $("inputFotoMural").files[0];
      if (file) foto = await uploadImagem(file);
      const como = $("muralPublicarComo").value;
      const body = { legenda: $("muralLegenda").value, foto_url: foto };
      if (como.startsWith("PET:")) { body.publicar_como = "PET"; body.id_pet = Number(como.split(":")[1]); }
      else { body.publicar_como = como; body.id_pet = $("muralPetId").value || null; }
      await api("/api/comunidade/mural", { method: "POST", body });
      $("muralLegenda").value = "";
      $("inputFotoMural").value = "";
      await carregarFeed();
      toast("Publicação enviada!");
    } catch (err) { tratarErro(err); }
  });

  $("buscaPetCarteira").addEventListener("input", () => carregarPets().catch(tratarErro));
  $("filtroPetsRede").addEventListener("click", (e) => {
    const chip = e.target.closest(".seg-chip");
    if (!chip) return;
    document.querySelectorAll("#filtroPetsRede .seg-chip").forEach((c) => c.classList.toggle("active", c === chip));
    state.filtroPetsCat = chip.dataset.cat || "";
    carregarPets().catch(tratarErro);
  });
  $("btnNovoPet").addEventListener("click", abrirNovoPet);

  $("inputFotoNovoPet").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    try {
      $("previewNovoPetWrap").classList.remove("hidden");
      $("previewNovoPet").src = URL.createObjectURL(file);
      state.fotoNovoPet = await uploadImagem(file);
    } catch (err) { tratarErro(err); }
  });
  $("formNovoPet").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const body = {
        nome: $("petNome").value, especie: $("petEspecie").value, porte: $("petPorte").value, sexo: $("petSexo").value,
        idade_estimada: $("petIdade").value, raca: $("petRaca").value, microchip_registro: $("petRegistro").value,
        perfil_emocional: $("petPerfilEmocional").value, status_saude: $("petSaude").value,
        vacina_inicial: $("petVacinaInicial").value, proxima_dose: $("petProximaDose").value,
        historia: $("petHistoria").value, castrado: $("petCastrado").checked, foto_url: state.fotoNovoPet,
      };
      if (ehOng()) body.status_adocao = $("petStatus").value;
      const created = await api("/api/pets", { method: "POST", body });
      $("modalNovoPet").close();
      await refreshTudo();
      toast(`Perfil de ${created.nome} criado (${created.microchip_registro})!`);
      abrirPerfilPet(created.id_pet);
    } catch (err) { tratarErro(err); }
  });

  $("inputFotoEditPet").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    try {
      $("editPetFotoStatus").textContent = "Enviando...";
      state.fotoEditPet = await uploadImagem(file);
      $("editPetFotoStatus").textContent = "✅ Nova foto pronta";
    } catch (err) { $("editPetFotoStatus").textContent = ""; tratarErro(err); }
  });
  $("formEditarPet").addEventListener("submit", async (e) => {
    e.preventDefault();
    const id = $("editPetId").value;
    const body = {
      nome: $("editPetNome").value, status_saude: $("editPetSaude").value, porte: $("editPetPorte").value,
      sexo: $("editPetSexo").value, idade_estimada: $("editPetIdade").value, raca: $("editPetRaca").value,
      temperamento: $("editPetTemperamento").value, perfil_emocional: $("editPetPerfilEmocional").value,
      historia: $("editPetHistoria").value, castrado: $("editPetCastrado").checked,
    };
    if (state.fotoEditPet) body.foto_url = state.fotoEditPet;
    if (!$("editPetStatusWrap").classList.contains("hidden")) body.status_adocao = $("editPetStatus").value;
    try {
      await api(`/api/pets/${id}`, { method: "PUT", body });
      $("modalEditarPet").close();
      await Promise.all([carregarPets(), carregarDeck(), carregarFeed()]);
      await abrirPerfilPet(Number(id));
      toast("Perfil do pet atualizado!");
    } catch (err) { tratarErro(err); }
  });

  // Explorador SQL
  $("selectConsultaSql").addEventListener("change", (e) => renderConsultaSql(Number(e.target.value)));
  $("btnExportarConsulta").addEventListener("click", exportarConsultaAtual);

  configurarDelegacao();
}

function configurarDelegacao() {
  document.body.addEventListener("click", async (e) => {
    const alvo = (sel) => e.target.closest(sel);
    try {
      let el;
      if ((el = alvo("[data-close-modal]"))) { $(el.dataset.closeModal).close(); return; }
      if ((el = alvo("[data-ver-pet]"))) {
        state.petPerfilTab = "feed";
        await abrirPerfilPet(Number(el.dataset.verPet));
        return;
      }
      if ((el = alvo("[data-pet-tab]"))) { state.petPerfilTab = el.dataset.petTab; renderPerfilPet(); return; }
      if ((el = alvo("[data-editar-pet]"))) { abrirEditarPet(); return; }
      if ((el = alvo("[data-adotar-pet]"))) {
        const pet = state.petPerfil;
        if (pet) { $("modalPetPerfil").close(); abrirModalAdocao(pet); }
        return;
      }
      if ((el = alvo("[data-copy-pix]"))) { navigator.clipboard?.writeText(el.dataset.copyPix); toast("Chave PIX copiada!"); return; }
      if ((el = alvo("[data-doar-ong]"))) { abrirModalDoacao({ idOng: Number(el.dataset.doarOng) }); return; }
      if ((el = alvo("[data-doar-campanha]"))) { abrirModalDoacao({ idCampanha: Number(el.dataset.doarCampanha) }); return; }
      if ((el = alvo("[data-editar-campanha]"))) { abrirModalCampanha(el.dataset.editarCampanha); return; }
      if ((el = alvo("[data-acolher-rua]"))) {
        const res = await api(`/api/rua/sinalizacoes/${el.dataset.acolherRua}/acolher`, { method: "POST", body: {} });
        await refreshTudo();
        toast(res.mensagem);
        return;
      }
      if ((el = alvo("[data-status-sin]"))) {
        const res = await api(`/api/rua/sinalizacoes/${el.dataset.statusSin}/status`, { method: "POST", body: { status: el.dataset.status } });
        await refreshTudo();
        toast(res.mensagem);
        return;
      }
      if ((el = alvo("[data-confirmar-adocao]"))) {
        const res = await api(`/api/adocoes/interesses/${el.dataset.confirmarAdocao}/confirmar`, { method: "POST", body: {} });
        await refreshTudo();
        toast(res.mensagem);
        return;
      }
      if ((el = alvo("[data-cancelar-visita]"))) {
        const res = await api(`/api/adocoes/interesses/${el.dataset.cancelarVisita}/cancelar`, { method: "POST", body: {} });
        await Promise.all([carregarMinhasVisitas(), renderFilaVisitas(), carregarResumo()]);
        toast(res.mensagem);
        return;
      }
      if ((el = alvo("[data-curtir-post]"))) {
        await api(`/api/comunidade/mural/${el.dataset.curtirPost}/curtir`, { method: "POST", body: {} });
        await recarregarPosts();
        return;
      }
    } catch (err) { tratarErro(err); }
  });

  document.body.addEventListener("submit", async (e) => {
    const form = e.target;
    try {
      if (form.dataset.comentarPost) {
        e.preventDefault();
        await api(`/api/comunidade/mural/${form.dataset.comentarPost}/comentarios`, { method: "POST", body: { texto: form.elements.texto.value } });
        await recarregarPosts();
        toast("Comentário publicado!");
      } else if (form.dataset.formPostPet) {
        e.preventDefault();
        const idPet = Number(form.dataset.formPostPet);
        let foto = "";
        const file = form.elements.foto.files[0];
        if (file) foto = await uploadImagem(file);
        await api("/api/comunidade/mural", { method: "POST", body: { legenda: form.elements.legenda.value, publicar_como: "PET", id_pet: idPet, foto_url: foto } });
        await Promise.all([carregarFeed(), abrirPerfilPet(idPet, "feed")]);
        toast("Publicado pelo perfil do pet!");
      } else if (form.dataset.formVacina) {
        e.preventDefault();
        const idPet = Number(form.dataset.formVacina);
        await api(`/api/pets/${idPet}/vacinas`, { method: "POST", body: {
          tipo_registro: form.elements.tipo.value, nome_item: form.elements.nome.value,
          lote_ou_clinica: form.elements.clinica.value, data_aplicacao: form.elements.data.value,
          proxima_dose: form.elements.proxima.value,
        } });
        await Promise.all([carregarPets(), abrirPerfilPet(idPet, "saude")]);
        toast("Registro adicionado à carteira do pet!");
      }
    } catch (err) { tratarErro(err); }
  });
}

document.addEventListener("DOMContentLoaded", () => {
  configurarAuth();
  configurarEventos();
  iniciarSessao();
});
