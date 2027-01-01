# Interface e navegação • referências e decisões

A1 é a referência da home de 2021. A2–5 orientam as páginas internas de 2025. Medidas A vêm de CSS e DOM, sem validação renderizada. Demais composições são R, inclusive a tela de partida. A faixa superior que abria `gartic.io` foi removida a pedido; medidas verticais atuais: home y=297 e internas y=182. O contrato funcional vigente está em [FUNCIONALIDADES.md](FUNCIONALIDADES.md).

## Grade e ordem de leitura

```text
                 conteúdo centralizado 1066 px
┌────────────────────────────────────────────────────────────┐
│ marca • navegação • busca • apps e canal                   │
├──────────────────────────── 734 ──┬─ 26 ─┬──── 306 ────────┤
│ HOME   Jogar e selecionar sala    │      │ conta           │
│        Mural Livre                │      │ último vencedor │
│        Mural do Jogo              │      │ ranking         │
├───────────────────────────────────┴──────┴─────────────────┤
│ notícias • navegação auxiliar • créditos                   │
└────────────────────────────────────────────────────────────┘
```

A1–5 usam corpo sem margem, #conteudo centralizado com 10 px acima, duas colunas de 734 e 306 px. A separação de 26 px resulta da diferença das larguras. R usar dimensões externas estáveis sem deslocamento ao carregar. Em 1366 px, margem de 150 px de cada lado. A1 usa #topoIndex mínimo 1066 px e logoHome2x.png de 458×164 nativos. A2–5 usam #topoInternas e logoGtc10.png de 302×116 nativos. Respeitar proporção, conferir caixa declarada antes de dimensionar. Usar apenas os arquivos fornecidos disponíveis. A barra do arquivo e o quadro de erro ficam fora.

A1 mostra login lateral, busca de sala e dois murais. A2–5 transferem login para balão superior e Jogar para a direita, com o conteúdo da rota à esquerda. A2–5 preveem topo fixo em body.flutuar, reservar 58 px nesse estado. R ativar quando o topo sair da vista e desativar em telas baixas. Nenhuma faixa deve cobrir campos em foco.

## Aparência

|Componente|Contrato|
|---|---|
|Texto A1–5|Arial 13 px, títulos e menus condensados pfdin em caixa alta. R substituir fonte ausente por Arial Narrow, Liberation Sans Narrow e sans-serif com peso forte. Títulos 18–22 px, rótulos 13 px, entrelinha 1,3|
|Base A1–5|Fundo #E8E8E8, rodapé #006BB2. A2–5 topo #007CCE a #005D9B. R caixas claras, borda de 1 px #B7C6D0, raio 5 px, sombra curta, barras azuis, texto #333 e cabeçalhos brancos|
|Ação primária A|Altura declarada 43 px, borda 1 px #E28208, raio 3 px, gradiente vertical #FFBB0F a #FF9009. Hover #FFCE25 no topo. Pressionado #FFB51A, sombra interna de 5 px e borda #8B4D06|
|Ações secundárias R|Cinza claro, contorno visível e texto escuro. Desabilitado sem sombra, acompanhado de motivo. Foco por contorno de 2 px com contraste contra o fundo. Estado ocupado preserva largura|
|Abas e lista A|Aba ativa com texto #333, sombra branca e recorte destacado. Sala selecionada #D9F0FA a #C0D5DE. R incluir marcador e estado anunciado, hover mais claro. Mostrar nome, vagas e cadeado quando necessário|
|Murais A|Home livre, cartão 189 px com imagem 170×140 e margens 10×25. Jogo, cartão 146 px com imagem 130×90 e margem esquerda 27. Interna livre, cartão 189 px com margens 10×21. R encaixar imagem sem distorcer, truncar título com acesso ao texto integral|
|Janelas A e R|A mostra fundo sobreposto, foto, mensagem, Info Sala, fechamento 30×30 e 11×11 nativos. R área clicável mínima 32 px, título e retorno de foco. Escape fecha, Tab permanece no diálogo. Erro e nova tentativa substituem carregamento|

PF DIN, Nunito, IcoMoon, sprites, texturas e miniaturas remotas estão ausentes. R usar tipografia local e criar substitutos próprios para os recursos ausentes, documentando a diferença. Evitar molduras promocionais vazias. Conservar densidade, alinhamento, botões e hierarquia. Nenhum carregamento remoto implícito.

## Caminhos

