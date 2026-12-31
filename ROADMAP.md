# Plano de entrega e critérios de conclusão

Etapas 1 a 8 e o ciclo 0.7 (recursos sociais, privacidade, legal e administração) aprovados/concluídos. **Ajustes posteriores autorizados:** cadastro ativo imediatamente sem confirmação de e-mail (contas pendentes legadas ativadas no primeiro login), remoção das propagandas externas (banner StopotS, imagem Gartic Phone, “Notícias do acervo”, “Jogue também”, popup/`gartic.io`) e do copyright `Gartic.com.br`, aviso legal no rodapé, leitura automática de `.env` e recuperação de senha por SMTP quando `GARTIC_EMAIL=YES`. Suíte atual: **81 testes**. Estado consolidado em [STATUS_FINAL.md](STATUS_FINAL.md). Sem deploy público, publicação ou divulgação.

Ajustes pós-Etapa 8 • Cadastro sem verificação de e-mail (teste dedicado e contas legadas `pending` ativadas no login); propagandas externas removidas; rodapé com “Esse é um projeto independente e não tem ligação com o Gartic da onrizon.” e sem copyright `Gartic.com.br`; `.env` opcional na raiz lido automaticamente com prioridade do ambiente; `GARTIC_EMAIL=YES` lê `GARTIC_EMAIL_SMTP_SERVER/PORT/LOGIN/PASSWORD`, envia o link de recuperação por SMTP (STARTTLS ou SSL na porta 465) e altera o texto de Privacidade para informar caixa de entrada/spam do e-mail cadastrado; padrão local preservado. Validação em Chrome/Edge (fluxo funcional, 30 layouts, compatibilidade/XSS/falha do ranking, privacidade no modo e-mail), **67 testes aprovados** em 121,588 s e instalação limpa temporária com 67 testes em 147,688 s e leitura real de `.env`. Escuta padrão `REVIVAL_HOST=0.0.0.0` com validação same-origin por Host/`REVIVAL_ORIGIN` (e opção `127.0.0.1` restrita).

Etapa 8 • Finalização: **61 testes automatizados aprovados** com `-W error` (inclui teste de `REVIVAL_TRUSTED_PROXY`); P14 contínuo de **15 min** aprovado com 10 salas × 8 participantes (585 rodadas, 70 partidas concluídas, eco p95 8,54 ms, fase p95 245,63 ms, 0 créditos duplicados, 0 divergências após 120 ressincronizações, RSS 57,9→62,8 MiB e handles 378→364); fluxo funcional, 30 layouts e compatibilidade aprovados em Chrome 159 e Edge 159, agora incluindo exportação PNG e reabertura de cópia; instalação limpa em diretório temporário com `.venv` novo, `requirements.txt`, backup/restauração e 61 testes aprovada. A faixa/popup que abria `gartic.io` e o link do rodapé foram removidos a pedido. Proxy reverso ganhou `REVIVAL_TRUSTED_PROXY` opt-in (X-Forwarded-For só do proxy configurado, último IP válido). Banco principal e `Web archive` intactos; versão mantida em 0.6.0.

Etapa 7 • Testes completos: **60 testes automatizados aprovados** com `-W error` (36 anteriores + 24 novos de segurança, concorrência, motor, ranking UTC, entradas inválidas e resiliência), 0 falhas; fluxo funcional completo, 30 layouts responsivos e compatibilidade/teclado/XSS/falha do ranking aprovados em Chrome 159 e Edge 159; carga progressiva aprovada até 80 WebSockets em 10 salas por 20 s (eco p95 7,44 ms, fase p95 241,24 ms, 10/10 quadros e estados coerentes). Nenhum defeito da aplicação foi confirmado; P14 contínuo de 15 min, Firefox/Safari, toque físico e falha física de disco permanecem não executados. Banco principal e `Web archive` intactos.

