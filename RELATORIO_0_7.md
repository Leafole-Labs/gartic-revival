# Re:Art 0.7 — relatório de implementação e validação

**Data:** 31/12/2026
**Versão entregue:** 0.7.0
**Escopo:** recursos sociais, presença, privacidade, páginas legais, configuração inicial do administrador e painel administrativo protegido. Implementação incremental sobre o monólito Python/aiohttp/SQLite existente, sem reconstrução e sem deploy público.

## 1. Auditoria inicial

Antes de alterar o código foram inspecionados o schema SQLite, as migrações 001–003, os módulos Python e os módulos JavaScript/CSS do portal. Achados relevantes:

- O schema estava na versão 3, com 26 tabelas, 809 termos (808 ativos) e 26 temas. `friendships`, `comments`, `notes` e `cases` já existiam, mas apenas `cases`/`case_actions` eram usados de forma funcional; amizades e comentários ainda não tinham rotas nem interface.
- `users.role` já distinguia `user` e `moderator`; o painel legado `/moderacao/` consumia `GET /cases` e `POST /cases/{id}/resolve`. `moderator` foi preservado como papel administrativo, sem criar papéis paralelos nem duplicar autenticação.
- `mural_posts`, `drawings`, `messages` (chat de sala), `drawings` e `game_rounds` já tinham integridade referencial adequada. Não havia curtidas, DMs, bloqueios, configurações de privacidade, auditoria administrativa nem evidência privada de denúncia.
- O `messages` existente é o chat de sala (`room` obrigatório); DMs exigem tabela própria para não misturar escopo público/de sala com conversa privada.
- Havia um `errors` middleware que convertia qualquer `web.HTTPException` em JSON; isso impedia redirecionamentos HTTP (`HTTPFound`) de funcionarem. O bug foi corrigido para preservar `HTTPRedirection` antes de capturar `HTTPException`.
- A autenticação usa Argon2id com parâmetros atuais; o setup reutiliza exatamente essa implementação. O banco principal tinha schema 3 e um usuário comum, sem administrador; a migração 004 será aplicada com backup no próximo reinício do servidor principal.
- `Web archive/` não foi modificado e o banco principal não foi usado nos testes.

## 2. Arquitetura implementada

A arquitetura permanece um monólito local Python + aiohttp + SQLite + frontend HTML/CSS/JavaScript nativo, sem dependências novas.

| Camada | Implementação |
|---|---|
| Banco/migração | `revival/migrations/004.sql`: 6 novas tabelas, reconstrução controlada de `friendships` para incluir `declined` e backfill de `user_privacy` para usuários existentes |
| Serviços sociais | `revival/social.py`: amizades, solicitações (inclusive concorrentes), presença via WebSocket, bloqueios, privacidade, curtidas/comentários auxiliares, DMs, lista de conversas, paginação e permissões |
| Comunidade | `revival/community.py`: perfil ampliado, mural com curtidas/comentários, destaques semanais, denúncias de comentários/DMs com evidência, privacidade de perfil/publicações e bloqueios |
| Administração | `revival/admin.py`: setup atômico, visão geral, usuários, sanções, casos, evidências privadas com auditoria e log de auditoria |
| Presença e tempo real | `revival/services.py` e `revival/websocket.py`: conexões sociais sem sala, mapa `social_clients`, presença calculada por conexões reais de sessões válidas, notificações para amigos e eventos de DM |
| Rotas/páginas | `revival/routes.py` e `revival/app.py`: setup em `/`, gate de APIs antes do setup, `/admin/` protegido no servidor, páginas estáticas `/termos/` e `/privacidade/` |
| Frontend | Novos `social.js`, `admin.js`, `setup.js`; atualização de `client.js`, `portal.js`, `layout.js`, `home.js`, `identity.js`, `gallery.js`, `internal.js`, `blocks.css` e `legal.css` |
| Documentos legais | `revival/static/terms.html`, `privacy.html` e `setup.html`, integrados à identidade visual |

### Presença

