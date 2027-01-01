# Arquitetura proposta • monólito local

**Etapa 5; atualizado nas versões 0.7, 0.8.0 e 0.8.1.** O contrato efetivamente implementado está em [FUNCIONALIDADES.md](FUNCIONALIDADES.md), incluindo a caixa local, os nomes de eventos, as rotas disponíveis e a paginação por página. O restante deste documento preserva a proposta inicial. Em especial, os recursos sociais adicionais da 0.7, o editor 2.0/replays/espectador/gamificação da 0.8 e as evidências imutáveis/contexto de denúncias da 0.8.1 foram integrados ao mesmo monólito; o cursor opaco e os recibos gerais de idempotência HTTP continuam não entregues.

Todas as escolhas são R. A2 cita Ajax e Canvas. O revival preserva Canvas e usa WebSocket para a sessão de jogo. O estado operacional atual e as instruções de instalação estão em [README.md](README.md); o contrato funcional está em [FUNCIONALIDADES.md](FUNCIONALIDADES.md).

## Componentes

|Escolha|Motivo e fronteira|
|---|---|
|Python 3.12+, aiohttp|Um processo e um laço assíncrono para HTTP, arquivos locais e WebSocket. Sem serviço intermediário|
|sqlite3 da biblioteca padrão, SQLite ≥ 3.37|Tabelas STRICT, transações e WAL em arquivo local. Conferir versão em cada plataforma antes de abrir|
|argon2-cffi|Argon2id para senhas de conta e sala, parâmetros incorporados ao hash, verificação fora do laço|
|Pillow|Decodificar e regravar uploads e gerar miniaturas locais, sem confiar no MIME enviado|
|HTML, CSS e módulos JavaScript nativos|Estrutura sem build, formulários, Fetch, Canvas 2D, Pointer Events e WebSocket nativos|

```mermaid
flowchart LR
    B[Navegador] -->|HTTP mesma origem| P[Portal e API]
    B <-->|WebSocket| W[Conexões]
    P --> A[Sessões e permissões]
    W --> A
    A --> S[Serviços do portal]
    A --> Q[Fila por sala]
    Q --> E[Motor e relógio]
    E --> W
    E --> D[Persistência]
    S --> D
    D --> DB[(SQLite local)]
```

## Evolução 0.8.0 — componentes adicionados

|Componente|Fronteira e integração|
|---|---|
|`revival/palette.py`|Persistência de favoritas por conta em `user_palettes`, validação hex, limite de 24 e acesso exclusivo à própria conta.|
|`revival/replays.py`|Listagem/visualização privada do autor, compartilhamento por token opaco e projeção pública sem IDs internos/sessão/chat/admin.|
|`revival/achievements.py`|Catálogo extensível por métrica/limiar em `achievements`, desbloqueio idempotente em `user_achievements`, backfill e notificação social.|
|`revival/seasons.py`|Temporadas semanais/mensais UTC em `seasons`, fechamento/inicialização transacional sob o escritor SQLite e ranking derivado de `scores`/`games` finalizados.|
|`revival/backups.py`|Backup/download/remoção/restauração no painel, permissão `canRestore`, validação de integridade/checksums, manutenção e rollback.|
|`revival/static_cache.py`|Ativos em memória com SHA-256/ETag, `Last-Modified`, 304, MIME explícito e fingerprint `?v=` injetado nos HTMLs.|
|`engine.py` + `drawing.py`|Formato misto legado/objeto (formas, traços hex, camadas), gravação de eventos de replay, `Spectator` separado de `Player`, limites e transações de fechamento/abortamento.|
|`websocket.py` + `rooms.py`|Revalidação de bloqueios/sala pública na reconexão, entrada/saída/limite de espectadores e rejeição de comandos de espectador no servidor.|
|`replay.js`, `spectator.js`, `gamification.js`|Player determinístico com checkpoints, interface de espectador com reconexão e páginas de conquistas, temporadas e gestão de replays.|
|`revival/evidence.py` (0.8.1)|Captura transacional de snapshot imutável por tipo de denúncia, contexto limitado de conversa, normalização de evidências legadas v1 e análise de estados `Disponível/Editado/Excluído/Indisponível` separando justificativa de conteúdo.|
|`admin.py` / `admin.js` / migração `007.sql`|Detalhe/contexto de caso auditados, seção `CONTEÚDO DENUNCIADO` na interface, `report_evidence` com autor/data original/contexto e triggers de imutabilidade.|
|`revival/exports.py`, `export_render.py` / migração `009.sql`|Exportação privada em ZIP sob `/configuracoes/`, fila persistente `data_exports`, worker em thread dedicada, snapshot somente leitura, renderização PNG com Pillow, páginas HTML offline, manifesto e checksums SHA-256, expiração em 24 h.|
|`revival/pages.py`|SSR das páginas públicas e placeholders privados sem dados; metadados/Open Graph; imagens HTTP `/desenho/*.png`, `/avatar/*.png`, `/replay/*/imagem.png`; `/mural/{id}`; `robots.txt` e `sitemap.xml`; cache/ETag público.|

