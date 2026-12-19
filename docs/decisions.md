# Decisões técnicas

## 2026-12-19 (tarde) — BRT e ônibus juntos no mapa, com cor por modo

Pedido do dono: mostrar as duas frotas ao mesmo tempo, em cores diferentes. Substitui o
fallback da entrada abaixo: o BRT deixa de ser reserva e vira uma segunda frota.

- Todo poll busca SPPO (ITS) e BRT em paralelo. Cada feature tem `modo` (`onibus` | `brt`).
  As frotas ficam em dicts separados: os ids dos dois feeds podem colidir.
- Fonte que falha não derruba a outra. A frota dela some aos poucos, conforme as posições passam
  de `STALE_AFTER_S`, o que também evita piscar num poll ruim. As duas falhando: levanta e
  congela o snapshot inteiro ("sem conexão — posições de HH:MM", como antes).
- Saiu o `source` do envelope. `/health` ganhou `por_modo` (contagem) e `live` (por feed);
  `vehicles` continua sendo o total, porque o script do portfólio depende disso.
- Cores: ônibus `#2E7BFF` (o azul de sempre), BRT `#E8590C` (laranja escuro). Azul x laranja
  segue distinguível em daltonismo e contrasta com o basemap claro. A barra de status vira a
  legenda: "● 2347 ônibus ● 290 BRT · há 20s". "atualizado há" encurtou para "há": com os dois
  modos, quebrava linha em 375px. Modo zerado some da barra (ex.: filtro por linha).
- O painel de detalhe mostra "BRT 22" na linha de um BRT.

## 2026-12-19 — SPPO migrado para a API ITS, com fallback BRT

O app em produção mostrava mapa vazio: `/api/v1/buses` com 0 ônibus e `stale: true`.
Causa: a prefeitura desligou `dados.mobilidade.rio/gps/sppo` (404 do gateway, deprecada
em 2026-10, prazo "até 30/11/2026"). Detalhes e medições em `docs/api-notes.md`.

**Decisão:** a fonte primária passa a ser a ITS (`its.mobilidade.rio/v1/geolocalizacao/veiculos`,
`sistema=sppo`), a substituta oficial: mesmo schema, JSON, sem chave. Não usamos o GTFS-RT
(protobuf = dependência nova pra mesma frota).

**Fallback BRT** (`dados.mobilidade.rio/gps/brt`, outro host/backend): se o SPPO falhar ou vier
vazio e o snapshot SPPO já tiver passado de `STALE_ENVELOPE_S`, o poll usa o BRT. Toda rodada
tenta o SPPO primeiro, então o app volta sozinho. A resposta ganhou `source` (`sppo`|`brt`) e o
front escreve "só BRT" na barra de status.

**Consequências:**
- `FETCH_WINDOW_S` saiu: a ITS não tem janela, só o minuto corrente, paginado por cursor.
- `_parse_ts` lê `datetime` como UTC (a ITS manda UTC de verdade). A entrada de 2026-08-18
  sobre o fuso vale só para a API antiga.
- Uma falha pontual do SPPO com snapshot fresco **não** troca pra BRT (seguraria ~2.300 pontos
  e mostraria ~300 por um poll): o erro sobe, `poll_forever` faz backoff e mantém o snapshot.
- Trocar de fonte limpa o snapshot: frotas de fontes diferentes não se misturam.
- `/health` fica `degraded` quando está no BRT. Render só olha o HTTP 200, não muda nada lá.
- Contagem: a API antiga dava 2,9k–3,4k veículos distintos (domingo à noite, incluindo
  `servico` tipo GARAGEM/MANUTENCAO); a ITS deu ~2.300 com linha preenchida (sábado à tarde).
  Horários diferentes, não é comparação limpa. No fallback BRT são ~285.
- O BRT também está deprecado. Se sumir, o fallback só falha e o store segura o último
  snapshot. Fallback durável seria o GTFS-RT `onibus` (protobuf).

## 2026-09-25 — Basemap trocado para OSM vetorial (OpenFreeMap liberty)

Primeira rodada com usuários reais segurando o app: a crítica mais forte foi que
**o mapa é pobre em detalhes e difícil de enxergar**. Procede — o CARTO
`dark_all` é um estilo minimalista de propósito (poucos nomes de rua, sem POI)
servido como raster de 256px sem variante retina, ou seja, borrado justamente
no celular, que é o alvo do app. O slider de brilho da sessão anterior tratava
o sintoma (mapa escuro demais) e não a causa (mapa sem informação).

**Decisão:** `style` passa a ser a URL de estilo vetorial
`https://tiles.openfreemap.org/styles/liberty` — dados OpenStreetMap com o
visual do mapa clássico do openstreetmap.org, nítido em qualquer zoom e
densidade de tela (sprites servidos em @2x), com nome de rua, bairro e POI. Sem
chave de API, sem limite de requisições, sem custo.

**Por que não `tile.openstreetmap.org` direto**, que era o pedido inicial: são
tiles 256px sem versão retina (mantinha o borrão no celular) e a política de uso
da OSMF proíbe distribuir aplicativo usando esses tiles — bateria de frente com
a Fase 6 (APK) do ROTEIRO.