- Online/offline é calculado pelas conexões WebSocket ativas vinculadas a sessões não revogadas/expiráveis. O portal mantém uma conexão social sem `room` para contas autenticadas; o ping/pong existente é preservado. A conexão de partida continua separada para não receber eventos sociais.
- Amigos recebem evento `social/presence` sem recarregar a página; a lista de amigos é recarregada apenas se o evento for de presença/amizade.
- `showOnline=false` faz a pessoa aparecer offline; `showRoom=false` impede qualquer dado de sala. Salas privadas nunca expõem código/nome no objeto de presença; o botão Seguir/Entrar na sala consulta o servidor, valida amizade, bloqueios, capacidade, banimento de sala, sala anterior e senha; a entrada em sala privada sem senha é recusada.
- `GET /friends/{id}/follow` devolve `{publicKey}` somente após validar tudo; o cliente então chama `POST /rooms/{code}/join` para efetivar a entrada.

## 3. Migrações e alterações no banco

`revival/migrations/004.sql` é incremental e roda na transação de migração existente, com backup automático antes de aplicar. Não apaga dados existentes.

- `friendships`: reconstruída preservando linhas e admitindo estados `pending`, `accepted` e `declined`; índices recriados.
- `blocks(blocker, blocked, createdAt)`: PK composta, `CHECK(blocker != blocked)`, índice reverso.
- `post_likes(post, user, createdAt)`: PK(post,user) impede curtida duplicada; índices por usuário/post/data.
- `direct_messages(id, sender, recipient, body, createdAt, readAt)`: `CHECK(sender != recipient)`, corpo 1–1000 caracteres, índices por par e não lidas.
- `user_privacy(user, showOnline, showRoom, friendRequests, directMessages, showActivity, showPosts, updatedAt)`: padrões `1,1,'everyone','everyone',1,1`; backfill para todos os usuários existentes.
- `admin_audit(admin, action, targetType, targetId, reason, metadata, createdAt)`: registros de acréscimo, sem rota de alteração por usuários comuns.
- `report_evidence(caseId, kind, reference, snapshot, createdAt)`: cópia JSON de evidência para comentário/DM denunciados, preservada mesmo se o conteúdo original for removido.
- Resultado: schema 4, 32 tabelas em banco novo, mesmos 809 termos. A migração 003 (Minecraft) foi preservada. O caminho de upgrade 003→004 foi testado com dados existentes (amizade aceita, desenho, publicação, comentário) e verificação de integridade/FKs.
- Reversão: tabelas aditivas podem ser removidas manualmente com processo parado; `friendships` reconstruída exige restauração do backup automático (ou cópia manual), documentado em `DATABASE.md`.

## 4. Funcionalidades concluídas

### Amigos, presença e bloqueios
- Pesquisa de usuários, envio de solicitação, aceite, recusa (persistida como `declined`), cancelamento, remoção de amizade, bloqueio e desbloqueio.
- Ações transacionais impedem autoadição, duplicidade e amizade inconsistente; solicitações simultâneas de duas contas resultam em uma única linha pendente (teste de concorrência).
- Lista de amigos e solicitações no portal (`/amigos/`), área de amigos nos perfis e resumo na barra lateral da home; indicadores de notificações no cabeçalho.
- Presença em tempo real via WebSocket; entrada/saída de sala e desconexão disparam atualização.
- Seguir/entrar na sala respeita privacidade, bloqueio, capacidade, senha, banimento e sala anterior; motivo é exibido ao usuário.
- Bloqueio afeta os dois lados em amizades, DMs, curtidas e comentários; a outra pessoa não vê lista de quem a bloqueou nem mensagem específica de bloqueio. Perfil e publicações do bloqueador deixam de expor presença/histórico/interações ao bloqueado.

### Galeria social
- Curtidas/estrelas com PK única, contagem real, idempotência em cliques/requisições repetidas, remoção de curtida e atualização na interface (card e modal).
- Comentários com autor, data, limite de 500 caracteres, limite de frequência, paginação por 20, exclusão pelo autor, exclusão por moderação, denúncia e proteção XSS (texto escapado no DOM; CSP sem scripts inline).
- Bloqueios filtram comentários e impedem comentar/curtir em publicações de contas relacionadas.
- Destaques da Semana na home: publicações visíveis dos últimos 7 dias com pelo menos uma curtida de outra conta; pontuação transparente `valid_likes*100 + recent_likes*10` (únicas de outras contas; últimas 48h desempatam; data/id desempatam), sem pontuar curtidas da própria conta; estado vazio real quando não há conteúdo elegível. API `GET /highlights`.

