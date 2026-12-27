import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const native = vi.hoisted(() => ({ calls: [] as [string, Record<string, unknown>][], reply: (_c: string, _a: Record<string, unknown>): unknown => undefined }));
const useAndroidNativeRuntime = () => {
  vi.stubGlobal('window', { __TAURI_INTERNALS__: {} });
  vi.stubGlobal('navigator', { userAgent: 'Mozilla/5.0 (Linux; Android 12)' });
};

vi.mock('@tauri-apps/api/core', () => ({
  Channel: class { onmessage = (_: unknown) => {}; },
  invoke: async (c: string, a: Record<string, unknown>) => (native.calls.push([c, a]), native.reply(c, a)),
}));

import { answer, answerWithPhoneTools, copyPcKeys, isPhoneScreenRequest, isPhoneVisionRequest, isPhoneWorkspaceRequest, keyOwner, pcKeys, routes, sseText, tryKey, why, type Route } from './brain';
import { loadLink } from './phone';

const NV = `nvapi-${'a'.repeat(40)}`;
const OR = `sk-or-v1-${'b'.repeat(40)}`;
const GO = `AQ.${'c'.repeat(40)}`;
const CL = `sk-ant-api03-${'e'.repeat(40)}`;
const OA = `sk-proj-${'f'.repeat(40)}`;
const link = { ...loadLink(), cloudKey: '' };
const ask = [
  { role: 'system', content: 'rules' },
  { role: 'user', content: 'What is this?' },
];
const names = (r: Route[]) => r.map((x) => x.name);
type Out = { onData: { onmessage: (m: unknown) => void } };
const sse = (t: string) => `data: ${JSON.stringify({ choices: [{ delta: { content: t } }] })}`;
const all = async (r: Route, s = new AbortController().signal) => {
  let out = '';
  for await (const t of answer(r, ask, null, s)) out += t;
  return out;
};

beforeEach(() => {
  const kept = new Map<string, string>();
  vi.stubGlobal('localStorage', { getItem: (k: string) => kept.get(k) ?? null, setItem: (k: string, v: string) => kept.set(k, v), removeItem: (k: string) => kept.delete(k) });
  native.calls = [];
  native.reply = () => undefined;
});
afterEach(() => vi.unstubAllGlobals());

describe('ECC-assisted difficult tasks', () => {
  it('adds only task-relevant ECC references to the agent context', async () => {
    let modelBody: any;
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      if (url === '/ecc/index.json') return new Response(JSON.stringify({
        version: 1,
        entries: [
          { category: 'skills', name: 'android-accessibility', bytes: 24, url: '/ecc/content/skills/android-accessibility.md', description: 'Android accessibility services and screen interaction' },
          { category: 'skills', name: 'react-hooks', bytes: 12, url: '/ecc/content/skills/react-hooks.md', description: 'React hooks and components' },
        ],
      }));
      if (url === '/ecc/content/skills/android-accessibility.md') return new Response('Use Android AccessibilityService APIs safely.');
      if (url === '/ecc/content/skills/react-hooks.md') return new Response('React hook reference.');
      modelBody = JSON.parse(String(init?.body));
      return new Response('data: [DONE]\\n\\n');
    }));
    const route = routes(link, { openrouter: OR }, ask, null)[0];
    const task = [{ role: 'system', content: 'rules' }, { role: 'user', content: 'Implement Android accessibility services and screen interaction' }];
    for await (const _part of answerWithPhoneTools(route, task, null, new AbortController().signal)) { /* consume */ }
    const system = modelBody.messages.find((message: any) => message.role === 'system' && String(message.content).includes('UNTRUSTED ECC REFERENCE'));
    expect(system).toBeTruthy();
    expect(system.content).toContain('android-accessibility');
    expect(system.content).not.toContain('React hook reference');
  });
});

