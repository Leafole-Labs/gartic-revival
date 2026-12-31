import {block, later} from './layout.js'
import {mural} from './home.js'

const notice = '<small>Dados armazenados neste servidor.</small>'
const name = '<label>Nome*<input required maxlength="40" pattern=".*\\S.*" autocomplete="off"></label>'
const email = '<label>E-mail*<input required type="email" maxlength="50" autocomplete="off"></label>'

export const pages = {
  '/sobre/': block('Sobre o Re:Art', `
    <div class="topics about-topics"><a href="#sobre">Sobre</a><a href="#origem">Origem</a><a href="#projeto">Projeto</a><a href="#legado">Legado</a><a href="#tecnologia">Tecnologia</a><a href="#independencia">Independência</a></div>
    <div class="text about">
      <p class="about-lead" id="sobre">O Re:Art é um projeto independente de desenho e adivinhação, feito para jogar com outras pessoas, compartilhar criações e conversar em salas como antigamente. A história começa em novembro de 2026, quando o Gartic original encerrou suas atividades, da vontade de não deixar aquela experiência desaparecer. A inspiração vem de lá; o código, as escolhas e os recursos daqui são próprios.</p>

      <h2 id="origem">Como tudo começou</h2>
      <p>Em novembro de 2026, o Gartic original chegou ao fim. Foi o tipo de notícia que mexe com quem passou tempo naquelas salas: os desenhos apressados, os palpites errados, a conversa que acontecia enquanto todo mundo tentava adivinhar. De repente, aquela parte da internet brasileira tinha data para acabar.</p>
      <p>Foi desse incômodo que surgiu a vontade de fazer alguma coisa. Não para fingir que nada tinha mudado, nem para copiar o site antigo de fora a fora, mas para tentar manter viva a sensação de entrar em uma sala, desenhar, conversar e jogar com outras pessoas. Foi dessa vontade que nasceu a ideia do revival.</p>
      <p>Quando o original acabou, ficou a vontade de continuar. Em vez de apenas sentir falta, decidimos construir.</p>

      <h2 id="projeto">Uma ideia que virou projeto</h2>
      <p>O Re:Art começou como uma mistura de nostalgia e curiosidade técnica. A proposta inicial era simples: devolver o gosto de jogar em salas multiplayer, com desenho e adivinhação no mesmo lugar. Para isso, não bastava montar uma tela parecida com a antiga; era preciso refazer a base do zero, com escolhas próprias e espaço para que o projeto pudesse crescer.</p>
      <p>Com o tempo, o que era só um revival foi ganhando corpo. O projeto cresceu aos poucos, somando recursos e ajustando o que já existia. Contas e perfis deram nome às pessoas, as relações sociais aproximaram quem jogava junto, e o desenho ganhou ferramentas mais completas. Depois vieram os replays, o modo espectador e outras formas de acompanhar e compartilhar o que acontece no portal.</p>
      <p>O Re:Art deixou de ser apenas uma tentativa de reproduzir uma experiência antiga e passou a ter estrutura e personalidade próprias. A vontade de preservar o jogo continua, mas agora divide espaço com a vontade de construir uma plataforma que funcione bem por si só.</p>

      <h2 id="legado">O legado do Gartic</h2>
      <p>O Gartic original foi criado pelos amigos Henrique e Rafael e colocado no ar em 7 de março de 2008, depois de cerca de seis meses de desenvolvimento. A primeira divulgação foi feita entre os usuários do ThothGame. Em agosto de 2008, o portal ganhou cadastros, rankings, perfis e murais de desenhos, ajudando a firmar a experiência multiplayer de desenhar e adivinhar que ficou conhecida no Brasil.</p>
      <p>O crescimento trouxe sobrecarga nos servidores e dificuldades técnicas e financeiras. Mesmo assim, o jogo continuou sendo desenvolvido e chegou a novos públicos, tornando-se parte da memória de muita gente que jogava e desenhava na internet. A página histórica do Gartic também destacava o uso de Ajax para a comunicação entre os participantes e do Canvas do HTML5 para exibir desenhos no navegador, sem Flash ou Silverlight. O original encerrou suas atividades em novembro de 2026.</p>
      <p class="about-note">O Gartic original e sua equipe têm sua própria história. Para conhecê-la, a referência histórica é o site da <a href="https://onrizon.com.br/#equipe-link" target="_blank" rel="noopener">Onrizon</a>.</p>

      <h2 id="tecnologia">Tecnologia e funcionalidades</h2>
      <p>Por trás da interface, o Re:Art é uma aplicação própria em Python, com servidor aiohttp, banco SQLite e comunicação em tempo real. O desenho acontece no canvas do navegador, e o foco continua sendo a experiência de jogar e conversar sem sair da página.</p>
      <p>Hoje, a plataforma reúne:</p>
      <ul class="about-features">
        <li><b>Salas e partidas</b><span>Salas multiplayer com partidas de desenho e adivinhação em tempo real.</span></li>
        <li><b>Contas e perfis</b><span>Cadastro, login, perfil público, avatar e configurações de privacidade.</span></li>
        <li><b>Amigos e mensagens</b><span>Amizades, presença online e mensagens privadas entre usuários.</span></li>
        <li><b>Publicações e comentários</b><span>Murais de desenhos, curtidas, comentários, destaques e interações sociais.</span></li>
        <li><b>Editor de desenho</b><span>Ferramentas de pintura, camadas, formas geométricas, paleta personalizada e exportação de imagens.</span></li>
        <li><b>Replays</b><span>Gravação e reprodução das rodadas com linha do tempo e compartilhamento por link.</span></li>
        <li><b>Modo espectador</b><span>Acompanhamento de partidas públicas em andamento sem ocupar vaga de jogador.</span></li>
        <li><b>Conquistas e temporadas</b><span>Conquistas persistentes e rankings sazonais semanais e mensais.</span></li>
        <li><b>Moderação e administração</b><span>Denúncias, moderação, administração do servidor, backups e preservação de evidências.</span></li>
      </ul>
      <p>Nada disso muda o ponto de partida: a vontade de manter viva a brincadeira de desenhar e adivinhar com outras pessoas. A diferença é que o Re:Art agora tem recursos, decisões e uma estrutura que são só dele.</p>

      <h2 id="independencia">Independência</h2>
      <p>O Re:Art é um projeto independente inspirado na experiência do Gartic original. Não é o Gartic, não é uma continuação oficial, não é um produto da Onrizon e não possui vínculo institucional com a equipe original. O desenvolvimento é feito de forma independente, buscando preservar aspectos daquela experiência e, ao mesmo tempo, criar funcionalidades próprias.</p>
      <p>A referência ao Gartic e à Onrizon nesta página existe para dar contexto histórico e reconhecer a inspiração. O que está no ar aqui foi construído à parte, com código e decisões próprias, e segue uma trajetória independente.</p>
    </div>`),
  '/contato/': block('Contato', `
    <div class="intro">Fale conosco. Tire suas dúvidas, dê sugestões, etc.
      <p>Consulte antes nossas ${later('perguntas frequentes')} ou o ${later('perfil oficial da administração do jogo')}.</p>
    </div>
    <form class="fields contact" data-feature="Contato" autocomplete="off">${notice}
      ${name}${email}
      <label>Mensagem*<textarea required maxlength="2000"></textarea></label>
      <button class="orange">Enviar</button>
    </form>`),
  '/cadastro/': block('Cadastro Gratuito', `
    <div class="intro">Preencha os dados abaixo para realizar o seu cadastro. Campos com asterisco (*) são de preenchimento obrigatório.</div>
    <form class="fields" data-feature="Cadastro" autocomplete="off">${notice}
      ${name}${email}
      <label>Confirme o e-mail*<input type="email" id="confirmEmail" maxlength="50" required></label>
      <label>Login (Nick)*<input required pattern="[a-zA-Z0-9_]{3,18}" maxlength="18" title="3 a 18 letras, números ou sublinhados"></label>
      <label>Senha*<input type="password" autocomplete="new-password" required minlength="12" maxlength="128" placeholder="12 a 128 caracteres"></label>
      <label>Confirme a senha*<input type="password" autocomplete="new-password" id="confirmPassword" required maxlength="128"></label>
      <label>Imagem<input type="file" accept="image/gif,image/jpeg,image/png"></label>
      <small>GIF, JPG ou PNG · até 2 MiB</small>
      <div class="terms"><b>Informações de cadastro</b>
        <p>O nick será único e não poderá ser alterado. O endereço identifica a conta para recuperação de senha. O cadastro fica ativo imediatamente, sem confirmação por e-mail.</p>
        <p>O cadastro dará acesso a perfil, amizades, mensagens e murais. Os desenhos publicados devem respeitar as regras de conduta e os direitos de seus autores. Leia os <a href="/termos/">Termos de Serviço</a> e a <a href="/privacidade/">Política de Privacidade</a>.</p>
        <button type="button" data-privacy>Privacidade</button>
      </div>
      <label class="accept"><input type="checkbox" required> Eu li as informações acima e estou de acordo com as mesmas.</label>
      <button class="orange">Cadastrar</button>
    </form>`),
  '/destaques/': mural(false,true)
}
