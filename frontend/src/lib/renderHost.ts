/** Defaults for a single-host render box (ComfyUI + llama.cpp + render-info). */
export const DEFAULT_COMFY_PORT = '8188'
export const DEFAULT_LLM_PORT = '8080'
export const DEFAULT_RENDER_INFO_PORT = '8190'

export type HostParts = {
  base: string
  comfyPort: string
  llmPort: string
  /** True when ports differ from defaults or Comfy/LLM hosts differ. */
  customPorts: boolean
  /** True when Comfy and llama.cpp are on different hosts (needs two URL fields). */
  splitHosts: boolean
  llmBase: string
}

function withScheme(raw: string): string {
  const text = raw.trim()
  if (!text) return text
  return /^[a-zA-Z][a-zA-Z0-9+.-]*:\/\//.test(text) ? text : `http://${text}`
}

/** Parse a typed host URL; strip path/query; optional port is returned separately. */
export function parseHostInput(raw: string): { base: string; port: string } | null {
  try {
    const url = new URL(withScheme(raw))
    if (!url.hostname) return null
    const base = `${url.protocol}//${url.hostname}`
    const port = url.port || (url.protocol === 'https:' ? '443' : url.protocol === 'http:' ? '80' : '')
    return { base, port }
  } catch {
    return null
  }
}

export function joinHostPort(base: string, port: string): string {
  const trimmed = base.trim().replace(/\/+$/, '')
  return `${trimmed}:${port.trim()}`
}

export function parseStoredServers(comfyUrl: string, llmUrl: string): HostParts {
  const comfy = parseHostInput(comfyUrl)
  const llm = parseHostInput(llmUrl)
  if (!comfy || !llm) {
    return {
      base: comfyUrl, comfyPort: DEFAULT_COMFY_PORT, llmPort: DEFAULT_LLM_PORT,
      customPorts: true, splitHosts: true, llmBase: llmUrl,
    }
  }
  const splitHosts = comfy.base !== llm.base
  const customPorts = splitHosts
    || comfy.port !== DEFAULT_COMFY_PORT
    || llm.port !== DEFAULT_LLM_PORT
  return {
    base: comfy.base,
    comfyPort: comfy.port || DEFAULT_COMFY_PORT,
    llmPort: llm.port || DEFAULT_LLM_PORT,
    customPorts,
    splitHosts,
    llmBase: llm.base,
  }
}

export function buildServerUrls(parts: {
  base: string
  comfyPort: string
  llmPort: string
  customPorts: boolean
  splitHosts?: boolean
  llmBase?: string
}): { comfy_url: string; llm_url: string } | null {
  const comfy = parseHostInput(parts.base)
  if (!comfy) return null
  const comfyPort = parts.customPorts ? parts.comfyPort.trim() : DEFAULT_COMFY_PORT
  const llmPort = parts.customPorts ? parts.llmPort.trim() : DEFAULT_LLM_PORT
  if (!/^\d{1,5}$/.test(comfyPort) || !/^\d{1,5}$/.test(llmPort)) return null
  if (parts.splitHosts) {
    const llm = parseHostInput(parts.llmBase || '')
    if (!llm) return null
    return { comfy_url: joinHostPort(comfy.base, comfyPort), llm_url: joinHostPort(llm.base, llmPort) }
  }
  return {
    comfy_url: joinHostPort(comfy.base, comfyPort),
    llm_url: joinHostPort(comfy.base, llmPort),
  }
}
