import {home,$,shell,block} from './layout.js'
import {front,sidebar,play,mural} from './home.js'
import {pages} from './internal.js'
import {init,fail,message,param,submit,me,emailEnabled} from './client.js'
import {account,tokenFlow,profile,report,moderation,recover} from './identity.js'
import {gallery,ranking,mine,search} from './gallery.js'
import {practice} from './paint.js'
import {configure,lobby} from './lobby.js'

const path=location.pathname
pages['/praticar/']=block('Praticar','<div id="studio"></div>')
pages['/mural-jogo/']=mural(true,true)
pages['/meus-desenhos/']=block('Meus desenhos','<div id="mine"></div>')
pages['/rank/dia/']=block('Ranking','<div class="ranking"></div>')
pages['/moderacao/']=block('Moderação','<div id="cases"></div>')
try { await init() } catch(error) {
  $('article').textContent='Não foi possível abrir o portal. Recarregue a página.'
  throw error
}
shell()
document.body.classList.toggle('drawing-page',path.startsWith('/jogar/')||path==='/praticar/')
if((path==='/moderacao/'&&me.role!=='moderator') || (path==='/meus-desenhos/'&&!me.role)){
  pages[path]=block('Acesso restrito',me.role?'Esta página exige permissão de moderação.':'Entre com uma conta confirmada para continuar.')
}
if(path.startsWith('/perfil/'))pages[path]=block('Perfil','Carregando perfil…')
$('article').innerHTML=home?front:(pages[path]||block('Jogar','<a href="/">Lista de salas</a>'))
$('aside').innerHTML=home?sidebar:play
document.title=home?'Gartic Revival • O portal de desenhos online':$('h1').textContent+' - Gartic Revival'
const dialog = $('dialog')
$('#close').onclick = () => dialog.close()
dialog.onclick = event => {
  if (event.target === dialog) {
    const rect = dialog.getBoundingClientRect()
    if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) dialog.close()
  }
}

const menus = [...document.querySelectorAll('details')]
function closeOthers(except) {
  for (const menu of menus) if (menu !== except) menu.open = false
}
for (const menu of menus) {
  menu.ontoggle = () => { if (menu.open) closeOthers(menu) }
  if (menu.closest('nav')) {
    menu.onpointerenter = e => { if (e.pointerType === 'mouse') menu.open = true }
    menu.onpointerleave = () => { if (!menu.contains(document.activeElement)) menu.open = false }
    menu.querySelector('summary').onclick = e => {
      if (e.detail && matchMedia('(hover:hover)').matches) {
        e.preventDefault()
        menu.open = true
      }
    }
  }
}
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') closeOthers()
})
document.addEventListener('click', e => {
  closeOthers(e.target.closest('details'))
  const target = e.target.closest('button')
  if (!target) return
  if(target.hasAttribute('data-privacy'))return message('Privacidade', emailEnabled
    ? 'Este servidor armazena cadastro, desenhos, histórico e mensagens. Não publique dados pessoais. O link de recuperação de senha é enviado para a caixa de entrada (ou spam) do e-mail cadastrado com a conta.'
    : 'Este servidor armazena cadastro, desenhos, histórico e mensagens. Não publique dados pessoais. Os links de recuperação ficam na caixa do operador local.')
  if(target.dataset.report)return report(target.dataset.report,target.dataset.id)
  const action=target.dataset.later
  if(!action)return
  closeOthers()
  switch(action){
    case 'Praticar': case 'Criar Novo':location.href='/praticar/';break
    case 'Criar Sala':configure();break
    case 'Rank do Dia (Pontos)':location.href='/rank/dia/';break
    case 'Esqueci minha senha':recover();break
    case 'Denunciar':report();break
    case 'Sugerir Palavras':report(null,null,'suggest');break
    case 'Reclamar Palavras':report(null,null,'dispute');break
    case 'Regras':message(action,'Não escreva a resposta no desenho nem combine respostas. Respeite os participantes. Cada acerto vale de 10 a 20 pontos e rende 5 ao desenhista. Apenas partidas padrão com duas contas confirmadas entram no ranking.');break
    case 'Aprenda':case 'perguntas frequentes':message(action,'Escolha uma sala, entre e marque Pronto. Com dois jogadores prontos começa a partida. Desenhe a palavra em sua vez. Nos outros turnos, use Responder. Para jogar sozinho, escolha Desenhos → Criar Novo.');break
    default:message(action,'Use o formulário de contato para falar com a administração local.')
  }
})

account()
tokenFlow()
window.addEventListener('hashchange',tokenFlow)
for(const form of document.querySelectorAll('.search'))submit(form,()=>search(form))
const jobs=[lobby()]
if($('.ranking')) jobs.push(ranking($('.ranking'),home))
for(const g of document.querySelectorAll('[data-kind]')){
  jobs.push(gallery(g,{kind:g.dataset.kind},home?(g.dataset.kind==='game'?12:9):20))
}
if($('#studio'))jobs.push(practice(param.get('id')))
if($('#mine'))jobs.push(mine())
if($('#cases'))jobs.push(moderation())
if(path.startsWith('/perfil/'))jobs.push(profile(path.split('/')[2]))
await Promise.all(jobs).catch(fail)
