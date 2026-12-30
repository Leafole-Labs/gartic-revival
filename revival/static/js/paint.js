import {act,api,message,modal,me} from './client.js'
import {$} from './layout.js'

const colors = ['#111111','#555555','#aaaaaa','#ffffff','#834429','#ed201a','#ff8800','#ffdc00','#388920','#1874dd','#93143c','#ff8373','#f356af','#fbd3a8','#a0db19','#075830','#1be5ec','#82cafa','#11258b','#7826b8']
const widths = [2,4,8,16,32]

export function render(canvas, strokes) {
  const ctx = canvas.getContext('2d')
  ctx.save()
  ctx.scale(canvas.width/640,canvas.height/480)
  ctx.fillStyle='#fff'
  ctx.fillRect(0,0,640,480)
  ctx.lineJoin=ctx.lineCap='round'
  for(const [color,width,batch] of strokes) {
    ctx.strokeStyle=ctx.fillStyle=colors[color]
    ctx.lineWidth=width
    ctx.beginPath()
    ctx.arc(...batch[0],width/2,0,2*Math.PI)
    ctx.fill()
    ctx.beginPath()
    for(const pair of batch) ctx.lineTo(...pair)
    ctx.stroke()
  }
  ctx.restore()
}

export function editor(root, send, full=true) {
  root.innerHTML = `<div id="brush"><select aria-label="Espessura">${widths.map(w=>`<option>${w}</option>`).join('')}</select>
    <button class="gray" id="erase">Borracha</button>
    ${full?'<button class="gray" id="undo">Desfazer</button><button class="gray" id="clear">Limpar</button>':''}
    <div id="palette"></div></div><canvas width="640" height="480" id="paper"></canvas>`
  const paper=$('#paper')
  let ops=[], color=0, pointer=null, pending=[], timer, enabled=true
  function apply(e) {
    if (!send && (e.type==='begin'||e.type==='points')) {
      const count=ops.reduce((n,stroke)=>n+stroke[2].length,0)
      if (count+e.points.length>20000 || (e.type==='begin' && ops.length>=500)) {
        stop()
        return message('Limite do quadro','Limite de 500 traços ou 20 mil pontos. Exporte ou desfaça um traço.')
      }
    }
    if (e.type==='begin') ops.push([e.color,e.width,e.points])
    if (e.type==='points' && ops.length) ops.at(-1)[2].push(...e.points)
    if (e.type==='undo') ops.pop()
    if (e.type==='clear') ops=[]
    render(paper,ops)
  }
  const emit = send || apply
  function pick(index) {
    color=index
    Array.from($('#palette').children).forEach((child,i)=>child.setAttribute('aria-pressed',index===i))
  }
  colors.forEach((hex,i)=>{
    const chip=document.createElement('button')
    chip.setAttribute('aria-label','Cor '+hex)
    const swatch=document.createElement('canvas')
    swatch.width=swatch.height=20
    const ctx=swatch.getContext('2d')
    ctx.fillStyle=hex
    ctx.fillRect(0,0,20,20)
    chip.append(swatch)
    chip.onclick=()=>pick(i)
    $('#palette').append(chip)
  })
  pick(0)
  $('#erase').onclick=()=>pick(3)
  if (full) {
    $('#undo').onclick=()=>emit({type:'undo'})
    $('#clear').onclick=()=>{if(confirm('Limpar todo o desenho?')) emit({type:'clear'})}
  }
  function coord(e) {
    const rect=paper.getBoundingClientRect()
    return [[e.clientX-rect.x,rect.width,640],[e.clientY-rect.y,rect.height,480]]
      .map(([v,size,max])=>Math.max(0,Math.min(max-1,Math.floor(v*max/size))))
  }
  function flush() {
    if (pending.length) emit({type:'points',points:pending.splice(0,32)})
  }
  paper.onpointerdown=e=>{
    if (!enabled || pointer!==null || e.button!==0) return
    pointer=e.pointerId
    paper.setPointerCapture(pointer)
    emit({type:'begin',color,width:Number($('#brush select').value),points:[coord(e)]})
    timer=setInterval(flush,40)
  }
  paper.onpointermove=e=>{
    if (e.pointerId===pointer) pending[Math.min(pending.length,31)]=coord(e)
  }
  function stop() {
    clearInterval(timer)
    pointer=null
    pending=[]
  }
  paper.onlostpointercapture=e=>{
    if (e.pointerId===pointer) {
      flush()
      emit({type:'end'})
      stop()
    }
  }
  apply({type:'clear'})
  return {apply, data:()=>ops, replace(board){stop();ops=board;render(paper,ops)},
    enable(value){enabled=value;$('#brush').hidden=!value;if(!value)stop()}}
}

export async function practice(id) {
  const board=editor($('#studio'))
  if (id) board.replace((await api('drawings/'+encodeURIComponent(id))).operations)
  $('#studio').insertAdjacentHTML('beforeend',`<p><button class="gray" id="export">Exportar PNG</button>
    <button class="orange" id="save">Salvar desenho</button> <a href="/meus-desenhos/">Meus desenhos</a></p>`)
  $('#export').onclick=()=>{
    const link=document.createElement('a')
    link.href=$('#paper').toDataURL()
    link.download='desenho.png'
    link.click()
  }
  $('#save').onclick=act(async()=>{
    if (!me.role) return message('Salvar','Entre em uma conta confirmada para salvar seus desenhos.')
    if (!board.data().length) return message('Salvar','Faça um desenho primeiro.')
    await api('drawings',{operations:board.data()})
    modal('Desenho salvo','<a href="/meus-desenhos/">Ver meus desenhos e publicar</a>')
  })
}