**Consequências:**
- Com style por URL não dá pra declarar a fonte `buses` no construtor do mapa —
  o estilo só existe depois do `load`. A camada saiu para `addBusLayer(map)`,
  chamada de dentro do `map.on("load")` em `main.ts`. Handlers de camada
  (`map.on("click", "buses", ...)`) podem continuar registrados antes disso:
  MapLibre resolve a camada na hora do evento. Confirmado ao vivo.
- **O slider de brilho foi removido** (HTML, CSS, JS e a chave
  `formiga-bus:brilho`). Ele operava sobre `raster-brightness-min` e não existe
  mais camada raster. Era muleta do basemap escuro; com o mapa novo perdeu o
  motivo de existir. A chave órfã no `localStorage` de quem já usou é
  inofensiva — sem migração.
- Pontos ganharam halo branco (`circle-stroke-color: #ffffff`, 1.5px, 0.9) no
  lugar do stroke azul-claro a 0.35, que era desenhado pra fundo escuro e sumia
  entre ruas coloridas.
- A `#status-bar` virou pílula sólida (mesmo padrão de card do `#empty-state`).
  O gradiente que terminava transparente era legível no escuro e sumiu no mapa
  claro — confirmado visualmente antes de corrigir.
- A atribuição foi para o canto **superior** direito: no padrão (inferior
  direito) a barra de busca cobre o controle, e o OpenFreeMap exige atribuição
  visível. O canto de cima vagou justamente com a saída do slider.
- **O worker do maplibre virou crítico pro mapa inteiro.** Com basemap raster,
  uma falha do worker derrubava só os pontos (foi assim que os dois bugs de
  bundler se manifestaram); com tiles vetoriais, derruba tudo. O `setWorkerUrl`
  apontando pra `public/maplibre/` continua obrigatório, e o teste no build de
  produção (`npm run build && npm run preview`) deixou de ser opcional.

Validado ao vivo em dev e no build de produção: 3.100+ ônibus renderizando,
filtro por linha, painel de detalhe e `fitBounds` funcionando, zero erro no
console, todas as requisições do estilo/sprite/fonte em 200.

## 2026-08-18 — Vite pré-bundlando maplibre-gl trava o worker pra sempre

Rodando o app de verdade no navegador (não só `tsc --noEmit`): o mapa carregava,
o basemap aparecia, mas nenhum ônibus renderizava — nem um ponto de teste
manual no centro exato do mapa. `map.loaded()`/`source.loaded()` ficavam
`false` para sempre. Causa: `node_modules/.vite/deps/maplibre-gl-worker.mjs`
ficava com request **pending indefinidamente** (confirmado via
`read_network_requests`). O pré-bundler do Vite (esbuild) reescreve o jeito
que o maplibre-gl v6 instancia seu worker (`new Worker(new URL(...), {type:
'module'})`) de um jeito que a requisição do worker nunca resolve — camadas
raster (basemap) não dependem do worker e renderizam normal, mascarando o
problema até alguém realmente olhar pros pontos.

**Decisão (dev):** `app/vite.config.ts` com `optimizeDeps.exclude: ["maplibre-gl"]`.
Resolve o dev server porque tira o maplibre-gl do pré-bundle do esbuild.

**Mesmo bug, causa diferente, no build de produção.** Depois de publicar no
Vercel, o mesmo sintoma voltou (pontos não renderizam, `map.loaded()` preso
em `false`) mesmo com o worker resolvendo em runtime — tentei apontar
explicitamente com `setWorkerUrl()` + `import ... from
"maplibre-gl/dist/maplibre-gl-worker.mjs?url"`, e ainda quebrava. Causa
real: o arquivo `maplibre-gl-worker.mjs` do próprio pacote faz `import` de
um `./maplibre-gl-shared.mjs` **irmão** (482KB, o runtime principal
compartilhado). Um import `?url` no Vite copia o arquivo cru como asset,
sem analisar `import`s internos — o irmão nunca ia para `dist/assets/`. O
worker tentava importar um arquivo inexistente, o `vite preview` (e o
Vercel) respondem com fallback de SPA (**200 com o `index.html`**, não 404)
pra qualquer asset não encontrado, e o navegador tentava executar HTML como
módulo ES — falha silenciosa, sem nada no console da aba principal (é
dentro do worker, contexto separado).

**Decisão (build/prod):** copiar os dois arquivos —
`maplibre-gl-worker.mjs` e `maplibre-gl-shared.mjs` — de
`node_modules/maplibre-gl/dist/` pra `app/public/maplibre/`, preservando a
relação de irmãos, e `setWorkerUrl("/maplibre/maplibre-gl-worker.mjs")` em
`map.ts`. Arquivo estático servido cru pelo Vite, sem nenhuma mágica de
bundler no meio. Confirmado com `vite preview` local rodando o build de
produção de verdade: 2192 pontos renderizando. **Se atualizar a versão do
maplibre-gl, recopiar os dois arquivos** — não há script automatizando
isso ainda (YAGNI enquanto for só um `cp` ocasional).

