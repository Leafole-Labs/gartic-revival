# SQLite • modelo lógico e físico (atualizado para a versão 0.8.1 / schema 9)

**Estado atual (0.8.1):** schema **9**, **39 tabelas**, 809 termos (808 ativos) e 14 conquistas seed. As migrações 003 (Minecraft), 004 (amigos, bloqueios, curtidas, DMs, privacidade, auditoria e evidências), 005 (conta reservada SISTEMA), 006 (paleta, replays/eventos, conquistas, temporadas e `users.canRestore`), **007** (metadados/contexto e imutabilidade de `report_evidence`), **008** (lixeira de desenhos) e **009** (exportação de dados pessoais) preservam os dados existentes e são aplicadas com backup automático antes da atualização.

## Migração 009 (exportação de dados pessoais)

|Coluna/objeto|Definição resumida|
|---|---|
|`data_exports`|`id PK`, `user → users`, `status` (`queued|processing|ready|failed|expired`), `progress` 0–100, `stage` (`queued|preparing|collecting|rendering|packaging|verifying|ready|failed|expired` ou `NULL`), `requestedAt`, `startedAt?`, `finishedAt?`, `expiresAt?`, `sizeBytes? ≥0`, `errorCode?` (≤60, sem conteúdo pessoal).|
|`one_active_data_export`|Índice único parcial em `user` para `status IN ('queued','processing')`; impede duas exportações concorrentes da mesma conta.|
|`ix_data_exports_user_requested`|Índice para listar o histórico recente por usuário/data decrescente.|
|Retenção|O ZIP pronto expira em 24 horas; a limpeza remove o arquivo e marca `expired`, preservando apenas metadados mínimos da solicitação (sem conteúdo pessoal do ZIP). O ZIP fica em `data/exports/u{user}/e{id}.zip`, fora dos estáticos e com acesso apenas pelo proprietário autenticado.|

## Migração 008 (lixeira de desenhos)

- `drawings.purgedAt INTEGER`: marca exclusão definitiva; o conteúdo (`operations`) é esvaziado (`[]`) e `preview` fica nulo quando a linha precisa permanecer por referência de publicação. Sem publicação associada, a linha é removida fisicamente na exclusão definitiva.
- `drawings.trashPostState TEXT CHECK(...)`: guarda o estado da publicação no instante em que o desenho foi movido para a lixeira (`visible`, `withdrawn`, `hidden` ou `NULL` sem publicação); permite restaurar a publicação visível sem sobrescrever publicações já retiradas/ocultas.
- `ix_drawings_trash_author` (parcial): índice para listar a lixeira do autor (`removedAt IS NOT NULL AND purgedAt IS NULL`).
- Backfill de linhas já existentes com `removedAt` preenchido: `trashPostState` recebe o estado atual da publicação associada, quando houver; nenhum conteúdo é recriado.

## Migração 007 (0.8.1)

`report_evidence` foi reconstruída preservando `id,caseId,kind,reference,snapshot,createdAt` das linhas existentes e passou a ter:

|Coluna/objeto|Definição resumida|
|---|---|
|`kind`|`directMessage`, `comment`, `post`, `roomMessage`, `user` ou `room` (CHECK ampliado).|
|`author INTEGER REFERENCES principals`|Identificador do autor original do conteúdo; `NULL` em evidências legadas sem fonte.|
|`originalCreatedAt INTEGER`|Data/hora original de publicação quando disponível; `NULL` em legado.|
|`context TEXT CHECK(context IS NULL OR json_valid(context))`|Snapshot JSON opcional de até 2 mensagens anteriores e 2 posteriores da conversa (DM/sala) no instante da denúncia, separado do snapshot do conteúdo denunciado.|
|`ix_report_evidence_case`|Índice por `caseId` recriado.|
|`report_evidence_immutable_update` / `report_evidence_immutable_delete`|Triggers `BEFORE UPDATE`/`BEFORE DELETE` que abortam alteração ou remoção da cópia preservada.|

