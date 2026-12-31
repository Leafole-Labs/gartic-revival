# Etapas 5 e 6 • operação e contrato do revival 0.6.0

A Etapa 6 manteve o contrato abaixo e integrou os módulos entre si; a Etapa 7 executou a campanha de testes sem alterar o contrato. Os relatórios estão em [INTEGRACAO.md](INTEGRACAO.md) e [TESTES_COMPLETOS.md](validacao/TESTES_COMPLETOS.md). Todas as decisões desta etapa são R. As fontes históricas A e as inferências I permanecem nos [requisitos](ESPECIFICACAO.md). Este documento descreve o que roda localmente e prevalece sobre exemplos de rotas planejados para versões futuras.

## Uso local

1. Instale as dependências do [README](README.md). Inicie com `python -m revival` no ambiente virtual. O servidor escuta em `0.0.0.0:8080` por padrão (aceita `127.0.0.1`, `localhost`, `0.0.0.0` e o IP local com validação same-origin; use `REVIVAL_HOST=127.0.0.1` para restringir ao próprio PC). Abrir `http://127.0.0.1:8080/` ou o endereço configurado em `REVIVAL_ORIGIN`.
2. Para jogar sem conta, abrir duas sessões independentes, por exemplo janela normal e anônima. Escolher a mesma sala, preencher nicks diferentes e jogar. Cada participante marca Pronto. Abas com o mesmo cookie representam a mesma pessoa. A última conexão assume o assento.
3. Para criar uma conta, usar Cadastro. O cadastro fica **ativo imediatamente, sem confirmação de e-mail**; basta entrar com nick e senha. Contas antigas ainda marcadas como pendentes são ativadas automaticamente no primeiro login. O e-mail identifica a conta para **recuperação de senha**: no modo padrão (`GARTIC_EMAIL` ausente/`NO`), o operador lê o novo arquivo em **data/mailbox** ou no diretório REVIVAL_MAILBOX, cuja primeira linha identifica o destinatário e a segunda contém o link; entregar o link somente ao titular. Com `GARTIC_EMAIL=YES` no `.env` (ou ambiente), a opção **Esqueci minha senha** aparece no login e o link é enviado por SMTP ao e-mail cadastrado usando `GARTIC_EMAIL_SMTP_SERVER`, `GARTIC_EMAIL_SMTP_PORT`, `GARTIC_EMAIL_SMTP_LOGIN` e `GARTIC_EMAIL_SMTP_PASSWORD`; o texto de Privacidade informa que o link chega à caixa de entrada (ou spam) do e-mail da conta. Com e-mail desligado (`GARTIC_EMAIL` ausente/`NO`), a opção **Esqueci minha senha** não é exibida e o texto de Privacidade não menciona caixa local nem links de recuperação; o endpoint local de caixa permanece apenas como compatibilidade de API, sem entrada na interface. A pessoa abre o link e redefine a senha. O link usa fragmento removido pelo navegador e enviado em POST, sem token na URL da requisição HTTP.
4. No modo padrão, o transporte é uma caixa de arquivos local, sem SMTP e sem comprovação automática de controle de um endereço externo. O operador tem acesso aos links e deve proteger o diretório, sobretudo no Windows, onde as ACLs herdadas determinam o acesso. O modo SMTP é opcional, exige as quatro variáveis e usa STARTTLS quando anunciado (ou SSL na porta 465); falha de envio retorna 503 sem deixar token ativo. O `.env` na raiz é lido automaticamente quando existe, sem sobrescrever variáveis de ambiente; `.env.example` é o modelo.
5. Uma conta ativa pode criar sala, editar sala vazia, distribuir o link da sala e comunicar a senha separadamente. Proteção por senha é opcional na pública e obrigatória na privada. Info Sala mostra o link. A sala padrão é gerenciada pelo moderador. Responsáveis podem remover participante por dez minutos. Uma sala encerrada fica arquivada.
6. Praticar funciona sem partida. Exportar PNG funciona sem conta. Uma conta pode salvar cada versão como desenho independente. Em Meus desenhos, abrir cópia ou publicar. O desenho de uma partida pública pode ser publicado pelo artista depois que a partida terminar. O título vem da palavra. Retirar uma publicação não apaga a obra do autor.
7. O operador pode parar o servidor e executar `python -m revival moderator NickConfirmado` no ambiente virtual. Reiniciar e entrar nessa conta. Em Moderação, revisar chamados e registrar decisões. Não há credencial de administrador predefinida. A promoção usa a trava do banco. Os testes promovem contas apenas em bases descartáveis.

