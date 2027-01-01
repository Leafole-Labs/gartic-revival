const show = (id, text) => { document.getElementById(id).textContent = text }

async function read(path, timeout = 7000) {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeout)
  try {
    const response = await fetch(path, {signal: controller.signal})
    if (!response.ok) throw new Error()
    return response.json()
  } finally {
    clearTimeout(timer)
  }
}

async function check() {
  let stage = "http"
  show("http", "Verificando…")
  show("db", "Verificando…")
  show("ws", "Aguardando…")
  try {
    const health = await read("/health")
    show("http", "Disponível")
    show("version", health.version)
    stage = "db"
    const db = await read("/api/v1/diagnostics")
    show("db", db.journal === "wal" && db.foreignKeys ? "WAL · schema " + db.schema : "Configuração inválida")
    stage = "ws"
    const session = await read("/api/v1/session")
    const url = new URL("/ws/v1", location.href)
    url.protocol = location.protocol === "https:" ? "wss:" : "ws:"
    const socket = new WebSocket(url)
    const wsTimer = setTimeout(() => {
      if (document.getElementById("ws").textContent === "Aguardando…") {
        show("ws", "Sem resposta")
        try { socket.close() } catch {}
      }
    }, 7000)
    socket.onopen = () => socket.send(JSON.stringify({v: 1, type: "sync", csrf: session.csrf}))
    socket.onmessage = event => {
      let data
      try { data = JSON.parse(event.data) } catch { return }
      if (data.type === "ready") socket.send(JSON.stringify({v: 1, type: "ping"}))
      if (data.type === "pong") {
        clearTimeout(wsTimer)
        show("ws", "Conectado")
      }
    }
    socket.onerror = () => { clearTimeout(wsTimer); show("ws", "Desconectado") }
    socket.onclose = () => { clearTimeout(wsTimer); if (document.getElementById("ws").textContent !== "Conectado") show("ws", "Desconectado") }
    window.addEventListener("pagehide", () => { clearTimeout(wsTimer); socket.close() })
  } catch {
    show(stage, stage === "ws" ? "Desconectado" : "Falha na verificação")
  }
}

check()