Snapshots novos usam `{"version":2, "subjectType", "subjectId", "author", "publishedAt", "capturedAt", ...}` mantendo `body`, `title`, `nick`, `name` no nível superior conforme o tipo (compatível com leitores anteriores que usam `content.body`). Nenhum backfill fictício é criado para denúncias antigas; linhas v1 permanecem legíveis. Reversão: restaurar backup consistente anterior à 007; não há migração reversa destrutiva automática.

## Migração 006 (0.8.0)

|Objeto|Definição resumida|
|---|---|
|`users.canRestore`|`INTEGER NOT NULL DEFAULT 0 CHECK(canRestore IN (0,1))`; moderadores existentes recebem `1`, contas comuns e `SISTEMA` ficam `0`. Controla backup/restauração administrativa junto de `role='moderator'` e status ativo.|
|`user_palettes`|`user PK → users`, `colors TEXT NOT NULL CHECK(json_valid(colors))` (array JSON de até 24 cores hex, validado no serviço), `updatedAt`. Uma paleta por conta.|
|`replays`|`id PK`, `round UNIQUE → game_rounds`, `game → games`, `author → principals`, `shareKey? UNIQUE CHECK(nulo ou ≥24)`, `visibility` (`private|shared`), `state` (`complete|interrupted`), `durationMs ≥0`, `eventCount ≥0`, `createdAt`, `updatedAt`. Índices por autor/data e jogo.|
|`replay_events`|PK `(replay → replays, seq ≥1)`, `atMs ≥0`, `kind` não vazio até 40, `payload TEXT CHECK(json_valid) CHECK(length ≤8192)`. Índice por replay/tempo/seq. Eventos são operações de desenho estruturadas, sem chat/palpite/sessão.|
|`achievements`|`id PK`, `code UNIQUE` (≤60), `category`, `title` (≤80), `description` (≤240), `metric` em `games_finished/drawings_created/correct_guesses/published_drawings/comments_created/friends_accepted`, `threshold ≥1`, `sortOrder`, `active` 0/1. Seed de 14 conquistas.|
|`user_achievements`|PK `(user → users, achievement → achievements)`, `unlockedAt`; índice por usuário/data. PK impede desbloqueio duplicado; inserção via `INSERT OR IGNORE`.|
|`seasons`|`id PK`, `kind` (`weekly|monthly`), `key UNIQUE`, `startsAt`, `endsAt > startsAt`, `state` (`active|closed`), `closedAt` (não nulo apenas se fechada), `createdAt`; índice único parcial `one_active_season(kind) WHERE state='active'` e índice por tipo/início. A pontuação sazonal é derivada de `scores`/`games` finalizados no intervalo, sem tabela de pontuação duplicada.|
|`data_exports`|Fila e histórico mínimo das exportações de dados pessoais (migração 009): usuário, estado, progresso/etapa, datas de solicitação/início/fim/expiração, tamanho e código de erro seguro; nunca armazena conteúdo do ZIP, senhas ou caminhos internos.|

A 006 também cria índices de replay e o histórico de temporadas; triggers não são usados, a integridade transacional fica no serviço/escritor serial. O replay é gravado na mesma transação do fechamento da rodada; o abortamento grava estado `interrupted`; rodadas abertas reconciliadas na inicialização recebem replay interrompido sem eventos recuperáveis. A restauração administrativa valida `schema_migrations`/checksums, `PRAGMA integrity_check`, `PRAGMA foreign_key_check` e o administrador atual antes de trocar o banco em uso com backup de segurança.

## Atualização da Etapa 5

A migração [002.sql](revival/migrations/002.sql) acrescenta 520 termos independentes dos níveis 2 e 3 e um índice de participação para conferir denúncias de mensagens. Usa a chave do tema e preserva conflitos já existentes. Mantém as 26 tabelas e o checksum da migração 001. Uma base nova recebe 10 termos por tema e nível. O teste de atualização confere os registros anteriores, o backup v1, as 78 combinações de tema e dificuldade e as chaves estrangeiras. Um reinício libera nicks de convidados e interrompe somente jogos abertos. O serviço grava os desenhos livres como versões independentes. Ver [operação](FUNCIONALIDADES.md).

