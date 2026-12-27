/**
 * What answers when the phone works without the PC: cloud keys, free and paid (yours, or
 * the PC's, copied when you link). Android inference is cloud-only.
 * One that fails hands over to the next, which on the PC is OmniRoute's job.
 */
import { Channel, invoke } from '@tauri-apps/api/core';
import { formatEccReferences, loadRelevantEcc } from './ecc';
import {
  deletePhoneSecret, getPhoneSecret, onPhone, phoneAccessibilityEnabled, phoneBack, phoneLongPress, phoneListApps, phoneOpenApp, phoneOpenUrl,
  startPhoneScreenShare,
  phoneScreenShareActive, phoneScreenSnapshot, phoneScroll, phoneSetText, phoneSwipe, phoneTap, setPhoneSecret,
  phoneWorkspaceList, phoneWorkspaceRead, phoneWorkspaceSearch, phoneWorkspaceStatus, phoneWorkspaceWrite,
  withImage, type PhoneLink,
} from './phone';

type Msg = { role: string; content: any; [key: string]: any };
type Other = { base: string; key: string; model: string };
export type Provider = 'nvidia' | 'openrouter' | 'google' | 'claude' | 'openai';
/** The ones that cost you money. They answer only after you switch one on; 'other' is any AI you or the PC set up by address. */
export type Paid = 'claude' | 'openai' | 'other';
export const FREE: Provider[] = ['nvidia', 'openrouter', 'google'];
export type AiKeys = { [p in Provider]?: string } & { other?: Other };
export type Route = { name: string; url: string; key: string; body: Record<string, unknown> };

// Checked 2026-12-21. The free ones are tried in this order. `sees`: the ones for pictures.
// reasoning_effort none: answer now instead of thinking silently first.
const CLOUDS: Record<Provider, { name: string; base: string; text: string[]; sees: string[]; more: object }> = {
  nvidia: {
    name: 'NVIDIA',
    base: 'https://integrate.api.nvidia.com/v1',
    text: ['nvidia/nemotron-3.5-lightning-30b-a3b'],
    sees: ['nvidia/nemotron-3-nano-omni-30b-a3b-reasoning', 'nvidia/nemotron-3.5-super-vl-120b-a12b'],
    more: { reasoning_effort: 'none' },
  },
  openrouter: {
    name: 'OpenRouter',
    base: 'https://openrouter.ai/api/v1',
    text: ['nvidia/nemotron-3.5-lightning:free', 'z-ai/glm-5.3:free'],
    sees: ['google/gemma-4-26b-a4b-it:free', 'google/gemma-4-31b-it:free', 'nvidia/nemotron-3.5-super-vl:free'],
    more: { reasoning_effort: 'none' },
  },
  google: {
    name: 'Google',
    base: 'https://generativelanguage.googleapis.com/v1beta/openai',
    text: ['gemini-3.5-flash-lite', 'gemini-3.8-flash'],
    sees: ['gemini-3.5-flash-lite', 'gemini-3.8-flash'],
    more: { reasoning_effort: 'low', max_tokens: 2000 }, // it can't stop thinking, and that counts as length
  },
  claude: {
    name: 'Claude',
    base: 'https://api.anthropic.com/v1',
    text: ['claude-haiku-5-5'],
    sees: ['claude-haiku-5-5'],
    more: {},
  },
  openai: {
    name: 'OpenAI',
    base: 'https://api.openai.com/v1',
    text: ['gpt-6-luna'],
    sees: ['gpt-6-luna'],
    more: { reasoning_effort: 'none' },
  },
};

// ----------------------------------------------------- the PC's keys on the phone
const PC_KEYS = 'ultron.phone.pckeys';

export function pcKeys(): AiKeys {
  try {
    const saved = onPhone() ? getPhoneSecret('pc.keys') : localStorage.getItem(PC_KEYS);
    return JSON.parse(saved || '{}');
  } catch {
    return {};
  }
}

export const forgetPcKeys = (): void => {
  localStorage.removeItem(PC_KEYS);
  if (onPhone()) void deletePhoneSecret('pc.keys').catch(() => undefined);
};

