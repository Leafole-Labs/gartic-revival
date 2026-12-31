import {$,block} from './layout.js'
import {act,api,date,emailEnabled,esc,me,modal,message,submit,categoryOptions,pager} from './client.js'
import {gallery} from './gallery.js'
import {render} from './paint.js'

const delivery='Verifique a caixa local configurada no servidor. Nenhum e-mail foi enviado.'
const pass='<label>Nova senha<input name="password" type="password" minlength="12" maxlength="128" required></label><label>Confirmação<input name="confirmPassword" type="password" required></label>'

export function recover() {
  if(!emailEnabled)return
  modal('Recuperar senha',`<form class="fields" id="recover">
    <label>E-mail<input type="email" name="email" required></label><button class="orange">${emailEnabled?'Enviar link por e-mail':'Gerar link local'}</button></form>`)
  submit($('#recover'),async d=>{
    await api('resets',d)
    message('Pedido recebido', emailEnabled
      ? 'Se a conta for elegível, o link de recuperação foi enviado para a caixa de entrada (ou spam) do e-mail cadastrado com a conta.'
      : 'Se a conta for elegível, o link foi gerado. '+delivery)
  })
}

export function tokenFlow(){
  const args=new URLSearchParams(location.hash.slice(1))
  if(!args.has('reset'))return
  const token=args.get('reset')
  history.replaceState(null,'',location.pathname)
  modal('Alterar senha',`<form class="fields" id="confirm">${pass}<button class="orange">Confirmar</button></form>`)
  submit($('#confirm'),async d=>{
    await api('resets/confirm',{...d,token})
    message('Concluído','Senha alterada. Entre novamente.')
  })
}

export function account(){
  const login=$('.login')
  if(!emailEnabled){
    login?.querySelectorAll('[data-later="Esqueci minha senha"]').forEach(element=>element.remove())
    const terms=document.querySelector('form[data-feature="Cadastro"] .terms p')
    if(terms)terms.textContent=terms.textContent.replace(' para recuperação de senha','')
  }
  if(me.role){
    if(login.closest('details')) login.closest('details').querySelector('summary').textContent=me.nick
    login.outerHTML=`<div class="account"><a href="/perfil/${me.nick}">${me.nick} · Perfil</a>
      <p><a href="/meus-desenhos/">Meus desenhos</a></p>
      ${me.role==='moderator'?'<p><a href="/moderacao/">Moderação</a></p>':''}
      <button id="logout" class="gray">Deslogar</button></div>`
    $('#logout').onclick=act(async()=>{await api('session',undefined,'DELETE');location.href='/'})
  }else{
    submit(login,async()=>{
      await api('sessions',{nick:login.elements[0].value,password:login.elements[1].value})
      location.reload()
    })
  }
  const form=$('form[data-feature="Cadastro"]')
  if(form){
    const [name,email,confirmEmail,nick,password,confirmPassword,avatar,accepted]=form.querySelectorAll('input')
    const hint=document.createElement('small')
    nick.parentNode.after(hint)
    nick.onchange=act(async()=>{
      if(nick.checkValidity()){
        const status=await api('availability?nick='+encodeURIComponent(nick.value))
        hint.textContent=status.available?'Nick disponível':'Nick já utilizado'
      }
    })
    form.oninput=()=>{
      confirmEmail.setCustomValidity(email.value.toLowerCase()===confirmEmail.value.toLowerCase()?'':'Os e-mails não coincidem.')
      confirmPassword.setCustomValidity(password.value===confirmPassword.value?'':'As senhas não coincidem.')
      avatar.setCustomValidity(avatar.files[0]?.size>2097152?'Limite de 2 MiB':'')
    }
    submit(form,async()=>{
      const data={name:name.value,email:email.value,confirmEmail:confirmEmail.value,nick:nick.value,
        password:password.value,confirmPassword:confirmPassword.value,accepted:accepted.checked}
      if(avatar.files[0])data.avatar=await new Promise((resolve,reject)=>{
        const reader=new FileReader()
        reader.onload=()=>resolve(reader.result.split(',')[1])
        reader.onerror=reject
        reader.readAsDataURL(avatar.files[0])
      })
      await api('users',data)
      form.reset()
      hint.textContent=''
      message('Cadastro realizado','Sua conta já está ativa. Entre com o login e a senha.')
    })
  }
  const contact=$('.contact')
  if(contact)submit(contact,async()=>{
    const [name,email,body]=contact.querySelectorAll('input,textarea')
    const r=await api('cases',{kind:'contact',name:name.value,email:email.value,body:body.value})
    contact.reset()
    message('Mensagem registrada','Protocolo '+r.protocol+'. Atendimento local, sem envio de e-mail.')
  })
}