### Mensagens privadas
- Tabela própria persistente, conversas individuais, envio/recebimento em tempo real, histórico paginado (20 por página, do mais recente), data/hora, lista de conversas, não lidas, marcação de leitura ao abrir, estados vazios e mensagens de erro.
- Permissão de envio considera conta ativa, bloqueios e privacidade (`everyone`, `friends`, `nobody`); autoadição, destinatário inexistente/inativo, corpo vazio/excessivo e terceiros são recusados. Participantes são os únicos autorizados a ler a conversa; administração não possui listagem de DMs.
- A notificação WebSocket é enviada apenas ao destinatário, com id da mensagem; a interface deduplica por id e recalcula contagens. Limites de frequência aplicados.

### Privacidade e denúncias
- Configurações independentes de bloqueio: status online, sala atual, solicitações de amizade (`everyone`, `friendsOfFriends`, `nobody`), DMs (`everyone`, `friends`, `nobody`), histórico de atividades e publicações. Padrões documentados e alteráveis em `/configuracoes/`.
- Denúncias de usuário, publicação, comentário, sala, chat de sala e DM (somente participante). Comentário/DM geram snapshot de evidência; DM vira caso com alvo no outro participante e evidência privada fora da fila pública.
- Páginas legais reais `/termos/` e `/privacidade/` (HTML estático na identidade visual), com conteúdo específico, limitações honestas e links no rodapé; resumo no modal de Privacidade foi atualizado.

### Setup inicial e administração
- Enquanto não existe `role='moderator'`, `/` serve a tela de setup e as rotas normais do portal redirecionam para `/`; APIs ficam bloqueadas com 503, exceto sessão, setup, disponibilidade de nick, saúde/diagnóstico e páginas legais. O setup cria somente a primeira conta administrativa, com validação de cadastro, Argon2id, transação `BEGIN IMMEDIATE` e verificação de concorrência; não usa credenciais padrão. Depois de criada, `POST /setup` retorna 409 e query strings não reabrem o fluxo.
- `/admin/` verifica sessão e papel no servidor antes de servir o painel; APIs administrativas usam `access="mod"`, CSRF, Origin, limite de frequência e auditoria.
- Painel: visão geral (total/ativos/online, salas ativas e ocupadas, partidas em andamento, denúncias/comentários pendentes, atividade recente), busca/detalhe/histórico de usuários, suspensão temporária com prazo e justificativa, desativação, reativação, moderação de publicações (ocultar/restaurar), comentários (remover/restaurar), resolução/rejeição e aplicação de sanção pelo caso.
- Evidências privadas só na rota `/admin/reports/{id}/evidence`, restrita a moderação, com registro `view_evidence` em `admin_audit`; fila de casos não traz o texto da DM.
- Ações administrativas são registradas com administrador, ação, alvo, data, motivo e metadados. Administradores não podem sancionar a si próprios nem outro administrador por essas rotas. A promoção de outro usuário ativo a moderador e a remoção de administração de outro moderador são permitidas com justificativa, auditoria (`promote_user`/`demote_user`) e sem autodemissão; uma conta promovida passa a acessar o painel imediatamente e pode promover outras contas.

## 5. Rotas criadas

### Páginas
`/` (setup quando necessário; portal normal depois), `/admin/` (proteção no servidor), `/amigos/`, `/mensagens/`, `/configuracoes/`, `/termos/`, `/privacidade/`.

