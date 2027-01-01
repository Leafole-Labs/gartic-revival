import {$,block,home} from './layout.js'
import {api,act,esc,me,categoryOptions,modal,message,submit,param} from './client.js'
import {game} from './game.js'

const path=r=>'rooms/'+r.publicKey
const link=r=>location.origin+'/sala/'+r.publicKey
const phases={waiting:'Espera',countdown:'Preparação',drawing:'Em jogo',interval:'Intervalo',result:'Resultado',saving:'Gravação pendente'}
export function configure(room={}) {
  if(!me.role)return message('Criar sala','Entre em uma conta confirmada primeiro.')
  const number=(label,field,min,max,value)=>`<label>${label}<input name="${field}" required type="number" min="${min}" max="${max}" value="${room[field]??value}"></label>`
  modal(room.id?'Editar sala':'Criar sala',`<form class="fields" id="config">
    <label>Nome<input name="name" required minlength="3" maxlength="40" value="${esc(room.name)}"></label>
    <label>Temas (1 a 5)<select name="categories" multiple required>${categoryOptions()}</select></label>
    <label>Dificuldade<select name="difficulty"><option value="0">Todas</option><option value="1">1</option><option value="2">2</option><option value="3">3</option></select></label>
    ${number('Jogadores','capacity',2,12,8)}${number('Meta de pontos','target',50,500,100)}
    ${number('Desenho (s)','drawSec',30,180,90)}${number('Intervalo (s)','intervalSec',5,30,10)}
    <label>Ferramentas<select name="toolkit"><option value="full">Completas</option><option value="basic">Básicas</option></select></label>
    <label>Disponibilidade<select name="visibility"><option value="public">Pública</option><option value="private">Privada</option></select></label>
    <label>Senha<input type="password" name="password" minlength="8" maxlength="128" autocomplete="new-password"></label>
    ${room.protected?'<label>Remover senha<input type="checkbox" name="clearPassword"></label>':''}
    <button class="orange">Salvar</button></form>`)
  const form=$('#config')
  for(const k of ['toolkit','difficulty','visibility'])if(room.id)form.elements[k].value=room[k]
  for(const opt of form.elements.categories.options)opt.selected=!!room.categories?.includes(Number(opt.value))
  submit(form,async d=>{
    d.categories=new FormData(form).getAll('categories')
    d.revision=room.revision
    const result=await api(room.id?path(room):'rooms',d,room.id?'PATCH':'POST')
    location.href='/sala/'+result.publicKey
  })
}

export function info(r) {
  if(!r)return message('Info Sala','Selecione uma sala na lista.')
  const rows={'Nome':r.name,'Criador':r.creator,'Temas':r.themes.join(', '),'Dificuldade':r.difficulty||'Todas',
    'Meta de pontos':r.target,'Tempo para desenhar':r.drawSec+' segundos','Intervalo':r.intervalSec+' segundos',
    'Ferramentas':r.toolkit==='full'?'Completas':'Básicas','Disponibilidade':r.visibility==='private'?'Privada':'Pública',
    'Senha':r.protected?'Sim':'Não','Jogadores':r.occupied+'/'+r.capacity,'Estado':r.occupied>=r.capacity?'Cheia':phases[r.phase]}
  modal('Info Sala',`<dl>${Object.entries(rows).map(([k,v])=>`<dt>${k}</dt><dd>${esc(v)}</dd>`).join('')}</dl>
    <input readonly aria-label="Link da sala" value="${esc(link(r))}"> <button id="copy">Copiar</button>
    <form class="fields" id="join">
    ${!me.role?'<label>Nick<input name="nick" required maxlength="18" pattern="[a-zA-Z0-9_]{3,18}"></label>':''}
    ${r.protected&&!r.joined?'<label>Senha<input required type="password" name="password"></label>':''}
    <button class="orange">Jogar</button></form>
    ${r.visibility==='public'&&r.live?`<p><button type="button" id="spectate" class="gray">Assistir partida (${r.spectators||0} espectador(es))</button></p>`:''}
    ${me.role?`<button data-report="room" data-id="${r.id}">Denunciar sala</button> · `:''}
    ${r.editable?'<button id="editRoom">Editar sala</button> · <button id="archive">Encerrar sala</button>':''}`)
  $('#copy').onclick=act(async()=>{await navigator.clipboard.writeText(link(r));$('#copy').textContent='Copiado'})
  if($('#spectate'))$('#spectate').onclick=()=>{location.href='/assistir/'+encodeURIComponent(r.publicKey)}
  if(!me.role)$('#join input').value=$('#nick')?.value||me.nick||''
  submit($('#join'),async d=>{
    await api(path(r)+'/join',d)
    location.href='/jogar/'+r.publicKey
  })
  if(r.editable){
    $('#editRoom').onclick=()=>configure(r)
    $('#archive').onclick=act(async()=>{
      if(confirm('Encerrar a sala?')){await api(path(r),{},'DELETE');location.href='/'}
    })
  }
}