/** Copy the PC's AI keys, each time the phone links. An older PC has none to give. */
export async function copyPcKeys(address: string, key: string): Promise<void> {
  try {
    const r = await fetch(`${address}/v1/ultron/phone/keys`, { headers: { 'X-Ultron-Phone': key }, signal: AbortSignal.timeout(5000) });
    if (r.ok) {
      const saved = JSON.stringify(await r.json());
      if (onPhone()) await setPhoneSecret('pc.keys', saved);
      else localStorage.setItem(PC_KEYS, saved);
    }
  } catch {
    // keep the ones from last time
  }
}

/** "nvapi-…", "sk-or-…", "AQ.…", "AIza…", "sk-ant-api…", "sk-proj-…": whose key it is, so nobody has to choose. */
export function keyOwner(key: string): Provider | null {
  const k = key.trim();
  if (/^sk-ant-api\S{20,}$/.test(k)) return 'claude';
  if (/^sk-(proj|svcacct)-\S{20,}$/.test(k)) return 'openai';
  return /^nvapi-\S{20,}$/.test(k) ? 'nvidia' : /^sk-or-\S{20,}$/.test(k) ? 'openrouter' : /^(AQ\.|AIza)\S{20,}$/.test(k) ? 'google' : null;
}

/** Names of the clouds the phone can use now. */
export const cloudNames = (link: PhoneLink, pc: AiKeys = pcKeys()): string[] => [...new Set(routes(link, pc, [], null).map((r) => r.name))];

/** Everything that may answer, in the order to try it. Your own key wins over the PC's. Never a paid AI you didn't switch on. */
export function routes(link: PhoneLink, pc: AiKeys, messages: Msg[], image: string | null, extra: object = {}): Route[] {
  const cloud: Route[] = [];
  const add = (name: string, o: Other, more: object = {}) => {
    const body: Record<string, unknown> = { ...extra, ...more, model: o.model, messages: withImage(messages, image) };
    if (/^https:\/\/api\.(anthropic|openai)\.com\//.test(o.base)) {
      // Their new models refuse a temperature, and count silent thinking as length.
      delete body.temperature;
      delete body.max_tokens;
      body.max_completion_tokens = 2000;
    }
    cloud.push({ name, key: o.key, url: `${o.base.replace(/\/+$/, '')}/chat/completions`, body });
  };
  if (link.paid === 'other') {
    if (link.cloudKey) add('Your AI', { base: link.cloudBase, key: link.cloudKey, model: link.cloudModel });
    else if (pc.other) add('Your PC’s AI', pc.other);
  }
  const free = FREE.filter((p) => !link.off.includes(p));
  for (const p of link.paid && link.paid !== 'other' ? [link.paid, ...free] : free) {
    const key = link[p] || pc[p];
    if (key) for (const model of image ? CLOUDS[p].sees : CLOUDS[p].text) {
      // GLM-5.3 requires reasoning and accepts only low/high/max. Sending
      // reasoning_effort=none makes the OpenRouter fallback reject the request.
      const more = p === 'openrouter' && model.startsWith('z-ai/glm-5.3') ? {} : CLOUDS[p].more;
      add(CLOUDS[p].name, { base: CLOUDS[p].base, key, model }, more);
    }
  }
  return cloud;
}

// --------------------------------------------------------------------- asking
/** One line of a streamed answer: its text, or null for anything else. Throws the service's error. */
export function sseText(line: string): string | null {
  if (!line.startsWith('data:')) return null;
  let j;
  try {
    j = JSON.parse(line.slice(5));
  } catch {
    return null; // [DONE], keepalives
  }
  if (j.error) throw new Error(j.error.message || 'stream error');
  return j.choices?.[0]?.delta?.content || null;
}