Fluxo de replay: ação de desenho aceita → evento estruturado em memória na `Match` → fechamento da rodada grava `drawings`/resultados + `replays`/`replay_events` na mesma transação → autor consulta/reproduz por eventos ou compartilha token público → player reconstrói o quadro por checkpoints/eventos sem vídeo.

Fluxo de restauração: requisição admin (`canRestore`) → validação de nome/backup (integridade, FK, checksums, administrador atual) → backup de segurança → bloqueio de manutenção e fechamento de sockets → troca via API de backup SQLite → auditoria → em falha, restauração automática do backup de segurança → liberação da manutenção.

## Limites dos módulos

- **web** entrega páginas, recursos próprios, navegação e componentes compartilhados. Cliente separa formulários, estado da sala, renderização Canvas e transporte. DOM recebe texto por APIs de texto. Nenhuma palavra secreta em HTML inicial.
- **identidade** controla conta, sessões, visitantes, tokens, autorização e revogação. **portal** trata perfis, amizades, recados, notícias, busca e classificação. **mídia** valida imagens e operações de desenho. **comunidade** controla publicação, casos, decisões e contato.
- **salas** controla reservas, capacidade, estado, bloqueios e configuração. **motor** recebe comandos validados, relógio e sorteio substituíveis em testes. Produz eventos públicos, privados e lote final. **tempo real** valida envelopes e entrega uma projeção por destinatário. Serviços HTTP passam pela mesma fila para ações que alteram partida.
- **dados** é o único acesso ao SQLite. Um escritor em thread dedicada com fila limitada de 256 trabalhos. Até duas threads de leitura, cada uma com conexão própria. Transações curtas sem espera por rede. Hash e mídia em executor limitado a dois trabalhos simultâneos. Só uma instância por arquivo, protegida por trava local do processo.

## Contrato HTTP v1

Páginas e recursos abaixo sob /api/v1. GET consulta, POST cria ou dispara ação, PATCH edita com revisão esperada, DELETE revoga ou retira. Nomes entre chaves são parâmetros. Respostas JSON com dados e próximo cursor opaco, ou erro com código estável, campos e identificador de solicitação. Datas externas UTC ISO 8601. Criação 201, sucesso 200 ou 204, entrada inválida 400, sessão ausente 401, proibição 403, oculto 404, conflito 409, tamanho 413, limite 429 e indisponibilidade 503.

