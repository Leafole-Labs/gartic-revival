# Relatório técnico — Re:Art 0.8.0

**Data:** 31/12/2026  
**Versão:** `0.8.0`  
**Escopo:** Editor 2.0, replays, modo espectador, conquistas, rankings sazonais, reconexão automática de WebSocket, cache de estáticos e backup/restauração administrativa.  
**Estado:** implementação concluída e validada localmente em bancos temporários. Sem deploy, publicação, divulgação, commit ou push. O banco principal e `Web archive/` não foram alterados por este ciclo.

## 1. Auditoria inicial

Antes de alterar o código foram revisados `README.md`, `STATUS_FINAL.md`, `ROADMAP.md`, `ARQUITETURA.md`, `DATABASE.md`, `FUNCIONALIDADES.md` e `RELATORIO_0_7.md`, além dos fluxos de `paint.js`, `game.js`, `websocket.py`, `engine.py`, `drawing.py`, `rooms.py`, `accounts.py`, `admin.py`, `community.py`, `social.py`, `app.py`, `routes.py`, `services.py`, `database.py` e `migrate.py`.

Pontos de integração identificados:

- **Editor e protocolo:** o formato persistido era uma lista de traços `[cor, espessura, pontos]`, validada por `drawing.validate`. O motor já mantinha quadro autoritativo, undo/redo, limite de 500 traços/20 mil pontos/512 KiB e transmitia deltas estruturados pelo WebSocket. A extensão preservou esse formato legado e acrescentou operações objeto para formas, traços em camadas hex e comandos de camada.
- **Partidas:** o motor já tinha estados (`waiting`, `countdown`, `drawing`, `interval`, `result`, `saving`), rodadas em `game_rounds`, respostas privadas e pontuação. O replay foi acoplado ao fechamento transacional da rodada; o espectador usa o mesmo quadro/estado público, mas sem assento, palavra secreta antes da revelação ou permissões de comando.
- **WebSocket:** já havia validação de envelope, sequência, recibo por conexão, monitor de sessão e reconexão básica. Foram adicionados revalidadores no servidor, backoff com jitter nos clientes, indicador visual e recuperação explícita de estado; a sessão e o assento continuam validados no servidor.
- **Administração e banco:** o painel `/admin/` já tinha auditoria, sanções, moderação e promoção/remoção de moderador; os backups existiam apenas na CLI (`backup`/`restore`). A restauração administrativa foi construída sobre o backup SQLite consistente já existente, com permissão específica `canRestore`, validação de integridade/migrações, backup de segurança e rollback.
- **Recursos estáticos:** eram servidos por `FileResponse` sob `Cache-Control: no-store` global. Foi introduzida uma camada própria com ETag forte, `Last-Modified`, `304`, fingerprint por query `v` e preservação de `no-store` em APIs/páginas dinâmicas.
- **Gamificação:** não havia tabelas de conquistas nem temporadas. Foram adicionadas estruturas aditivas, métricas derivadas de eventos reais e endpoints somente de leitura para pontuação sazonal.

Restrições preservadas: monólito Python/aiohttp/SQLite, sem nova dependência, sem serviço externo, sem alteração de `Web archive/`, sem tocar no banco principal, sem propagandas externas e mantendo o aviso legal e a identidade visual.

## 2. Arquitetura implementada

### Backend