Etapa 6 • Integração verificada com 36 testes automatizados (incluindo partida com dois clientes WebSocket, salas públicas/privadas, bloqueio, moderação, reinício real do processo e restauração de backup), 5 cenários de integração A–E e validação em Chrome com dois perfis independentes. O portal passou a usar dados reais em contas, salas, murais, busca, ranking, moderação e contato; a caixa local, os backups e o diagnóstico permanecem locais. Nenhuma migração nova foi criada: schema 2, 26 tabelas, 780 termos. O banco principal do projeto não foi alterado nem populado pelos testes. Permanecem a queda sem retomada de turno, a fila de gravação `saving` sob indisponibilidade persistente de disco, o limite por IP atrás de proxy e a matriz ampliada da Etapa 7.

Etapa 5 • Verificados cadastro e confirmação por caixa local, login, redefinição, perfis, salas, partidas por WebSocket, Canvas, chat, reconexão, prática, classificação, murais e controles de moderação. Os 28 testes automatizados e a execução em duas sessões Chrome usam bancos temporários. Migração 002 aplicada com backup no banco do projeto, 780 termos e integridade conferida. Os registros de demonstração da etapa anterior não alimentam as consultas. Permanecem em aberto a matriz completa P01–P14, ensaio de carga, falhas de disco e funções sociais complementares. A entrega é local, sem serviço externo de e-mail.

Interface verificada no Chrome em seis larguras, com navegação, validação local, filtros, abas, modais e demonstrações identificadas. O diagnóstico passou para /diagnostico/. Suíte de 19 testes aprovada. [Capturas, diferenças e limites](validacao/INTERFACE.md). Contas, salas, murais e classificação ainda não possuem integração funcional no portal.

Verificação da fundação em Python 3.12.10 e SQLite 3.49.1 com 18 testes aprovados. Foram exercitados migração e rollback, persistência, escrita serializada, restrições, backup e restauração, Argon2id, sessões anônimas, erros HTTP, WebSocket e desligamento. Os 148 hashes do acervo foram conferidos. A entrega de tokens por e-mail e os fluxos completos de conta ficaram fora desta autorização. Ver [comandos e limites](README.md). A matriz P01–P14 permanece como plano de integração futura.

## Marcos

|Etapa|Entregas e ordem|Condição para encerrar|
|---|---|---|
|1 • Auditoria|[Relatório](AUDITORIA.md), inventário, dependências|Aprovação recebida. Preservar hashes do acervo|
|2 • Especificação|[F01–16](ESPECIFICACAO.md), [arquitetura](ARQUITETURA.md), [banco](DATABASE.md), [motor](GAME_ENGINE.md), [interface](UI_SPEC.md) e este plano|Revisar decisões R, registrar lacunas e obter autorização para fundação|
|3 • Fundação|Ambiente local, servidor, validação de configuração, migrações, escritor, identidade, sessões e entrega protegida. Catálogo e salas padrão|Banco vazio e atualizado iniciam, segunda execução não duplica dados, migração inválida bloqueia início, backup restaura, sessões revogadas não funcionam|
|4 • Interface|Grade e componentes, home, internas, navegação, estados, Canvas e acessibilidade|Comparar medidas com acervo e verificar matriz de larguras. Somente controles operacionais na versão navegável. Estados isolados em ambiente de teste|
|5 • Funcionalidades|Primeiro F05–08 e motor com relógio controlado. Depois F01–04, F09–12 e F13–16 com dados reais|Cada serviço tem testes positivos, negativos e de autorização. Contrato de eventos validado por papel. Todo requisito tem percurso navegável ou integração pendente explicitamente registrada|
|6 • Integração (concluída)|Ligar HTTP, socket, persistência, projeções, sessões e mídia. Tratar falhas e reconexões|Dois perfis independentes completam partida e conferem totais após reinício. Publicação chega ao mural e à busca. Resolver todas as pendências da etapa 5|
|7 • Testes (executada; aguarda avaliação)|Executar matriz abaixo, repetir falhas corrigidas e conferir acervo|Relatório com versões, resultados e evidências. Nenhuma divergência crítica de autorização, segredo, crédito, integridade ou fluxo obrigatório. Marcar o que não foi executado|
|8 • Finalização (concluída)|Guia de instalação, configuração, contas, operação, limitações, restauração e recuperação|Instalação limpa em diretório temporário aprovada com `requirements.txt`, servidor, backup/restauração e 61 testes; estado consolidado em [STATUS_FINAL.md](STATUS_FINAL.md); 148 arquivos do acervo intactos|

