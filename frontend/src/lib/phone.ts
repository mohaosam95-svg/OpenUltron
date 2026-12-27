/**
 * The Android app's link to the desktop Ultron.
 *
 * Synced: the PC answered at the saved Tailscale address with the pairing key,
 * so the phone uses the PC's brain, tools, voice and shared history.
 * Standalone: no PC in reach, so the phone talks to a cloud model with the
 * user's own key, speaks with Android's voice, and queues chat lines to upload
 * to the PC's history on the next sync.
 *
 * On the PC (browser HUD or desktop app) none of this applies: hub() is '' and
 * every call stays same-origin, exactly as before.
 */
import { Channel, invoke } from '@tauri-apps/api/core';
import { authHeaders, isTauri } from './api';
import { deleteCachedPhoneSecret, getCachedPhoneSecret, setCachedPhoneSecret } from './phone-secret';
import { copyPcKeys, type Paid, type Provider } from './brain';

export type PhoneLink = {
  address: string; // https://my-pc.tail1234.ts.net (from Settings on the PC)
  key: string; // pairing key shown on the PC
  cloudBase: string; // OpenAI-compatible endpoint for standalone mode
  cloudKey: string;
  cloudModel: string;
  standalone: boolean; // chosen in Settings: never use the PC
  nvidia: string; // free keys, added in the setup screen (lib/brain.ts)
  openrouter: string;
  google: string;
  claude: string;
  openai: string;
  paid: Paid | ''; // the one paid AI you switched on, if any
  off: Provider[]; // free ones you switched off
};

const LINK = 'ultron.phone';
const QUEUE = 'ultron.phone.queue';
const SECRET_FIELDS = ['key', 'cloudKey', 'nvidia', 'openrouter', 'google', 'claude', 'openai'] as const;
const LEGACY_PC_KEYS = 'ultron.phone.pckeys';
const DEFAULTS: PhoneLink = {
  address: '',
  key: '',
  cloudBase: 'https://openrouter.ai/api/v1',
  cloudKey: '',
  cloudModel: 'google/gemini-2.5-flash',
  standalone: false,
  nvidia: '',
  openrouter: '',
  google: '',
  claude: '',
  openai: '',
  paid: '',
  off: [],
};

export const onPhone = (): boolean => isTauri() && /Android/i.test(navigator.userAgent);

export function loadLink(): PhoneLink {
  try {
    const saved = { ...DEFAULTS, ...JSON.parse(localStorage.getItem(LINK) || '{}') } as PhoneLink;
    if (onPhone()) for (const field of SECRET_FIELDS) saved[field] = getCachedPhoneSecret('link.' + field) || saved[field] || '';
    return saved;
  } catch {
    return { ...DEFAULTS };
  }
}

/** Move phone credentials out of WebView storage and into Android Keystore. */
export async function hydratePhoneSecrets(): Promise<void> {
  if (!onPhone()) return;
  let legacy: Record<string, unknown> = {};
  try { legacy = JSON.parse(localStorage.getItem(LINK) || '{}'); } catch { legacy = {}; }
  for (const field of SECRET_FIELDS) {
    const name = 'link.' + field;
    try {
      const stored = await invoke<{ value?: string }>('plugin:ultronphone|secureGet', { name });
      const value = stored?.value || (typeof legacy[field] === 'string' ? legacy[field] as string : '');
      if (value) {
        setCachedPhoneSecret(name, value);
        if (!stored?.value) await invoke('plugin:ultronphone|secureSet', { name, value });
      }
      legacy[field] = '';
    } catch {
      // Keep legacy values in place if secure storage cannot migrate them.
    }
  }
  const legacyPc = localStorage.getItem(LEGACY_PC_KEYS);
  try {
    const stored = await invoke<{ value?: string }>('plugin:ultronphone|secureGet', { name: 'pc.keys' });
    const value = stored?.value || legacyPc || '';
    if (value) {
      setCachedPhoneSecret('pc.keys', value);
      if (!stored?.value) await invoke('plugin:ultronphone|secureSet', { name: 'pc.keys', value });
    }
    if (legacyPc && value) localStorage.removeItem(LEGACY_PC_KEYS);
  } catch {
    // Keep the legacy copy until the encrypted copy is safely written.
  }
  localStorage.setItem(LINK, JSON.stringify(legacy));
}