| Módulo | Responsabilidade adicionada |
|---|---|
|`revival/palette.py`|Paleta favorita por usuário autenticado (`GET/PUT/PATCH/DELETE /palette`), validação de hex, deduplicação, limite de 24 cores e isolamento por conta.|
|`revival/replays.py`|Listagem do autor, replay privado, compartilhamento/revogação por token opaco e endpoint público sem IDs internos, sessão, chat ou dados administrativos.|
|`revival/achievements.py`|Catálogo extensível por métrica/limiar, avaliação idempotente sob o escritor SQLite, notificação social, backfill sem notificação e consultas de catálogo/perfil.|
|`revival/seasons.py`|Temporadas semanais e mensais em UTC, fechamento/inicialização transacional, histórico, ranking derivado de partidas finalizadas e posição do usuário.|
|`revival/backups.py`|Listagem, criação, download, remoção, validação e restauração de backups no painel, com auditoria e barreiras de segurança.|
|`revival/static_cache.py`|Carregamento dos ativos com ETag SHA-256, `Last-Modified`, resposta condicional `304`, cache imutável para URL versionada, MIME explícito e fingerprint injetado nas páginas HTML.|
|`revival/engine.py`|Formas/camadas no quadro, gravação de eventos de replay, estado/assinatura de espectador, remoção de espectadores expirados, avaliação de conquistas ao final da rodada e persistência atômica de replays completos/interrompidos.|
|`revival/drawing.py`|Validação mista compatível com traços legados e novas operações `shape`, `stroke` e `layer`, incluindo cores hex, limites de entradas, pontos, comandos de camada e bytes.|
|`revival/rooms.py`|Entrada/saída de espectador, limite de 20 espectadores, preservação de espectador em tentativa de entrada em sala cheia, remoção ao virar jogador e limpeza no arquivamento.|
|`revival/websocket.py`|Revalidação de bloqueios e visibilidade pública da sala na reconexão direta, inclusive para espectadores.|
|`revival/database.py`|`restore_from` via API de backup do SQLite, preservação de FKs e verificação; registro de replays interrompidos para rodadas abandonadas.|
|`revival/admin.py` / `revival/__main__.py`|`canRestore` no setup/CLI, promoção sem permissão implícita, endpoint de concessão/revogação da permissão de restauração e auditoria.|
|`revival/app.py`|Bloqueio de manutenção durante restauração, carregamento dos ativos versionados, preservação de cabeçalhos de cache explícitos e tarefas de inicialização de temporadas/conquistas.|

### Frontend

- `paint.js`: renderização legada e renderização em camadas com canvas offscreen por camada, formas (`line`, `rect`, `rectfill`, `circle`, `circlefill`, `ellipse`), pré-visualização local sem envio definitivo, painel compacto de camadas (criar, selecionar, renomear, ocultar, bloquear, reordenar e excluir), paleta personalizada com favoritas persistentes, seletor de cor, reordenação/remoção e teclado nativo nos controles.
- `replay.js`: player determinístico com reconstrução a partir de eventos, checkpoints a cada 20 eventos, reprodução automática, pausa/continuação, reinício, velocidades `0,5x/1x/2x/4x`, timeline navegável para frente/trás, indicador de progresso e canvas.
- `replay-page.js` e `replay.html`: página pública dedicada em `/replay/{token}`.
- `spectator.js`: página `/assistir/{code}`, canvas somente leitura, estado público, jogadores/espectadores com papéis visuais, reconexão com revalidação, mensagens de erro e botão de entrada na próxima partida somente quando a partida está encerrada.
- `gamification.js`: páginas `/conquistas/`, `/temporadas/` e `/replays/`, incluindo estados de carregamento/vazio, troca de período/temporada, busca, paginação, compartilhamento e revogação.
- `game.js` / `client.js`: indicador global de conexão, backoff exponencial com limite de 15 s e jitter de ±25%, recuperação de snapshot/quadro/estado, sincronização social e prevenção de conexões simultâneas.
- `admin.js`: seção de backups/restauração visível apenas para quem possui `canRestore`, formulário de criação, integridade/tamanho/schema, download, remoção com confirmação, restauração com confirmação literal `RESTAURAR`, justificativa e aviso de ação destrutiva; botões de concessão/revogação da permissão de restauração.

## 3. Funcionalidades concluídas

### 3.1 Editor 2.0

- Camadas com identificador, nome editável, camada ativa, visibilidade, bloqueio, movimentação de ordem e exclusão (camada base mantida para compatibilidade legada); composição final de todas as camadas visíveis.
- Operações em camadas isoladas: cada traço/forma pertence à camada ativa e as camadas são renderizadas em buffers separados; ocultar uma camada afeta apenas sua contribuição visual.
- Formas geométricas com pré-visualização local, mesmos eventos de ponteiro para mouse/toque, cor/espessura, undo/redo e envio definitivo apenas ao soltar.
- Paleta personalizada: seletor de cor, adicionar/remover/reordenar favoritas, persistência por conta e restauração ao reabrir; convidados não persistem favoritas.
- Compatibilidade: desenhos antigos com lista de traços continuam funcionando; formatos mistos são validados e renderizados pelo Canvas 2D. Operações com cor personalizada usam hex; cores da paleta base continuam como índices `0–19` para preservar documentos antigos.

