'use strict'

const $ = (id) => document.getElementById(id)
const token = location.hash.slice(1) || sessionStorage.getItem('launcher-token') || ''
sessionStorage.setItem('launcher-token', token)
history.replaceState(null, '', '/')
let current = null
let dirty = false
let logs = null
let polling = false
let servicesKey = ''
const stateLabels = { stopped: 'Stopped', starting: 'Starting', loading: 'Loading', ready: 'Ready', external: 'Started elsewhere', exited: 'Exited' }
const modeHelp = {
  all: 'This computer runs the image/video engines and the Studio website.',
  render: 'This computer provides generation for a Studio website running here or on another computer. Render info tells that website which launch options are on.',
  web: 'This computer runs the Studio website and stores your gallery. Set the rendering server URLs in Studio Settings.',
}

async function api(path, body) {
  const response = await fetch('/api/' + path, {
    method: body === undefined ? 'GET' : 'POST',
    headers: { 'X-Launcher-Token': token, 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const result = await response.json()
  if (!response.ok) throw new Error(result.error || `Request failed (${response.status})`)
  return result
}

function showError(id, message) {
  $(id).textContent = message || ''
  $(id).hidden = !message
}

function accessValue(prefix) {
  return $(prefix + '-access').value === 'custom' ? $(prefix + '-custom').value.trim() : $(prefix + '-access').value
}

function formConfig() {
  return {
    mode: $('mode').value, render_host: accessValue('render'), ui_host: accessValue('ui'),
    model: $('model').value.trim(), llm_gpu_layers: Number($('llm-gpu-layers').value),
    llm_kv_offload: $('llm-kv-offload').checked, low_vram_mode: $('low-vram-mode').checked,
  }
}

function networkHints() {
  for (const prefix of ['render', 'ui']) $(prefix + '-custom-label').hidden = $(prefix + '-access').value !== 'custom'
  $('network-warning').hidden = accessValue('render') === '127.0.0.1' && accessValue('ui') === '127.0.0.1'
  $('mode-help').textContent = modeHelp[$('mode').value]
  $('render-access').disabled = $('mode').value === 'web'
  $('render-custom').disabled = $('mode').value === 'web'
  $('model').disabled = $('mode').value === 'web'
  $('llm-gpu-layers').disabled = $('mode').value === 'web'
  $('llm-kv-offload').disabled = $('mode').value === 'web'
  // Web only keeps Low VRAM as the fallback used when Render info cannot be reached.
  $('ui-access').disabled = $('mode').value === 'render'
  $('ui-custom').disabled = $('mode').value === 'render'
}

function fillForm(config) {
  $('mode').value = config.mode
  $('model').value = config.model
  $('llm-gpu-layers').value = config.llm_gpu_layers
  $('llm-kv-offload').checked = config.llm_kv_offload
  $('low-vram-mode').checked = !!config.low_vram_mode
  for (const [prefix, host] of [['render', config.render_host], ['ui', config.ui_host]]) {
    $(prefix + '-access').value = ['127.0.0.1', '0.0.0.0'].includes(host) ? host : 'custom'
    $(prefix + '-custom').value = host
  }
  networkHints()
}

function element(tag, text, className) {
  const node = document.createElement(tag)
  if (text !== undefined) node.textContent = text
  if (className) node.className = className
  return node
}

function renderServices(data) {
  const key = JSON.stringify([data.services, data.operation.active, dirty])
  if (key === servicesKey) return
  servicesKey = key
  const fragment = document.createDocumentFragment()
  for (const service of data.services) {
    const card = element('article', undefined, 'card')
    const head = element('div', undefined, 'section-head')
    head.append(element('h3', service.label), element('span', stateLabels[service.state], 'badge ' + service.state))
    const host = service.listen_host === '0.0.0.0' ? location.hostname : service.listen_host
    card.append(head, element('p', `http://${host}:${service.port}`, 'url'))
    if (service.changed) card.append(element('p', 'Settings changed — restart to apply', 'hint changed'))
    if (service.state === 'external') card.append(element('p', 'This service was started outside the manager. Stop it in its original terminal once, then start it here. We will not stop an unknown process.', 'hint'))
    if (service.state === 'exited') card.append(element('p', `Service exited${service.exit_code !== null ? ` (code ${service.exit_code})` : ''}. Open Logs to see why.`, 'hint changed'))
    const actions = element('div', undefined, 'actions')
    for (const [action, label] of [['start', 'Start'], ['restart', 'Restart'], ['stop', 'Stop']]) {
      const button = element('button', label, 'secondary')
      button.dataset.action = action
      button.dataset.target = service.id
      button.disabled = data.operation.active || dirty || service.state === 'external' ||
        (action !== 'start' && !service.managed) || (action === 'start' && service.managed)
      button.setAttribute('aria-label', `${label} ${service.label}`)
      actions.append(button)
    }
    const button = element('button', 'Logs', 'secondary')
    button.dataset.logs = service.id
    button.setAttribute('aria-label', `${service.label} logs`)
    actions.append(button)
    card.append(actions)
    fragment.append(card)
  }
  $('services').replaceChildren(fragment)
}

function renderAddresses(data) {
  const host = data.config.render_host
  const addresses = host === '0.0.0.0' ? data.addresses : host === '127.0.0.1' ? [] : [host]
  const comfy = data.services.find((service) => service.id === 'comfy')
  const llama = data.services.find((service) => service.id === 'llama')
  const website = data.services.find((service) => service.id === 'frontend')
  const fragment = document.createDocumentFragment()
  for (const ip of addresses) {
    const row = element('div', undefined, 'address')
    const info = data.services.find((service) => service.id === 'info')
    row.append(
      element('p', `ComfyUI: http://${ip}:${comfy.port}`, 'url'),
      element('p', `llama.cpp: http://${ip}:${llama.port}`, 'url'),
      element('p', `Render info: http://${ip}:${info.port}`, 'url'),
    )
    fragment.append(row)
  }
  const uiHost = data.config.ui_host
  for (const ip of uiHost === '0.0.0.0' ? data.addresses : uiHost === '127.0.0.1' ? [] : [uiHost]) {
    const row = element('div', undefined, 'address')
    row.append(element('p', `Studio website: http://${ip}:${website.port}`, 'url'))
    fragment.append(row)
  }
  $('addresses').replaceChildren(fragment)
  const links = (data.panel_urls || []).map((url, index) => {
    const link = element('a', `${index === 0 ? 'Local' : 'Network'}: ${new URL(url).origin}`, 'url')
    link.href = url
    link.target = '_blank'
    link.rel = 'noreferrer'
    const row = element('p')
    row.append(link)
    return row
  })
  $('panel-addresses').replaceChildren(...links)
  $('address-help').textContent = host === '127.0.0.1'
    ? 'Rendering access is set to “This computer only”. Choose “Other computers on my network” and restart rendering services to connect remotely.'
    : 'Use the IP on your trusted LAN or VPN. These are saved settings: services must be started/restarted before the URLs work. If no IP is listed, use this computer’s LAN/VPN address.'
}

function render(data) {
  current = data
  if (!dirty) fillForm(data.config)
  $('settings-fields').disabled = data.operation.active
  $('action-state').textContent = data.operation.message
  $('cancel').hidden = !data.operation.active
  showError('operation-error', data.operation.error)
  renderServices(data)
  for (const button of document.querySelectorAll('.group-actions [data-action]')) button.disabled = data.operation.active || dirty
  $('root').textContent = data.root
  const website = data.services.find((service) => service.id === 'frontend')
  const remote = !['127.0.0.1', 'localhost'].includes(location.hostname)
  const localWebsite = website.listen_host === '127.0.0.1'
  $('open-studio').setAttribute('aria-disabled', String(remote && localWebsite))
  $('open-studio').title = remote && localWebsite ? 'Allow network access to the Studio website and restart it first.' : ''
  if (remote && localWebsite) $('open-studio').removeAttribute('href')
  else $('open-studio').href = `http://${website.listen_host === '0.0.0.0' ? location.hostname : website.listen_host}:${website.port}`
  const options = data.models.map((model) => {
    const option = document.createElement('option')
    option.value = model
    return option
  })
  $('models').replaceChildren(...options)
  renderAddresses(data)
}

async function refreshLogs() {
  if (!logs) return
  const name = logs
  const data = await api('logs/' + name)
  if (logs !== name) return
  for (const stream of ['out', 'err']) {
    const pre = $('log-' + stream)
    if (pre.textContent !== data[stream]) {
      pre.textContent = data[stream]
      pre.scrollTop = pre.scrollHeight
    }
  }
}

async function refresh() {
  if (polling) return
  polling = true
  try {
    render(await api('status'))
    await refreshLogs()
    showError('connection-error', null)
  } catch (error) {
    showError('connection-error', `${error.message}. If the controller was closed, open the launcher again. Your services are not stopped.`)
  } finally {
    polling = false
  }
}

$('settings').addEventListener('input', () => {
  dirty = true
  $('save-result').textContent = 'Unsaved changes. Save before starting or restarting.'
  networkHints()
  if (current) render(current)
})
$('settings').addEventListener('submit', async (event) => {
  event.preventDefault()
  try {
    const config = await api('config', formConfig())
    dirty = false
    fillForm(config)
    $('save-result').textContent = 'Saved. Panel access updated; restart services to apply their changes.'
    showError('connection-error', null)
    await refresh()
  } catch (error) {
    showError('connection-error', error.message)
  }
})
document.addEventListener('click', async (event) => {
  const button = event.target.closest('button')
  if (!button) return
  try {
    if (button.dataset.action) {
      await api('action', { action: button.dataset.action, target: button.dataset.target })
      await refresh()
    } else if (button.dataset.logs) {
      logs = button.dataset.logs
      $('log-title').textContent = current.services.find((service) => service.id === logs).label + ' logs'
      $('log-panel').hidden = false
      await refreshLogs()
      $('log-panel').scrollIntoView({ behavior: 'smooth', block: 'start' })
    } else if (button.id === 'close-logs') {
      logs = null
      $('log-panel').hidden = true
    } else if (button.id === 'cancel') {
      await api('cancel', {})
      await refresh()
    }
  } catch (error) {
    showError('connection-error', error.message)
  }
})
void refresh()
setInterval(refresh, 2000)