export async function saveLink(l: PhoneLink): Promise<void> {
  const clean = { ...l, address: l.address.trim().replace(/\/+$/, '') };
  if (onPhone()) {
    await Promise.all(SECRET_FIELDS.map(async (field) => {
      const name = 'link.' + field;
      const value = clean[field] || '';
      setCachedPhoneSecret(name, value);
      await invoke('plugin:ultronphone|secureSet', { name, value });
      clean[field] = '';
    }));
  }
  localStorage.setItem(LINK, JSON.stringify(clean));
}

export function getPhoneSecret(name: 'pc.keys'): string {
  return getCachedPhoneSecret(name);
}

export async function setPhoneSecret(name: 'pc.keys', value: string): Promise<void> {
  if (!onPhone()) {
    localStorage.setItem(LEGACY_PC_KEYS, value);
    return;
  }
  setCachedPhoneSecret(name, value);
  await invoke('plugin:ultronphone|secureSet', { name, value });
}

export async function deletePhoneSecret(name: 'pc.keys'): Promise<void> {
  deleteCachedPhoneSecret(name);
  if (onPhone()) await invoke('plugin:ultronphone|secureDelete', { name });
  localStorage.removeItem(LEGACY_PC_KEYS);
}

let synced = false;
export const isSynced = (): boolean => !onPhone() || synced;

/** Prefix for Ultron API calls: '' on the PC, the PC's address on a synced phone. */
export const hub = (): string => (onPhone() && synced ? loadLink().address : '');

/** Is the PC reachable right now? Updates hub(). On sync, uploads queued chat. */
export async function checkLink(): Promise<boolean> {
  if (!onPhone()) return true;
  const { address, key, standalone } = loadLink();
  let ok = false;
  if (address && key && !standalone) {
    try {
      const r = await fetch(`${address}/v1/ultron/phone`, {
        headers: { 'X-Ultron-Phone': key },
        signal: AbortSignal.timeout(3000),
      });
      ok = r.ok;
    } catch {
      ok = false;
    }
  }
  const was = synced;
  synced = ok;
  if (ok && !was) await Promise.all([flushQueue(), copyPcKeys(address, key)]);
  return ok;
}

// ------------------------------------------------------------- shared history
export type HistoryEntry = { id: string; ts: number; role: 'user' | 'ultron'; text: string; from?: string };

function readQueue(): HistoryEntry[] {
  try {
    return JSON.parse(localStorage.getItem(QUEUE) || '[]');
  } catch {
    return [];
  }
}

async function postHistory(entries: HistoryEntry[], headers: Record<string, string>): Promise<boolean> {
  try {
    const r = await fetch(`${hub()}/v1/ultron/history`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...headers },
      body: JSON.stringify({ entries }),
    });
    return r.ok;
  } catch {
    return false;
  }
}

async function flushQueue(): Promise<void> {
  const q = readQueue();
  if (q.length && (await postHistory(q, authHeaders()))) localStorage.removeItem(QUEUE);
}

/** Store one exchange in the shared history (or queue it until the PC is back). */
export async function logTurn(user: string, reply: string): Promise<void> {
  const ts = Date.now() / 1000;
  const from = onPhone() ? 'phone' : 'pc';
  const id = () => `${from}-${crypto.randomUUID()}`;
  const entries: HistoryEntry[] = [
    { id: id(), ts, role: 'user', text: user, from },
    { id: id(), ts: ts + 0.001, role: 'ultron', text: reply, from },
  ];
  if (isSynced() && (await postHistory(entries, authHeaders()))) return;
  if (onPhone()) localStorage.setItem(QUEUE, JSON.stringify([...readQueue(), ...entries].slice(-400)));
}

export async function fetchHistory(limit = 30): Promise<HistoryEntry[]> {
  if (!isSynced()) return readQueue().slice(-limit);
  try {
    const r = await fetch(`${hub()}/v1/ultron/history?limit=${limit}`, { headers: authHeaders() });
    return r.ok ? ((await r.json()).entries as HistoryEntry[]) : [];
  } catch {
    return [];
  }
}

// ------------------------------------------------- Android speech in and out
// Android's WebView has no Web Speech API, so the app's VoicePlugin (Kotlin)
// uses the phone's own recognizer and text-to-speech.

/** Listen for one sentence. Resolves '' on silence or no match. */
export async function listenOnce(lang: string): Promise<string> {
  const r = await invoke<{ text?: string }>('plugin:ultronvoice|listen', { lang });
  return r?.text ?? '';
}