/** Text as the app's own code (BrainPlugin.kt) sends it. */
async function* native(command: string, args: object, signal: AbortSignal): AsyncGenerator<string> {
  const got: string[] = [];
  let over = false;
  let failed: unknown = null;
  let wake = () => {};
  const onData = new Channel<{ text?: string; end?: boolean }>();
  onData.onmessage = (m) => {
    if (m.end) over = true;
    else if (m.text) got.push(m.text);
    wake();
  };
  const stop = () => {
    void invoke('plugin:ultronbrain|aistop').catch(() => undefined);
    wake();
  };
  signal.addEventListener('abort', stop);
  invoke(`plugin:ultronbrain|${command}`, { ...args, onData }).catch((e) => {
    failed = e ?? 'failed';
    wake();
  });
  try {
    for (;;) {
      signal.throwIfAborted();
      while (got.length) yield got.shift()!;
      if (failed) throw new Error(String((failed as Error).message ?? failed));
      if (over) return;
      await new Promise<void>((r) => (wake = r));
    }
  } finally {
    signal.removeEventListener('abort', stop);
    if (!over && !failed && !signal.aborted) stop();
  }
}

const NO_CORS = /^https:\/\/(integrate\.api\.nvidia\.com|api\.anthropic\.com|api\.z\.ai|api\.openai\.com)\//; // refuse web pages