### 3.2 Replay

- Eventos estruturados por rodada (`begin`, `points`, `end`, `fill`, `shape`, `layer`, `clear`, `undo`, `redo`), com sequência, tempo relativo em ms e payload JSON; cada operação carrega cor, espessura, ferramenta/forma e camada necessárias à reconstrução determinística.
- Limites: 2.000 eventos, 1 MiB de payloads de evento, payload individual de 8 KiB, além dos limites já existentes do quadro; o quadro final continua limitado a 500 operações visuais/20 mil pontos/512 KiB.
- Persistência atômica no fechamento da rodada junto de `drawings`/resultados; abortamento explícito salva replay parcial com estado `interrupted`. Rodadas abertas abandonadas por queda são registradas como interrompidas na próxima inicialização, sem eventos recuperáveis de memória (ver limitações).
- Player com checkpoints internos, navegação reversível na timeline, pausa, reinício, velocidade, progresso, metadados de rodada/artista e aviso de replay interrompido.
- Compartilhamento apenas para replays `complete`: token opaco `secrets.token_urlsafe(18)`, URL `/replay/{token}`, payload público sem `id`, `round`, `game`, `author`, `shareKey`, sessão, chat ou dados administrativos; revogação invalida o link anterior e um novo compartilhamento gera outro token. Replays privados só são acessíveis ao autor autenticado.

### 3.3 Modo espectador

- Entrada em sala pública com partida em andamento via `POST /rooms/{code}/spectate`; salas privadas são recusadas, salas protegidas exigem senha, bloqueios de sala são respeitados e não é necessário ocupar vaga de jogador.
- Limite de 20 espectadores por sala; reentrada do mesmo espectador é idempotente; tentativa de entrada em sala cheia não remove nem fecha o espectador existente.
- Estado e permissões próprios no servidor (`Spectator`), separados de `Player`; comandos de desenho, palpite, chat e pronto retornam erro de autorização. Espectador não recebe `word` antes da revelação, não recebe respostas privadas nem eventos administrativos.
- Estado público inclui jogadores, pontuação, desenhista, tema, fase, espectadores e `finished`; quadro em tempo real e transições de rodada são recebidos pelo mesmo protocolo de quadro.
- Reconexão de espectador revalida sessão, bloqueio e visibilidade pública da sala no servidor; entrada na próxima partida usa a API normal de `join`, com validação de capacidade/estado/permissões e sem transformar o espectador em jogador ativo no meio da rodada. O botão só aparece quando a partida está encerrada; erro de sala cheia/indisponível é exibido.

### 3.4 Gamificação

- 14 conquistas seed em quatro categorias (Participação, Desenho, Acertos e Comunidade), com catálogo extensível por `metric` + `threshold`; nova conquista com métrica existente exige apenas novo registro no catálogo.
- Desbloqueio automático por eventos reais: partidas finalizadas, desenhos criados, acertos, publicações, comentários e amizades aceitas. Persistência em `user_achievements` com PK `(user, achievement)`, `INSERT OR IGNORE` e avaliação sob o escritor serial; avaliações concorrentes geram um único desbloqueio.
- Notificação em tempo real por evento social `achievement` e toast na interface; histórico exibido no perfil, página `/conquistas/` e endpoint público `/users/{login}/achievements`. O frontend não possui rota para conceder conquistas.
- Temporadas `weekly` (semana ISO UTC, segunda a domingo) e `monthly` (mês UTC) com histórico e estado `active`/`closed`; fechamento e criação ocorrem em transação no startup e em cada consulta de temporada, sem depender apenas de timers em memória. Jogos finalizados por `endedAt` geram `seasons` históricas mesmo se o servidor ficou desligado na virada.
- Pontuação sazonal derivada de `scores` de partidas `finished` e classificadas (`rankedCategory IS NOT NULL`), com participante não abandonado e conta ativa; jogos criados, cancelados/interrompidos, anulados e contas suspensas/desativadas não pontuam. Empates de pontos compartilham posição via `RANK() OVER (ORDER BY points DESC)` e são ordenados por vitórias, partidas e nick. Não há endpoint de escrita de pontuação sazonal.

