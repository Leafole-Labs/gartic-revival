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
    if(current.id!==me.id || current.role!==me.role || current.canRestore!==me.canRestore
       || current.nick!==me.nick && me.role)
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
const API_TIMEOUT = 8000
export async function api(path, data, method=data===undefined?'GET':'POST') {
  const file = data instanceof File
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), API_TIMEOUT)
  let response
  try {
    response = await fetch('/api/v1/'+path,{
      method, headers:{'Content-Type':file?'application/octet-stream':'application/json','X-CSRF':csrf||''},
      body:file?data:JSON.stringify(data), signal:controller.signal
    })
  } catch (error) {
    if (error?.name === 'AbortError')
      throw Object.assign(new Error('Tempo esgotado ao carregar. Tente novamente.'),{status:0,timeout:true})
    throw Object.assign(new Error('Não foi possível conectar ao servidor.'),{status:0})
  } finally {
    clearTimeout(timer)
  }
  if (response.ok && ['sessions','session','resets/confirm','me'].includes(path) && method!=='GET')
    sessions?.postMessage('changed')
  if (response.status===204) return {}
  let result = {}
  try { result = await response.json() } catch { result = {} }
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
const connectionStates = {}
export function setConnection(source, state) {
  connectionStates[source] = state
  const node = document.getElementById('connectionStatus')
  if (!node) return
  const values = Object.values(connectionStates)
  const status = values.includes('offline') ? 'offline'
    : values.includes('reconnecting') ? 'reconnecting'
    : values.includes('connecting') ? 'connecting' : 'online'
  node.dataset.state = status
  if (status === 'online') {
    node.textContent = ''
    node.hidden = true
    return
  }
  node.textContent = status === 'reconnecting' ? 'Reconectando…'
    : status === 'offline' ? 'Desconectado' : 'Conectando…'
  node.hidden = false
}
export function backoffDelay(attempt, base = 500, cap = 15000) {
  const exponential = Math.min(cap, base * 2 ** Math.min(Math.max(0, attempt), 10))
  const jitter = 0.25
  return Math.round(exponential * (1 - jitter + Math.random() * 2 * jitter))
}
let toastTimer
export function toast(title, text) {
  let node = document.getElementById('appToast')
  if (!node) {
    node = document.createElement('div')
    node.id = 'appToast'
    node.className = 'app-toast'
    node.setAttribute('role', 'status')
    node.setAttribute('aria-live', 'polite')
    document.body.append(node)
  }
  node.innerHTML = `<b>${esc(title)}</b><span>${esc(text)}</span>`
  node.classList.add('show')
  clearTimeout(toastTimer)
  toastTimer = setTimeout(() => node.classList.remove('show'), 6000)
}
export function connectSocial(handler){
  if(!me?.role)return ()=>{}
  let ws=null, attempt=0, stopped=false, ping, timer
  function open(){
    if(stopped || (ws && ws.readyState <= 1))return
    setConnection('social','connecting')
    ws=new WebSocket(location.origin.replace(/^http/,'ws')+'/ws/v1')
    ws.onopen=()=>ws.send(JSON.stringify({v:1,type:'sync',csrf}))
    ws.onmessage=({data})=>{
      let event
      try{ event=JSON.parse(data) }catch{ return }
      if(event.type==='ready'){
        attempt=0
        setConnection('social','online')
        clearInterval(ping)
        ping=setInterval(()=>{ if(ws?.readyState===1) ws.send(JSON.stringify({v:1,type:'ping'})) },20000)
      }else if(event.type==='social'){
        refreshCounts()
        try{ handler?.(event) }catch(error){ console.debug(error) }
      }
    }
    ws.onclose=event=>{
      clearInterval(ping)
      ws=null
      if(stopped)return
      if(event.code===1008){ location.reload(); return }
      setConnection('social','reconnecting')
      attempt += 1
      clearTimeout(timer)
      timer=setTimeout(open, backoffDelay(attempt))
    }
    ws.onerror=()=>{ try{ ws.close() }catch{} }
  }
  window.addEventListener('online',()=>{ if(!stopped && !ws){ clearTimeout(timer); open() } })
  open()
  return ()=>{ stopped=true; clearTimeout(timer); clearInterval(ping); try{ ws?.close() }catch{} }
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
