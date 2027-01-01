import {home,$,shell,block} from './layout.js'
import {front,sidebar,play,mural} from './home.js'
import {pages} from './internal.js'
import {init,message,param,submit,me,emailEnabled,connectSocial,toast} from './client.js'
import {account,tokenFlow,profile,report,moderation,recover} from './identity.js'
import {gallery,ranking,mine,trashPage,search,highlights} from './gallery.js'
import {practice} from './paint.js'
import {configure,lobby} from './lobby.js'
import {friendsPage,friendsSummary,privacyPage,messagesPage} from './social.js'
import {adminPage} from './admin.js'
import {achievementsPage,seasonsPage,replaysPage} from './gamification.js'
import {spectatorPage} from './spectator.js'

const path=location.pathname
pages['/praticar/']=block('Praticar','<div id="studio"></div>')
pages['/mural-jogo/']=mural(true,true)
pages['/meus-desenhos/']=block('Meus desenhos','<p><a href="/lixeira/">Abrir lixeira</a></p><div id="mine"></div>')
pages['/lixeira/']=block('Lixeira','<div id="trash"></div>')
pages['/rank/dia/']=block('Ranking','<div class="ranking"></div>')
pages['/moderacao/']=block('Moderação','<div id="cases"></div>')
pages['/amigos/']=block('Amigos','<div id="friends"></div>')
pages['/mensagens/']=block('Mensagens','<div id="messages"></div>')
pages['/configuracoes/']=block('Privacidade e segurança','<div id="privacySettings"></div>')
pages['/admin/']=block('Painel administrativo','<div id="admin"></div>')
pages['/conquistas/']=block('Conquistas','<div id="achievements"></div>')
pages['/temporadas/']=block('Rankings sazonais','<div id="seasonsPage"></div>')
pages['/replays/']=block('Meus replays','<div id="replays"></div>')
if(path.startsWith('/assistir/'))pages[path]=block('Assistir partida','<div id="spectator"></div>')

const serverPublic = () => {
  const article = $('article')
  if (!article?.dataset.ssr) return false
  return path === '/' || path === '/sobre/' || path.startsWith('/perfil/') ||
    path.startsWith('/mural/') || ['/destaques/','/mural-jogo/','/rank/dia/','/conquistas/','/temporadas/'].includes(path)
}

function settleLoadingStates() {
  for (const node of document.querySelectorAll('article *, aside *')) {
    if (node.children.length || ['SCRIPT','STYLE','TEXTAREA','INPUT'].includes(node.tagName)) continue
    const text = (node.textContent || '').trim()
    if (!text || text.length > 90) continue
    if (/^(Carregando|Buscando|Aguarde|Inicializando)\b.*(\.\.\.|…)?$/i.test(text)) {
      node.textContent = node.tagName === 'OPTION' ? 'Indisponível' : 'Não foi possível carregar esta seção agora.'
      node.setAttribute?.('role', 'status')
    }
  }
}

function noteUnavailable() {
  const article = $('article')
  if (!article || article.querySelector('.load-status')) return
  const note = document.createElement('p')
  note.className = 'load-status'
  note.setAttribute('role', 'status')
  note.textContent = 'Algumas informações não puderam ser atualizadas agora. O conteúdo disponível continua visível.'
  article.prepend(note)
}