R integral. Especificação declarativa para futura migração 001. Não há script executável. O acervo não fornece schema ou dados de servidor.

## Notação normativa

Todas as tabelas são STRICT. Salvo PK explícita, incluir id INTEGER PRIMARY KEY. I significa INTEGER, T TEXT, B BLOB. Tudo NOT NULL, exceto sufixo ?. Campo com seta é INTEGER REFERENCES tabela(id), salvo indicação. PK composta substitui id. U indica UNIQUE. Datas com final At e campos until, deadline são I em milissegundos UTC. Valores de enumeração entre parênteses exigem CHECK. Booleano é I restringido a 0 ou 1. Intervalos são inclusivos. Sem defaults implícitos, criação fornece todos os obrigatórios. Digest B de 32 bytes, hash de senha T no formato Argon2id. IDs expostos de salas são aleatórios. Chaves normalizadas são produzidas antes da gravação, sem depender do NOCASE para Unicode.

FK com ON UPDATE e DELETE RESTRICT por padrão. Remoção lógica de contas, salas, catálogo e conteúdo referenciado. Expurgo físico de tokens, sessões expiradas e recibos independentes. Texto obrigatório não vazio após trim, exceto corpo apagado com marcador de remoção. Validar limites simples também via CHECK. Objetos serializados T exigem JSON válido, versão e validação estrutural no serviço. B de operações é JSON UTF-8 validado, até 524288 bytes. Sem nomes dinâmicos de tabela fornecidos pelo usuário.

```mermaid
erDiagram
    principals ||--o| users : identifica
    principals ||--o{ user_sessions : autentica
    principals ||--o{ room_members : ocupa
    rooms ||--o{ room_members : admite
    rooms ||--o{ room_categories : oferece
    categories ||--o{ room_categories : associa
    categories ||--o{ words : agrupa
    rooms ||--o{ games : recebe
    games ||--|{ game_players : registra
    games ||--o{ game_rounds : organiza
    game_rounds ||--o{ guesses : recebe
    game_rounds ||--o{ scores : credita
    game_rounds o|--o| drawings : origina
    drawings ||--o| mural_posts : publica
    mural_posts ||--o{ comments : recebe
```

## Catálogo de tabelas

### Identidade e portal

|Tabela|Colunas adicionais e restrições|
|---|---|
|schema_migrations|version I PK positiva, checksum B digest, appliedAt|
|principals|kind T (anon,guest,user), nick T?, nickKey T? U, createdAt, retiredAt?. Nick e chave juntos. Ativos guest/user exigem nick de 3–18. Anônimo sem nick. Liberar nick de G ao aposentar, guardar cópia no elenco|
|users|id PK → principals, name T 1–40, email T até 50, emailKey T U, passwordHash T, role T (user,moderator), status T (pending,active,suspended,disabled), acceptedAt, policyVersion T, verifiedAt?, until?, avatar B? PNG até 512 KiB, revision I ≥1. Suspensão exige until. Active exige verifiedAt|
|user_sessions|principal → principals, digest B U, csrfDigest B, createdAt, lastSeenAt, expiresAt, revokedAt?. expiresAt > createdAt. CSRF em cookie separado legível pela página, validar valor enviado contra digest|
|account_tokens|user → users, purpose T (verify,reset), digest B U, createdAt, expiresAt, consumedAt?. expiresAt > createdAt|
|request_receipts|principal → principals, operation T, requestKey T, fingerprint B, result T JSON sem segredo, expiresAt, PK(principal,operation,requestKey). Impressão por HMAC com chave local protegida|
|friendships|lowUser → users, highUser → users, requester → users, state T (pending,accepted), createdAt, updatedAt, U(lowUser,highUser), lowUser < highUser, requester em ambos. Recusa ou desfazer remove a linha|
|notes|owner → users, author → users, parent → notes?, body T 1–500, createdAt, removedAt?. Resposta no mesmo perfil, um nível|
|news|author → users, title T 1–100, body T 1–10000, publishedAt?, removedAt?, revision I ≥1. Sem publicação é rascunho|