### 3.5 Melhorias técnicas

- Reconexão automática em social, partida e espectador com detecção de fechamento, backoff exponencial com teto, jitter, indicador visual, novo snapshot/quadro/estado, revalidação de sessão/permissões/bloqueios e sem reenvio de ações já confirmadas.
- Cache estático com `ETag` forte, `Last-Modified`, `Cache-Control: public, max-age=0, must-revalidate` para URLs sem fingerprint e `public, max-age=31536000, immutable` para `?v=<hash>` válido; páginas HTML e respostas de API continuam `no-store` (ou cabeçalho explícito `no-store` nos downloads de backup).
- Backup administrativo com validação de nome, contenção no diretório de backups, listagem com integridade/schema, criação pelo mecanismo SQLite existente, download autorizado, remoção e auditoria.
- Restauração administrativa com permissão `canRestore` específica, confirmação literal `RESTAURAR`, justificativa, validação de integridade/`foreign_key_check`/checksums das migrações, exigência do administrador atual ativo no backup, criação de backup de segurança antes da troca, bloqueio de manutenção, fechamento de WebSockets/limpeza de partidas em memória, rollback automático em falha e auditoria na base restaurada.

## 4. Migração 006 e banco

`revival/migrations/006.sql` é aditiva e preserva dados existentes:

- `ALTER TABLE users ADD COLUMN canRestore INTEGER NOT NULL DEFAULT 0 CHECK(canRestore IN (0,1))`; moderadores já existentes recebem `1` (preservação da autoridade administrativa anterior); contas comuns e `SISTEMA` ficam com `0`.
- Novas tabelas STRICT: `user_palettes`, `replays`, `replay_events`, `achievements`, `user_achievements`, `seasons` (6 tabelas; total **38**, schema **6**).
- Índices: autor/data de replays, jogo de replays, eventos por replay/tempo, conquistas por usuário/data e temporada por tipo/início; índice único parcial `one_active_season(kind) WHERE state='active'`.
- Catálogo inicial de 14 conquistas na própria migração, com `CHECK` de métricas, limites de texto e `active`.
- `replays.round` único e referências a `game_rounds`, `games` e `principals`; `replay_events` com PK composta, sequência positiva, tempo não negativo, payload JSON válido e limite de 8 KiB; `replays.shareKey` único e nulo quando não compartilhado.
- Backup automático antes da migração pelo fluxo já existente; teste de upgrade de schema 5 para 6 preservando dados, concedendo `canRestore` ao moderador legado, mantendo `SISTEMA` sem permissão e validando FKs/checksums.

O banco principal do projeto não foi aberto para escrita nem migrado neste ciclo. Na próxima inicialização autorizada, as migrações pendentes serão aplicadas automaticamente com backup prévio; conferir schema/versão em `/diagnostico/`.

## 5. Rotas novas e alteradas

### Páginas HTML

| Rota | Conteúdo |
|---|---|
|`/conquistas/`|Catálogo de conquistas e progresso da conta.|
|`/temporadas/`|Rankings semanais/mensais, histórico, busca, paginação e posição do usuário.|
|`/replays/`|Meus replays, player em modal, compartilhar/revogar link e abrir página pública.|
|`/assistir/{code}`|Interface de espectador em tempo real.|
|`/replay/{token}`|Página pública dedicada de replay compartilhado.|

Páginas HTML existentes passaram a receber fingerprint `?v=<12 hex>` nos recursos `/static/`; a rota de estáticos aplica cache condicional.

### APIs novas

