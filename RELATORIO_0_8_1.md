# Relatório técnico — Re:Art 0.8.1

**Data:** 31/12/2026  
**Versão:** `0.8.1`  
**Escopo:** contexto completo e preservação imutável de evidências no painel administrativo de denúncias.  
**Estado:** implementação incremental concluída e validada localmente. Sem deploy, publicação, divulgação, commit ou push. Banco principal e `Web archive/` não foram alterados.

## 1. Auditoria inicial

Foram revisados `ARQUITETURA.md`, `DATABASE.md`, `FUNCIONALIDADES.md`, `STATUS_FINAL.md`, `RELATORIO_0_8.md`, o painel `/admin/` (`admin.py`, `admin.js`, CSS), a criação de denúncias em `community.py`, o sistema de mensagens privadas (`direct_messages`, `social.py`), comentários/publicações (`comments`, `mural_posts`, `drawings`), mensagens de sala (`messages`, `engine.py`), salas (`rooms.py`) e a tabela `report_evidence`.

### Como cada denúncia referenciava o conteúdo

| Tipo (`cases`/campo) | Referência original | Evidência antes da 0.8.1 | O que podia desaparecer ou mudar |
|---|---|---|---|
| Mensagem privada (`targetUser` + `report_evidence.kind='directMessage'`) | `report_evidence.reference` → `direct_messages.id`; `targetUser` guarda o outro participante | `snapshot` JSON com `id,sender,recipient,body,createdAt`; sem nicks, autor estruturado ou contexto | Texto privado não aparecia no `/admin/reports` (correto), mas a análise dependia de abrir uma rota separada; não havia contexto limitado da conversa nem metadados de captura além de `createdAt` |
| Comentário (`cases.comment`) | `comments.id` via FK | `snapshot` JSON com `id,author,body,createdAt` | Sem nick do autor, publicação/título, estado original; edição direta ou remoção alterava a leitura atual |
| Publicação (`cases.post`) | `mural_posts.id` via FK | **Nenhuma evidência** | Título, estado e desenho (`operations`) podiam mudar; após ocultar/retirar, o conteúdo original não estava congelado |
| Mensagem de sala (`cases.message`) | `messages.id` via FK | **Nenhuma evidência** | Texto podia ser editado/removido; não havia cópia do conteúdo no instante da denúncia |
| Usuário (`cases.targetUser`) | `users.id` via FK | **Nenhuma evidência** | Perfil (nick, estado, data) podia mudar; a justificativa era a única informação textual |
| Sala (`cases.room`) | `rooms.id` via FK | **Nenhuma evidência** | Nome, visibilidade, lotação, configuração e arquivamento podiam mudar; não havia snapshot |
| Contato/sugestão/disputa | Campos próprios (`cases.body`, `proposedTerm`, `word`) | Não é denúncia de conteúdo | Fora do escopo de `CONTEÚDO DENUNCIADO` |

### Como `report_evidence` era usada

- A tabela existia desde a migração `004.sql` com `id, caseId, kind CHECK(...), reference, snapshot JSON, createdAt`.
- Apenas `comment` e `directMessage` criavam linhas; `post`, `message`, `targetUser` e `room` não tinham evidência.
- `admin_reports` usava `CASE_COLUMNS` com joins vivos em `comments`, `mural_posts` e `targetUser`, misturando estado atual com o caso. A justificativa (`cases.body`) ficava ao lado de trechos atuais, sem separação clara entre o que foi denunciado e o motivo escrito pelo denunciante.
- A rota `/admin/reports/{id}/evidence` lia o snapshot e auditava `view_evidence`; as denúncias antigas de comentário/DM tinham snapshots v1 reduzidos, enquanto as demais não tinham nenhuma cópia.
- O painel não mostrava autor, data original, destinatário/conversa, tipo técnico do conteúdo, estado atual estruturado nem contexto de mensagens vizinhas.
- `cases` mantém FKs para `comment`, `post`, `message`, `room` e `targetUser`; por isso exclusões físicas de comentário/post podem ser bloqueadas por FK, enquanto remoção/ocultação/arquivamento usam marcas lógicas. `direct_messages` não é referenciada por `cases`, apenas pela evidência, e pode ser apagada fisicamente.

