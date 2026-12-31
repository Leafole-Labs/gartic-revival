import {act,api,message,modal,me} from './client.js'
import {$} from './layout.js'

const colors = ['#111111','#555555','#aaaaaa','#ffffff','#834429','#ed201a','#ff8800','#ffdc00','#388920','#1874dd','#93143c','#ff8373','#f356af','#fbd3a8','#a0db19','#075830','#1be5ec','#82cafa','#11258b','#7826b8']
const widths = [2,4,8,16,32]

function rgb(hex) {
  const value = parseInt(hex.slice(1), 16)
  return [value >> 16 & 255, value >> 8 & 255, value & 255]
}

function floodFill(ctx, canvas, px, py, hex) {
  const width = canvas.width, height = canvas.height
  if (px < 0 || py < 0 || px >= width || py >= height) return
  const image = ctx.getImageData(0, 0, width, height)
  const data = image.data
  const start = (py * width + px) * 4
  const sr = data[start], sg = data[start + 1], sb = data[start + 2], sa = data[start + 3]
  const [fr, fg, fb] = rgb(hex)
  if (Math.abs(sr - fr) <= 24 && Math.abs(sg - fg) <= 24 && Math.abs(sb - fb) <= 24 && sa === 255) return
  const matches = index => Math.abs(data[index] - sr) <= 24 && Math.abs(data[index + 1] - sg) <= 24
    && Math.abs(data[index + 2] - sb) <= 24 && Math.abs(data[index + 3] - sa) <= 24
  const stack = [[px, py]]
  while (stack.length) {
    const [x, y] = stack.pop()
    const row = y * width
    if (!matches((row + x) * 4)) continue
    let left = x, right = x
    while (left > 0 && matches((row + left - 1) * 4)) left--
    while (right < width - 1 && matches((row + right + 1) * 4)) right++
    for (let cx = left; cx <= right; cx++) {
      const i = (row + cx) * 4
      data[i] = fr; data[i + 1] = fg; data[i + 2] = fb; data[i + 3] = 255
    }
    for (const ny of [y - 1, y + 1]) {
      if (ny < 0 || ny >= height) continue
      for (let nx = left; nx <= right;) {
        if (matches((ny * width + nx) * 4)) {
          stack.push([nx, ny])
          while (nx <= right && matches((ny * width + nx) * 4)) nx++
        } else nx++
      }
    }
  }
  ctx.putImageData(image, 0, 0)
}

export function render(canvas, strokes) {
  const ctx = canvas.getContext('2d')
  const sx = canvas.width / 640, sy = canvas.height / 480
  ctx.save()
  ctx.setTransform(1, 0, 0, 1, 0, 0)
  ctx.fillStyle = '#fff'
  ctx.fillRect(0, 0, canvas.width, canvas.height)
  ctx.restore()
  for (const [color, width, batch] of strokes) {
    if (width === 0) {
      const [x, y] = batch[0]
      const px = Math.max(0, Math.min(canvas.width - 1, Math.floor(x * sx)))
      const py = Math.max(0, Math.min(canvas.height - 1, Math.floor(y * sy)))
      floodFill(ctx, canvas, px, py, colors[color])
      continue
    }
    ctx.save()
    ctx.scale(sx, sy)
    ctx.lineJoin = ctx.lineCap = 'round'
    ctx.strokeStyle = ctx.fillStyle = colors[color]
    ctx.lineWidth = width
    ctx.beginPath()
    ctx.arc(batch[0][0], batch[0][1], width / 2, 0, 2 * Math.PI)
    ctx.fill()
    ctx.beginPath()
    for (const pair of batch) ctx.lineTo(...pair)
    ctx.stroke()
    ctx.restore()
  }
}

