import { supabase } from '../supabase'

type NativeInboundMessage =
  | { type: 'native:set-session'; access_token: string; refresh_token: string }
  | { type: 'native:log'; level?: 'debug' | 'info' | 'warn' | 'error'; message: string }

function parseMessage(data: unknown): NativeInboundMessage | null {
  if (typeof data !== 'string') return null
  try {
    const obj = JSON.parse(data) as any
    if (!obj || typeof obj.type !== 'string') return null
    return obj
  } catch {
    return null
  }
}

async function handleMessage(data: unknown) {
  const msg = parseMessage(data)
  if (!msg) return

  if (msg.type === 'native:log') {
    // eslint-disable-next-line no-console
    console.log(`[native] ${msg.level || 'info'}: ${msg.message}`)
    return
  }

  if (msg.type === 'native:set-session') {
    if (!msg.access_token || !msg.refresh_token) return
    await supabase.auth.setSession({
      access_token: msg.access_token,
      refresh_token: msg.refresh_token,
    })
  }
}

/**
 * Installs a message bridge for the iOS/Android hybrid WebView shell.
 *
 * Native -> Web: posts JSON messages to set session after OAuth/magic-link flows.
 */
export function installNativeBridge() {
  if (typeof window === 'undefined') return
  const w = window as any
  if (!w.__STIMULIR_NATIVE__) return

  // RN WebView can emit messages on either document or window depending on platform.
  const handler = (event: any) => {
    void handleMessage(event?.data)
  }

  window.addEventListener('message', handler)
  document.addEventListener('message', handler as any)
}