| Método e rota | Acesso | Regra |
|---|---|---|
|`GET /api/v1/palette`|Conta autenticada|Retorna favoritas da própria conta.|
|`PUT`/`PATCH /api/v1/palette`|Conta autenticada|Salva lista validada (até 24 hex únicos); não aceita configuração de terceiros.|
|`DELETE /api/v1/palette`|Conta autenticada|Limpa favoritas da própria conta.|
|`GET /api/v1/replays`|Conta autenticada|Lista paginada dos replays cujo autor é a conta.|
|`GET /api/v1/replays/{id}`|Conta autenticada|Somente autor; caso contrário 404.|
|`POST /api/v1/replays/{id}/share`|Conta autenticada|Somente autor e replay `complete`; gera/reaproveita token e retorna `shareUrl`.|
|`DELETE /api/v1/replays/{id}/share`|Conta autenticada|Revoga token e volta a privado.|
|`GET /api/v1/replays/public/{token}`|Sessão válida|Somente compartilhado; payload sem IDs internos/sessão/chat/admin.|
|`GET /api/v1/achievements`|Sessão|Catálogo ativo e desbloqueios da sessão atual.|
|`GET /api/v1/users/{login}/achievements`|Sessão|Conquistas públicas de conta ativa (exceto `SISTEMA`).|
|`GET /api/v1/seasons`|Sessão|Histórico paginado por tipo (`weekly`, `monthly`, `all`).|
|`GET /api/v1/seasons/current`|Sessão|Temporada ativa do tipo solicitado.|
|`GET /api/v1/seasons/current/ranking`|Sessão|Ranking da temporada ativa, paginação, busca e posição do usuário.|
|`GET /api/v1/seasons/{id}/ranking`|Sessão|Ranking de temporada histórica/ativa.|
|`POST /api/v1/rooms/{code}/spectate`|Sessão|Entrada como espectador em sala pública com partida; senha se protegida; bloqueios/limite.|
|`GET /api/v1/admin/backups`|Moderador com `canRestore`|Lista nome, tamanho, data, integridade e schema.|
|`POST /api/v1/admin/backups`|Moderador com `canRestore`|Cria backup SQLite consistente; auditoria `backup_create`.|
|`GET /api/v1/admin/backups/{name}`|Moderador com `canRestore`|Download autorizado por nome seguro; auditoria `backup_download`.|
|`DELETE /api/v1/admin/backups/{name}`|Moderador com `canRestore`|Remove backup; auditoria `backup_delete`.|
|`POST /api/v1/admin/restore`|Moderador com `canRestore`|Exige `backup`, `confirm="RESTAURAR"` e `reason`; valida, cria segurança, restaura/rollback; auditoria `restore_backup`.|
|`POST /api/v1/admin/users/{id}/restore-permission`|Moderador com `canRestore`|Concede/revoga `canRestore` de outro moderador com justificativa e auditoria; não altera a própria permissão.|

### Rotas e protocolos alterados

- `POST /api/v1/rooms/{code}/leave` aceita espectador, removendo apenas seu registro de espectador.
- `GET /api/v1/rooms/{code}` e listagens incluem `spectating`, `live` e contagem de espectadores; privacidade de salas privadas preservada.
- `GET /api/v1/games/{id}/drawings` inclui o id do replay da rodada quando pertencente ao próprio artista/conta.
- `POST /api/v1/admin/users/{id}/promote` cria moderador com `canRestore=0`; `demote` zera `canRestore`; `GET /api/v1/admin/users` e `/me` expõem a permissão.
- WebSocket de partida aceita comandos `shape` e `layer` no toolkit completo; `begin`/`fill`/`shape` aceitam `layer`; cores hex são aceitas nos comandos estendidos; o formato legado de traço continua aceito para as mesmas entradas antigas.
- Fechamento/reabertura de conexão de partida/espectador revalida bloqueios (`room_blocks`) e, para espectador, `visibility='public'` e sala não arquivada.
- Cabeçalhos de cache dos estáticos mudaram; APIs e páginas dinâmicas continuam com `Cache-Control: no-store`.

## 6. Testes executados e resultados

### 6.1 Suíte automatizada