export async function speakNative(text: string, lang: string): Promise<void> {
  await invoke('plugin:ultronvoice|speak', { text, lang });
}

export function stopNative(): void {
  void invoke('plugin:ultronvoice|stop').catch(() => undefined);
}

/** The text of a QR code in the camera's picture, or ''. Only the middle square is read. */
export async function readQr(v: HTMLVideoElement): Promise<string> {
  const side = Math.min(v.videoWidth, v.videoHeight);
  if (!side) return '';
  const n = Math.min(side, 720);
  const c = document.createElement('canvas');
  c.width = c.height = n;
  const g = c.getContext('2d', { willReadFrequently: true })!;
  g.drawImage(v, (v.videoWidth - side) / 2, (v.videoHeight - side) / 2, side, side, 0, 0, n, n);
  const px = g.getImageData(0, 0, n, n).data;
  let gray = '';
  for (let i = 0; i < px.length; i += 4) gray += String.fromCharCode((px[i] * 77 + px[i + 1] * 150 + px[i + 2] * 29) >> 8);
  const r = await invoke<{ text?: string }>('plugin:ultronvoice|qr', { gray: btoa(gray), width: n });
  return r?.text ?? '';
}


/** Android display frames are sent only during a user-started MediaProjection session. */
export type PhoneScreenFrame = { jpegBase64: string; capturedAt: number };
let latestPhoneScreenFrame: string | null = null;
export const getLatestPhoneScreenFrame = (): string | null => latestPhoneScreenFrame;

export async function startPhoneScreenShare(onFrame?: (imageDataUrl: string, capturedAt: number) => void): Promise<void> {
  if (!onPhone()) throw new Error('Screen sharing is available in the Android app only.');
  // Never let a frame from a previous capture session satisfy the new-session handshake.
  latestPhoneScreenFrame = null;
  const channel = new Channel<PhoneScreenFrame>();
  channel.onmessage = (frame) => {
    try {
      if (!frame.jpegBase64) return;
      const image = `data:image/jpeg;base64,${frame.jpegBase64}`;
      latestPhoneScreenFrame = image;
      onFrame?.(image, frame.capturedAt);
    } finally {
      // One in-flight frame only: Android drops newer frames until this ACK arrives.
      void invoke('plugin:ultronphone|screenFrameAck').catch(() => undefined);
    }
  };
  await invoke('plugin:ultronphone|screenStart', { onFrame: channel });
}

export async function stopPhoneScreenShare(): Promise<void> {
  if (!onPhone()) return;
  await invoke('plugin:ultronphone|screenStop');
  latestPhoneScreenFrame = null;
}

export async function phoneScreenSnapshot(): Promise<string | null> {
  if (!onPhone()) return null;
  const frame = await invoke<PhoneScreenFrame>('plugin:ultronphone|screenSnapshot');
  if (!frame.jpegBase64) return null;
  latestPhoneScreenFrame = `data:image/jpeg;base64,${frame.jpegBase64}`;
  return latestPhoneScreenFrame;
}

export async function phoneScreenShareStatus(): Promise<{ active: boolean; error?: string }> {
  if (!onPhone()) return { active: false, error: 'La captura de pantalla solo está disponible en Android.' };
  const status = await invoke<{ active: boolean; error?: string }>('plugin:ultronphone|screenStatus');
  return status;
}

export async function phoneScreenShareActive(): Promise<boolean> {
  return (await phoneScreenShareStatus()).active;
}

export async function phoneAccessibilityEnabled(): Promise<boolean> {
  if (!onPhone()) return false;
  const status = await invoke<{ enabled: boolean }>('plugin:ultronphone|accessibilityStatus');
  return status.enabled;
}

export async function openPhoneAccessibilitySettings(): Promise<void> {
  await invoke('plugin:ultronphone|accessibilitySettings');
}

/** Coordinates are normalized to the current display (0..1), not raw pixels. */
export const phoneTap = (x: number, y: number): Promise<void> =>
  invoke('plugin:ultronphone|phoneTap', { x, y });
export const phoneLongPress = (x: number, y: number, durationMs = 700): Promise<void> =>
  invoke('plugin:ultronphone|phoneLongPress', { x, y, durationMs });
export const phoneSwipe = (x: number, y: number, x2: number, y2: number, durationMs = 450): Promise<void> =>
  invoke('plugin:ultronphone|phoneSwipe', { x, y, x2, y2, durationMs });