## Módulos

|Arquivo em revival/|Responsabilidade|
|---|---|
|app.py, routes.py, services.py|Ciclo da aplicação, páginas e diagnóstico, tarefas, conexões e recursos compartilhados|
|api.py, util.py|Contexto da requisição, JSON, acesso, validação, limites por ação e respostas de erro|
|accounts.py, auth.py, mailer.py|Identidade, Argon2id, tokens, caixa local, envio SMTP opcional, sessões, perfil editável e avatar|
|rooms.py|Consulta, configurações, senha, admissão, reserva, saída, bloqueio e arquivamento|
|engine.py, websocket.py|Máquina de estados, temporizadores, envio privado e comum, controle de autoria e gravação dos resultados|
|drawing.py|Limites e formato dos traços do Canvas e das obras persistidas|
|community.py|Classificação derivada, perfis públicos, histórico, murais, busca, denúncias e decisões|
|database.py, migrate.py, migrations/|WAL, escritor único, leituras, migração, recuperação e backup|
|static/js/|client para HTTP e diálogos, portal para navegação, layout/home/internal para estrutura, identity para contas e fila, lobby para salas, paint para Canvas, game para WebSocket e gallery para murais e classificação|

## API HTTP ativa

Prefixo /api/v1. O navegador começa por GET session e mantém os cookies. A escrita exige Origin igual à origem do servidor e X-CSRF da sessão. A autenticação troca o cookie e o token CSRF. JSON por padrão, exceto avatar binário. A página de diagnóstico mantém /health e GET diagnostics.

|Método e recurso|Efeito|
|---|---|
|GET session, DELETE session, GET me|Abrir sessão anônima, sair ou consultar identidade atual|
|GET availability?nick=, POST users, POST sessions|Consultar disponibilidade, cadastrar (conta já ativa, sem confirmação de e-mail) e entrar; contas legadas pendentes são ativadas no login|
|POST confirmations, confirmations/resend, resets, resets/confirm|Compatibilidade legada de confirmação por token e fluxo de solicitar/concluir redefinição de senha; `resets` responde `delivery: local` ou `email` conforme `GARTIC_EMAIL`|
|PATCH me, POST me/avatar|Alterar nome ou senha com credencial atual, substituir imagem pela conta autenticada|
|GET users/{nick}, users/{nick}/avatar, search?q=|Perfil e histórico público, PNG convertido, pesquisa de nick|
|GET categories, rooms, rooms/{chave}|Catálogo, listagem com q e category opcionais, acesso pelo link. Senhas e hashes nunca são devolvidos|
|POST rooms, PATCH ou DELETE rooms/{chave}|Criar, editar com revision e arquivar|
|POST rooms/{chave}/join, /leave, /kick|Reservar lugar, sair, remover com motivo|
|GET ranking|period day/week/month/year/all em UTC, metric points/wins, category, q e page|
|GET drawings, GET drawings/{id}, POST drawings|Listar desenhos próprios, carregar operações permitidas e salvar desenho livre; a página Meus Desenhos exporta cada desenho em PNG ou JPEG (640×480)|
|GET games/{id}/drawings|Após uma partida encerrada (`finished`), listar somente os desenhos feitos pelo próprio jogador naquela partida (rodada, palavra e operações) para revisão e cópia para Meus Desenhos|
|GET posts, POST posts, DELETE posts/{id}|Filtrar por kind free/game/all, q, nick e page, publicar ou retirar|
|POST cases|report por targetUser, message, room ou post. Também contact, suggest e dispute. Devolve protocolo|
|GET cases, POST cases/{id}/resolve|Moderador consulta fila e registra resolve, reject, hide, disable, addWord ou disableWord conforme alvo|