## 2026-08-18 — Frontend sem framework (vanilla TS, não React)

O ROTEIRO original previa React 18. Revisando o escopo real da UI — um mapa,
uma busca, uma barra de status e um bottom sheet — não há árvore de
componentes, rotas ou estado compartilhado complexo o bastante para
justificar um framework. React+ReactDOM é peso de bundle que o app paga em
toda carga inicial, direto contra o requisito "carregar rápido" em 4G.

**Decisão:** TypeScript vanilla + Vite (só como bundler/dev server) +
MapLibre GL JS direto. Capacitor empacota a pasta `dist/` do mesmo jeito,
com ou sem framework por baixo. Zustand cai fora pelo mesmo motivo — vira
um módulo com algumas variáveis e funções.

## 2026-08-18 — Timestamps da API rotulados como UTC ('Z') mas são hora de Brasília

Ao rodar o backend (Fase 1) contra a API real, `vehicles` ficava sempre 0 no
`/health`. Causa: `datetime`/`datetime_envio`/`datetime_servidor` trazem
sufixo `Z` (UTC), mas o valor já é America/Sao_Paulo (UTC-3). Confirmado
comparando os três campos, em vários registros, contra o relógio UTC real —
os três batem ~3h atrás de forma consistente. Interpretar literalmente como
UTC fazia todo ônibus nascer "3h no passado" e o `drop_stale` (180s) zerava
a frota a cada ciclo.

**Decisão:** `transform._parse_ts` troca `Z` por `-03:00` (não `+00:00`) ao
converter para epoch. Brasil aboliu horário de verão em 2019, então UTC-3
fixo é seguro — não precisa de `zoneinfo`/tabela de fusos para isso.
Detalhes e evidência em `docs/api-notes.md`, seção 2.1.

## 2026-08-17 — Schema real da API diverge do ROTEIRO.md

O ROTEIRO.md foi escrito lendo o código de referência, sem acesso de rede.
A Fase 0 (`scripts/probe_api.py` contra a API real) mostrou que o schema
mudou desde a referência. Detalhes completos em `docs/api-notes.md`; resumo:

- `ordem` → `id_veiculo`; `linha` → `servico`; `datahora` (Unix ms) →
  `datetime` (ISO 8601 UTC). `latitude`/`longitude` já são float, não string
  com vírgula.
- **`&linha=` não filtra no servidor** — filtro sempre no backend/cliente.
- **Sem CORS** — proxy backend confirmado como obrigatório.
- **Não existe janela pequena que capture a "frota inteira" de uma vez**: a
  contagem de veículos distintos ainda cresce em janelas de até 10 min, e o
  payload cresce ~2,4 MB/min quase linearmente.

**Decisão:** em vez de aumentar a janela de consulta para tentar pegar a
frota inteira numa chamada só, o `store.py` da Fase 1 vai usar uma janela
curta (90s) a cada poll de 20s e **mesclar por `id_veiculo` no snapshot em
memória entre ciclos**, em vez de substituir o snapshot inteiro a cada
chamada. `drop_stale` continua sendo o mecanismo que remove veículo sumido,
usando a idade do `datetime` (fix do GPS), não do `datetime_servidor`.
Isso muda a redação original da Fase 1 do ROTEIRO ("guarda o snapshot
processado em memória" era ambíguo sobre merge vs. substituição) e precisa
ser seguido literalmente assim na implementação do backend.

**Por quê:** perseguir uma janela grande o bastante para capturar a frota
inteira de uma vez custaria dezenas de MB por chamada a cada 20s — inviável
tanto para a API pública (risco de rate limit/derrubar a fonte) quanto para
o servidor do backend. Mesclar estado entre polls resolve o mesmo problema
sem essa janela grande, e é uma consequência direta do achado de que
`dataInicial`/`dataFinal` não filtram pelo campo `datetime` do jeito que se
esperava (ver `docs/api-notes.md`, seção 2).

## 2026-10-27 — Auditoria de segurança/design

- `innerHTML` com dados externos removido de `main.ts` (linha/id da API da prefeitura e o filtro do usuário/localStorage eram XSS). Regra: `textContent`/`replaceChildren`.
- `maplibre-gl` 6.4.0 → ^6.16 (GHSA-jrc7-96c5-q579, crítico). Worker/shared recopiados para `app/public/maplibre/`.
- `app/vercel.json`: CSP + nosniff + HSTS + Referrer/Permissions-Policy. **`connect-src` assume backend em `*.onrender.com`; se o domínio mudar, atualizar.** CSP testada contra o build de produção (mapa renderiza).
- Backend: `linha` limitada a 16 chars (422 acima), falha de poll agora loga, `allow_headers` vazio, Dockerfile sem root, requirements fixados.
- `CORS_ORIGINS` restrito a https://formiga-bus.vercel.app em `render.yaml`/`.env.example` (o default em `config.py` continua `*` para dev local; localhost precisa de `CORS_ORIGINS=*` ou da origem do Vite).
- Não feito (ponytail): rate limiting (Render free = 1 instância, dado público e leitura de memória).