## 2. Problema identificado

O moderador via a justificativa da denúncia, mas não necessariamente o conteúdo que originou o caso:

1. Publicações, mensagens de sala, usuários e salas não tinham evidência preservada.
2. Comentários e mensagens privadas tinham apenas um snapshot mínimo, sem autor/nick, publicação de origem, metadados completos ou contexto.
3. Edições/exclusões posteriores podiam alterar o que o painel exibia, sem indicar se o conteúdo era original, atual, editado ou excluído.
4. Não existia uma seção `CONTEÚDO DENUNCIADO` visualmente separada da justificativa, nem estado `Disponível/Editado/Excluído/Indisponível`.
5. Contexto adicional de conversas não era apresentado de forma limitada e auditada.
6. A rota de evidência precisava continuar restrita e auditada, sem virar um mecanismo de leitura indiscriminada de mensagens privadas.

## 3. Solução implementada

### 3.1 Evidência imutável no instante da denúncia

- Toda nova denúncia `kind='report'` captura e grava a evidência **na mesma transação** que cria o caso (`POST /api/v1/cases`), evitando corrida entre leitura e gravação.
- O snapshot v2 preserva o texto original no nível superior (`body`, ou `title`/`operations` para publicação, `nick` para usuário, `name` para sala), mantendo compatibilidade com leitores antigos que acessam `content.body`.
- Metadados registrados: `kind`, `reference`, `author`, `originalCreatedAt`, `createdAt` (captura), `snapshot` JSON com versão/tipo/ID, autor e nicks, data/hora original, estado/dados de origem, e `context` JSON separado.
- A tabela ganhou um trigger `BEFORE UPDATE` e outro `BEFORE DELETE` que abortam alterações na cópia preservada. O código da aplicação nunca atualiza/apaga `report_evidence`; restaurar uma mensagem/comentário/publicação altera apenas a tabela atual.
- Nova denúncia do mesmo objeto cria outra linha de evidência vinculada ao novo caso; a evidência antiga não é reutilizada nem sobrescrita.
- Nenhuma evidência foi inventada para denúncias antigas. Casos antigos sem snapshot continuam acessíveis, com `status='unavailable'`; quando existe conteúdo atual recuperável da fonte original, ele é oferecido apenas como referência rotulada, sem ser confundido com prova histórica.

### 3.2 Conteúdo por tipo

- **Mensagem privada:** corpo original exato, remetente/destinatário (IDs e nicks), data original, conversa; contexto limitado a até 2 mensagens anteriores e 2 posteriores da mesma conversa no instante da denúncia. A rota `/evidence` continua sem devolver mensagens vizinhas não denunciadas.
- **Comentário:** corpo original exato, autor/nick, data, publicação de origem (ID/título/data/estado) e autor da publicação.
- **Publicação:** título original, autor/nick, data, estado inicial e operações do desenho (`operations`) preservadas para renderização mesmo se a publicação/desenho for removido/ocultado.
- **Mensagem de sala:** corpo original, autor/nick, data, sala (ID/nome/código público/visibilidade), partida quando houver, e até 2 mensagens anteriores e 2 posteriores da mesma sala/partida.
- **Usuário:** perfil público preservado (ID, nick, data de criação, estado, papel, existência de avatar).
- **Sala:** dados públicos da sala (ID, código público, nome, tipo, visibilidade, criador/nick, data, capacidade, meta, tempos, dificuldade, ferramenta, proteção por senha como booleano, arquivamento). O hash de senha nunca entra no snapshot.

### 3.3 Estados do conteúdo

A análise compara a evidência preservada com a fonte atual, sem usar a justificativa como conteúdo:

- **Disponível (`available`):** evidência preservada e conteúdo atual existe e confere.
- **Editado (`edited`):** evidência preservada e conteúdo atual existe com diferença (corpo, título, operações ou nome, conforme o tipo).
- **Excluído (`deleted`):** conteúdo atual removido/ocultado/retirado/arquivado/inexistente, mas a evidência preservada continua íntegra.
- **Indisponível (`unavailable`):** não há evidência histórica recuperável (casos antigos sem `report_evidence` ou snapshot ilegível); a justificativa e os demais metadados do caso continuam visíveis.

