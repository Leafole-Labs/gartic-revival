# Motor multiplayer • contrato v1

**Etapa 5.** Estado final e resultados P14 (15 min, 10 salas × 8 participantes) em [STATUS_FINAL.md](STATUS_FINAL.md). Implementação em [engine.py](revival/engine.py), [rooms.py](revival/rooms.py) e [websocket.py](revival/websocket.py). O [contrato operacional](FUNCIONALIDADES.md) detalha as diferenças. Cada conexão conserva 128 recibos recentes. A reconexão restaura o quadro inteiro. O limite de saída usa timeout de escrita. A indisponibilidade de gravação no fechamento pausa o jogo até a recuperação. Silenciar é uma preferência local da aba.

A2 documenta Canvas, multiplayer e Ajax. A1–5 exibem campos de tema, dificuldade, meta, tempos, ferramentas, disponibilidade, senha e jogadores. I sugere turnos separados por intervalos. **Todo o protocolo, valores e regras abaixo são R**, inclusive WebSocket. Não existe partida salva para validar regras históricas.

## Sala e configuração

Padrão é sala pública permanente com um tema, sem senha, 8 vagas, meta 100, desenho 90 s, intervalo 10 s, dificuldade todas e ferramentas completas. Criadas persistem até arquivamento. Nome de 3–40 caracteres, 1–5 temas ativos, dificuldade todas ou nível 1–3, 2–12 vagas, meta 50–500, desenho 30–180 s, intervalo 5–30 s. Básico permite lápis, cor, espessura e borracha. Completo acrescenta desfazer e limpar. Sala privada exige identificador aleatório e senha de 8–128 caracteres. Link não inclui senha. Arquivar interrompe partida sem classificação. Remoção pelo dono bloqueia reentrada por 10 min. Dono ausente não interrompe o jogo. M gerencia padrão.

Salvar exige pelo menos dez respostas normalizadas diferentes compatíveis por tema. Revalidar ao iniciar. Partida congela configuração e banco elegível em memória. Alteração editorial vale na próxima partida. Sala insuficiente fica em espera com motivo visível.

## Máquina de estados

```mermaid
stateDiagram-v2
    [*] --> Espera
    Espera --> Contagem: dois prontos
    Contagem --> Espera: quórum perdido
    Contagem --> Desenho: passam 5 s
    Desenho --> Intervalo: acertos completos ou prazo ou abandono
    Intervalo --> Desenho: próximo da fila
    Intervalo --> Resultado: meta ou limite
    Desenho --> Interrompida: perda definitiva de quórum
    Intervalo --> Interrompida: perda definitiva de quórum
    Resultado --> Espera: após 10 s
    Interrompida --> Espera: limpar estado
```

1. Admissão HTTP valida sessão, proteção, bloqueio e capacidade na fila da sala. Reserva expira em 10 s sem WebSocket. Um principal ocupa uma única sala. Nick G segue a sintaxe de F02, é único entre presentes e não pode coincidir com conta. Uma conexão ativa por principal. Nova conexão autenticada substitui a antiga por geração. Eventos da conexão substituída são ignorados.
2. Após sincronização, jogador marca Pronto. Dois prontos conectados iniciam contagem. Só prontos formam elenco inicial, em ordem de admissão. Os demais e novos ingressos assistem sem desenhar ou responder e podem entrar na próxima partida. Reserva e espectadores contam no limite. Zerar prontidão ao retornar à espera.
3. Um ciclo percorre a fila inicial uma vez. Cada turno corresponde a uma rodada persistida. Pular ausentes na sua vez, sem reposição. Sortear tema uniforme entre elegíveis com respostas ainda não usadas, depois palavra uniforme com gerador do servidor. Ao esgotar respostas, reiniciar conjunto evitando repetição imediata. Guardar termo e forma normalizada da rodada. Só o desenhista recebe a palavra. Outros recebem tema e tempo, sem lista de alternativas, identificador da palavra ou texto em metadados.
4. Limpar quadro e acertos, iniciar relógio. Terminar ao atingir prazo ou quando todos os demais jogadores ainda no elenco acertarem. Ausência temporária não reduz o conjunto. No último acerto, fechar antes de processar outro comando. Revelar palavra, motivo, pontos e quadro final após confirmação no SQLite. Intervalo bloqueia traços e respostas, mantém conversa.
5. No fechamento da rodada, verificar se alguém ativo atingiu a meta ou se terminou o quinto ciclo. Em qualquer dessas condições, classificar os membros sem abandono por pontos, número de acertos e depois ordem inicial. Com zero acertos válidos no jogo, encerrar sem vencedor. Gravar o resultado nesse fechamento e exibi-lo por 10 s após o intervalo. Caso o jogo continue, avançar na fila após o intervalo. Se todos os restantes da fila estiverem ausentes, aguardar reconexão ou expiração sem girar em laço.
6. Com menos de dois membros definitivos do elenco, interromper, cancelar turno aberto, manter histórico, sem vitória ou crédito global. Uma saída após rodada decisiva já gravada não invalida o resultado. Fixar vencedor e estado final na transação decisiva, exibindo o intervalo antes do resultado. Partida concluída nunca reabre.

## Desenho e sincronização

