import {block, later} from './layout.js'
import {mural} from './home.js'

const notice = '<small>Dados armazenados neste servidor.</small>'
const name = '<label>Nome*<input required maxlength="40" pattern=".*\\S.*" autocomplete="off"></label>'
const email = '<label>E-mail*<input required type="email" maxlength="50" autocomplete="off"></label>'

export const pages = {
  '/sobre/': block('Sobre', `
    <div class="topics"><a href="#team">Equipe Gartic</a><a href="#history">História</a><a href="#technology">Tecnologia</a></div>
    <div class="text">
      <h2 id="team">Equipe Gartic</h2>
      <p>A página histórica indica o site da <a href="https://onrizon.com.br/#equipe-link">Onrizon</a> para consultar a equipe do Gartic.</p>
      <h3>Ex-Integrantes</h3>
      <p>A relação de ex-integrantes não está disponível nesta versão.</p>
      <h2 id="history">História</h2>
      <p>Em 7 de março de 2008, os amigos Henrique e Rafael colocaram no ar o Gartic, projeto iniciado seis meses antes. A primeira divulgação foi feita entre os usuários do ThothGame.</p>
      <p>No início, bastava escolher um nick e uma sala para jogar. Em agosto de 2008, o novo portal trouxe cadastros, rankings, perfis e murais de desenhos.</p>
      <p>O crescimento trouxe sobrecarga nos servidores e dificuldades técnicas e financeiras. A equipe continuou a desenvolver o projeto brasileiro e a levá-lo a novos públicos.</p>
      <h2 id="technology">Tecnologia</h2>
      <p>O site descrevia o uso de Ajax para a comunicação entre os participantes e do Canvas do HTML5 para exibir desenhos diretamente no navegador, sem Flash ou Silverlight.</p>
      <small>Resumo da página de 02/10/2025. Este revival é independente.</small>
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
