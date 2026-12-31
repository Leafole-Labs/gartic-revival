import {$,block} from './layout.js'
import {act,api,categoryOptions,date,esc,me,modal,pager,profileLink,submit,values} from './client.js'
import {render} from './paint.js'

async function showArt(item) {
  const own=item.nick===me.nick
  const data=await api('drawings/'+item.drawing)
  modal(item.title,`<canvas id="large" width="640" height="480"></canvas>
    ${profileLink(item.nick)} · ${date(item.publishedAt)}
    ${own?'<button id="withdraw">Retirar publicação</button>':`<button data-report="post" data-id="${item.id}">Denunciar</button>`}`)
  render($('#large'),data.operations)
  if(own)$('#withdraw').onclick=act(async()=>{
    if(confirm('Retirar esta publicação?')){
      await api('posts/'+item.id,{},'DELETE')
      location.reload()
    }
  })
}
export async function gallery(container,filter={},max=20,page=1) {
  container.textContent='Carregando desenhos…'
  const {rows,hasMore}=await api('posts?'+new URLSearchParams({...filter,page}))
  container.innerHTML=''
  if(!rows.length)container.textContent='Sem desenhos publicados.'
  for(const item of rows.slice(0,max)){
    const button=document.createElement('button')
    button.innerHTML=`<b>${esc(item.title)}</b><canvas width="170" height="128"></canvas><span>${esc(item.nick)}</span>`
    button.onclick=act(()=>showArt(item))
    container.append(button)
    try {
      const data=await api('drawings/'+item.drawing)
      render(button.querySelector('canvas'),data.operations)
    } catch(error) {
      if(error.status!==404)throw error
      button.replaceWith('Publicação retirada')
    }
  }
  if(max===20)pager(container,page,hasMore,next=>gallery(container,filter,max,next))
}

export async function mine(page=1) {
  const {rows,hasMore}=await api('drawings?page='+page)
  const root=$('#mine')
  root.innerHTML=rows.length?'':'Nenhum desenho. <a href="/praticar/">Praticar</a>'
  for(const item of rows){
    const div=document.createElement('div')
    div.innerHTML=`<p>${date(item.createdAt)} · ${esc(item.title||'Desenho livre')}</p>
      <canvas width="240" height="180"></canvas>
      ${!item.round?`<a href="/praticar/?id=${item.id}">Abrir cópia</a>`:''}
      ${item.post?'Publicado':'<button type="button" class="gray" data-publish>Publicar</button>'}
      <p><button type="button" class="gray" data-export="png">Exportar PNG</button>
      <button type="button" class="gray" data-export="jpeg">Exportar JPEG</button></p>`
    root.append(div)
    const operations=(await api('drawings/'+item.id)).operations
    render(div.querySelector('canvas'),operations)
    for(const button of div.querySelectorAll('[data-export]')){
      button.onclick=()=>{
        const jpeg=button.dataset.export==='jpeg'
        const full=document.createElement('canvas')
        full.width=640; full.height=480
        render(full,operations)
        const link=document.createElement('a')
        link.href=full.toDataURL(jpeg?'image/jpeg':'image/png',jpeg?0.92:undefined)
        link.download=`desenho-${item.id}.${jpeg?'jpeg':'png'}`
        link.click()
      }
    }
    const publish=div.querySelector('[data-publish]')
    if(publish)publish.onclick=act(async()=>{
      const title=item.title||prompt('Título da obra')
      if(!title)return
      await api('posts',{drawing:item.id,title})
      await mine(page)
    })
  }
  pager(root,page,hasMore,mine)
}

export async function ranking(root,compact=false) {
  root.innerHTML=`<div id="last"></div><h3>Ranking</h3>
    <form id="rank"><select name="metric" aria-label="Ordem"><option value="points">Pontos</option><option value="wins">Vitórias</option></select>
    <select name="period" aria-label="Período"><option value="day">Dia</option><option value="week">Semana</option><option value="month">Mês</option><option value="year">Ano</option><option value="all">Geral</option></select>
    <select aria-label="Tema" name="category"><option value="0">Todos os temas</option>${categoryOptions()}</select>
    <input name="q" placeholder="Nick"><button>Filtrar</button></form>
    <div id="rankingRows"></div>${compact?'<a href="/rank/dia/">Ver rank completo</a>':''}`
  let revision=0
  async function load(page=1){
    const requested=++revision
    const {rows,winner,hasMore}=await api('ranking?'+new URLSearchParams({...values($('#rank')),page}))
    if(requested!==revision)return
    $('#last').innerHTML=winner?'<h3>Último vencedor</h3>'+profileLink(winner):''
    const dest=$('#rankingRows')
    dest.innerHTML=rows.length?`<ol start="${(page-1)*20+1}">${rows.slice(0,compact?15:20).map(r=>`<li><span>${r.points} pts · ${r.wins} vit.</span>${profileLink(r.nick)}</li>`).join('')}</ol>`:'<p>Sem resultados neste filtro.</p>'
    if(!compact)pager(dest,page,hasMore,load)
  }
  submit($('#rank'),()=>load())
  $('#rank').onchange=act(()=>load())
  await load()
}

export async function search(form,page=1){
  const q=form.querySelector('input').value.trim()
  if(q.length<2)throw new Error('Digite ao menos dois caracteres.')
  if(form.elements.type.value==='art'){
    modal('Desenhos','<div id="found" class="gallery"></div>')
    return gallery($('#found'),{q})
  }
  const {rows,hasMore}=await api('search?'+new URLSearchParams({q,page}))
  modal('Jogadores',rows.map(r=>profileLink(r.nick)).join('<br>')||'Nenhum resultado')
  pager($('dialog .content'),page,hasMore,next=>search(form,next))
}