Quando há edição, o painel mostra dois blocos visualmente distintos: **Evidência preservada** (azul, conteúdo do instante da denúncia) e **Conteúdo atual** (âmbar, estado atual). Em exclusão, o bloco atual informa o estado sem apagar o bloco de evidência. Em `Indisponível`, a seção informa explicitamente a ausência de evidência histórica; o conteúdo atual recuperável, quando existir, aparece separado como referência.

### 3.4 Interface administrativa

A página `/admin/` organiza cada denúncia nesta ordem:

1. `CONTEÚDO DENUNCIADO` — seção destacada em azul, com tipo, estado, caso, autor/ID, data original, destinatário/conversa/publicação/sala, estado atual, captura da evidência e link contextual quando apropriado; blocos de evidência e conteúdo atual; botão secundário de modal de evidência.
2. `Informações da denúncia` — caso, tipo, estado, protocolo e **justificativa do denunciante** em bloco próprio, com aviso de que não é o conteúdo original.
3. `Informações do denunciante` — nick/ID e data de criação da conta.
4. `Contexto adicional` — até 2 mensagens anteriores e 2 posteriores da conversa (DM ou sala), com a mensagem denunciada destacada; para outros tipos, informa que o contexto de conversa não se aplica.
5. `Ações administrativas` — justificativa da ação, dias de suspensão e botões existentes de moderação.

- Todos os textos são inseridos via `esc()` em `<pre>`/texto; nenhum conteúdo é interpretado como HTML. Os únicos elementos desenhados são canvases de operações de desenho validadas.
- O layout preserva a paleta azul/branca e os componentes existentes; mensagens longas usam `white-space: pre-wrap`, `overflow-wrap:anywhere` e rolagem vertical limitada.
- A lista `/admin/reports` continua **sem** o corpo privado de mensagens diretas; o conteúdo completo é obtido somente pela rota autenticada de análise/evidência, com registro em `admin_audit`.
- O endpoint `/admin/reports/{id}/evidence` mantém o formato anterior (`content.body`), sem incluir o contexto de mensagens vizinhas; novo endpoint específico `/admin/reports/{id}/context` fornece apenas o contexto limitado do caso.

### 3.5 Auditoria e permissões

- Todas as rotas exigem sessão administrativa ativa (`role='moderator'`) no servidor; usuário comum recebe 403 e visitante não autenticado é recusado.
- `/admin/reports/{id}`, `/admin/reports/{id}/evidence` e `/admin/reports/{id}/context` só aceitam o ID do caso recebido e derivam o conteúdo das tabelas/evidência internas; não aceitam ID de mensagem/conversa livre.
- Cada acesso de análise, evidência ou contexto grava `view_evidence` em `admin_audit` com `targetType='case'`, `targetId`, motivo e metadados (`scope`, tipo, ID da evidência, presença de contexto). As auditorias de decisão existentes foram preservadas.
- Não foi criada rota genérica de listagem/consulta de DMs; contexto é limitado, não paginável e restrito ao caso denunciado.

## 4. Arquivos alterados/criados

**Novos**

- `revival/migrations/007.sql` — evolução de `report_evidence` e triggers de imutabilidade.
- `revival/evidence.py` — captura transacional, snapshots v2, contexto limitado, análise de estados e compatibilidade com snapshots v1.
- `tests/test_stage08_1_report_context.py` — testes de conteúdo/contexto/estados/permissões/imigração.
- `validacao/denuncias_0_8_1.py` — validação em navegador real.
- `RELATORIO_0_8_1.md` — este relatório.

**Alterados**