## Matriz mínima de verificação futura

|Caso|Procedimento e resultado observável|
|---|---|
|P01 • F01, F16|Abrir cada destino por teclado e clique, voltar à home, simular falha do ranking. Jogar permanece utilizável. Nenhum link vazio ou pedido de rastreamento|
|P02 • F02–03|Concorrer pelo mesmo nick em maiúsculas e minúsculas. Só um cadastro vence. Confirmar, entrar, sair, repetir token, expirar recuperação, redefinir e recusar cookie antigo em HTTP e socket. Verificar que caixa local é inacessível pela web|
|P03 • F04|Tentar editar terceiro, solicitar amizade duplicada, aceitar, trocar recado, desfazer. Leitor sem vínculo não acessa nem por URL direta|
|P04 • F05–06|Criar pública e privada, filtrar, consultar Info, errar senha, copiar link e disputar última vaga com dez clientes. Uma admissão, nenhuma senha em eventos, logs ou URLs. Bloqueio e expiração liberam vaga corretamente|
|P05 • F07|Com relógio controlado verificar contagem, fila, sorteio sem repetição, papel de espectador, troca de artista, prazo exato, abandono, todos acertam, cinco ciclos, meta, empate e ausência de acertos. Conferir exemplo 16, 12 e 10 do motor|
|P06 • F07|Dois navegadores e espectador com atraso. Traçar, apagar, desfazer, limpar, perder delta e sincronizar. Comparar operações canônicas. Desenho alheio, resposta do artista, alteração de pontos, comando duplicado e de turno anterior não alteram estado. Inspecionar mensagens antes da revelação|
|P07 • F07|Queda por 29 s após detecção preserva assento. Aos 30 s expira. Testar conexão substituída, retorno durante intervalo e perda de quórum. Nenhuma dupla presença ou crédito repetido|
|P08 • F08, F10–12|Praticar sem conta, exportar, salvar como U, reabrir, publicar, comentar, buscar com e sem acento, ocultar e verificar retirada. Impedir publicação de outro autor ou sala privada. Conflito de revisão não perde edição|
|P09 • F09|Comparar razão de créditos e classificação em virada UTC de dia, semana, mês e ano. Separar tema Geral e agregado. Convidado, sala criada, interrupção e anulação não somam. Vitória contada uma vez|
|P10 • F13–15|Denunciar conteúdo acessível, negar evidência privada, disputar atribuição entre moderadores, aprovar sugestão e reclamação. Conferir próxima seleção, histórico da ação e privacidade do protocolo. Simular entrega indisponível e repetir sem duplicar caso|
|P11 • dados|Interromper processo antes e depois do commit decisivo, bloquear escritor, impor falha de gravação, reiniciar e restaurar backup. Sem créditos parciais, partidas abertas órfãs ou FK inválida|
|P12 • qualidade|Testar entradas com marcação, parâmetros inválidos, origem cruzada, upload corrompido, excesso de mensagens e revogação de acesso. Confirmar saída textual, rejeição e recuperação sem afetar outra sala|
|P13 • compatibilidade|Chrome, Edge, Firefox e Safari estáveis disponíveis, desktop e toque, nos tamanhos de UI_SPEC. Registrar versões e plataformas indisponíveis sem inferir aprovação|
|P14 • concorrência|Meta inicial em máquina local documentada de 10 salas com 8 participantes durante 15 min, um artista por sala a 25 lotes/s. Medir p95 de eco abaixo de 250 ms, atraso de fase abaixo de 500 ms, zero créditos repetidos e zero divergência após sincronização|