- A1 Home explícita. R marca sempre volta a /. Cadastro → /cadastro/. Jogo → Aprenda, Regras, Criar Sala e Rank do Dia. Desenhos → Criar Novo (/praticar/) e Destaques do Dia (/destaques/). Contato, Ajude → Sugerir Palavras, Reclamar Palavras e Denunciar, Sobre. Menus abrem por ponteiro, clique ou teclado. Escape fecha. A1 usa área de apps 140×44, internas 114×58.
- Busca superior inicia por nick, busca dos desenhos por desenho. R sugestões navegáveis por setas e Enter. Conta conectada permite perfil e saída. Rodapé com Contato, Regras, Privacidade, ajuda e créditos do projeto. Separar divulgação histórica, apps e canal dos controles locais de partida. Links externos somente com destino verificado e identificado. O link externo do GitHub no cabeçalho permanece em linha única, sem quebrar o rótulo, em páginas internas e em qualquer largura suportada.
- A1 lista de salas 666×172 e botão 255 px. A2–5 lista 257×340 e botão 257 px. Iniciar em Padrão. Trocar aba limpa seleção incompatível. Info Sala apresenta todos os campos de F06, jogadores, link e botão Jogar. Exibir “Carregando...” durante consulta e “Carregando foto...” durante ampliação. Sem seleção, indicar como habilitar Info. Se sala lotar durante confirmação, devolver à lista atualizada.
- A5 cadastro em sequência nome, e-mail, confirmação, nick, senha, confirmação, imagem, informações, aceite e envio. A3 contato com campos de 300 px e mensagem 300×150, links de ajuda antes do formulário. A2 alterna equipe, história e tecnologia. A4 três obras por linha, seis linhas quando há 18 itens.
- R Configurações > Privacidade inclui a área **Exportar meus dados** com botão Solicitar exportação, indicador de estado (Não solicitada/Na fila/Em processamento/Disponível para download/Falhou/Expirada), última exportação, download quando pronta, lista do conteúdo incluído e aviso de dados pessoais; em telas estreitas os botões e o painel quebram em coluna sem rolagem horizontal.
- Arquivamento/SSR: páginas públicas entregam o mesmo layout clássico já renderizado no HTML inicial (cabeçalho, conteúdo, cartões de publicações com imagens locais e rodapé), com `title`/description/canonical/Open Graph e `robots.txt`/`sitemap.xml`. Sem JavaScript o conteúdo e os links continuam visíveis; com falha/timeout de API nenhum indicador “Carregando…” permanece indefinidamente. Imagens públicas usam URLs estáveis (`/desenho/{id}.png`, `/avatar/{nick}.png`, `/replay/{token}/imagem.png`). Não há botão ou integração nativa do Wayback Machine.
- R F03-04 e F12-16 reutilizam a caixa interna de 734 px. Formulários com rótulos alinhados, asterisco e erro textual junto ao campo. Perfil com avatar, estatísticas, murais, amigos e recados. Detalhe de obra com autor e comentários abaixo. Ranking e moderação usam tabelas compactas com cabeçalho e paginação. Em administração, abrir evidência antes de confirmar sanção. Criação de sala agrupa identificação, acesso, temas, tempos e ferramentas na ordem do resumo de revisão.

## Telas sem captura • R

**Partida.** Na esquerda, barra de fase, tema, tempo e palavra exclusiva do artista. Quadro branco de 640×480 centralizado em 734 px, ferramentas acima e paleta abaixo. Na direita, jogadores com papel, presença e pontos, histórico de conversa e campo Conversar. Responder fica imediatamente abaixo do quadro, distinto da conversa. Espectador vê aviso e botão Pronto quando disponível. Acerto privado substitui campo por confirmação. Intervalo mostra palavra e créditos. Resultado mantém placar e indica retorno à espera. Reconexão bloqueia ações e preserva quadro até sincronizar. Sem animação que atrase o próximo turno.

**Prática.** Mesma superfície e ferramentas completas. Barra lateral com título, salvar, abrir, exportar e publicar. Mudanças pendentes com indicação textual. **Paleta proposta** em duas fileiras de dez, com nomes acessíveis e seleção marcada. Preto, cinza escuro, cinza, branco, marrom, vermelho, laranja, amarelo, verde, azul na primeira. Vinho, salmão, rosa, bege, verde-claro, verde-escuro, ciano, azul-claro, azul-marinho e violeta na segunda. Usar um único mapa de cores versionado no cliente e no renderizador.

## Adaptação e aceite • R

A partir de 1066 px preservar grade fixa. De 800 a 1065 px reduzir largura esquerda, manter lateral até 306 px e intervalo 16 px, ajustar listas e quebrar cartões. Abaixo de 800 px, coluna única com menu em linhas, conta compacta, Jogar antes dos murais na home e após conteúdo nas internas. Partida prioriza tempo, quadro e resposta. Jogadores e conversa em abas abaixo, com aviso de mensagens. Escalar quadro proporcionalmente sem mudar coordenadas. Sem rolagem horizontal da página em 360 px. Tabelas extensas rolam no próprio bloco.

Verificar 360, 768, 1024, 1066 e 1366 px, teclado, zoom 200%, toque, foco e leitura dos estados. Em desktop medir caixas com tolerância de 1 px e comparar separadamente com [1] e [2–5]. Registrar lacunas de recursos, sem prometer comparação pixel a pixel da partida.