- **93 testes `unittest` executados com `-W error`: 93 aprovados, 0 falhas, 0 erros**, em **283,567 s**.
- Arquivos novos desta versão:
  - `tests/test_stage08_editor_replay.py`: persistência/isolamento da paleta; validação mista de formas/camadas/cores; registro de eventos de replay; reconstrução determinística comparada ao quadro persistido; listagem/privacidade; compartilhamento/revogação/troca de token; persistência após reinício; replay interrompido parcial e bloqueio de compartilhamento.
  - `tests/test_stage08_spectator.py`: entrada em sala pública cheia, privada recusada, ausência de partida recusada, ausência de palavra secreta, bloqueio de comandos no servidor, limite de 20, bloqueio de reconexão direta, participação após término, sala cheia e não promoção automática no meio da rodada, disparo real de conquistas no fechamento da partida.
  - `tests/test_stage08_gamification.py`: desbloqueio por eventos reais, notificação WebSocket, perfil, catálogo, idempotência e concorrência, persistência de temporadas, ranking semanal/mensal, empates, filtro, exclusões, fechamento/histórico, consistência de relógio/restart e ausência de rota de escrita.
  - `tests/test_stage08_admin_cache.py`: ETag/304/Last-Modified/fingerprint/MIME/`no-store`; CRUD de backups; permissão específica e delegação; auditoria; restauração válida; confirmação/traversal/corrupção/schema; rollback após falha simulada; backup concorrente; upgrade v5→v6 preservando dados.
- Regressão 0.7: testes anteriores de conta, salas, motor, ranking, recuperação, segurança, concorrência, fuzz, resiliência, SMTP, social, moderação, promoção/remoção e mensagens do `SISTEMA` continuam aprovados.

### 6.2 Navegadores reais

- `validacao/versao_0_8.py` **aprovado em Chrome e Microsoft Edge** (banco/caixa/porta temporários): backup UI (criar, validar diálogo de restauração, remover), cadastro/login, paleta favorita com persistência/reordenação, camadas (criar/renomear/bloquear/desbloquear/ocultar/excluir), formas com cor personalizada, isolamento visual, undo/redo, salvar/reabrir desenho, partida real com forma do artista, entrada e visualização de espectador sem palavra secreta nem controles de jogador, reconexão automática de jogador/social e espectador, player de replay (autoplay/pausa/reinício/velocidade/timeline/progresso), link público e revogação, página de conquistas, perfil com conquistas e página de temporadas.
- `validacao/funcional.py` (regressão 0.7.0) aprovado em Chrome, cobrindo cadastro/login, prática livre/balde/undo/redo, exportação PNG/JPEG, salvar/reabrir/publicar, partida em dois navegadores com desenho/balde/reconexão/chat/pontos, salas privadas/permissões, moderação, recuperação oculta sem e-mail e sincronização entre abas.
- `validacao/compatibilidade.py` aprovado em Chrome e Edge, incluindo teclado, modais, validação, XSS, falha do ranking, privacidade e modo `GARTIC_EMAIL=YES`.
- `validacao/social_0_7.py` aprovado em Chrome, cobrindo setup, social, DMs, galeria, admin, privacidade/legal e mensagens do `SISTEMA` pós-decisão.
- Observação de manutenção do teste legado: duas expressões IIFE de `validacao/funcional.py` foram convertidas para funções equivalentes aceitas pelo Playwright sem `eval` no contexto da CSP estrita; nenhuma asserção foi removida.

## 7. Problemas encontrados e correções