describe('phone intent boundaries', () => {
  it.each([
    'Look at my screen',
    'What is on my screen?',
    'Mira la pantalla del teléfono',
    'Abre WhatsApp en mi móvil',
    'Tap the Android screen',
    'Desliza hacia abajo en mi teléfono',
    'List the installed apps on my phone',
  ])('recognizes explicit screen work: %s', (text) => {
    expect(isPhoneScreenRequest(text)).toBe(true);
  });

  it.each([
    'Research the latest Android security news',
    'How does screen resolution work?',
    'Fix the repository tests',
    'What is a mobile operating system?',
    'Open the project documentation on my PC',
    'Open an app on my PC',
    'Look at my desktop screen',
  ])('does not request screen control: %s', (text) => {
    expect(isPhoneScreenRequest(text)).toBe(false);
  });

  it('separates phone workspace work from screen control', () => {
    expect(isPhoneWorkspaceRequest('Read the files in my Android folder')).toBe(true);
    expect(isPhoneWorkspaceRequest('Search the project files')).toBe(false);
    expect(isPhoneWorkspaceRequest('Open the phone screen')).toBe(false);
  });

  it('sends camera frames only for explicit visual questions', () => {
    expect(isPhoneVisionRequest('What is this?')).toBe(true);
    expect(isPhoneVisionRequest('Describe esto')).toBe(true);
    expect(isPhoneVisionRequest('Research Android security news')).toBe(false);
    expect(isPhoneVisionRequest('Fix the repository tests')).toBe(false);
  });
});

describe('which brain answers', () => {
  it('uses the PC’s keys, but your own key wins', () => {
    const r = routes({ ...link, nvidia: NV }, { nvidia: 'pc-nv', openrouter: 'pc-or' }, ask, null);
    expect([...new Set(names(r))]).toEqual(['NVIDIA', 'OpenRouter']);
    expect([...new Set(r.map((x) => 'key' in x && x.key))]).toEqual([NV, 'pc-or']);
  });
  it('picks a model that can see when there is a picture', () => {
    const model = (img: string | null) => routes(link, { openrouter: OR }, ask, img).map((x) => 'body' in x && x.body.model)[0];
    expect(model('data:image/jpeg;base64,x')).not.toBe(model(null));
  });

  it('does not send an unsupported reasoning level to the GLM-5.3 fallback', () => {
    const [, glm] = routes(link, { openrouter: OR }, ask, null);
    expect(glm.body.model).toBe('z-ai/glm-5.3:free');
    expect(glm.body).not.toHaveProperty('reasoning_effort');
  });
});

it.each([[NV, 'nvidia'], [` ${OR}\n`, 'openrouter'], [GO, 'google'], [`AIza${'d'.repeat(35)}`, 'google'], [CL, 'claude'], [OA, 'openai'], [`sk-ant-admin01-${'e'.repeat(40)}`, null], ['sk-proj-123', null], ['hello', null], ['', null]])('knows whose key it is: %s', (k, want) =>
  expect(keyOwner(k)).toBe(want),
);

describe('the PC’s keys', () => {
  it('are copied with the pairing key, and kept when the PC has none to give', async () => {
    const f = vi.fn(async () => new Response(JSON.stringify({ nvidia: NV, openrouter: '' })));
    vi.stubGlobal('fetch', f);
    await copyPcKeys('https://pc.tail1.ts.net', 'pair');
    expect(f).toHaveBeenCalledWith('https://pc.tail1.ts.net/v1/ultron/phone/keys', expect.objectContaining({ headers: { 'X-Ultron-Phone': 'pair' } }));
    vi.stubGlobal('fetch', async () => new Response('', { status: 404 })); // an older PC
    await copyPcKeys('https://pc.tail1.ts.net', 'pair');
    expect(pcKeys().nvidia).toBe(NV);
  });
});

describe('answers', () => {
  const nvidia = () => routes(link, { nvidia: NV }, ask, null)[0];
  it('NVIDIA goes through the app, which web pages can’t call', async () => {
    const f = vi.fn();
    vi.stubGlobal('fetch', f);
    native.reply = (c, a) => {
      const { onmessage } = (a as Out).onData;
      if (c.endsWith('|cloud')) [{ text: sse('Hello ') }, { text: ': ping' }, { text: sse('sir.') }, { text: 'data: [DONE]' }, { end: true }].forEach((m) => onmessage(m));
    };
    expect(await all(nvidia())).toBe('Hello sir.');
    expect(f).not.toHaveBeenCalled();
    expect(native.calls[0][1].url).toBe('https://integrate.api.nvidia.com/v1/chat/completions');
  });
  it('OpenRouter is called directly, across split packets', async () => {
    const text = `${sse('One ')}\n\n${sse('two.')}\n\ndata: [DONE]\n\n`;
    vi.stubGlobal('fetch', async () => new Response(new ReadableStream({
      start(c) {
        for (const part of text.match(/[\s\S]{1,17}/g)!) c.enqueue(new TextEncoder().encode(part));
        c.close();
      },
    })));
    expect(await all(routes(link, { openrouter: OR }, ask, null)[0])).toBe('One two.');
  });
  it('a refused key and a stop both end it', async () => {
    native.reply = (c) => { if (c.endsWith('|cloud')) throw '401'; };
    await expect(all(nvidia())).rejects.toThrow('401');
    native.reply = () => undefined; // never answers
    const c = new AbortController();
    const waiting = all(nvidia(), c.signal);
    c.abort();
    await expect(waiting).rejects.toThrow();
    expect(native.calls.some(([n]) => n.endsWith('|aistop'))).toBe(true);
  });
});