## Riscos e decisões para revisão

- Não há tela de jogo, lista preenchida nem regras completas. Tempos, pontuação, elegibilidade, ferramentas e permissões são propostas ajustáveis. Novas referências devem ser comparadas por rota e data.
- Faltam fontes e sprites. Registrar diferenças visuais por componente e manter substitutos próprios. Revisar direitos de uso de marca, imagens e conteúdo antes de qualquer publicação externa.
- O catálogo de 26 temas exige curadoria independente. Não extrair nomes de desenhos como respostas oficiais. Verificar volume mínimo por dificuldade antes de habilitar configurações.
- SQLite tem escritor único. Testar contenção e priorizar fechamento de turno. Uma queda perde operações voláteis. A interrupção explícita evita publicar resultados parciais.
- Compartilhamento externo exige revisão de privacidade, retenção, moderação, entrega de e-mails e proteção de rede. A caixa local atende demonstração no mesmo computador.
- Registrar por caso ambiente, preparação, esperado, observado, evidência, responsável e data. Usar resultados aprovado, falhou, bloqueado ou não executado. Uma especificação aprovada não comprova execução.

## Ciclo 0.7 — recursos sociais, privacidade e administração (concluído)

O ciclo 0.7 foi implementado de forma incremental, sem reconstruir o portal nem alterar o acervo. Entregas e critérios atendidos:

- **Setup inicial:** `/` sem administrador mostra a configuração inicial; criação simultânea da primeira conta administrativa resulta em um único vencedor e respostas 409; depois do setup o portal normal abre e o setup não reabre. APIs do portal ficam bloqueadas antes do setup.
- **Social:** amizades (solicitação, aceite, recusa persistida, cancelamento, remoção), busca de usuários, bloqueios e presença por WebSocket real; seguir/entrar na sala com senha, capacidade, privacidade e bloqueios; eventos em tempo real sem recarregar.
- **Galeria:** curtidas/estrelas idempotentes, comentários com paginação/limites/XSS/moderação/denúncia, Destaques da Semana com dados reais e fórmula transparente; bloqueios respeitados.
- **Mensagens privadas:** persistência SQLite, conversas individuais, lista, não lidas, paginação, tempo real, privacidade, isolamento e limites.
- **Privacidade e legal:** seis controles independentes de bloqueio; páginas reais `/termos/` e `/privacidade/` no rodapé; denúncias com evidência privada e preservação de evidências.
- **Administração:** `/admin/` e APIs protegidos no servidor; CSRF/Origin/limites; dashboard; usuários/sanções/reativação/histórico; promoção de outro usuário ativo a moderador e remoção de administração (com justificativa, auditoria e sem autodemissão); moderação de posts/comentários; evidência de DM apenas por caso com auditoria; trilha `admin_audit`; sem listagem indiscriminada de DMs.
- **Banco:** migrações `004.sql` (schema social/privacidade/administração) e `005.sql` (conta reservada `SISTEMA`), schema 5, 32 tabelas; upgrades preservando dados; backup automático; reversão por backup para a reconstrução de `friendships` e remoção manual das tabelas aditivas.
- **Validação:** 81 testes `unittest` com `-W error`; `validacao/social_0_7.py` em Chrome e Edge (incluindo promoção/remoção de moderador e mensagem do SISTEMA após decisão de denúncia); regressão de `funcional.py` e `compatibilidade.py` (inclusive SMTP) em Chrome/Edge; integridade e persistência verificadas em bancos temporários.

Relatório detalhado: [RELATORIO_0_7.md](RELATORIO_0_7.md).