### Catálogo, salas e autorização

|Tabela|Colunas adicionais e restrições|
|---|---|
|categories|name T 1–60, nameKey T U, active booleano|
|words|category → categories, term T 1–60, answerKey T 1–60, difficulty I 1–3, active booleano, U(category,answerKey). Termo histórico não é sobrescrito|
|rooms|publicKey T U, owner → users?, name T 3–40, nameKey T, kind T (standard,created), visibility T (public,private), passwordHash T?, capacity I 2–12, target I 50–500, drawSec I 30–180, intervalSec I 5–30, difficulty I 0–3 com 0 todas, toolkit T (basic,full), revision I ≥1, createdAt, archivedAt?. Private exige hash. Standard exige owner nulo, public e sem hash. Created exige owner|
|room_categories|room → rooms, category → categories, PK(room,category). Serviço exige 1 em padrão ou 1–5 em criada, na mesma transação da configuração|
|room_members|room → rooms, principal → principals, joinedAt, leftAt?, reason T? (leave,timeout,kick,restart,closed), U(id,room,principal). Saída e motivo simultâneos, leftAt ≥ joinedAt. Uma linha por admissão confirmada|
|room_blocks|room → rooms, principal → principals, actor → users, reason T 1–500, createdAt, until, PK(room,principal), until > createdAt. Renovar por atualização|

### Partidas e resultados

|Tabela|Colunas adicionais e restrições|
|---|---|
|games|room → rooms, config T JSON congelado sem senha, rankedCategory → categories?, state T (running,finished,interrupted,void), startedAt, endedAt?, winner → principals?, U(id,room). Só running sem endedAt. Winner apenas finished ou void. FK(id,winner) para game_players(game,principal), diferida. rankedCategory só na partida elegível|
|game_players|game → games, principal → principals, room → rooms, member → room_members, position I 1–12, nickSnapshot T, abandonedAt?, PK(game,principal), U(game,position), FK(game,room) para games(id,room), FK(member,room,principal) para room_members(id,room,principal)|
|game_rounds|game → games, ordinal I 1–60, cycle I 1–5, artist → principals, word → words, termSnapshot T, answerKey T, startedAt, deadline, endedAt?, state T (open,closed,cancelled), reason T? (all,time,departure,abort), U(game,ordinal), U(id,game), FK(game,artist) para game_players. deadline > startedAt. Só open sem fim e motivo|
|guesses|round → game_rounds, game → games, principal → principals, commandKey T, body T 1–60, receivedAt, elapsedMs I ≥0, correct booleano, U(round,principal,commandKey), U(id,round). FK(round,game) para game_rounds(id,game) e FK(game,principal) para game_players|
|scores|round → game_rounds, game → games, principal → principals, guess → guesses, kind T (guess,artist), points I, PK(guess,kind). FK(guess,round) para guesses(id,round), FK(round,game) para game_rounds(id,game), FK(game,principal) para game_players. Guess vale 10–20 e artist exatamente 5|
|messages|room → rooms, game → games?, member → room_members, principal → principals, commandKey T, body T 1–240, createdAt, removedAt?, U(member,commandKey). FK(member,room,principal) para room_members e FK(game,room) para games. Game nulo em espera|

Cada acerto gera exatamente dois créditos na mesma transação. Serviço confere que o palpite é correto, autor diferente do artista, destinatários correspondentes, tempo aceito e rodada aberta. Só o serviço de fechamento insere scores. Game e room repetidos nas chaves compostas garantem consistência de pertencimento. Não armazenar totais mutáveis em users.