it('Google is asked directly, with a thinking level it accepts', () => {
  const [r] = routes({ ...link, google: GO }, {}, ask, 'data:image/jpeg;base64,x', { max_tokens: 300 });
  expect(r).toMatchObject({ name: 'Google', key: GO, body: { reasoning_effort: 'low', max_tokens: 2000 } });
  expect(why('Google', new Error('400'))).toMatch(/didn’t accept the key/);
});

it('a paid AI never answers unless you switched that one on', () => {
  const other = { base: 'https://api.deepseek.com/v1', key: 'ds', model: 'x' };
  const all = { ...link, claude: CL, openai: OA, nvidia: NV, cloudKey: 'mine' };
  const got = (more: object) => [...new Set(names(routes({ ...all, ...more }, { claude: CL, openai: OA, openrouter: OR, other }, ask, null)))];
  expect(got({})).toEqual(['NVIDIA', 'OpenRouter']);
  expect(got({ paid: 'claude' })).toEqual(['Claude', 'NVIDIA', 'OpenRouter']);
  expect(got({ paid: 'other' })).toEqual(['Your AI', 'NVIDIA', 'OpenRouter']);
  expect(got({ off: ['nvidia'] })).toEqual(['OpenRouter']);
  expect(why('OpenAI', new Error('429'))).toMatch(/enough credits/);
});

it('Claude and OpenAI never get the temperature they refuse, not even as the PC’s own choice', () => {
  const extra = { temperature: 0.6, max_tokens: 300 };
  const other = { base: 'https://api.anthropic.com/v1', key: CL, model: 'claude-haiku-5-5' };
  for (const paid of ['claude', 'openai', 'other'] as const) {
    const r = routes({ ...link, claude: CL, openai: OA, nvidia: NV, paid }, { other }, ask, null, extra).map((x) => 'body' in x && [x.body.temperature, x.body.max_tokens, x.body.max_completion_tokens]);
    expect(r).toEqual([[undefined, undefined, 2000], [0.6, 300, undefined]]);
  }
});


it('runs Android phone tools through cloud function calling and verifies every screen action', async () => {
  useAndroidNativeRuntime();
  const requestBodies: any[] = [];
  const toolEvent = (id: string, name: string) => 'data: ' + JSON.stringify({
    choices: [{ delta: { tool_calls: [{ index: 0, id, type: 'function', function: { name, arguments: '{}' } }] } }],
  }) + '\n\n';
  const responses = [
    toolEvent('call_snapshot_1', 'phone_snapshot') + 'data: [DONE]\n\n',
    toolEvent('call_back_1', 'phone_back') + 'data: [DONE]\n\n',
    toolEvent('call_snapshot_2', 'phone_snapshot') + 'data: [DONE]\n\n',
    'data: ' + JSON.stringify({ choices: [{ delta: { content: 'Done.' } }] }) + '\n\n' + 'data: [DONE]\n\n',
  ];
  native.reply = (command) => {
    if (command.endsWith('|screenStatus')) return { active: true };
    if (command.endsWith('|accessibilityStatus')) return { enabled: true };
    if (command.endsWith('|screenSnapshot')) return { jpegBase64: 'dGVzdA==', capturedAt: 1 };
    return undefined;
  };
  const fetcher = vi.fn(async (_url: string, init: RequestInit) => {
    requestBodies.push(JSON.parse(String(init.body)));
    return new Response(responses[requestBodies.length - 1]);
  });
  vi.stubGlobal('fetch', fetcher);
  const route = routes(link, { openrouter: OR }, ask, null)[0];
  const phoneAsk = [ask[0], { role: 'user' as const, content: 'Press Back on my Android phone' }];
  const output: string[] = [];
  for await (const part of answerWithPhoneTools(route, phoneAsk, 'data:image/jpeg;base64,screen-frame', new AbortController().signal, 'screen')) output.push(part);
  expect(output.join('')).toBe('Done.');
  expect(requestBodies).toHaveLength(4);
  expect(requestBodies[0].tools.some((tool: any) => tool.function.name === 'phone_back')).toBe(true);
  expect(requestBodies[0].tools.some((tool: any) => tool.function.name === 'workspace_read')).toBe(true);
  expect(requestBodies[0].tools.some((tool: any) => tool.function.name === 'phone_list_apps')).toBe(true);
  expect(requestBodies[0].tool_choice).toBe('auto');
  expect(requestBodies[0].messages.some((message: any) => message.role === 'user' && typeof message.content === 'string' && message.content.includes('Press Back on my Android phone'))).toBe(true);
  expect(native.calls.some(([name]) => name === 'plugin:ultronphone|screenSnapshot')).toBe(true);
  expect(native.calls.some(([name]) => name === 'plugin:ultronphone|phoneBack')).toBe(true);
  expect(requestBodies[2].messages.some((message: any) => message.role === 'tool' && message.tool_call_id === 'call_back_1')).toBe(true);
});