| Problema | Correção e evidência |
|---|---|
|Renderização de camadas tratava o resultado de `buildDocument` como objeto em vez de lista.|Corrigido em `paint.js`; painel de camadas e canvas passaram a renderizar; browser Chrome/Edge.|
|MIME de `.js`/`.css` no Windows podia sair como `text/plain`/inválido na nova rota estática.|Mapa explícito de MIME e charset UTF-8 em `static_cache.py`; scripts/CSS carregam nos navegadores e teste de cache.|
|Novo painel acima do canvas deslocava o canvas para fora da área clicável em viewport 1280×720, quebrando a regressão de clique do balde.|Ferramentas de paleta personalizada e camadas foram posicionadas abaixo do canvas, preservando o tamanho do quadro e a usabilidade; `funcional.py` aprovado.|
|Falha de entrada em sala cheia removia/fechava o registro de espectador antes de validar a vaga.|`rooms.join` só remove/fecha o espectador depois de `admit` bem-sucedido; teste de espectador e browser.|
|Reconexão direta de espectador poderia ignorar bloqueio de sala ou mudança para privada.|Validação de `room_blocks` e de `rooms.visibility/archivedAt` no WebSocket antes do attach; teste de bloqueio na reconexão.|
|Replay interrompido poderia ser compartilhado, expondo metadados de rodada não concluída.|Compartilhamento exige `state='complete'` (HTTP 409); UI informa que replay interrompido não é compartilhável; teste dedicado.|
|Cliente de partida tratava fechamento normal/eco de handshake como terminal e não reconectava em simulação de perda.|Somente `1008` encerra imediatamente; demais códigos seguem backoff e o servidor revalida assento/sessão. Reconexão de jogador/social/espectador exercitada no browser.|
|Perfil usava `<article>` dentro de `<article>` para conquistas, quebrando seletor estrito da regressão.|Conquistas do perfil passaram a usar `div.achievement`; `funcional.py` aprovado.|
|Separador da fase no jogo foi alterado para `•`, incompatível com a regressão que divide por `·`.|Restaurado `' · '` no cliente e alinhado o novo teste de browser.|
|Toast de conquista continha o título “Primeiro desenho publicado”, colidindo com o localizador estrito “Publicado” da regressão.|Notificação usa descrição da conquista; página/perfil continuam exibindo título, descrição e data.|
|Dois predicados legados usavam IIFE avaliada como string e eram bloqueados por CSP sem `unsafe-eval`.|Predicados convertidos para arrow functions equivalentes no script de validação, mantendo a CSP estrita da aplicação.|
|Restauração administrativa podia falhar após cópia parcial.|Backup de segurança é criado antes; falha simulada restaura o backup de segurança e preserva dados/serviço; teste com `restore_from` defeituoso.|
|Status de temporada vazia no Edge podia ser lido antes do carregamento assíncrono.|Placeholder de carregamento no `<select>`/ranking e espera explícita no teste; Edge aprovado.|

## 8. Limitações restantes

- **Sem deploy/publicação:** o servidor principal não foi reiniciado por este ciclo; a migração 006 (e eventuais pendências anteriores) só será aplicada na próxima inicialização autorizada, com backup automático. Conferir `/diagnostico/` e o backup gerado antes de liberar acesso.
- **Replay e queda abrupta:** rodadas concluídas ou abortadas explicitamente persistem eventos e quadro de forma transacional. Se o processo for morto abruptamente no meio de uma rodada, os eventos ainda em memória não são gravados; na próxima inicialização a rodada é reconciliada como interrompida com metadados vazios (0 eventos) e o replay não pode ser compartilhado. Não há persistência incremental por evento.
- **Backup/restauração:** o backup cobre o SQLite (contas, desenhos, replays, conquistas, temporadas, auditoria etc.); não inclui `.env`, caixa local de recuperação de senha, diretório de backups, `Web archive/` nem arquivos externos ao banco. A restauração exige backup com schema/checksums atuais e o administrador atual ativo com `canRestore` presente no backup; sessões passam a ser as do backup (pode ser necessário novo login). Uma tentativa de restauração fecha conexões e limpa partidas em memória; em falha com rollback os dados são preservados, mas partidas em andamento são interrompidas.
- **Cache:** o fingerprint é aplicado aos recursos referenciados diretamente nos HTMLs (com `?v=`); importações relativas entre módulos JS usam `ETag` e `max-age=0, must-revalidate`, sem hash imutável individual. Alterações em arquivos estáticos passam a valer após reinício (recarga do mapa de ativos/versões).
- **Espectador:** limite fixo de 20 por sala; a interface de espectador não exibe chat (eventos de chat são ignorados no cliente de espectador, permanecendo apenas no servidor para jogadores); salas privadas não têm modo espectador; salas públicas protegidas exigem senha.
- **Temporadas:** rankings são derivados de `games.endedAt` e `scores`; não há snapshot congelado de pontuação em tabela separada, portanto a integridade histórica depende da preservação dessas tabelas. Fronteiras são UTC (semana ISO e mês calendário); empates compartilham posição por pontos e são ordenados por vitórias/partidas/nick.
- **Conquistas:** backfill no startup não gera notificações para conquistas retrospectivas; apenas desbloqueios por eventos novos notificam. Novas conquistas que usem as seis métricas atuais podem ser adicionadas só com dados no catálogo; métricas inéditas exigem implementação no backend.
- **Compatibilidade de navegador:** Chrome e Edge foram exercitados em desktop. Firefox, Safari, toque físico, zoom 200% e leitor de tela não foram executados neste ciclo. A compatibilidade do editor com browsers antigos não é prometida.
- **Formato de desenho:** desenhos antigos (lista de traços) permanecem válidos; desenhos novos com camadas/formas/cores hex usam operações objeto que exigem o cliente 0.8.0 para edição completa. A exportação PNG/JPEG continua sendo a forma portátil de visualização.
- **Sem novas dependências:** permanecem apenas `aiohttp`, `argon2-cffi` e `Pillow` em `requirements.txt`.