### Setup, amigos, presença, privacidade e DMs
- `GET /api/v1/setup`, `POST /api/v1/setup`
- `GET /api/v1/friends`, `GET /api/v1/friends/search?q=`, `POST /api/v1/friends/requests`, `POST /api/v1/friends/requests/{uid}/accept`, `POST /api/v1/friends/requests/{uid}/decline`, `DELETE /api/v1/friends/requests/{uid}`, `DELETE /api/v1/friends/{uid}`, `POST /api/v1/friends/{uid}/follow`
- `GET /api/v1/blocks`, `POST /api/v1/blocks`, `DELETE /api/v1/blocks/{uid}`
- `GET /api/v1/privacy`, `GET /api/v1/privacy/options`, `PATCH /api/v1/privacy`
- `GET /api/v1/messages`, `GET /api/v1/messages/{uid}?page=`, `POST /api/v1/messages/{uid}`
- `GET /api/v1/social/counts`

### Galeria e denúncias
- `POST /api/v1/posts/{id}/like`, `DELETE /api/v1/posts/{id}/like`
- `GET /api/v1/posts/{id}/comments?page=`, `POST /api/v1/posts/{id}/comments`, `DELETE /api/v1/comments/{id}` (e alias `DELETE /api/v1/posts/{post}/comments/{id}`)
- `GET /api/v1/highlights`
- Extensões em `GET /users/{nick}`, `GET /posts`, `GET /drawings/{id}`, `GET /me` e `POST /cases` (alvos `comment` e `directMessage`; `user` como alias de `targetUser`).

### Administração
- `GET /api/v1/admin/overview`
- `GET /api/v1/admin/users?q=&page=`, `GET /api/v1/admin/users/{id}`, `GET /api/v1/admin/users/{id}/history`
- `POST /api/v1/admin/users/{id}/suspend`, `/reactivate`, `/disable`, `/promote`, `/demote`
- `GET /api/v1/admin/reports?state=&page=`, `GET /api/v1/admin/reports/{id}`, `GET /api/v1/admin/reports/{id}/evidence`
- `POST /api/v1/admin/reports/{id}/resolve`
- `GET /api/v1/admin/audit?page=`

## 6. Proteções administrativas

- Autenticação e autorização no servidor em todas as rotas `/api/v1/admin/*`; ocultar botões não é controle de segurança.
- Página `/admin/` devolve 403 sem sessão/papel válido; APIs devolvem 401 sem sessão e 403 para conta comum/administração suspensa.
- CSRF obrigatório em escritas, Origin/Referer conforme middleware existente, cookies `HttpOnly`/`Secure` em produção.
- Setup atômico sob trava do escritor SQLite; após o primeiro moderador, novas tentativas retornam 409.
- Sem credenciais padrão; Argon2id reutilizado; conta administrativa criada ativa e com `user_privacy` inicial.
- Suspensão revoga sessões, tokens de conta e conexões WebSocket; login de conta suspensa é recusado até reativação/expiração. Rotas administrativas não alteram papel nem permitem sancionar administração.
- Evidência de DM apenas por caso, com registro obrigatório de acesso; não existe rota administrativa para listar mensagens privadas indiscriminadamente.
- Limites de frequência em setup, ações administrativas, evidências, DMs, comentários, curtidas, solicitações e bloqueios; logs técnicos sem segredos.

## 7. Políticas legais criadas

- `/termos/`: natureza independente sem vínculo com Gartic/Onrizon; contas e responsabilidades; conteúdo do usuário e licença limitada de operação; condutas proibidas; denúncias, bloqueios e moderação; disponibilidade/limitações; encerramento de contas sem exclusão automática; canal de contato.
- `/privacidade/`: dados de cadastro/perfil, cookies e sessões (`sid`/`csrf`), desenhos/curtidas/comentários, amizades/presença/bloqueios/privacidade, mensagens privadas sem criptografia de ponta a ponta, denúncias/auditoria, logs técnicos, finalidades, compartilhamento limitado, retenção/exclusão/backups, direitos e contato.
- Os textos evitam promessas de criptografia E2E, certificações, conformidade legal automática ou dados nunca armazenados; descrevem também as limitações reais de exclusão e do operador com acesso ao SQLite/backups.

## 8. Testes automatizados e de navegador