- `revival/community.py` — `POST /cases` usa captura de evidência na mesma transação do caso.
- `revival/admin.py` — metadados de denunciante/tipo de evidência, detalhe com análise auditada e rota de contexto; `/evidence` preserva o contrato anterior.
- `revival/static/js/admin.js` — seção `CONTEÚDO DENUNCIADO`, estados, blocos evidência/atual, justificativa separada, denunciante, contexto, modal seguro e carregamento auditado.
- `revival/static/css/blocks.css` — estilos de destaque da seção, evidência vs. conteúdo atual, estados, texto preservado e contexto.
- `revival/__init__.py` — versão `0.8.1`.
- Testes existentes de schema (`test_database.py`, `test_server.py`, `test_admin_stage9.py`, `test_stage08_admin_cache.py`) atualizados de schema 6 para 7.
- Documentação: `README.md`, `STATUS_FINAL.md`, `ROADMAP.md`, `ARQUITETURA.md`, `DATABASE.md`, `FUNCIONALIDADES.md`, `INTEGRACAO.md`, `llms.txt`, `validacao/TESTES_COMPLETOS.md`, `validacao/INTERFACE.md`.

## 5. Migração 007

`007.sql` preserva todas as linhas existentes de `report_evidence` e:

1. Reconstrói a tabela em transação com `kind` permitindo também `room`.
2. Adiciona `author INTEGER REFERENCES principals`, `originalCreatedAt INTEGER` e `context TEXT CHECK(context IS NULL OR json_valid(context))`.
3. Copia exatamente `id, caseId, kind, reference, snapshot, createdAt` das linhas antigas; os novos campos ficam `NULL` para denúncias legadas (sem backfill fictício).
4. Recria o índice `ix_report_evidence_case`.
5. Cria triggers `report_evidence_immutable_update` e `report_evidence_immutable_delete` para bloquear alteração/remoção da cópia preservada.

Schema final: **7**, **38 tabelas** (a migração apenas evolui uma tabela existente). Backup automático é criado antes da migração pelo mecanismo já existente. Upgrade v6→v7 testado preservando caso e evidência legada, FKs válidas, tipos novos e triggers. Reversão: restaurar backup consistente anterior à 007; não há migração reversa destrutiva automática.

## 6. Preservação de evidências — comportamento detalhado

- A captura ocorre no escritor SQLite durante a criação do caso; falha na validação/consulta reverte caso e evidência juntos.
- Editar o conteúdo original depois não altera `snapshot`/`context`; a análise passa para `edited` e mostra os dois textos.
- Excluir/remover/ocultar/retirar/arquivar o original depois não apaga a evidência; a análise passa para `deleted` e mantém o bloco preservado.
- Restaurar comentário/publicação/mensagem de sala atualiza somente a fonte atual; a evidência continua igual. Se o texto restaurado for diferente do original preservado, o estado permanece `edited`; se igual, volta a `available`.
- Nova denúncia gera nova linha em `report_evidence` para o novo `caseId`; nunca sobrescreve a evidência do caso anterior.
- Denúncia antiga com snapshot v1 de comentário/DM continua legível: o corpo original é mantido, autor/nick são completados a partir do ID original quando possível (metadado, sem alterar o texto), e `legacyEvidence=true` é sinalizado.
- Denúncia antiga sem evidência (`report_evidence` ausente) retorna `unavailable`, sem criar linha retroativa; a justificativa e metadados permanecem no caso e, se a fonte atual ainda existir, é exibida apenas como referência atual.

## 7. Rotas alteradas/criadas

| Rota | Alteração |
|---|---|
|`POST /api/v1/cases`|Permanece criando o caso; para `kind='report'`, captura snapshot/contexto imutável na mesma transação e associa ao `caseId`.|
|`GET /api/v1/admin/reports`|Mantém lista sanitizada (sem corpo de DM); acrescenta `reporterNick/reporterId`, `evidenceKind`, `evidenceCount` e mantém `reportType` compatível com o contrato anterior.|
|`GET /api/v1/admin/reports/{id}`|Passa a retornar `content`/`reportedContent` (análise estruturada), `context`, `reporter` e ações; registra `view_evidence` com escopo `analysis` para casos `report`.|
|`GET /api/v1/admin/reports/{id}/evidence`|Mantém `{case, evidence:[{id,kind,reference,content,createdAt}]}` com `content.body` etc.; acrescenta `capturedAt`, `authorId`, `originalCreatedAt`, `subjectType`, `subjectId`; continua sem incluir contexto/outras mensagens; registra `view_evidence`.|
|`GET /api/v1/admin/reports/{id}/context`|**Nova**: moderador autenticado, somente por ID de caso; retorna tipo, autor, data e contexto limitado (até 2 mensagens anteriores e 2 posteriores) da conversa; registra `view_evidence` com escopo `context`.|
|`GET /api/v1/admin/messages`|Continua inexistente (404); não há rota de listagem/consulta indiscriminada de DMs.|
|`/admin/`|Interface de denúncias reorganizada na ordem solicitada, com `CONTEÚDO DENUNCIADO` destacado, estados, evidência vs. atual, contexto e justificativa separada; ações existentes preservadas.|