export async function profile(login){
  const user=await api('users/'+encodeURIComponent(login))
  const own=user.id===me.id
  $('article').innerHTML=block(user.nick,`
    ${user.avatar?`<img class="avatar" src="/api/v1/users/${user.nick}/avatar" alt="Avatar">`:''}
    ${own?`<h3>${esc(user.name)}</h3>`:''}Desde ${date(user.createdAt)}
    <p>${user.points} pontos · ${user.wins} vitórias · ${user.games} partidas classificadas</p>
    ${own?'<button id="edit" class="gray">Editar perfil</button>':`<button data-report="targetUser" data-id="${user.id}">Denunciar</button>`}
    <h3>${own?'Últimas partidas':'Últimas partidas públicas'}</h3>
    ${user.history.map(g=>`<p>${date(g.endedAt)} · ${esc(g.name)} · ${g.points} pontos ${g.ranked?'· Classificada':'· Fora do ranking'} ${g.victory?'· Venceu':''}</p>`).join('')||'Sem partidas'}
    <h3>Desenhos</h3><div id="works" class="gallery"></div>`)
  if(own)$('#edit').onclick=()=>{
    modal('Editar perfil',`<form class="fields" id="profile">
      <label>Nome<input name="name" value="${esc(user.name)}" required></label>
      <label>Senha atual<input name="current" type="password" required></label>
      ${pass.replaceAll(' required','')}<button class="orange">Salvar</button></form>
      <hr><form id="avatar"><input type="file" accept="image/png,image/jpeg,image/gif" required><button class="gray">Atualizar avatar</button></form>`)
    submit($('#profile'),async d=>{
      await api('me',d,'PATCH')
      location.reload()
    })
    submit($('#avatar'),async()=>{
      await api('me/avatar',$('#avatar input').files[0])
      location.reload()
    })
  }
  await gallery($('#works'),{nick:login})
}

export function report(target,id,kind='report') {
  if(!me.role)return message('Ajude','Faça login para continuar.')
  modal(kind==='report'?'Denunciar':kind==='suggest'?'Sugerir palavra':'Reclamar palavra',`
    <form class="fields" id="report">
    ${kind==='report'?target?'':'<label>Nick<input name="nick" required></label>':
    '<label>Tema<select name="category">'+categoryOptions()+'</select></label><label>Palavra<input name="term" required></label>'}
    <label>Motivo<textarea name="body" required maxlength="2000"></textarea></label>
    <button class="orange">Enviar</button></form>`)
  submit($('#report'),async d=>{
    if(d.nick){target='targetUser';id=(await api('users/'+encodeURIComponent(d.nick))).id}
    const r=await api('cases',{...d,kind,target,id})
    message('Pedido registrado','Protocolo '+r.protocol)
  })
}

export async function moderation(page=1){
  const {rows,hasMore}=await api('cases?page='+page)
  const container=$('#cases')
  container.innerHTML=rows.length?'':'Fila vazia'
  for(const c of rows){
    const form=document.createElement('form')
    const actions={resolve:'Resolver',reject:'Rejeitar'}
    if(c.targetUser)actions.disable='Desativar conta'
    if(c.post||c.message)actions.hide='Ocultar'
    if(c.proposedTerm)actions.addWord='Aprovar palavra'
    if(c.word)actions.disableWord='Desativar palavra'
    form.innerHTML=`<h3>#${c.id} · ${esc(c.kind)}</h3><p>${esc(c.body)}</p>
      <p>${esc(c.evidence||c.title||c.proposedTerm||c.term||c.contactEmail||c.roomName||c.targetName)}</p>
      <select name="action">${Object.entries(actions).map(([k,v])=>`<option value="${k}">${v}</option>`).join('')}</select>
      <input required name="reason" placeholder="Justificativa"><button class="gray">Registrar</button>`
    container.append(form)
    if(c.drawing){
      const picture=document.createElement('canvas')
      picture.width=240
      picture.height=180
      render(picture,(await api('drawings/'+c.drawing)).operations)
      form.prepend(picture)
    }
    submit(form,async d=>{
      if(!confirm('Confirmar decisão?'))return
      await api('cases/'+c.id+'/resolve',d)
      await moderation(rows.length===1&&page>1?page-1:page)
    })
  }
  pager(container,page,hasMore,moderation)
}