**Ranking derivado**, sem tabela rankings. Filtrar games finished com rankedCategory, intervalo de endedAt semiaberto e participantes usuários sem abandono. Somar créditos por jogo e principal antes de juntar ao elenco. Contar uma vitória por jogo cujo winner seja o principal. Incluir jogadores sem crédito com zero. Agregar por usuário ativo, filtrar categoria se solicitada. Void exclui o jogo sem apagar fatos. Perfis usam o mesmo agregado geral. Não juntar vitórias diretamente às linhas de créditos.

### Arte, comunidade e atendimento

|Tabela|Colunas adicionais e restrições|
|---|---|
|drawings|author → principals, round → game_rounds? U, operations B, preview B? PNG até 512 KiB, revision I ≥1, createdAt, updatedAt, removedAt?. Round nulo para prática de U, obrigatório e imutável para obra do artista da rodada|
|mural_posts|drawing → drawings U, title T 1–100, titleKey T, state T (visible,withdrawn,hidden), publishedAt, updatedAt. Autor e mural derivados de drawings. Republicar atualiza a mesma linha, exceto se moderada|
|comments|post → mural_posts, author → users, body T 1–500, createdAt, removedAt?|
|cases|publicKey T U, kind T (report,suggest,dispute,contact), author → users?, body T 1–2000, state T (open,assigned,resolved,rejected), assignee → users?, createdAt, closedAt?, contactName T? até 80, contactEmail T? até 254, category → categories?, proposedTerm T? até 60, word → words?, targetUser → users?, room → rooms?, post → mural_posts?, comment → comments?, note → notes?, message → messages?, game → games?|
|case_actions|caseId → cases, actor → users, action T (claim,reject,reply,hide,suspend,disable,archive,void,addWord,disableWord,resolve), reason T 1–2000, createdAt, until?, delivery T? (pending,local,failed). Histórico somente de acréscimo|

CHECK por variante em cases exige somente as colunas de contexto da variante. Contact requer nome e e-mail e aceita autor nulo. Demais exigem autor. Report exige exatamente um dos sete alvos targetUser até game. Suggest exige category e proposedTerm. Dispute exige word, derivando tema e termo dele. Somente casos finais têm closedAt. Apenas open não tem assignee. Ação e efeito persistem juntos, com validação do alvo e ator. Para anular partida, usar denúncia de jogo. Resposta de contato entregue após commit, repetir entrega por ID sem duplicar decisão.

## Índices da migração 001

PK e U já criam caminhos únicos. Acrescentar os seguintes índices, com nome estável derivado de tabela e campos. Cobrir cada FK restante por índice das colunas na ordem declarada quando ainda não for prefixo de outro índice.

- Únicos parciais em room_members(principal) sem leftAt, games(room) em running, game_rounds(game) em open, guesses(round,principal) quando correct=1 e account_tokens(user,purpose) sem consumedAt. Invalidar tokens anteriores antes de emitir.
- user_sessions(principal,revokedAt,expiresAt), user_sessions(expiresAt), account_tokens(expiresAt), request_receipts(expiresAt), friendships(highUser,state), notes(owner,createdAt,id), news(publishedAt,id).
- rooms(kind,visibility,nameKey,id) sem archivedAt, room_categories(category,room), room_members(room,leftAt), words(category,active,difficulty,id), room_blocks(until).
- games(state,endedAt,id), games(rankedCategory,state,endedAt), game_players(principal,game), guesses(round,receivedAt), scores(game,principal), messages(room,createdAt,id).
- drawings(author,updatedAt,id), mural_posts(state,publishedAt,id), comments(post,createdAt,id), cases(state,createdAt,id), cases(author,createdAt), case_actions(caseId,createdAt). Busca por trecho pode varrer registros visíveis. Medir antes de adotar índice de texto.

## Durabilidade, migração e retenção