|Grupo|Operações previstas|
|---|---|
|Identidade|GET session inclui CSRF, POST guests, users, sessions, confirmations, confirmations/resend, resets, resets/confirm. DELETE session. PATCH me e POST me/avatar multipart|
|Social|GET users/{nick}, GET/POST friendships, PATCH/DELETE friendships/{id}, GET/POST users/{nick}/notes, DELETE notes/{id}|
|Salas|GET categories, GET/POST rooms, GET/PATCH/DELETE rooms/{id}, POST rooms/{id}/join com senha opcional, POST rooms/{id}/leave e rooms/{id}/kick. Resposta de entrada traz ID de assento e prazo, sem credencial na URL|
|Desenhos|GET/POST drawings, GET/PATCH drawings/{id}, GET media/{id} com autorização, GET/POST posts, GET/DELETE posts/{id}, GET/POST posts/{id}/comments, DELETE comments/{id}|
|Consulta|GET search por tipo e txt, GET ranking por período, tema e métrica, GET games/{id} com resumo do próprio participante. GET news e news/{id}, POST/PATCH/DELETE editorial por M|
|Atendimento|POST cases com tipo e alvo, GET cases e cases/{id} conforme autor ou M, POST cases/{id}/claim e cases/{id}/resolve. POST contact aceita V. Nenhum protocolo público revela e-mail|

Criar sala, publicar, enviar caso e admitir usam chave de idempotência do cliente por principal e operação, 24 h, com impressão do pedido. Mesmo identificador com conteúdo diferente gera conflito. No contato anônimo usar sessão prévia. Repetir recibo de admissão não recria reserva vencida. Cursor usa par ordenação e ID. Ordenação e filtros vêm de listas permitidas.

## WebSocket /ws/v1

Upgrade na mesma origem, cookie e Origin válidos, sem segredo na URL. Primeiro comando em até 5 s é sincronizar com CSRF, sala, assento e última versão conhecida. Revalidar participação e sessão. Cada comando traz versão de protocolo, ID único, tipo, sala, partida e rodada quando aplicáveis, sequência crescente por conexão e dados tipados. Identidade vem da conexão. Mensagens de entrada até 8 KiB, texto JSON, rejeitar binários e tipos desconhecidos.

|Cliente → servidor|Servidor → cliente|
|---|---|
|sincronizar, pronto, sair|snapshotInicio, snapshotParte, snapshotFim, presenca, fase, prazo|
|iniciarTraco, pontos, fimTraco, desfazer, limpar|operacao, quadro, recibo ou erro privado|
|responder, conversar|respostaPrivada, acerto, conversa, placar, revelacao, resultado|
|pedirEstado|estado atualizado, palavraPrivada apenas ao desenhista|

Eventos comuns recebem sequência pública contígua por sala. Recibos e segredos usam sequência privada separada. Snapshot fixa versão de corte. Descartar repetidos, ressincronizar em lacuna. Ping a cada 10 s, declarar queda após 20 s sem pong. Reconectar com espera de 0,5, 1, 2, 4 e depois 5 s até expirar reserva. Fila de saída acima de 1 MiB desconecta apenas consumidor lento. Regras de tempo em [motor](GAME_ENGINE.md).

## Segurança e operação local