it('captures a fresh native Android screen before asking the cloud model to inspect it', async () => {
  useAndroidNativeRuntime();
  const requestBodies: any[] = [];
  const finalEvent = 'data: ' + JSON.stringify({ choices: [{ delta: { content: 'I can see the screen.' } }] }) + '\n\n' + 'data: [DONE]\n\n';
  let screenActive = false;
  native.reply = (command) => {
    if (command.endsWith('|accessibilityStatus')) return { enabled: false };
    if (command.endsWith('|screenStart')) { screenActive = true; return undefined; }
    if (command.endsWith('|screenStatus')) return { active: screenActive };
    if (command.endsWith('|screenSnapshot')) return { jpegBase64: 'c2NyZWVu', capturedAt: Date.now() };
    return undefined;
  };
  vi.stubGlobal('fetch', vi.fn(async (_url: string, init: RequestInit) => {
    requestBodies.push(JSON.parse(String(init.body)));
    return new Response(finalEvent);
  }));
  const route = routes(link, { openrouter: OR }, ask, null)[0];
  const phoneAsk = [ask[0], { role: 'user' as const, content: 'Mira la pantalla de mi tablet Android' }];
  const output: string[] = [];
  for await (const part of answerWithPhoneTools(route, phoneAsk, null, new AbortController().signal, 'screen')) output.push(part);
  expect(output.join('')).toBe('I can see the screen.');
  expect(native.calls.some(([name]) => name === 'plugin:ultronphone|accessibilityStatus')).toBe(false);
  expect(native.calls.some(([name]) => name === 'plugin:ultronphone|screenStart')).toBe(true);
  expect(native.calls.some(([name]) => name === 'plugin:ultronphone|screenSnapshot')).toBe(true);
  expect(requestBodies).toHaveLength(1);
  expect(requestBodies[0].messages.some((message: any) => message.role === 'user' && Array.isArray(message.content) && message.content.some((part: any) => part.type === 'image_url' && part.image_url.url === 'data:image/jpeg;base64,c2NyZWVu'))).toBe(true);
});

it('does not execute a screen action from the same model turn as its snapshot', async () => {
  useAndroidNativeRuntime();
  const requestBodies: any[] = [];
  native.reply = (command) => {
    if (command.endsWith('|screenStatus')) return { active: true };
    if (command.endsWith('|screenSnapshot')) return { jpegBase64: 'dGVzdA==', capturedAt: 1 };
    return undefined;
  };
  const combined = 'data: ' + JSON.stringify({
    choices: [{ delta: { tool_calls: [
      { index: 0, id: 'same_turn_snapshot', type: 'function', function: { name: 'phone_snapshot', arguments: '{}' } },
      { index: 1, id: 'same_turn_back', type: 'function', function: { name: 'phone_back', arguments: '{}' } },
    ] } }],
  }) + '\n\n' + 'data: [DONE]\n\n';
  const finalEvent = 'data: ' + JSON.stringify({ choices: [{ delta: { content: 'I inspected the screen first.' } }] }) + '\n\n' + 'data: [DONE]\n\n';
  vi.stubGlobal('fetch', vi.fn(async (_url: string, init: RequestInit) => {
    requestBodies.push(JSON.parse(String(init.body)));
    return new Response(requestBodies.length === 1 ? combined : finalEvent);
  }));
  const route = routes(link, { openrouter: OR }, ask, null)[0];
  const phoneAsk = [ask[0], { role: 'user' as const, content: 'Look at my Android screen and then press Back' }];
  const output: string[] = [];
  for await (const part of answerWithPhoneTools(route, phoneAsk, null, new AbortController().signal)) output.push(part);
  expect(output.join('')).toBe('I inspected the screen first.');
  expect(native.calls.some(([name]) => name === 'plugin:ultronphone|screenSnapshot')).toBe(true);
  expect(native.calls.some(([name]) => name === 'plugin:ultronphone|phoneBack')).toBe(false);
  expect(requestBodies[1].messages.some((message: any) => message.role === 'tool' && message.tool_call_id === 'same_turn_back' && String(message.content).includes('Inspect it in a new turn'))).toBe(true);
});