1. Arquivo local, WAL persistente, synchronous FULL, foreign_keys ON e busy_timeout 3000 ms em cada conexão. Escritor único, BEGIN IMMEDIATE para operações compostas. Leitores curtos. Retentar somente indisponibilidade transitória com orçamento total de 5 s incluindo espera. Checkpoint passivo periódico. Sem arquivo em compartilhamento de rede.
2. Migrações ordenadas, checksum SHA-256 e transação por versão sob trava exclusiva de aplicação. Aplicar 001 em banco vazio, criar tabelas e índices, semear temas e catálogo original validado, depois salas padrão. Não criar usuários fictícios. Registrar versão após foreign_key_check e validações. Recusar versão futura, alteração de checksum ou catálogo insuficiente. Atualização com mudança estrutural usa cópia para tabela nova e comparação de contagens.
3. Backup consistente pela API de backup SQLite antes de atualizar. Verificar integrity_check e restauração em arquivo separado. Em falha reverter transação e não iniciar serviço. Reversão de versão por restauração validada com processo parado. Não copiar apenas o arquivo principal em uso.
4. **Memória** guarda sockets, reservas, prontidão, gerações, limites, temporizadores, ordem de eventos, respostas e traços do turno aberto, placar provisório e cache de leitura. **SQLite** guarda admissões confirmadas, início de jogo e rodada antes da divulgação, conversas antes do envio, abandonos e lote final atômico antes do resultado. Repetir fechamento já confirmado lê resultado existente. Reinício marca membros abertos como saídos, cancela rodadas abertas e interrompe jogos running numa transação.
5. Expurgar diariamente recibos e tokens vencidos, sessões expiradas e conversas com mais de 30 dias sem caso associado. Preservar mensagens referenciadas sob acesso restrito. Manter palpites corretos e créditos para auditoria, remover erros após 30 dias. Conteúdo retirado não fica público. Política de retenção de casos e contas desativadas requer revisão antes de exposição pública.

## Atualização 0.7 — schema 4 (migração 004; base do schema 5)

Na migração 004 o schema passou a ter **32 tabelas** e histórico de migrações 1–4; a 005 posterior mantém 32 tabelas e leva o histórico a 1–5 (ver adendo 005). A `004.sql` é incremental, roda sob a transação e o backup automático do migrador, preserva os dados existentes e altera somente o necessário:

| Tabela | Definição atual (STRICT) |
|---|---|
| `friendships` | Reconstruída para aceitar `state IN ('pending','accepted','declined')`, mantendo `id`, `lowUser`, `highUser`, `requester`, `createdAt`, `updatedAt`, `U(lowUser,highUser)`, `CHECK(lowUser<highUser AND requester IN (lowUser,highUser))` e os índices `ix_friendships_highUser_state`/`ix_friendships_requester`; linhas existentes copiadas antes de substituir a tabela |
| `blocks` | `blocker INTEGER REFERENCES users`, `blocked INTEGER REFERENCES users`, `createdAt`, `PK(blocker,blocked)`, `CHECK(blocker!=blocked)`, índice reverso `(blocked,blocker)` |
| `post_likes` | `post INTEGER REFERENCES mural_posts`, `user INTEGER REFERENCES users`, `createdAt`, `PK(post,user)` (impede curtida duplicada), índices por usuário/post/data |
| `direct_messages` | `id PK`, `sender/recipient REFERENCES users`, `body` 1–1000 com `trim` não vazio, `createdAt`, `readAt?`, `CHECK(sender!=recipient)`, índices por par direto/reverso e não lidas |
| `user_privacy` | `user PK REFERENCES users`, `showOnline`, `showRoom`, `showActivity`, `showPosts` (0/1), `friendRequests IN ('everyone','friendsOfFriends','nobody')`, `directMessages IN ('everyone','friends','nobody')`, `updatedAt`; linha criada para cada usuário existente no backfill e para novos cadastros/setup |
| `admin_audit` | `id PK`, `admin REFERENCES users`, `action` (≤60), `targetType` (≤30), `targetId?`, `reason` 1–2000, `metadata TEXT JSON` (padrão `{}`), `createdAt`; índices por data/id, administrador e alvo |
| `report_evidence` | `id PK`, `caseId REFERENCES cases`, `kind IN ('directMessage','comment','post','roomMessage','user')`, `reference?`, `snapshot TEXT JSON`, `createdAt`; índice por caso |