## 8. Testes executados e resultados

### 8.1 Suíte automatizada

Comando:

```powershell
.\.venv\Scripts\python -W error -m unittest discover -s tests -p "test_*.py"
```

Resultado: **97 testes aprovados, 0 falhas, 0 erros**, com `-W error`, em **280,519 s**.

Novo arquivo `tests/test_stage08_1_report_context.py` (4 testes):

- `test_dm_snapshot_context_edit_delete_new_report_and_trigger`: snapshot imutável de DM, autor/data/tipo/objeto/captura, contexto limitado (2 antes/2 depois), separação da justificativa, lista sem texto privado, `/evidence` sem mensagens vizinhas, `/context` auditado, permissões de usuário comum e moderador, trigger de imutabilidade, edição posterior (`edited`), nova denúncia com evidência própria, exclusão (`deleted`), nova denúncia de alvo removido (404), restauração sem sobrescrever evidência.
- `test_comment_post_legacy_evidence_and_admin_actions`: evidência de comentário e publicação (palavras/operações), edição, remoção/restauração administrativa preservando snapshot, estado `edited`/`deleted`/`available`, snapshot legado v1, denúncia antiga sem evidência (`unavailable`, `/evidence` 404), metadados e fallback atual separados.
- `test_room_message_user_room_context_and_legacy_without_evidence`: snapshot/contexto de mensagem de sala, edição/remoção/restauração, perfil de usuário, edição/arquivamento de sala, links contextuais e casos legados sem evidência.
- `test_upgrade_v6_to_v7_preserves_evidence_and_expands_kinds`: upgrade v6→v7 com evidência legada preservada, novas colunas nulas, tipo `room`, triggers de update/delete, 38 tabelas, FKs válidas e backup anterior.

Regressão: os 93 testes anteriores da 0.8.0/0.7.0 foram executados com as expectativas de schema atualizadas para 7; decisões administrativas, mensagens do `SISTEMA`, DMs, comentários, publicações, moderação legada, backup/restauração, replays, espectadores, conquistas e temporadas permanecem aprovados.

### 8.2 Validação em navegador

- `validacao/denuncias_0_8_1.py` **aprovado em Chrome e Microsoft Edge** (servidor/banco temporários): denúncia de DM com payload XSS, seção `CONTEÚDO DENUNCIADO` com texto original e autor/ID/data/destinatário, justificativa em seção separada e fora do bloco de conteúdo, contexto limitado (2 anteriores/2 posteriores, sem vizinhos distantes), ordem das seções, estado `Disponível`, edição direta no banco → `Editado` com evidência original + conteúdo atual separados, exclusão → `Excluído` mantendo evidência e contexto, caso legado sem evidência → `Indisponível` sem confundir justificativa, comentário com XSS → remoção administrativa → `Excluído` mantendo evidência → restauração → `Disponível`; ausência de `<img src=x>` injetado e `window.__xss` nulo; auditoria de remoção visível.
- `validacao/social_0_7.py` **aprovado em Chrome e Microsoft Edge** após a mudança do painel (setup, social, DMs, galeria, admin, privacidade/legal e mensagens do `SISTEMA`).
- `validacao/versao_0_8.py` reexecutado com sucesso em **Chrome e Edge** após a mudança do painel (editor 2.0, replays, espectador, conquistas, temporadas, reconexão e backup).
- `validacao/funcional.py` reexecutado com sucesso em **Chrome** e `validacao/compatibilidade.py` em **Chrome e Edge** (teclado, modais, validação, XSS, falha do ranking, privacidade e recuperação no modo `GARTIC_EMAIL=YES`).

## 9. Problemas encontrados e corrigidos