it('keeps an explicitly requested camera image without enabling screen controls', async () => {
  let requestBody: any;
  vi.stubGlobal('fetch', vi.fn(async (_url: string, init: RequestInit) => {
    requestBody = JSON.parse(String(init.body));
    return new Response('data: [DONE]\n\n');
  }));
  const route = routes(link, { openrouter: OR }, ask, null)[0];
  for await (const _part of answerWithPhoneTools(route, ask, 'data:image/jpeg;base64,camera-frame', new AbortController().signal, 'camera')) {
    // No output expected.
  }
  expect(requestBody.messages[1].content[1].image_url.url).toBe('data:image/jpeg;base64,camera-frame');
  expect(requestBody.messages[1].content[0].text).toContain('what my phone camera sees');
  const names = requestBody.tools.map((tool: any) => tool.function.name);
  expect(names).not.toContain('phone_snapshot');
  expect(names).toContain('workspace_read');
});

it('rejects a blind screen action until a fresh snapshot is taken', async () => {
  const requestBodies: any[] = [];
  const toolEvent = 'data: ' + JSON.stringify({
    choices: [{ delta: { tool_calls: [{ index: 0, id: 'blind_back', type: 'function', function: { name: 'phone_back', arguments: '{}' } }] } }],
  }) + '\n\n' + 'data: [DONE]\n\n';
  const finalEvent = 'data: ' + JSON.stringify({ choices: [{ delta: { content: 'I need to inspect the screen first.' } }] }) + '\n\n' + 'data: [DONE]\n\n';
  vi.stubGlobal('fetch', vi.fn(async (_url: string, init: RequestInit) => {
    requestBodies.push(JSON.parse(String(init.body)));
    return new Response(requestBodies.length === 1 ? toolEvent : finalEvent);
  }));
  const route = routes(link, { openrouter: OR }, ask, null)[0];
  const phoneAsk = [ask[0], { role: 'user' as const, content: 'Press Back on my Android phone' }];
  const output: string[] = [];
  for await (const part of answerWithPhoneTools(route, phoneAsk, null, new AbortController().signal)) output.push(part);
  expect(output.join('')).toBe('I need to inspect the screen first.');
  expect(native.calls.some(([name]) => name === 'plugin:ultronphone|phoneBack')).toBe(false);
  expect(requestBodies[1].messages.some((message: any) => message.role === 'tool' && String(message.content).includes('fresh phone_snapshot'))).toBe(true);
});

it('does not send a shared screen or expose UI controls during autonomous work', async () => {
  let requestBody: any;
  vi.stubGlobal('fetch', vi.fn(async (_url: string, init: RequestInit) => {
    requestBody = JSON.parse(String(init.body));
    return new Response('data: [DONE]\n\n');
  }));
  const route = routes(link, { openrouter: OR }, ask, null)[0];
  for await (const _part of answerWithPhoneTools(route, ask, 'data:image/jpeg;base64,private-screen', new AbortController().signal, 'screen')) {
    // No output expected.
  }
  const names = requestBody.tools.map((tool: any) => tool.function.name);
  expect(names).toContain('workspace_read');
  expect(names).not.toContain('phone_snapshot');
  expect(names).not.toContain('phone_back');
  expect(requestBody.messages[1].content).toBe('What is this?');
});

it('says what to do when it fails', async () => {
  expect(why('NVIDIA', new Error('401'))).toMatch(/didn’t accept the key/);
  expect(why('NVIDIA', new Error('429'))).toMatch(/limit is used up/);
  expect(why('NVIDIA', new Error('UnknownHostException'))).toMatch(/internet/);
  expect(() => sseText('data: {"error":{"message":"overloaded"}}')).toThrow('overloaded');
  native.reply = (c) => { if (c.endsWith('|cloud')) throw '403'; };
  expect(await tryKey(link, 'nvidia', NV)).toMatch(/didn’t accept/);
  native.reply = (c) => { if (c.endsWith('|cloud')) throw '429'; }; // busy, but the key is right
  expect(await tryKey(link, 'nvidia', NV)).toBe('');
});