- Suíte `unittest` com `-W error`: **81 testes aprovados** (67 anteriores preservados/adaptados ao setup + 12 novos em `tests/test_social_stage9.py`/`tests/test_admin_stage9.py` + 2 em `tests/test_system_messages.py`). Novos testes usam apenas bancos/caixas/portas temporários.
- Cobertura social: ciclo completo de amizade, recusa/cancelamento, solicitações concorrentes, presença/desconexão WebSocket, privacidade de sala/follow, bloqueio simétrico sem vazamento, curtidas duplicadas/concorrentes, XSS/paginação/limites de comentários, destaques e anticorrupção, DMs em tempo real/isolamento/privacidade/paginação/persistência após reinício, privacidade de perfil/publicações.
- Cobertura administrativa: `/` setup sem administrador, rotas bloqueadas, CSRF/validação, criação concorrente (1×200 e 4×409), não reabertura, proteção de `/admin/` e APIs, sanções/reativação/histórico/auditoria, promoção de usuário comum a moderador (e acesso imediato ao painel), remoção de administração, bloqueio de autodemissão/promoção de conta suspensa, moderação de post/comentário, evidência privada + auditoria, ausência de rota de DMs, páginas legais, upgrade 003→004 com dados preservados, persistência após reinício.
- Navegador real (Playwright, contextos independentes): `validacao/social_0_7.py` aprovado em **Chrome** e **Edge** cobrindo setup pela interface, painel admin, cadastro/login de duas contas, busca/amizade, presença online/offline sem recarregar, DMs em tempo real, curtir/comentar com payload XSS, destaques, denúncia de comentário, moderação e sanção/reativação pela interface do admin, **promoção de outro usuário a moderador com acesso ao painel e remoção posterior**, privacidade refletindo em outro navegador e páginas legais.
- Regressão: `validacao/funcional.py` (Chrome) e `validacao/compatibilidade.py` (Chrome/Edge, incluindo modo `GARTIC_EMAIL=YES`) aprovados após adaptar os scripts para criarem o primeiro administrador no banco temporário.
- Preservação: `Web archive/` mantido intacto (148 arquivos, 26.215.634 bytes, SHA-256 agregado `da06b12179b6b21718c35c0164f37b78b4afc3b015e9dee7044f6b3cc9124c04`); banco principal não recebeu dados de teste.

## 9. Problemas encontrados e corrigidos

1. Middleware convertia redirecionamentos em JSON 302 sem `Location`; corrigido preservando `web.HTTPRedirection`.
2. Consulta de usuários administrativos usava `users.createdAt` inexistente (data fica em `principals.createdAt`); corrigido em listagem e detalhe.
3. Tela de conversa vazia não exibia o formulário de envio porque `renderMessages` retornava antes de atualizar cabeçalho/permissões; corrigido.
4. Handler de ações de amigos chamava o resultado de `run(...)` como função; corrigido.
5. Destaques não incluíam contagem de comentários para o modal; subconsulta acrescentada.
6. Limites iniciais de comentários/DM eram baixos para paginação legítima de 20+ itens; ajustados mantendo limites de abuso (comentários 30/60 s, DMs 40/10 s, curtidas 120/60 s).
7. Testes legados precisaram criar o primeiro administrador via API de setup e deixar de comparar campos novos de perfil com igualdade estrita; nenhuma autorização foi enfraquecida para testes.
8. Scripts de validação legados precisavam de bootstrap administrativo no banco temporário; ajustados com `validacao/apoio.py` e mantiveram os fluxos anteriores.

## 10. Limitações restantes

- Presença online depende de conexão WebSocket ativa; sessão aberta sem conexão social (por exemplo, cliente de API puro) aparece offline por definição. O portal mantém a conexão social automaticamente para contas logadas.
- Não há criptografia de ponta a ponta para DMs; o operador técnico com acesso ao arquivo SQLite pode ler os dados. A administração do portal só acessa evidência de DM por denúncia e com registro de auditoria, mas isso não impede acesso direto do operador ao banco/backups.
- Não há exclusão automática de conta ou de DMs pela interface; encerramento/remoção depende do operador via Contato/SQLite/backups, conforme documentado.
- Notificações em tempo real usam WebSocket por sessão; múltiplas abas recebem o evento e deduplicam por id, mas não há servidor de notificações externo nem Web Push.
- Limites de frequência são em memória por processo, como no restante do projeto; não há múltiplas instâncias.
- Bloqueios entre contas não escondem a existência pública de perfis, mas removem amizade/interações e filtram publicações/comentários; o bloqueado não recebe indicação explícita de bloqueio.
- A busca de usuários públicos usa `instr` no nick normalizado, sem ranking textual avançado.
- O painel administrativo não oferece personalização geral do servidor, criação de outros administradores pela interface (apenas CLI local `moderator`) nem exclusão física de contas.
- Compatibilidade de navegador continua validada em Chrome/Edge (Chromium); Firefox/Safari não foram executados.
- Produção atrás de proxy TLS/CDN continua exigindo configuração e validação próprias; não houve deploy público.
- O banco principal recebe as migrações pendentes (inclusive 005) ao reiniciar o servidor; backup automático é criado nesse momento.