## 9. Instruções de atualização e operação

1. **Antes de atualizar:** pare o servidor, faça backup do banco e preserve `data/` (ou diretório configurado) e `backups/`. Não é necessário alterar `requirements.txt` nesta versão.
2. **Atualizar o código** e iniciar com `python -m revival` (ou atalhos `run.bat`/`run.sh`/`run.command`). A migração `006.sql` roda com backup automático antes; verifique `/diagnostico/` (versão `0.8.0`, schema `6`).
3. **Administração:** o administrador criado pelo setup e moderadores existentes migrados recebem `canRestore=1`; novos moderadores promovidos pelo painel começam com `canRestore=0`. Use `/admin/` → “Permitir restauração” (ou `POST /api/v1/admin/users/{id}/restore-permission`) para conceder a outro moderador ativo. A própria permissão não pode ser alterada pelo próprio usuário.
4. **Backup manual:** `/admin/` → “Backups e restauração” → “Criar backup manual”. A CLI continua disponível:
   ```powershell
   .\.venv\Scripts\python -m revival backup
   .\.venv\Scripts\python -m revival restore <arquivo-backup> <arquivo-destino>
   ```
   O download administrativo exige `canRestore` e é auditado.
5. **Restauração pelo painel:** use um backup da mesma instalação que contenha o administrador atual ativo com `canRestore`; digite exatamente `RESTAURAR`, informe justificativa e confirme. O sistema cria automaticamente um backup de segurança do estado atual; em caso de falha, tenta restaurar esse backup de segurança. Após a restauração, recarregue a página; se a sessão não existir no backup, faça login novamente.
6. **Testes locais:** sempre usar banco temporário (`REVIVAL_DB`, `REVIVAL_MAILBOX` ou `Settings(...)` nos testes). Comandos:
   ```powershell
   .\.venv\Scripts\python -W error -m unittest discover -s tests -p "test_*.py"
   python validacao/versao_0_8.py
   python validacao/funcional.py
   python validacao/compatibilidade.py
   ```
   Para Edge no teste 0.8, definir `REVIVAL_BROWSER=msedge`.
7. **Rollback:** para voltar o código à 0.7.0, pare o servidor e restaure o backup automático criado antes da 006 (ou um backup consistente anterior). As tabelas/coluna aditivas da 006 não são removidas automaticamente por não haver migração reversa destrutiva.

## 10. Integridade de banco e arquivos históricos

- **Banco principal:** não foi aberto para escrita, migrado, limpo ou populado por este ciclo; todos os testes e validações usaram arquivos temporários. O estado pendente será reconciliado apenas na próxima inicialização autorizada.
- **`Web archive/`:** não foi modificado nem apagado; nenhum teste escreve nessa pasta.
- **Repositório:** as alterações 0.8.0 permanecem locais/não commitadas; não houve `git commit`, `git push`, deploy ou divulgação pública.