export async function lobby() {
  const code=location.pathname.split('/')[2]
  if(location.pathname.startsWith('/jogar/')){
    const room=await api('rooms/'+encodeURIComponent(code))
    if(room.joined)return game(room)
    location.replace(link(room))
    return
  }
  if(!$('#play'))return
  const list=$('#rooms'),input=$('#nick')
  if(me.nick){input.value=me.nick;input.readOnly=!!me.role}
  $('#play').insertAdjacentHTML('afterend','<a id="resume" hidden>Voltar à minha sala</a><small role="status" id="lobbyStatus"></small>')
  let tab=0, selected, data=[], version=0
  const normalize=s=>s.normalize('NFD').replace(/\p{M}/gu,'').toLowerCase()
  function render(){
    const q=normalize($('#filter')?.value||'')
    const found=data.filter(r=>r.kind===(tab?'created':'standard')&&normalize(r.name).includes(q))
    selected=found.find(r=>r.publicKey===selected?.publicKey)
    list.innerHTML=found.map(r=>`<button type="button" data-room="${r.publicKey}" aria-pressed="${selected===r}" title="${esc(r.name)} · ${phases[r.phase]}">
      <b>${r.protected?'🔒 ':''}${esc(r.name)}</b><span>${r.occupied}/${r.capacity}</span></button>`).join('')||'<p>Nenhuma sala encontrada.</p>'
  }
  $('#play').insertAdjacentHTML('beforeend',`<select aria-label="Filtrar tema" id="theme"><option value="">Todos os temas</option>${categoryOptions()}</select>
    <button type="button" id="refresh">Atualizar</button>`)
  async function refresh(){
    const current=++version
    let result
    try {result=await api('rooms')}
    catch(error){
      if(current===version)$('#lobbyStatus').textContent='Não foi possível atualizar a lista de salas agora. O conteúdo exibido pode estar desatualizado.'
      return
    }
    if(current!==version)return
    $('#lobbyStatus').textContent=''
    $('#resume').hidden=!result.current
    if(result.current)$('#resume').href='/jogar/'+encodeURIComponent(result.current)
    const count=result.rooms.filter(r=>r.visibility==='public').reduce((n,r)=>n+r.occupied,0)
    document.querySelectorAll('.counter b').forEach((el,i)=>el.textContent=String(count).padStart(5,'0')[i])
    data=result.rooms.filter(r=>!$('#theme').value||r.categories.includes(Number($('#theme').value)))
    render()
  }
  $('#theme').onchange=$('#refresh').onclick=act(refresh)
  if($('#filter'))$('#filter').oninput=render
  for(const btn of document.querySelectorAll('[data-tab]'))btn.onclick=()=>{
    tab=Number(btn.dataset.tab)
    $('.tabs [aria-pressed=true]').setAttribute('aria-pressed','false')
    btn.setAttribute('aria-pressed','true')
    if($('#filter'))$('#filter').value=''
    list.parentElement.scrollTop=0
    render()
  }
  list.onclick=e=>{
    const btn=e.target.closest('[data-room]')
    if(!btn)return
    selected=data.find(r=>r.publicKey===btn.dataset.room)
    list.querySelector('[aria-pressed=true]')?.setAttribute('aria-pressed','false')
    btn.setAttribute('aria-pressed','true')
  }
  $('#info').onclick=act(async()=>info(selected?await api(path(selected)):null))
  submit($('#play'),async()=>{
    if(!selected||selected.protected)return info(selected)
    await api(path(selected)+'/join',{nick:input.value})
    location.href='/jogar/'+selected.publicKey
  })
  await refresh()
  if(location.pathname.startsWith('/sala/'))info(await api('rooms/'+encodeURIComponent(code)))
  setInterval(()=>{if(!document.hidden&&!$('dialog').open)refresh().catch(()=>{})},15000)
}