export const phoneScroll = (direction: 'up' | 'down'): Promise<void> =>
  invoke('plugin:ultronphone|phoneScroll', { direction });
export const phoneSetText = (text: string): Promise<void> =>
  invoke('plugin:ultronphone|phoneSetText', { text });
export const phoneBack = (): Promise<void> => invoke('plugin:ultronphone|phoneBack');
export const phoneOpenApp = (packageName: string): Promise<void> =>
  invoke('plugin:ultronphone|phoneOpenApp', { packageName });
export const phoneListApps = (): Promise<{ apps: { name: string; packageName: string }[] }> =>
  invoke('plugin:ultronphone|phoneListApps');
export const phoneOpenUrl = (url: string): Promise<void> =>
  invoke('plugin:ultronphone|phoneOpenUrl', { url });


export type PhoneWorkspaceStatus = { selected: boolean; name: string; writeEnabled: boolean };
export type PhoneWorkspaceFile = { path: string; name: string; directory: boolean; size: number; mimeType: string };

export const pickPhoneWorkspace = (): Promise<{ selected: boolean }> =>
  invoke('plugin:ultronphone|workspacePick');
export const phoneWorkspaceStatus = (): Promise<PhoneWorkspaceStatus> =>
  invoke('plugin:ultronphone|workspaceStatus');
export const setPhoneWorkspaceWriteEnabled = (enabled: boolean): Promise<{ writeEnabled: boolean }> =>
  invoke('plugin:ultronphone|workspaceSetWriteEnabled', { enabled });
export const phoneWorkspaceList = (path = ''): Promise<{ files: PhoneWorkspaceFile[]; truncated: boolean }> =>
  invoke('plugin:ultronphone|workspaceList', { path });
export const phoneWorkspaceSearch = (query: string): Promise<{ matches: { path: string; snippet: string }[]; filesScanned: number }> =>
  invoke('plugin:ultronphone|workspaceSearch', { query });
export const phoneWorkspaceRead = (path: string): Promise<{ path: string; text: string; bytes: number }> =>
  invoke('plugin:ultronphone|workspaceRead', { path });
export const phoneWorkspaceWrite = (path: string, content: string): Promise<{ path: string; bytes: number }> =>
  invoke('plugin:ultronphone|workspaceWrite', { path, content });

// ------------------------------------------------------------------- cameras
export type Cam = 'back' | 'front' | 'both';

/** "open the front camera", "use both cameras", "flip the camera", "exit vision": which one, or null. */
export function cameraCommand(said: string, now: Cam): Cam | 'on' | 'off' | null {
  const s = said
    .toLowerCase()
    .replace(/[^a-z ]/g, ' ')
    .replace(/\b(ultron|please|the|my|to|mode|now)\b/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
  if (/^(exit|close|stop|end|turn off) (vision|cameras?)$/.test(s)) return 'off';
  if (/^(flip|switch|change) cameras?$/.test(s)) return now === 'back' ? 'front' : 'back';
  const m = s.match(/^(?:(?:open|start|turn on|switch|use|show) )?(back|rear|front|selfie|both|dual) cameras?$/);
  if (m) return /front|selfie/.test(m[1]) ? 'front' : /both|dual/.test(m[1]) ? 'both' : 'back';
  return /^((open|start|turn on) (vision|camera)|vision)$/.test(s) ? 'on' : null;
}

type Msg = { role: string; content: string };
/** Standalone phone: put the camera picture into the last question (OpenAI image format). */
export function withImage(messages: Msg[], image: string | null, source: 'screen' | 'camera' = 'camera'): object[] {
  if (!image || !messages.length) return messages;
  const last = messages[messages.length - 1];
  const guidance = source === 'screen'
    ? 'This is a current screenshot of my Android phone display. Read the visible interface and text; distinguish UI elements from the wallpaper.'
    : 'This picture is what my phone camera sees right now. Answer from it, name things exactly, read any text, and say so if you cannot tell. If two pictures are side by side, they are my back and front cameras.';
  const text = `${last.content}\n\n(${guidance})`;
  return [...messages.slice(0, -1), { role: last.role, content: [{ type: 'text', text }, { type: 'image_url', image_url: { url: image } }] }];
}

/** A camera that has just opened sends black pictures first. */
export function isBlack(px: Uint8ClampedArray): boolean {
  for (let i = 0; i < px.length; i += 4) if (px[i] + px[i + 1] + px[i + 2] > 36) return false;
  return true;
}