async function boot() {
  try {
    await init()
  } catch (error) {
    // Mantém o HTML renderizado pelo servidor visível quando a API/sessão não responde.
    console.debug(error)
    return
  }
  shell()
  document.body.classList.toggle('drawing-page',path.startsWith('/jogar/')||path==='/praticar/')
  const keepServer = serverPublic()
  if ((path==='/moderacao/'&&me.role!=='moderator') || (path==='/admin/'&&me.role!=='moderator') ||
     (['/meus-desenhos/','/lixeira/','/amigos/','/mensagens/','/configuracoes/','/replays/'].includes(path)&&!me.role)){
    pages[path]=block('Acesso restrito', me.role?'Esta página exige permissão de moderação.':'Entre com uma conta confirmada para continuar.')
  }
  if (!keepServer) {
    if(path.startsWith('/perfil/'))pages[path]=block('Perfil','Carregando perfil…')
    $('article').innerHTML=home?front:(pages[path]||block('Jogar','<a href="/">Lista de salas</a>'))
    $('aside').innerHTML=home?sidebar:play
    document.title=home?'Re:Art — O portal de desenhos online':$('h1').textContent+' - Re:Art'
  }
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
    if(target.hasAttribute('data-privacy'))return message('Privacidade',
      'Este servidor armazena cadastro, sessões, desenhos, comentários, curtidas, amizades e mensagens privadas em SQLite. Mensagens privadas não têm criptografia de ponta a ponta. Consulte a Política de Privacidade e os Termos de Serviço no rodapé.'+
      (emailEnabled?' O link de recuperação de senha é enviado para a caixa de entrada (ou spam) do e-mail cadastrado com a conta.':''))
    if(target.dataset.report)return report(target.dataset.report,target.dataset.id)
    const action=target.dataset.later
    if(!action)return
    closeOthers()
    switch(action){
      case 'Praticar': case 'Criar Novo':location.href='/praticar/';break
      case 'Criar Sala':configure();break
      case 'Rank do Dia (Pontos)':location.href='/rank/dia/';break
      case 'Esqueci minha senha':if(emailEnabled)recover();break
      case 'Denunciar':report();break
      case 'Sugerir Palavras':report(null,null,'suggest');break
      case 'Reclamar Palavras':report(null,null,'dispute');break
      case 'Regras':message(action,'Não escreva a resposta no desenho nem combine respostas. Respeite os participantes. Cada acerto vale de 10 a 20 pontos e rende 5 ao desenhista. Apenas partidas padrão com duas contas confirmadas entram no ranking.');break
      case 'Aprenda':case 'perguntas frequentes':message(action,'Escolha uma sala, entre e marque Pronto. Com dois jogadores prontos começa a partida. Desenhe a palavra em sua vez. Nos outros turnos, use Responder. Para jogar sozinho, escolha Desenhos — Criar Novo.');break
      default:message(action,'Use o formulário de contato para falar com a administração local.')
    }
  })

  account()
  tokenFlow()
  window.addEventListener('hashchange',tokenFlow)
  const achievementQueue=[]
  let achievementToastTimer
  function notifyAchievement(item){
    achievementQueue.push(item)
    if(achievementToastTimer)return
    const showNext=()=>{
      const achievement=achievementQueue.shift()
      if(!achievement){achievementToastTimer=null;return}
      const detail=achievement.description?`${achievement.title} — ${achievement.description}`:achievement.title
      toast('Conquista desbloqueada',detail||'Nova conquista')
      achievementToastTimer=setTimeout(showNext,5000)
    }
    showNext()
  }
  connectSocial(event => {
    if(event.kind==='achievement' && event.achievement)notifyAchievement(event.achievement)
    window.dispatchEvent(new CustomEvent('social',{detail:event}))
  })
  for(const form of document.querySelectorAll('.search'))submit(form,()=>search(form))
  const jobs=[lobby()]
  if($('.ranking')) jobs.push(ranking($('.ranking'),home))
  for(const g of document.querySelectorAll('[data-kind]')){
    jobs.push(gallery(g,{kind:g.dataset.kind},home?(g.dataset.kind==='game'?12:9):20))
  }
  if($('#highlights'))jobs.push(highlights($('#highlights')))
  if($('#friendsSummary')&&me.role)jobs.push(friendsSummary())
  if($('#studio'))jobs.push(practice(param.get('id')))
  if($('#mine'))jobs.push(mine())
  if($('#trash'))jobs.push(trashPage())
  if($('#cases'))jobs.push(moderation())
  if(path==='/amigos/'&&me.role)jobs.push(friendsPage())
  if(path==='/mensagens/'&&me.role)jobs.push(messagesPage())
  if(path==='/configuracoes/'&&me.role)jobs.push(privacyPage())
  if(path==='/admin/'&&me.role==='moderator')jobs.push(adminPage())
  if(path==='/conquistas/')jobs.push(achievementsPage())
  if(path==='/temporadas/')jobs.push(seasonsPage())
  if(path==='/replays/'&&me.role)jobs.push(replaysPage())
  if(path.startsWith('/assistir/'))jobs.push(spectatorPage())
  if(path.startsWith('/perfil/'))jobs.push(profile(path.split('/')[2]))
  const results = await Promise.allSettled(jobs)
  const failed = results.filter(result => result.status === 'rejected')
  for (const result of failed) console.debug(result.reason)
  settleLoadingStates()
  if (failed.length) noteUnavailable()
}

await boot()
