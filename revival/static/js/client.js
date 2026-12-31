import {$, updateBadges} from './layout.js'

let csrf
const sessions = 'BroadcastChannel' in window ? new BroadcastChannel('revival-session') : null
if (sessions) sessions.onmessage = () => location.reload()
let checking = false
export async function checkSession() {
  if (!me || checking || document.hidden) return
  checking=true
  try {
    const current=await api('me')
    if(current.id!==me.id || current.role!==me.role || current.nick!==me.nick && me.role)
      location.reload()
  } catch(error) {
    if(error.status===401) location.reload()
  } finally {
    checking=false
  }
}
export let me, categories, emailEnabled=false
export const esc = value => String(value??'').replace(/[&<>"']/g, c=>'&#'+c.charCodeAt(0)+';')
export const date = value => new Date(value).toLocaleString('pt-BR')
export const profileLink = name => `<a href="/perfil/${encodeURIComponent(name)}">${esc(name)}</a>`
export const values = form => Object.fromEntries(new FormData(form))
export const param = new URLSearchParams(location.search)
export function modal(title, html) {
  $('#dialog-title').textContent = title
  $('dialog .content').innerHTML = html
  if (!$('dialog').open) $('dialog').showModal()
}
export const message = (title, body) => modal(title,esc(body))
export const fail = error => message('Aviso',error.message)
export function act(fn) {
  return (...args) => Promise.resolve().then(()=>fn(...args)).catch(fail)
}
export async function api(path, data, method=data===undefined?'GET':'POST') {
  const file = data instanceof File
  const response = await fetch('/api/v1/'+path,{
    method, headers:{'Content-Type':file?'application/octet-stream':'application/json','X-CSRF':csrf||''},
    body:file?data:JSON.stringify(data)
  })
  if (response.ok && ['sessions','session','resets/confirm','me'].includes(path) && method!=='GET')
    sessions?.postMessage('changed')
  if (response.status===204) return {}
  const result = await response.json()
  if (!response.ok) {
    if (me && response.status===401 && path!=='sessions') location.reload()
    throw Object.assign(new Error(result.error || 'Falha na comunicação'),{status:response.status})
  }
  if (result.csrf) csrf = result.csrf
  return result
}
export async function init() {
  const session = await api('session')
  emailEnabled=!!session.email
  ;[me,{categories}] = await Promise.all([api('me'),api('categories')])
  updateBadges(me)
  window.addEventListener('pageshow',e=>{if(e.persisted)checkSession()})
  document.addEventListener('visibilitychange',checkSession)
  if(me.role)setInterval(checkSession,30000)
}
export async function refreshCounts(){
  if(!me?.role)return
  try{ updateBadges(await api('social/counts')) }catch(error){ if(error.status!==401) console.debug(error) }
}
export function connectSocial(handler){
  if(!me?.role)return ()=>{}
  let ws, retry=500, stopped=false, ping
  function open(){
    if(stopped)return
    ws=new WebSocket(location.origin.replace(/^http/,'ws')+'/ws/v1')
    ws.onopen=()=>ws.send(JSON.stringify({v:1,type:'sync',csrf}))
    ws.onmessage=({data})=>{
      let event
      try{ event=JSON.parse(data) }catch{ return }
      if(event.type==='ready'){
        retry=500
        clearInterval(ping)
        ping=setInterval(()=>{ if(ws.readyState===1) ws.send(JSON.stringify({v:1,type:'ping'})) },20000)
      }else if(event.type==='social'){
        refreshCounts()
        try{ handler?.(event) }catch(error){ console.debug(error) }
      }
    }
    ws.onclose=event=>{
      clearInterval(ping)
      if(event.code===1008 && !stopped){ location.reload(); return }
      if(!stopped){ setTimeout(open,retry); retry=Math.min(retry*2,10000) }
    }
    ws.onerror=()=>{ try{ ws.close() }catch{} }
  }
  open()
  return ()=>{ stopped=true; clearInterval(ping); try{ ws?.close() }catch{} }
}
export async function followFriend(userId, room){
  let password
  if(room?.private || room?.protected){
    password=prompt('Esta sala é privada ou protegida por senha. Informe a senha para entrar:')
    if(password===null)return
  }
  const result=await api('friends/'+userId+'/follow',password===undefined?{}:{password})
  await api('rooms/'+encodeURIComponent(result.publicKey)+'/join',password===undefined?{}:{password})
  location.href='/jogar/'+encodeURIComponent(result.publicKey)
}
export const sync = room => ({type:'sync',room,v:1,csrf})
export const categoryOptions = () => categories.map(c=>`<option value="${c.id}">${esc(c.name)}</option>`).join('')
export function submit(form, run) {
  form.onsubmit = e=>{
    e.preventDefault()
    if (form.dataset.busy) return
    form.dataset.busy='1'
    form.setAttribute('aria-busy','true')
    form.querySelector('.form-error')?.remove()
    Promise.resolve().then(()=>run(values(form))).catch(error=>{
      if(!form.isConnected || !form.closest('dialog')) return fail(error)
      const warning=document.createElement('p')
      warning.className='form-error'
      warning.role='alert'
      warning.textContent=error.message
      form.append(warning)
    }).finally(()=>{
      delete form.dataset.busy
      form.removeAttribute('aria-busy')
    })
  }
}
export function pager(container,page,hasMore,load) {
  if(page===1&&!hasMore)return
  const nav = document.createElement('div')
  nav.className='topics'
  for(const [label,step] of [['Anterior',-1],['Próxima',1]]) {
    if (step<0?page<=1:!hasMore) continue
    const button = document.createElement('button')
    button.className='gray'
    button.textContent=label
    button.onclick=act(()=>load(page+step))
    nav.append(button)
  }
  container.append(nav)
}