Paginação por **page** iniciando em 1, até 20 linhas por página nas consultas paginadas. A listagem de salas retorna o conjunto acessível para filtro imediato. As abas e a busca local não tornam privadas as linhas públicas. O portal atualiza a ocupação a cada 15 segundos. O ranking soma créditos por participante e jogo antes de agregar vitórias. Resultados privados, salas criadas, desistências, partidas interrompidas e partidas padrão sem dois usuários confirmados no início não geram créditos globais.

## Transporte de jogo

WebSocket /ws/v1 com Origin e cookie da sessão. Em até cinco segundos, enviar sync com v=1, csrf e room igual à chave pública da admissão. Sem room, o modo diagnóstico oferece ping/pong. O servidor vincula o membro à identidade, sem aceitar IDs de usuário ou placares no comando.

- Ações de jogo incluem v=1, type, seq inteiro crescente por conexão e round atual para traços e palpites. Cada comando aceito recebe ack. Uma repetição idêntica entre os 128 últimos comandos aceitos da conexão recebe o mesmo ack sem aplicar a ação outra vez. Reuso da sequência com outro conteúdo é recusado. Não há repetição automática de comandos. O cliente reconectado recupera uma fotografia completa.
- Cliente envia ready para alternar prontidão, chat e guess com text, begin com color, width e points, points para continuar, end, fill com color e points (um ponto), undo, redo e clear. O balde (`fill`) é aceito nas ferramentas básicas e completas e é reproduzido por flood fill na renderização do quadro; no quadro lógico fica registrado como `[color, 0, [[x, y]]]`, conta como um traço/ponto e pode ser desfeito/refeito no modo completo. Cores são índices 0–19, branco funciona como borracha. Coordenadas são inteiros em 640 × 480. Máximo de 32 pontos por lote, 500 traços, 20 mil pontos e 512 KiB por rodada. Ferramentas básicas não permitem desfazer, refazer ou limpar. No modo completo, `undo` move a última operação para a pilha de refazer, `redo` restaura a última operação desfeita (com `stroke` no evento), uma nova ação (`begin`/`fill`) limpa a pilha de refazer e `clear` limpa quadro e histórico reversível; a reconexão zera a pilha de refazer no servidor e no cliente.
- Servidor envia snapshot, mensagens recentes, board em fragmentos, state e ready de conexão. Entradas subsequentes recebem versões de estado, operações aceitas, chat, hide, answer privado e error. A palavra só integra a projeção do artista até a revelação. Durante o turno, palpites errados ficam privados. Bloqueiam-se a conversa do artista e de quem acertou e o envio literal da palavra.
- A contagem inicial dura 5 s. O servidor usa relógio monotônico, seleção com secrets, tolerância de ausência de 30 s e reserva inicial de 10 s. O placar durante a rodada é provisório. Uma falha operacional no fechamento mantém o lote em memória e coloca a sala em saving se a tentativa imediata não resolver. A cada cinco segundos o motor tenta novamente sem revelar a palavra aos adivinhadores durante a pausa. A transação final grava respostas, créditos e desenho, e, se for decisiva, grava o vencedor. Reinício interrompe partidas abertas, libera assentos e preserva resultados confirmados. Não há retomada de turno após queda do processo. Ao final de uma partida concluída, na fase de resultado (e enquanto a sala aguarda a próxima), aparece o botão **Revisar Desenhos**: ele lista apenas os desenhos feitos pelo próprio jogador naquela partida, cada um com Canvas e, somente para conta autenticada, o botão **Salvar em Meus Desenhos**, que cria uma cópia livre via `POST /drawings` (limites de 100 desenhos/16 MiB por conta). Convidado sem conta pode revisar os próprios desenhos, mas o botão de salvar não aparece.
- As fórmulas, os limites de sala e o desempate constam em [GAME_ENGINE.md](GAME_ENGINE.md). Em vez de difundir imagens, o cliente reaplica as operações autorizadas. O desenho livre utiliza o mesmo formato em lista de traços, cada traço com cor, largura e lista de pares de coordenadas.

## Segurança e capacidades

