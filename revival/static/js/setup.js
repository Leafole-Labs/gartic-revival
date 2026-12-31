const form = document.querySelector('#setupForm')
const error = document.querySelector('#setupError')
let csrf = ''

async function session() {
  const response = await fetch('/api/v1/session', {credentials: 'same-origin'})
  const data = await response.json()
  if (!response.ok) throw new Error(data.error || 'Não foi possível iniciar a configuração.')
  csrf = data.csrf
  return data
}

session().catch(failure)

function failure(err) {
  error.textContent = err.message || 'Não foi possível concluir a configuração.'
}

form.addEventListener('submit', async event => {
  event.preventDefault()
  error.textContent = ''
  const data = Object.fromEntries(new FormData(form))
  data.accepted = form.elements.accepted.checked
  if (data.email.toLowerCase() !== data.confirmEmail.toLowerCase()) {
    error.textContent = 'Os e-mails não coincidem.'
    return
  }
  if (data.password !== data.confirmPassword) {
    error.textContent = 'As senhas não coincidem.'
    return
  }
  const button = form.querySelector('button[type=submit]')
  if (button.disabled) return
  button.disabled = true
  button.textContent = 'Criando...'
  try {
    if (!csrf) await session()
    const response = await fetch('/api/v1/setup', {
      method: 'POST', credentials: 'same-origin',
      headers: {'Content-Type': 'application/json', 'X-CSRF': csrf},
      body: JSON.stringify(data)
    })
    const result = await response.json().catch(() => ({}))
    if (!response.ok) {
      if (response.status === 409) {
        error.textContent = result.error || 'Configuração inicial já concluída.'
        setTimeout(() => location.href = '/', 900)
        return
      }
      throw new Error(result.error || 'Não foi possível criar a administração.')
    }
    location.href = result.redirect || '/admin/'
  } catch (err) {
    failure(err)
  } finally {
    button.disabled = false
    button.textContent = 'Criar administração'
  }
})