## 11. Evidências de persistência e integridade

- Teste de upgrade 003→004 com dados legados preservou amizade, comentário, desenho/publicação, criou `user_privacy` para usuários existentes e passou em `PRAGMA foreign_key_check`.
- Testes de reinício real/novo app com o mesmo SQLite confirmaram persistência de DMs, amizades, sanções, auditoria, ranking/histórico e sessões/registros existentes; dados da partida continuam preservados como antes.
- Teste de concorrência do setup confirmou exatamente um administrador e respostas 409 nas demais tentativas; teste de solicitações simultâneas confirmou uma única linha pendente.
- `PRAGMA integrity_check`/`foreign_key_check` permanecem sem falhas nos bancos temporários e no banco principal (somente leitura durante a auditoria; schema 3 até o reinício operacional).
- Nenhum dado de teste foi gravado no banco principal; scripts de validação e testes usam `TemporaryDirectory`.
- `Web archive` preservado sem alterações.

## 12. Estado de prontidão

A versão 0.7.0 foi validada localmente com 81 testes automatizados e roteiros de navegador em Chrome e Edge. O projeto permanece local/independente, sem deploy, publicação ou divulgação pública. Antes de uso continuado, reiniciar o servidor para aplicar as migrações pendentes (inclusive 005, com backup automático). As limitações acima devem ser consideradas na operação.

## 13. Revisão pós-0.7 — promoção de moderador e conta reservada SISTEMA

- **Promoção/remoção de moderador:** o painel administrativo ganhou `POST /api/v1/admin/users/{id}/promote` e `/demote`, com botões “Tornar moderador”/“Remover administração”. Só conta administrativa ativa, com justificativa, CSRF/Origin e limite pode promover outra conta `user` ativa ou remover outro moderador; autodemissão é proibida, conta suspensa/desativada não é promovida, e o papel é lido do SQLite a cada requisição (acesso ao painel efetivo imediatamente). Ações `promote_user`/`demote_user` são auditadas. Cobertura: `tests/test_admin_stage9.py::test_promote_and_demote_moderator_permissions` e fluxo de navegador Chrome/Edge em `validacao/social_0_7.py`.
- **Conta reservada SISTEMA (schema 5, migração 005):** criada por `005.sql` como usuário `role='user'`, hash inutilizável, privacidade restritiva; protegida contra cadastro/login/reset/convite/bloqueio/amizade/promoção/sanção e excluída de buscas/estatísticas/lista administrativa. `revival/system.py` formata e persiste as mensagens automáticas.
- **Mensagens automáticas de denúncias:** toda decisão de caso `kind='report'` — rejeitada, aceita/resolvida, publicação ocultada/restaurada, comentário removido/restaurado, suspensão/reativação, dentre outras — envia DM persistente do `SISTEMA` ao autor com protocolo, resultado e justificativa, além de notificação WebSocket em tempo real. O fluxo legado `/cases/{id}/resolve` também notifica; contato/sugestão/disputa não. O autor não pode responder à conta reservada. Cobertura em `tests/test_system_messages.py` e verificação visual da conversa SISTEMA em `validacao/social_0_7.py`.
- **Validação:** 81 testes `unittest` (`-W error`), Chrome/Edge em `social_0_7.py`, regressão `funcional.py`/`compatibilidade.py`; banco principal não contaminado (schema 4 com duas contas moderadoras na última leitura; 005 aplicada no próximo reinício com backup).