- Inicialização futura confere versão, integridade de migrações, chaves estrangeiras e trava. Recupera jogos abertos e serve em 127.0.0.1 porta 8080 por padrão. Configuração local para endereço, porta, origem, caminho do banco, caixa de entrega e limites. Exposição externa exige TLS, WSS, cookies Secure e revisão operacional.
- Sessão opaca aleatória de 32 bytes, persistir somente digest. Cookie HttpOnly, SameSite=Lax, Path=/, Secure sob HTTPS. Renovar identidade e CSRF no login. Expirar após 24 h inativas ou 7 dias absolutos, G após 2 h inativas. Verificar revogação em ações e a cada minuto. Invalidar sockets na saída. CSRF e origem em escritas, inclusive login. Sem CORS aberto.
- Argon2id inicial 64 MiB, 3 iterações, paralelismo 1, salt aleatório por hash e atualização ao autenticar. Token aleatório de 32 bytes, uso único transacional, digest no banco, confirmação 24 h, recuperação 30 min. Entrega local em caixa de arquivos restrita ao operador fora da raiz pública, expurgada após consumo ou expiração. Não simular e-mail enviado. Adaptador SMTP opcional futuro. Primeiro moderador promovido pelo operador local, sem senha predefinida.
- Consultas parametrizadas. CSP somente origem própria, imagens locais e blob de prévia, sem scripts inline, sem frames. Bloquear interpretação de tipo e referências externas. Avatar até 2 MiB e 4 megapixels, recusar imagens corrompidas, remover metadados e reduzir a 256 px. Não aceitar SVG ou caminho do cliente. Demais pedidos até 64 KiB, desenho até 512 KiB. Validar esquema e propriedade em cada operação.
- Limites iniciais por sessão e proteção adicional por IP. 5 falhas de login por conta em 10 min, 30 por IP, 3 pedidos de recuperação por endereço/hora, 5 contatos por IP/hora, 10 tentativas de senha de sala/min, 5 conversas/10 s, 3 palpites/s, 40 mensagens de desenho/s e 10 demais comandos/s. Excesso retorna espera, reincidência encerra conexão. Não registrar segredos, texto de conversa ou e-mail em logs.
- Encerramento ordenado suspende novas entradas, avisa clientes, drena transações e marca partidas abertas interrompidas. Monitorar fila, atraso de relógio, erros de escrita e reconexões. Sob saturação recusar novas admissões antes de comprometer fechamentos. Sem dependência de CDN, serviços de nuvem ou múltiplos nós.

## Atualização 0.7 — arquitetura efetivamente implementada

A proposta histórica acima permanece como referência, mas o sistema atual está na versão 0.8.1, schema 9 (39 tabelas), e incorpora os componentes reais descritos nas seções 0.7/0.8/0.8.1 e abaixo:

- **`revival/social.py`:** endpoints de amigos/solicitações, presença, bloqueios, privacidade, mensagens privadas, lista de conversas, permissões e contadores. Toda escrita composta (solicitação concorrente, bloqueio com limpeza de relações/curtidas, envio de DM) ocorre no escritor serial SQLite com `BEGIN IMMEDIATE`.
- **`revival/admin.py`:** setup atômico (`POST /api/v1/setup`), dashboard (`/admin/overview`), usuários/sanções, casos/denúncias, ações de moderação, evidência privada por caso e auditoria (`admin_audit`). Acesso administrativo usa o papel existente `moderator`, verificado no servidor em `endpoint(..., "mod")` e na rota HTML `/admin/`.
- **Gate de setup:** `Services.has_admin()` é consultado pelas rotas HTML e pelo decorador `api.endpoint`; antes do primeiro moderador, apenas setup/sessão/disponibilidade/saúde/diagnóstico/legais estão acessíveis. `app.errors` preserva redirecionamentos `HTTPRedirection` (necessário para `/` durante o setup).
- **Presença e tempo real:** o WebSocket `/ws/v1` mantém o protocolo de jogo (com `room`) e ganhou o modo social sem `room`; `Services.clients` registra todas as conexões para presença/desconexão e `Services.social_clients` recebe apenas eventos `type='social'` (presença, amigos, DMs, comentários), evitando interferência nos clientes de partida. `online_users()` cruza sockets ativos com sessões não revogadas/não expiradas; `notify_presence()` avisa amigos aceitos; `social_broadcast()` envia apenas aos sockets sociais das sessões da conta.
- **Comunidade:** `community.py` mantém ranking/perfis/murais/casos e acrescenta perfil com privacidade/bloqueio/relacionamento/presença, curtidas por PK única, comentários paginados, destaques semanais com pontuação anti-manipulação, curtidas/comentários em bloqueios e denúncias de comentário/DM com snapshot em `report_evidence`.
- **Persistência e integridade:** migrações `004.sql` e `005.sql` incrementais; a 005 cria a conta reservada `SISTEMA` usada por `revival/system.py` para DMs automáticas de decisões de denúncias, com proteção contra uso/alteração e realtime via WebSocket social; `friendships` reconstruída preservando linhas para incluir `declined`; novas tabelas `blocks`, `post_likes`, `direct_messages`, `user_privacy`, `admin_audit`, `report_evidence`; backfill de privacidade para usuários existentes. Backup automático antes da migração; `verify()` valida integridade/FKs.
- **Frontend:** módulos nativos `social.js` (amigos, mensagens, privacidade, resumo da home), `admin.js` (dashboard, relatórios, usuários, auditoria, evidência), `setup.js`; `client.js` mantém sessão/CSRF/cache de API e abre o WebSocket social com reconexão e atualização de badges; `layout.js` adiciona Amigos/Mensagens/links legais; `home.js` adiciona Destaques da Semana e resumo de amigos; `gallery.js` mantém cartões acessíveis e modal com curtidas/comentários; `identity.js` integra área de amigos no perfil.
- **Páginas estáticas:** `setup.html`, `terms.html`, `privacy.html` e `css/legal.css` seguem a identidade visual existente via `portal.css`/`blocks.css`; não há build, framework ou CDN.
- **Operação:** dados continuam em SQLite local; SMTP opcional e caixa local permanecem como antes; logs JSON não registram senhas, tokens, palavras secretas nem DMs. O banco principal recebe as migrações pendentes (atualmente até 009) ao reiniciar o servidor, com backup automático.
- **Compatibilidade com arquivadores:** `routes.py` delega páginas públicas a `revival/pages.py`, que consulta apenas dados públicos no SQLite e devolve HTML semântico com conteúdo real antes do JavaScript. O shell do portal (cabeçalho, menus, rodapé, login e lobby) é replicado no servidor para funcionar sem JS; o cliente hidrata os mesmos IDs/classes sem apagar o conteúdo inicial em caso de falha. `export_render.render_png` também gera imagens públicas HTTP sob demanda/em cache de memória limitado (128 entradas), com ETag. Rotas públicas de mídia validam visibilidade/privacidade antes de renderizar; `robots.txt`/`sitemap.xml` e cache público com revalidação complementam a captura por ferramentas externas. Nenhuma migração de banco foi necessária.
- **Exportação de dados pessoais (migração 009):** `exports.py` mantém `data_exports` e um `ExportManager` iniciado no ciclo de vida (`services.exports`). Um `ThreadPoolExecutor(max_workers=1)` renderiza/empacota fora do event loop; cada job lê um snapshot consistente do SQLite em conexão somente leitura, gera arquivos em diretório temporário privado, verifica ZIP/checksums e move para `data/exports/u{id}/e{id}.zip`. A API expõe `GET/POST /api/v1/exports`, `GET /api/v1/exports/{id}` e `GET /api/v1/exports/{id}/download`; a expiração remove ZIPs após 24 h mantendo apenas metadados. A UI em `/configuracoes/` (`social.js`) consulta o estado e faz polling enquanto `queued`/`processing`.
- **Lixeira de desenhos (migração 008):** exclusão em Meus Desenhos marca `removedAt`, guarda `trashPostState` e retira a publicação visível; `/lixeira/` lista os desenhos do autor (`removedAt IS NOT NULL AND purgedAt IS NULL`) e permite restaurar (limpando `removedAt` e reexibindo a publicação que estava visível) ou excluir definitivamente (remove a linha sem publicação ou anula `operations` e marca `purgedAt` quando há publicação/histórico referenciado).
- **Evidências de denúncias (0.8.1):** `revival/evidence.py` captura snapshot imutável e contexto limitado na transação do caso; `report_evidence` tem autor/data original/contexto e triggers de imutabilidade; `admin.py` expõe detalhe/contexto auditados e `admin.js` renderiza `CONTEÚDO DENUNCIADO` separado da justificativa, com estados e escape XSS.