export function editor(root, send, full=true) {
  root.innerHTML = `<div id="brush"><select aria-label="Espessura">${widths.map(w=>`<option>${w}</option>`).join('')}</select>
    <button type="button" class="gray" id="pencil" aria-pressed="true">Lápis</button>
    <button type="button" class="gray" id="fill" aria-pressed="false">Balde</button>
    <button type="button" class="gray" id="erase">Borracha</button>
    ${full?'<button type="button" class="gray" id="undo">Desfazer</button><button type="button" class="gray" id="redo" disabled>Refazer</button><button type="button" class="gray" id="clear">Limpar</button>':''}
    <div id="palette"></div></div><canvas width="640" height="480" id="paper"></canvas>`
  const paper = $('#paper')
  let ops = [], redoOps = [], color = 0, pointer = null, pending = [], timer, enabled = true, tool = 'pencil'
  function updateButtons() {
    const undo = $('#undo'), redo = $('#redo')
    if (undo) undo.disabled = !ops.length
    if (redo) redo.disabled = !redoOps.length
  }
  function apply(e) {
    if (!send && (e.type === 'begin' || e.type === 'points')) {
      const count = ops.reduce((n, stroke) => n + stroke[2].length, 0)
      if (count + e.points.length > 20000 || (e.type === 'begin' && ops.length >= 500)) {
        stop()
        return message('Limite do quadro', 'Limite de 500 traços ou 20 mil pontos. Exporte ou desfaça um traço.')
      }
    }
    if (e.type === 'begin') {
      redoOps = []
      ops.push([e.color, e.width, e.points])
    }
    if (e.type === 'points' && ops.length) ops.at(-1)[2].push(...e.points)
    if (e.type === 'fill') {
      redoOps = []
      ops.push([e.color, 0, e.points])
    }
    if (e.type === 'undo') {
      if (ops.length) redoOps.push(ops.pop())
    }
    if (e.type === 'redo') {
      if (e.stroke) {
        if (redoOps.length) redoOps.pop()
        ops.push(e.stroke)
      } else if (redoOps.length) {
        ops.push(redoOps.pop())
      }
    }
    if (e.type === 'clear') {
      ops = []
      redoOps = []
    }
    render(paper, ops)
    updateButtons()
  }
  const emit = send || apply
  function pick(index) {
    color = index
    Array.from($('#palette').children).forEach((child, i) => child.setAttribute('aria-pressed', index === i))
  }
  function setTool(next) {
    tool = next
    $('#pencil').setAttribute('aria-pressed', String(next === 'pencil'))
    $('#fill').setAttribute('aria-pressed', String(next === 'fill'))
  }
  colors.forEach((hex, i) => {
    const chip = document.createElement('button')
    chip.type = 'button'
    chip.setAttribute('aria-label', 'Cor ' + hex)
    const swatch = document.createElement('canvas')
    swatch.width = swatch.height = 20
    const ctx = swatch.getContext('2d')
    ctx.fillStyle = hex
    ctx.fillRect(0, 0, 20, 20)
    chip.append(swatch)
    chip.onclick = () => pick(i)
    $('#palette').append(chip)
  })
  pick(0)
  $('#pencil').onclick = () => setTool('pencil')
  $('#fill').onclick = () => setTool('fill')
  $('#erase').onclick = () => { setTool('pencil'); pick(3) }
  if (full) {
    $('#undo').onclick = () => emit({type: 'undo'})
    $('#redo').onclick = () => emit({type: 'redo'})
    $('#clear').onclick = () => { if (confirm('Limpar todo o desenho?')) emit({type: 'clear'}) }
  }
  function coord(e) {
    const rect = paper.getBoundingClientRect()
    return [[e.clientX - rect.x, rect.width, 640], [e.clientY - rect.y, rect.height, 480]]
      .map(([v, size, max]) => Math.max(0, Math.min(max - 1, Math.floor(v * max / size))))
  }
  function flush() {
    if (pending.length) emit({type: 'points', points: pending.splice(0, 32)})
  }
  paper.onpointerdown = e => {
    if (!enabled || e.button !== 0) return
    if (tool === 'fill') {
      e.preventDefault()
      emit({type: 'fill', color, points: [coord(e)]})
      return
    }
    if (pointer !== null) return
    pointer = e.pointerId
    paper.setPointerCapture(pointer)
    emit({type: 'begin', color, width: Number($('#brush select').value), points: [coord(e)]})
    timer = setInterval(flush, 40)
  }
  paper.onpointermove = e => {
    if (e.pointerId === pointer) pending[Math.min(pending.length, 31)] = coord(e)
  }
  function stop() {
    clearInterval(timer)
    pointer = null
    pending = []
  }
  paper.onlostpointercapture = e => {
    if (e.pointerId === pointer) {
      flush()
      emit({type: 'end'})
      stop()
    }
  }
  apply({type: 'clear'})
  return {apply, data: () => ops, replace(board) { stop(); ops = board; redoOps = []; render(paper, ops); updateButtons() },
    enable(value) { enabled = value; $('#brush').hidden = !value; if (!value) stop() }}
}

export async function practice(id) {
  const board = editor($('#studio'))
  if (id) board.replace((await api('drawings/' + encodeURIComponent(id))).operations)
  $('#studio').insertAdjacentHTML('beforeend', `<p><button class="gray" id="export">Exportar PNG</button>
    <button class="orange" id="save">Salvar desenho</button> <a href="/meus-desenhos/">Meus desenhos</a></p>`)
  $('#export').onclick = () => {
    const link = document.createElement('a')
    link.href = $('#paper').toDataURL()
    link.download = 'desenho.png'
    link.click()
  }
  $('#save').onclick = act(async () => {
    if (!me.role) return message('Salvar', 'Entre em uma conta confirmada para salvar seus desenhos.')
    if (!board.data().length) return message('Salvar', 'Faça um desenho primeiro.')
    await api('drawings', {operations: board.data()})
    modal('Desenho salvo', '<a href="/meus-desenhos/">Ver meus desenhos e publicar</a>')
  })
}