| Problema | Correção/evidência |
|---|---|
|Snapshots v1 só cobriam comentário/DM e não tinham metadados/contexto.|Captura v2 transacional para os seis tipos; contexto separado; migração para `room`/colunas/triggers.|
|`admin_reports` expunha trechos atuais e misturava justificativa com conteúdo.|Lista continua sanitizada; detalhe auditado fornece conteúdo separado; UI reorganizada na ordem solicitada.|
|Teste de regressão existente exigia que a lista não contivesse o texto da DM e que `/evidence` não contivesse mensagem vizinha não denunciada.|Conteúdo privado permanece fora da lista; contexto fica em coluna/rota própria (`/context` e detalhe auditado); `/evidence` mantém só a evidência denunciada.|
|Teste legado esperava `reportType='user'` para denúncia de DM (classificação anterior baseada em `targetUser`).|`reportType` preservado para compatibilidade; o tipo real aparece em `evidenceKind` e em `content.contentType='directMessage'`/rótulo “Mensagem privada”.|
|Consultas de análise usavam aliases ausentes para nicks/títulos e causavam erro 500.|Aliases explícitos adicionados em `evidence.py`; testes de todos os tipos e browser aprovados.|
|Casos antigos sem evidência podiam parecer disponíveis.|Estado `unavailable` explícito, sem backfill; conteúdo atual, se existir, é rotulado como referência atual separada.|
|Era necessário impedir alteração acidental da prova por código futuro/SQL.|Triggers `BEFORE UPDATE`/`BEFORE DELETE` em `report_evidence`; testes de upgrade e DM.|
|Navegador de validação estava buscando relatório fechado no filtro padrão “Abertas”.|Fluxo de teste passou a usar filtro “Todas” após a decisão administrativa; comportamento do painel preservado.|

## 10. Limitações restantes

- Denúncias antigas sem `report_evidence` não ganham evidência retroativa; ficam `Indisponível`, preservando justificativa, vínculos e metadados. Quando a fonte atual ainda existe, ela é exibida apenas como conteúdo atual de referência.
- Mensagens privadas e de sala não possuem API de edição/exclusão pelo usuário; os estados `Editado`/`Excluído` foram exercitados por alterações diretas no banco e por ações administrativas de comentário/publicação/sala. A análise já compara o estado atual para esses cenários.
- O contexto é limitado a 2 mensagens anteriores e 2 posteriores no instante da denúncia para novos casos; para legados sem contexto congelado, tenta-se recuperar o mesmo limite da tabela atual, se disponível, com aviso. Não há paginação/navegação arbitrária de conversas.
- O snapshot de publicação guarda as operações do desenho (até o limite existente de 512 KiB) e título; não guarda thumbnail binário separado. A renderização usa o próprio motor Canvas 2D.
- Evidências são imutáveis por gatilho no SQLite; um administrador com acesso físico ao arquivo do banco ainda pode restaurar um backup ou manipular o arquivo fora do processo (limite inerente ao modelo local). Backups administrativos incluem a tabela/evidências por serem SQLite.
- Permanecem as limitações gerais da 0.8.0: sem deploy/publicação, Firefox/Safari/toque físico não testados neste ciclo, replay de queda abrupta sem eventos em memória e backup restrito ao SQLite.
- O banco principal não foi aberto para escrita; a migração 007 será aplicada na próxima inicialização autorizada com backup automático.

## 11. Integridade e operação

- **Banco principal:** não alterado por este ciclo; migrações pendentes até a 007 serão aplicadas no próximo reinício autorizado, com backup automático.
- **`Web archive/`:** 148 arquivos, 26.215.634 bytes, não modificado.
- **Sem deploy, commit, push ou divulgação.**
- **Para atualizar:** parar o servidor, preservar `data/` e backups, atualizar o código e iniciar com `python -m revival`. Conferir `/diagnostico/` (versão `0.8.1`, schema `7`). Em caso de problema, o backup automático pré-007 (ou backup consistente anterior) pode ser restaurado conforme o fluxo operacional; a 007 não tem reversão destrutiva automática.
- **Para testar:** usar sempre banco/caixa/porta temporários; executar a suíte com `-W error` e `validacao/denuncias_0_8_1.py` (definir `REVIVAL_BROWSER=msedge` para Edge).