Quadro branco lógico 640×480. Coordenadas inteiras de 0 a 639 e 0 a 479. Paleta fixa de 20 cores, espessuras 2, 4, 8, 16 e 32. Borracha usa branco. Segmentos retos com união e ponta redondas. Clique isolado gera ponto. Pointer Events convertem escala local em coordenadas lógicas. Caneta, toque e mouse compartilham o protocolo.

- Início com ferramenta, cor, espessura e primeiro ponto. Lotes de até 32 pontos a cada 40 ms, fim explícito. Um traço aberto por vez. Validar autoria, geração, partida, rodada, prazo, sequência, limites e ferramenta. Servidor atribui ID do traço e ordem. Descartar campos extras. Prévia local provisória é reconciliada com eco aceito. Sem imagens, HTML ou comandos arbitrários. O balde de tinta é a operação `fill` (`color`, `points` com um ponto), gravada no quadro como `[color, 0, [[x,y]]]` e aplicada por flood fill sobre o quadro renderizado; permitida em ferramentas básicas e completas, sujeita aos mesmos limites e ao undo no modo completo. No modo completo, `undo` move a última operação para uma pilha de refazer e `redo` restaura a última operação desfeita; uma nova ação (`begin`/`fill`) limpa a pilha de refazer, `clear` zera quadro e histórico reversível e a reconexão reinicia a pilha de refazer.
- Desfazer remove último traço completo desde a última limpeza. Limpar exige confirmação e zera histórico reversível. Fechar traço aberto em queda ou fim. Limites por turno de 500 traços, 20 mil pontos e 512 KiB serializados, incluindo operações removidas. Ao atingir limite, preservar quadro, sinalizar e bloquear mais desenho.
- Ao entrar ou detectar lacuna, receber fotografia lógica com operações visíveis, traço aberto, versão, placar, fase, prazo e últimas 30 mensagens permitidas. Enviar em blocos de até 32 KiB, aplicar apenas após bloco final, depois deltas posteriores. Um único estado canônico por sala. Histórico completo das operações aceitas da rodada válida vai ao SQLite no fechamento.

## Respostas, conversa e pontos

Canal Responder só para adivinhador conectado do elenco ainda sem acerto. Canal Conversa para presentes, inclusive espectadores. Texto simples, aparado, 1–60 caracteres na resposta e 1–240 na conversa. Normalizar por decomposição Unicode NFD, remoção de marcas, minúsculas pt-BR, substituição de pontuação e espaços consecutivos por um espaço, aparar. Rejeitar resultado vazio. Aceitar apenas igualdade integral. Sem aproximação ou sinônimos na v1. Exemplo de teste, “PÃO-de-ló” equivale a “pao de lo”.

Erros ficam privados. Acerto anuncia o nick sem ecoar texto. Durante desenho, bloquear conversa do desenhista e de quem acertou. Bloquear mensagens contendo a resposta normalizada como sequência de palavras. O filtro não impede combinação externa entre jogadores. Conversa tem denúncia e silenciamento local. Respostas não alimentam a busca.

Se D é duração em ms e R é tempo restante no recebimento pelo servidor, cada primeiro acerto dá **10 + piso(10 × R / D)** ao autor e **5** ao desenhista. Em 90 s, acerto após 36 s rende 16 e 5. Com dois acertos em 36 s e 72 s, adivinhadores recebem 16 e 12, desenhista 10. Prazo é exclusivo. Acerto exatamente no prazo vale zero e é recusado. Pontos exibidos antes do fechamento são provisórios.

Só contam para F09 partidas concluídas em salas padrão com pelo menos dois usuários confirmados no elenco inicial. Apenas U que terminam sem abandono recebem crédito global. G recebe placar local e pode vencer sem transferir a vitória. A vitória pertence ao tema único da sala padrão. Anulação administrativa exclui toda a partida das agregações. Jogos criados permanecem no histórico.

## Falhas e integridade

- Queda reserva assento por 30 s, sem parar relógio. Reconectar com a mesma sessão recupera identidade, papel, palavra apenas se autorizada e acertos. Saída explícita, expulsão ou expiração encerra participação imediatamente. Não admitir retorno ao elenco até a próxima partida.
- Desenhista ausente pode retornar até o menor prazo entre tolerância e fim do turno. Se abandonar definitivamente antes do fim, fechar antecipadamente com acertos já aceitos, ou sem pontos se nenhum. Se o tempo acabar primeiro, aplicar regra normal. Se só restar um conectado, a rodada pode expirar, mas o próximo turno espera dois conectados. Expiração que reduz elenco abaixo de dois prevalece sobre fechamento ainda não confirmado.
- Relógio monotônico e fila serial por sala. Ordenar por instante de recepção e sequência interna. Antes de qualquer comando processar prazos vencidos, inclusive tolerâncias. Relógio do cliente apenas anima a contagem. Repetição do mesmo ID devolve o mesmo recibo enquanto a sessão de jogo existir. ID diferente não contorna unicidade do acerto.
- Persistir rodada, respostas, desenho, créditos e eventual vencedor em uma transação. Bloquear avanço durante gravação. Falha transitória mantém lote idempotente por até 5 s. Falha permanente congela sala e sinaliza indisponibilidade até recuperação. Em reinício, jogos abertos passam a interrompidos. Perde-se o turno volátil, sem reconstruir pontuação por dados do cliente. Consultar [modelo](DATABASE.md) e [transporte](ARQUITETURA.md).