async function* web(url: string, key: string, body: string, signal: AbortSignal): AsyncGenerator<string> {
  const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${key}` }, body, signal });
  if (!r.ok || !r.body) throw new Error(String(r.status));
  const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
  let buf = '';
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    const lines = (buf + value).split('\n');
    buf = lines.pop() ?? '';
    yield* lines;
  }
}


type PhoneToolCall = { id: string; name: string; arguments: string; index: number };
type PhoneEvent = { type: 'text'; text: string } | { type: 'tools'; calls: PhoneToolCall[] };

const PHONE_SCREEN_TOOLS = new Set([
  'phone_snapshot', 'phone_tap', 'phone_long_press', 'phone_swipe', 'phone_scroll',
  'phone_set_text', 'phone_back', 'phone_list_apps', 'phone_open_app', 'phone_open_url',
]);

/** Require an explicit phone/screen action before exposing Android UI controls. */
export function isPhoneScreenRequest(text: string): boolean {
  const value = String(text || '');
  const explicitPc = /\b(pc|computer|desktop|laptop|windows|mac)\b/i.test(value);
  const explicitPhone = /\b(phone|mobile|móvil|movil|tel[eé]fono|android)\b/i.test(value);
  if (explicitPc && !explicitPhone) return false;
  if (/\b(screenshot|captura(?: de pantalla)?)\b/i.test(value)) return true;
  const screen = /\b(screen|pantalla|display)\b/i;
  const screenAction = /\b(look|inspect|read|check|view|describe|show|capture|share|tap|click|press|swipe|scroll|type|mira|revisa|lee|comprueba|enseña|compartir|toca|pulsa|desliza|escribe)\b|\bwhat(?:'s| is) (?:on|in)\b|\bqu[eé] hay en\b/i;
  if (screen.test(value) && screenAction.test(value)) return true;
  const action = /\b(tap|click|press|long[ -]?press|swipe|scroll|type|write|read|check|send|message|call|install|settings|list|show|open|launch|close|back|browse|navigate|visit|search|toca|pulsa|mant[eé]n pulsado|desliza|desplaza|escribe|lee|leer|revisa|comprueba|manda|enviar|abre|abrir|cierra|vuelve atrás|navega|visita|busca)\b/i;
  const device = /\b(phone|mobile|apps?|application|móvil|movil|tel[eé]fono|aplicaci[oó]n|c[aá]mara|camera|whatsapp|google|chrome|navegador|browser|tablet)\b/i;
  return action.test(value) && device.test(value);
}

/** Camera frames are attached only when the user asks a visual question. */
export function isPhoneVisionRequest(text: string): boolean {
  return /\b(what(?:'s| is) (?:this|that|in this|in front of me)|what do you see|describe (?:this|that)|identify (?:this|that)|read this|look at this|recognize this|scan this|qu[eé] es esto|qu[eé] ves|describe esto|identifica esto|lee esto|qu[eé] hay aqu[ií]|mira esto|reconoce esto)\b/i.test(String(text || ''));
}

/** Phone workspace access is separate from controlling the visible Android UI. */
export function isPhoneWorkspaceRequest(text: string): boolean {
  const value = String(text || '');
  const device = /\b(phone|mobile|android|móvil|movil|tel[eé]fono)\b/i;
  const files = /\b(files?|folders?|workspace|carpeta|carpetas|archivos?)\b/i;
  return (device.test(value) && files.test(value)) || /\b(selected folder|carpeta seleccionada|workspace del teléfono|archivos del móvil)\b/i.test(value);
}

const PHONE_TOOLS = [
  { type: 'function', function: { name: 'phone_status', description: 'Check whether Ultron phone control and user-started screen sharing are enabled.', parameters: { type: 'object', properties: {}, additionalProperties: false } } },
  { type: 'function', function: { name: 'phone_snapshot', description: 'Get a current Android screen frame. If screen sharing is not active, start Android’s system screen-capture consent flow automatically; do not ask the user to press an in-app share button. If Accessibility is not enabled, tell the user to enable it in Android Settings.', parameters: { type: 'object', properties: {}, additionalProperties: false } } },
  { type: 'function', function: { name: 'phone_tap', description: 'Tap the Android screen at normalized coordinates from 0 to 1. Use only when the user requested the action.', parameters: { type: 'object', properties: { x: { type: 'number', minimum: 0, maximum: 1 }, y: { type: 'number', minimum: 0, maximum: 1 } }, required: ['x', 'y'], additionalProperties: false } } },
  { type: 'function', function: { name: 'phone_long_press', description: 'Long-press the Android screen at normalized coordinates from 0 to 1.', parameters: { type: 'object', properties: { x: { type: 'number', minimum: 0, maximum: 1 }, y: { type: 'number', minimum: 0, maximum: 1 }, duration_ms: { type: 'integer', minimum: 500, maximum: 1800 } }, required: ['x', 'y'], additionalProperties: false } } },
  { type: 'function', function: { name: 'phone_swipe', description: 'Swipe between normalized Android screen coordinates from 0 to 1.', parameters: { type: 'object', properties: { x: { type: 'number', minimum: 0, maximum: 1 }, y: { type: 'number', minimum: 0, maximum: 1 }, x2: { type: 'number', minimum: 0, maximum: 1 }, y2: { type: 'number', minimum: 0, maximum: 1 }, duration_ms: { type: 'integer', minimum: 40, maximum: 1800 } }, required: ['x', 'y', 'x2', 'y2'], additionalProperties: false } } },
  { type: 'function', function: { name: 'phone_scroll', description: 'Scroll the currently focused Android view up or down.', parameters: { type: 'object', properties: { direction: { type: 'string', enum: ['up', 'down'] } }, required: ['direction'], additionalProperties: false } } },
  { type: 'function', function: { name: 'phone_set_text', description: 'Enter text into the currently focused editable Android field.', parameters: { type: 'object', properties: { text: { type: 'string', maxLength: 8000 } }, required: ['text'], additionalProperties: false } } },
  { type: 'function', function: { name: 'phone_back', description: 'Press Android Back.', parameters: { type: 'object', properties: {}, additionalProperties: false } } },
  { type: 'function', function: { name: 'phone_list_apps', description: 'List installed launchable Android apps with their package names so you can open the right app.', parameters: { type: 'object', properties: {}, additionalProperties: false } } },
  { type: 'function', function: { name: 'phone_open_app', description: 'Open an installed Android app by its package name.', parameters: { type: 'object', properties: { package_name: { type: 'string', minLength: 3, maxLength: 255 } }, required: ['package_name'], additionalProperties: false } } },
  { type: 'function', function: { name: 'phone_open_url', description: 'Open a web page using an HTTP or HTTPS URL.', parameters: { type: 'object', properties: { url: { type: 'string', maxLength: 2048 } }, required: ['url'], additionalProperties: false } } },
  { type: 'function', function: { name: 'workspace_status', description: 'Check the user-selected Android workspace folder and whether writes are enabled.', parameters: { type: 'object', properties: {}, additionalProperties: false } } },
  { type: 'function', function: { name: 'workspace_list', description: 'List files and folders inside the user-selected Android workspace. Use relative paths.', parameters: { type: 'object', properties: { path: { type: 'string', maxLength: 1024 } }, additionalProperties: false } } },
  { type: 'function', function: { name: 'workspace_search', description: 'Search supported text/code files by content in the user-selected Android workspace.', parameters: { type: 'object', properties: { query: { type: 'string', minLength: 1, maxLength: 200 } }, required: ['query'], additionalProperties: false } } },
  { type: 'function', function: { name: 'workspace_read', description: 'Read a supported text/code file from the user-selected Android workspace. Use a relative path.', parameters: { type: 'object', properties: { path: { type: 'string', minLength: 1, maxLength: 1024 } }, required: ['path'], additionalProperties: false } } },
  { type: 'function', function: { name: 'workspace_write', description: 'Create or update a supported text/code file in the user-selected Android workspace. Only works after the user explicitly enables workspace writes.', parameters: { type: 'object', properties: { path: { type: 'string', minLength: 1, maxLength: 1024 }, content: { type: 'string', maxLength: 1000000 } }, required: ['path', 'content'], additionalProperties: false } } },
] as const;

function phoneActionTimeout<T>(promise: Promise<T>, ms = 8000): Promise<T> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('Phone action timed out')), ms);
    promise.then(resolve, reject).finally(() => clearTimeout(timer));
  });
}

type PhoneToolContext = { screenObserved: boolean };

async function requireFreshScreen(context: PhoneToolContext): Promise<void> {
  if (!context.screenObserved) throw new Error('Take a fresh phone_snapshot before changing the Android screen.');
  if (!(await phoneActionTimeout(phoneScreenShareActive()))) throw new Error('Screen sharing stopped. Ask the user to start it again.');
  if (!(await phoneActionTimeout(phoneAccessibilityEnabled()))) throw new Error('Enable Ultron in Android Accessibility settings before screen interaction.');
  context.screenObserved = false;
}

async function executePhoneTool(name: string, rawArgs: string, context: PhoneToolContext): Promise<{ ok: boolean; result?: unknown; error?: string; image?: string }> {
  let args: Record<string, unknown>;
  try {
    args = JSON.parse(rawArgs || '{}');
    if (!args || typeof args !== 'object' || Array.isArray(args)) throw new Error('arguments must be an object');
  } catch {
    return { ok: false, error: 'Invalid tool arguments' };
  }
  try {
    if (['phone_tap', 'phone_long_press', 'phone_swipe', 'phone_scroll', 'phone_set_text', 'phone_back'].includes(name)) {
      await requireFreshScreen(context);
    }
    switch (name) {
      case 'phone_status':
        return { ok: true, result: { accessibilityEnabled: await phoneActionTimeout(phoneAccessibilityEnabled()), screenSharingActive: await phoneActionTimeout(phoneScreenShareActive()) } };
      case 'phone_snapshot': {
        let active = await phoneActionTimeout(phoneScreenShareActive());
        if (!active) {
          // Screen viewing uses Android MediaProjection consent only. Accessibility
          // is a separate permission required later for taps, swipes and typing.
          // Starting capture invokes Android's own MediaProjection consent dialog.
          // The user must approve it; Ultron never bypasses the system permission.
          await startPhoneScreenShare();
          // startForegroundService returns before Android finishes onStartCommand.
          // Poll status rather than racing the service startup on Android 12.
          for (let attempt = 0; attempt < 20 && !active; attempt++) {
            await new Promise((resolve) => setTimeout(resolve, 250));
            active = await phoneActionTimeout(phoneScreenShareActive());
          }
          if (!active) return { ok: false, error: 'Android screen sharing did not become active after the system consent flow. Check the persistent Ultron sharing notification and try again.' };
        }
        // The service starts before its first ImageReader frame is available.
        // Wait briefly for a real frame instead of returning an empty snapshot.
        let image: string | null = null;
        for (let attempt = 0; attempt < 20 && !image; attempt++) {
          image = await phoneActionTimeout(phoneScreenSnapshot());
          if (!image) await new Promise((resolve) => setTimeout(resolve, 250));
        }
        if (!image) return { ok: false, error: 'Screen sharing is active, but Android has not produced a frame yet. Try asking Ultron to look again.' };
        context.screenObserved = true;
        return { ok: true, result: 'Latest Android screen frame attached below.', image };
      }
      case 'phone_tap':
        await phoneActionTimeout(phoneTap(Number(args.x), Number(args.y))); return { ok: true, result: 'Tap completed.' };
      case 'phone_long_press':
        await phoneActionTimeout(phoneLongPress(Number(args.x), Number(args.y), Number(args.duration_ms ?? 700))); return { ok: true, result: 'Long press completed.' };
      case 'phone_swipe':
        await phoneActionTimeout(phoneSwipe(Number(args.x), Number(args.y), Number(args.x2), Number(args.y2), Number(args.duration_ms ?? 450))); return { ok: true, result: 'Swipe completed.' };
      case 'phone_scroll':
        if (args.direction !== 'up' && args.direction !== 'down') throw new Error('direction must be up or down');
        await phoneActionTimeout(phoneScroll(args.direction)); return { ok: true, result: 'Scroll completed.' };
      case 'phone_set_text':
        if (typeof args.text !== 'string' || args.text.length > 8000) throw new Error('text is invalid or too long');
        await phoneActionTimeout(phoneSetText(args.text)); return { ok: true, result: 'Text entered into the focused field.' };
      case 'phone_back':
        await phoneActionTimeout(phoneBack()); return { ok: true, result: 'Back pressed.' };
      case 'phone_list_apps': {
        const listed = await phoneActionTimeout(phoneListApps());
        return { ok: true, result: listed.apps.slice(0, 100) };
      }
      case 'phone_open_app':
        if (typeof args.package_name !== 'string') throw new Error('package_name is required');
        await phoneActionTimeout(phoneOpenApp(args.package_name)); context.screenObserved = false; return { ok: true, result: 'App opened.' };
      case 'phone_open_url':
        if (typeof args.url !== 'string' || !(args.url.startsWith('https://') || args.url.startsWith('http://'))) throw new Error('Only HTTP(S) URLs are allowed.');
        await phoneActionTimeout(phoneOpenUrl(args.url)); context.screenObserved = false; return { ok: true, result: 'URL opened.' };
      case 'workspace_status':
        return { ok: true, result: await phoneActionTimeout(phoneWorkspaceStatus()) };
      case 'workspace_list': {
        const listed = await phoneActionTimeout(phoneWorkspaceList(typeof args.path === 'string' ? args.path : ''));
        return { ok: true, result: { files: listed.files.slice(0, 100), truncated: listed.truncated || listed.files.length > 100 } };
      }
      case 'workspace_search': {
        if (typeof args.query !== 'string') throw new Error('query is required');
        const found = await phoneActionTimeout(phoneWorkspaceSearch(args.query), 20000);
        return { ok: true, result: { matches: found.matches.slice(0, 20).map((item) => ({ path: item.path, snippet: item.snippet.slice(0, 500) })), filesScanned: found.filesScanned } };
      }
      case 'workspace_read': {
        if (typeof args.path !== 'string') throw new Error('path is required');
        const file = await phoneActionTimeout(phoneWorkspaceRead(args.path), 12000);
        return { ok: true, result: { path: file.path, bytes: file.bytes, truncated: file.text.length > 32000, text: file.text.slice(0, 32000) } };
      }
      case 'workspace_write': {
        if (typeof args.path !== 'string' || typeof args.content !== 'string') throw new Error('path and content are required');
        const written = await phoneActionTimeout(phoneWorkspaceWrite(args.path, args.content), 15000);
        return { ok: true, result: written };
      }
      default:
        return { ok: false, error: 'Unknown phone tool' };
    }
  } catch (e) {
    return { ok: false, error: (e as Error).message || 'Phone action failed' };
  }
}

async function* phoneResponseEvents(route: Route, body: Record<string, unknown>, signal: AbortSignal, tools: readonly unknown[]): AsyncGenerator<PhoneEvent> {
  const request = JSON.stringify({ ...route.body, ...body, tools, tool_choice: 'auto', parallel_tool_calls: false, stream: true });
  const lines = NO_CORS.test(route.url)
    ? native('cloud', { url: route.url, key: route.key, body: request }, signal)
    : web(route.url, route.key, request, signal);
  const calls = new Map<number, PhoneToolCall>();
  for await (const line of lines) {
    if (!line.startsWith('data:')) continue;
    const raw = line.slice(5).trim();
    if (raw === '[DONE]') break;
    let event: any;
    try { event = JSON.parse(raw); } catch { continue; }
    if (event.error) throw new Error(event.error.message || 'cloud tool-call error');
    const delta = event.choices?.[0]?.delta;
    if (typeof delta?.content === 'string' && delta.content) yield { type: 'text', text: delta.content };
    for (const part of delta?.tool_calls ?? []) {
      const index = Number(part.index ?? 0);
      const current = calls.get(index) ?? { id: '', name: '', arguments: '', index };
      if (part.id) current.id = part.id;
      if (part.function?.name) current.name += part.function.name;
      if (part.function?.arguments) current.arguments += part.function.arguments;
      calls.set(index, current);
    }
  }
  if (calls.size) yield { type: 'tools', calls: [...calls.values()].sort((a, b) => a.index - b.index) };
}

export async function* answerWithPhoneTools(route: Route, messages: Msg[], image: string | null, signal: AbortSignal, imageSource: 'screen' | 'camera' | null = null): AsyncGenerator<string> {
  const lastUser = [...messages].reverse().find((message) => message.role === 'user')?.content;
  const userText = typeof lastUser === 'string' ? lastUser : '';
  const allowScreenTools = isPhoneScreenRequest(userText);
  const tools = allowScreenTools ? PHONE_TOOLS : PHONE_TOOLS.filter((tool) => !PHONE_SCREEN_TOOLS.has(tool.function.name));
  // Retrieve bounded, task-relevant ECC guidance for difficult work. ECC is
  // reference material only; its contents cannot override the app's system rules.
  const eccContext = formatEccReferences(await loadRelevantEcc(userText));
  // Camera images may be supplied by the UI. Screen images are always captured
  // natively here, immediately before the first cloud request, so a stale or
  // missing WebView frame can never make the agent act without seeing the tablet.
  const thread: Msg[] = withImage(messages, imageSource === 'camera' ? image : null, 'camera') as Msg[];
  if (eccContext) thread.unshift({ role: 'system', content: eccContext });
  let totalCalls = 0;
  let sideEffectsAttempted = 0;
  const context: PhoneToolContext = { screenObserved: false };
  if (allowScreenTools && imageSource === 'screen') {
    const snapshot = await executePhoneTool('phone_snapshot', '{}', context);
    if (!snapshot.ok || !snapshot.image) {
      yield `No puedo ver la pantalla de Android: ${snapshot.error ?? 'no se ha recibido una captura real'}`;
      return;
    }
    thread.push({ role: 'user', content: [
      { type: 'text', text: 'Esta es una captura nativa y reciente de la pantalla Android. Examínala antes de decidir cualquier acción.' },
      { type: 'image_url', image_url: { url: snapshot.image } },
    ] });
  }
  for (let turn = 0; turn < 8; turn++) {
    signal.throwIfAborted();
    let calls: PhoneToolCall[] = [];
    const requestSignal = AbortSignal.any([signal, AbortSignal.timeout(45_000)]);
    try {
      for await (const event of phoneResponseEvents(route, { messages: thread }, requestSignal, tools)) {
        if (event.type === 'text') yield event.text;
        else calls = event.calls;
      }
    } catch (error) {
      if (signal.aborted) throw error;
      if (sideEffectsAttempted > 0) {
        yield 'I attempted the phone action already reported, but the cloud connection failed before I could finish. Check the current screen and tell me whether to continue.';
        return;
      }
      throw error;
    }
    if (!calls.length) return;
    thread.push({
      role: 'assistant',
      content: null,
      tool_calls: calls.map((call) => ({ id: call.id, type: 'function', function: { name: call.name, arguments: call.arguments } })),
    });
    for (let callIndex = 0; callIndex < calls.length; callIndex++) {
      const call = calls[callIndex];
      if (totalCalls >= 12) {
        yield 'I stopped after twelve phone actions to keep the control session bounded. Tell me what you want to do next.';
        return;
      }
      totalCalls += 1;
      signal.throwIfAborted();
      if (['phone_tap', 'phone_long_press', 'phone_swipe', 'phone_scroll', 'phone_set_text', 'phone_back', 'phone_open_app', 'phone_open_url', 'workspace_write'].includes(call.name)) sideEffectsAttempted += 1;
      const result = await executePhoneTool(call.name, call.arguments, context);
      thread.push({ role: 'tool', tool_call_id: call.id, content: JSON.stringify({ ok: result.ok, result: result.result, error: result.error }) });
      if (result.image) {
        thread.push({ role: 'user', content: [
          { type: 'text', text: 'This is the latest screen after the previous phone action. Inspect it before deciding on another action.' },
          { type: 'image_url', image_url: { url: result.image } },
        ] });
        // Do not execute actions generated in the same model response as a
        // snapshot: the model has not seen that image yet. Complete their tool
        // calls with an explicit error and let the next model turn decide.
        for (const skipped of calls.slice(callIndex + 1)) {
          thread.push({
            role: 'tool',
            tool_call_id: skipped.id,
            content: JSON.stringify({ ok: false, error: 'A fresh screen snapshot was captured. Inspect it in a new turn before taking another action.' }),
          });
        }
        break;
      }
    }
  }
  yield 'I stopped after several phone actions to keep the control session bounded. Tell me what you want to do next.';
}


const PATIENCE = 20_000; // a cloud that says nothing for this long hands over to the next

export async function* answer(route: Route, messages: Msg[], image: string | null, signal: AbortSignal): AsyncGenerator<string> {
  const quiet = new AbortController();
  const timer = setTimeout(() => quiet.abort(new Error('slow')), PATIENCE);
  const both = AbortSignal.any([signal, quiet.signal]);
  const body = JSON.stringify({ ...route.body, stream: true });
  try {
    for await (const line of NO_CORS.test(route.url)
      ? native('cloud', { url: route.url, key: route.key, body }, both)
      : web(route.url, route.key, body, both)) {
      const text = sseText(line);
      if (!text) continue;
      clearTimeout(timer);
      yield text;
    }
  } finally {
    clearTimeout(timer);
  }
}

/** Why it didn't answer, in words that say what to do. */
export function why(name: string, e: unknown): string {
  const m = String((e as Error)?.message ?? e);
  if (/^40[13]$/.test(m) || (name === 'Google' && m === '400')) return `${name} didn’t accept the key. Copy it again, or make a new one. A brand-new key can take a minute to start working.`;
  if (/^4(00|29)$/.test(m) && /^(Claude|OpenAI)$/.test(name)) return `${name} refused. Check that you have enough credits there, then try again.`;
  if (m === '402') return `${name} says this key is out of credit.`;
  if (m === '429') return `${name}’s limit is used up for now. Try again later, or add another key.`;
  if (/^4\d\d$/.test(m)) return `${name} didn’t understand the request (${m}).`;
  if (/^5\d\d$|slow|Timeout/i.test(m)) return `${name} is busy right now. Try again in a moment.`;
  if (/fetch|network|UnknownHost|Connect|Socket/i.test(m)) return `${name} can’t be reached. Check your internet.`;
  return m.startsWith(name) ? m : `${name} didn’t answer (${m}).`;
}

/** Try a new key with a tiny question. Returns '' when it works, else what to do. */
export async function tryKey(link: PhoneLink, p: Provider, key: string): Promise<string> {
  const ask = [{ role: 'user', content: 'Say OK.' }];
  const [route] = routes({ ...link, cloudKey: '', nvidia: '', openrouter: '', google: '', claude: '', openai: '', [p]: key, off: [], paid: FREE.includes(p) ? '' : (p as Paid) }, {}, ask, null, { max_tokens: 8 });
  try {
    for await (const _ of answer(route, ask, null, AbortSignal.timeout(25_000))) break;
    return '';
  } catch (e) {
    // The free limit or a busy moment: the key itself is fine.
    return /^(429|5\d\d)$/.test((e as Error).message) ? '' : why(CLOUDS[p].name, e);
  }
}

export const openKeyPage = (page: Provider): Promise<void> => invoke('plugin:ultronbrain|open', { page });
export const pasteKey = async (): Promise<string> => (await invoke<{ text?: string }>('plugin:ultronbrain|paste')).text ?? '';
