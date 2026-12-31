import {$,block} from './layout.js'
import {api,act,backoffDelay,checkSession,esc,me,message,modal,setConnection,sync} from './client.js'
import {editor,render} from './paint.js'
import {createReplayPlayer} from './replay.js'

export async function game(room) {
  $('article').innerHTML=block(esc(room.name),`<p id="phase">Conectando…</p><div id="studio"></div>
    <form id="guess"><input required maxlength="60" placeholder="Resposta"><button class="gray">Responder</button></form>
    <p id="notice" role="status"></p><button id="review" class="gray" hidden>Revisar Desenhos</button>
    <button id="ready" class="orange">Pronto</button>
    <button id="leave" class="gray">Sair</button> <a href="/meus-desenhos/">Meus desenhos</a>`)
  $('aside').innerHTML=block('Jogadores','<div id="players"></div>')+
    block('Conversa','<div id="log"></div><form id="say"><input required maxlength="240" placeholder="Mensagem"><button class="gray">Enviar</button></form>')
  let ws=null, state, seq=0, deadline, parts='', version=null, closed=false, attempt=0, timer=null, reviewGame=null
  const savedReview = new Set()
  const send = event => {
    if (ws?.readyState===1 && state) ws.send(JSON.stringify({...event,v:1,seq:++seq,round:state.round}))
  }
  const board=editor($('#studio'),send,room.toolkit==='full')
  function idle(){
    state=null
    board.enable(false)
    for(const id of ['#guess','#ready','#review']){const node=$(id);if(node)node.hidden=true}
    const say=$('#say'); if(say)say.hidden=false
    $('#players').textContent='Aguardando conexão…'
  }
  idle()
  const muted=new Set()
  const labels={waiting:'Aguardando jogadores',countdown:'Preparar',drawing:'Desenhando',interval:'Intervalo',result:'Resultado',saving:'Gravação pendente'}
  function clock() {
    if (!state) return
    const name=id=>state.players.find(p=>p.id===id)?.nick
    const left=Math.max(0,Math.ceil((deadline-performance.now())/1000))
    $('#phase').textContent=[labels[state.phase],state.phase==='drawing'?name(state.artist):'',state.theme,
      state.word, state.phase==='result'?'Vencedor: '+(state.winnerName||'sem vencedor'):'',
      state.phase==='waiting'?'':left+' s'].filter(Boolean).join(' · ')
  }
  setInterval(clock,250)
  function update(event) {
    const next=state?.round!==event.round
    if(next) {
      $('#notice').textContent=''
      $('#guess input').value=''
    }
    if(event.phase==='countdown' && event.game!==reviewGame) reviewGame=null
    if(event.phase==='result') reviewGame=event.game
    $('#review').hidden=!(reviewGame && ['result','waiting'].includes(event.phase))
    state=event
    deadline=performance.now()+event.remaining*1000
    const self=event.players.find(p=>p.id===event.you)
    if (!self) return
    const active=event.phase==='drawing'
    const artist=event.artist===event.you
    board.enable(active && artist)
    $('#ready').hidden=!['waiting','countdown'].includes(event.phase)
    $('#ready').textContent=self.ready?'Cancelar pronto':'Pronto'
    $('#guess').hidden=!active||artist||self.guessed||!self.playing
    $('#say').hidden=event.phase==='saving'||active&&(artist||self.guessed)
    $('#players').innerHTML=event.players.map(p=>`<p><b>${esc(p.nick)}</b> • ${p.score} pts
      ${!p.online?'(ausente)':active?(p.id===event.artist?'✎':p.guessed?'✓':!p.playing?'assistindo':''):p.ready?'✓':''}
      ${p.id!==event.you?`<button data-mute="${esc(p.nick)}">${muted.has(p.nick)?'Ouvir':'Silenciar'}</button>`:''}
      ${room.editable&&p.id!==event.you?`<button data-kick="${p.id}">Remover</button>`:''}</p>`).join('')
    if (event.spectators?.length) {
      $('#players').insertAdjacentHTML('beforeend', `<p class="spectators-line"><span class="role-badge spectator">Espectadores</span> ${event.spectators.map(item=>esc(item.nick)).join(', ')}</p>`)
    }
    clock()
    if ((next && active || event.phase==='result') && $('#phase').getBoundingClientRect().top<0)
      $('#phase').scrollIntoView({block:'start'})
  }
  function chat(event) {
    if(muted.has(event.nick))return
    const line=document.createElement('p')
    line.id='msg'+event.id
    line.innerHTML=`<b>${esc(event.nick)}</b> ${esc(event.text)} ${me.role?`<button data-report="message" data-id="${event.id}">Denunciar</button>`:''}`
    const log=$('#log')
    log.append(line)
    if(log.children.length>60) log.firstChild.remove()
    log.scrollTop=log.scrollHeight
  }
  function scheduleReconnect(){
    if(closed)return
    attempt += 1
    setConnection('game','reconnecting')
    $('#phase').textContent='Reconectando…'
    clearTimeout(timer)
    timer=setTimeout(connect, backoffDelay(attempt))
  }
  function terminal(messageText){
    board.replace([])
    $('#players').textContent=''
    $('#log').replaceChildren()
    $('#phase').textContent=messageText
    $('#leave').textContent='Voltar às salas'
    $('#leave').onclick=()=>location.href='/'
    setConnection('game','offline')
    checkSession()
  }
  function connect() {
    if(closed || (ws && ws.readyState<=1))return
    clearTimeout(timer)
    setConnection('game','connecting')
    seq=0
    version=null
    parts=''
    ws=new WebSocket(location.origin.replace(/^http/,'ws')+'/ws/v1')
    ws.onopen=()=>ws.send(JSON.stringify(sync(room.publicKey)))
    ws.onmessage=({data})=>{
      let event
      try{ event=JSON.parse(data) }catch{ return }
      if (event.version!==undefined) {
        if(version!==null && event.version!==version+1) {
          ws.close(4001,'Ressincronizar')
          return
        }
        version=event.version
      }
      switch(event.type) {
        case 'snapshot': parts='';$('#log').replaceChildren();event.messages.forEach(chat);break
        case 'board': parts+=event.part;break
        case 'state':
          if(parts){board.replace(JSON.parse(parts));parts=''}
          attempt=0
          setConnection('game','online')
          update(event);break
        case 'ready':
          setConnection('game','online');break
        case 'ack':break
        case 'chat':chat(event);break
        case 'hide':document.getElementById('msg'+event.id)?.remove();break
        case 'answer':$('#notice').textContent=event.correct?'Você acertou!':'Ainda não. Tente outra resposta.';break
        case 'error':$('#notice').textContent=event.code;break
        default:board.apply(event)
      }
    }
    ws.onclose=e=>{
      ws=null
      idle()
      if(closed)return
      if(e.code===1008){
        terminal('Conexão encerrada. Verifique a sessão ou entre novamente.')
        return
      }
      scheduleReconnect()
    }
    ws.onerror=()=>{ try{ ws?.close() }catch{} }
  }
  $('#players').onclick=act(async e=>{
    const nick=e.target.dataset.mute
    if(nick){
      if(muted.has(nick)) muted.delete(nick)
      else muted.add(nick)
      e.target.textContent=muted.has(nick)?'Ouvir':'Silenciar'
      return
    }
    if(!e.target.dataset.kick)return
    const reason=prompt('Motivo da remoção')
    if(reason)await api('rooms/'+room.publicKey+'/kick',{id:e.target.dataset.kick,reason})
  })
  $('#review').onclick=act(async()=>{
    if(!reviewGame)return
    const {drawings}=await api('games/'+reviewGame+'/drawings')
    if(!drawings.length)return message('Revisar Desenhos','Você não fez desenhos nesta partida.')
    modal('Revisar Desenhos','<div id="reviewList" class="gallery"></div>')
    const list=$('#reviewList')
    for(const item of drawings){
      const box=document.createElement('div')
      box.innerHTML=`<p>Rodada ${item.ordinal}${item.word?' • '+esc(item.word):''}</p>
        <canvas width="300" height="225"></canvas>
        ${me.role?'<button type="button" class="gray review-save">Salvar em Meus Desenhos</button>':''}
        ${me.role&&item.replay?`<button type="button" class="gray review-replay" data-replay="${item.replay}">Ver replay</button>`:''}`
      list.append(box)
      render(box.querySelector('canvas'),item.operations)
      const button=box.querySelector('.review-save')
      const key=reviewGame+':'+item.round
      if(button){
        if(savedReview.has(key)){
          button.textContent='Salvo em Meus Desenhos'
          button.disabled=true
        }
        button.onclick=act(async()=>{
          await api('drawings',{operations:item.operations})
          savedReview.add(key)
          button.textContent='Salvo em Meus Desenhos'
          button.disabled=true
        })
      }
      const replayButton=box.querySelector('.review-replay')
      if(replayButton) replayButton.onclick=act(async()=>{
        const data=await api('replays/'+replayButton.dataset.replay)
        modal('Replay da rodada','<div id="replayModal"></div>')
        const player=createReplayPlayer($('#replayModal'),data.replay)
        $('dialog').addEventListener('close',()=>player.destroy(),{once:true})
      })
    }
  })
  $('#ready').onclick=()=>send({type:'ready'})
  $('#leave').onclick=act(async()=>{
    closed=true
    clearTimeout(timer)
    setConnection('game','offline')
    try{ ws?.close() }catch{}
    await api('rooms/'+room.publicKey+'/leave',{})
    location.href='/'
  })
  for(const [id,type] of [['#guess','guess'],['#say','chat']]){
    $(id).onsubmit=e=>{
      e.preventDefault()
      const input=$(id+' input')
      send({type,text:input.value})
      input.value=''
    }
  }
  connect()
}