- Argon2id, sessão com digest, confirmação legada válida por 24 h e recuperação por 30 min, consumo único em transação. Redefinição revoga sessões. O banco não guarda tokens brutos. A caixa local mantém o segredo até uso ou limpeza, com expurgo periódico de links invalidados; não incluir a caixa em pacotes públicos. No modo SMTP, o remetente é `GARTIC_EMAIL_SMTP_LOGIN`, o destinatário é o e-mail cadastrado e o corpo contém apenas o link e orientação de expiração; a senha SMTP nunca é gravada em logs. O `.env` contém segredos quando o modo SMTP está ativo e deve ter permissão restrita.
- Pillow 13.0.0 apenas para avatar. Entrada GIF, JPEG ou PNG até 2 MiB e 4 megapixels. Primeiro quadro, nova imagem PNG sem metadados, máximo 256 × 256. O cadastro aceita avatar em base64, atualização recebe bytes. A API não publica o arquivo enviado. Murais aceitam somente operações validadas. Desenhos livres limitados a 100 registros e 16 MiB por conta. Obras de rodadas dependem da retenção de histórico e dos limites por rodada.
- Limites de tentativas, mensagens e operações são locais ao processo. A moderação permite ocultar mensagens e obras, desativar contas, aceitar ou recusar sugestões e registrar decisões com motivo em case_actions. Contato registra pedido no servidor. Não há resposta por e-mail automática, painel de recursos ou sanções temporárias completas.

## Verificação e limites

Comandos na raiz em PowerShell

```powershell
.\.venv\Scripts\python -W error -m unittest discover -s tests -v
python validacao/funcional.py
```

O segundo comando requer Chrome e Playwright no Python de validação. Ele abre um servidor em porta temporária com SQLite e caixa descartáveis. Simula cadastro com ativação imediata, login, prática, publicação e consulta por outro visitante. Duas sessões reais entram na mesma sala. O teste lê pixels do quadro do adivinhador antes e depois da recarga, confere a ocultação da palavra, envia mensagem, acerta e verifica os pontos. O ensaio separado validacao/navegador.py usa um servidor já em execução e verifica 30 combinações de página e largura.

A suíte de 67 testes inclui uma partida com dois usuários ativos e WebSockets reais, quatro turnos com avanço controlado de relógio e meta de teste de 50 pontos, oito créditos totalizando 100 pontos, classificação e retorno à espera. Outro teste conecta três clientes e cobre espectador, queda e perda de quórum. Há testes de concorrência na última vaga, promoção de moderador, reinício, migração com backup, falhas de integridade, duplicidade de cadastro, bloqueio, expiração de token, upload e retirada de publicação. A Etapa 6 acrescentou `tests/test_integration.py` com os cenários A–E de integração entre contas, salas, motor, WebSocket, SQLite e comunidade, além do teste de processo em `tests/test_recovery.py`. A Etapa 7 acrescentou 24 testes de segurança, concorrência, regras do motor, limites UTC do ranking, entradas inválidas e resiliência; a Etapa 8 acrescentou o teste de `REVIVAL_TRUSTED_PROXY` e ampliou a validação de prática/exportação; os ajustes posteriores acrescentaram testes de cadastro ativo sem confirmação de e-mail/ativação de conta legada, aviso legal/ausência de copyright e propagandas, leitura de `.env` e entrega de recuperação por SMTP (incluindo falha e SSL). Os resultados, a matriz e as limitações estão em [TESTES_COMPLETOS.md](validacao/TESTES_COMPLETOS.md), [resultados_p14.json](validacao/resultados_p14.json) e [STATUS_FINAL.md](STATUS_FINAL.md).

Escopo ainda aberto para revisão nas próximas etapas: ensaio contínuo de 15 min da matriz P14, ensaios físicos de falha de disco além das falhas simuladas, controle de retenção global, transporte externo de e-mail, idempotência geral HTTP, restauração de deltas sem fotografia completa, comentários, amizades, recados, fluxos editoriais ampliados, compatibilidade Firefox/Safari e validação de produção atrás de proxy TLS. A integração da Etapa 6 está consolidada em [INTEGRACAO.md](INTEGRACAO.md); as Etapas 7 e 8 foram concluídas e o estado final está em [STATUS_FINAL.md](STATUS_FINAL.md).