**Preservação e unicidade:** `friendships` mantém a restrição de par ordenado (`lowUser<highUser`) e requester participante; os estados `pending/accepted/declined` impedem estados inconsistentes. Amizades duplicadas são bloqueadas pela PK/UNIQUE do par; `post_likes` pela PK(post,user); DMs validam remetente/destinatário diferentes e corpo; `blocks` impede auto-bloqueio. Exclusão de conta não é feita pelas rotas; por isso as novas FKs não usam cascata e não há perda silenciosa de evidência/auditoria. Evidências de denúncia permanecem no SQLite até remoção manual do operador, mesmo após resolução do caso.

**Privacidade padrão do backfill e de novos usuários:** `showOnline=1`, `showRoom=1`, `friendRequests='everyone'`, `directMessages='everyone'`, `showActivity=1`, `showPosts=1`. A ausência de linha em `user_privacy` é tratada como esses padrões nas consultas.

**Reversão:** as seis novas tabelas são aditivas e podem ser removidas com processo parado após backup; a reconstrução de `friendships` não tem script down automático (o migrador só aplica versões), então a reversão exata dessa tabela exige restaurar o backup automático criado antes da 004 ou copiar os dados para uma tabela original. O backup/restauração do SQLite continua sendo o mecanismo operacional suportado.

**Índices e integridade:** a 004 adiciona índices para todas as novas FKs e consultas quentes (bloqueio reverso, curtidas por post/data, DMs por par/não lidas, auditoria por alvo/data, evidência por caso). A verificação de integridade e `PRAGMA foreign_key_check` é executada após cada migração. Os dados de termos permanecem 809 (808 ativos; Minecraft com `mesa` desativada pela 003).

## Atualização pós-0.7 — schema 5 (migração 005)

A migração `005.sql` é uma carga de dados idempotente (sem novas tabelas ou alteração de estrutura) e cria a conta reservada `SISTEMA`, necessária como remetente persistente das DMs automáticas (`direct_messages.sender REFERENCES users`):

- `principals`: insere `kind='user'`, `nick='SISTEMA'`, `nickKey='sistema'` se ainda não existir.
- `users`: para esse principal, `name='Sistema'`, `email/emailKey='sistema@revival.invalid'`, `passwordHash='$argon2id$reserved'` (prefixo válido para o CHECK, porém hash Argon2id inutilizável; login/reset bloqueados também no código), `role='user'`, `status='active'`, `verifiedAt`/`acceptedAt` definidos, `policyVersion='1'`, `revision=1`.
- `user_privacy`: linha da conta com `showOnline=0`, `showRoom=0`, `friendRequests='nobody'`, `directMessages='nobody'`, `showActivity=1`, `showPosts=1`, de modo que o usuário não aparece online nem recebe respostas/solicitações.
- Garantias no código: nick/e-mail reservados em disponibilidade/cadastro, bloqueio de convidado em salas, exclusão de buscas/listas administrativas/estatísticas de usuários comuns, bloqueio de amizade/bloqueio/promoção/sanção/alteração e exclusão de pedidos de recuperação de senha. A conta permanece referenciável em `GET /users/SISTEMA` (perfil indica relação `system`) e nas conversas de DM.
- Reversão: com processo parado e sem depender de mensagens do SISTEMA, a conta pode ser removida manualmente das tabelas dependentes e de `users`/`principals`; o backup automático anterior à migração é o caminho seguro. O histórico de versões passa a ser 1, 2, 3, 4 e 5.
