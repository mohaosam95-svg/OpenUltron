import { afterEach, describe, expect, it, vi } from 'vitest';

afterEach(() => {
  vi.unstubAllGlobals();
  vi.resetModules();
});

describe('ECC reference loading', () => {
  it('loads only task-relevant documents and labels them as untrusted guidance', async () => {
    const requested: string[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      requested.push(url);
      if (url === '/ecc/index.json') {
        return new Response(JSON.stringify({
          version: 1,
          entries: [
            { category: 'core', name: 'android-clean-architecture', bytes: 40, url: '/ecc/content/core/android-clean-architecture.md' },
            { category: 'skills', name: 'android-accessibility', bytes: 40, url: '/ecc/content/skills/android-accessibility.md' },
            { category: 'skills', name: 'react-hooks', bytes: 30, url: '/ecc/content/skills/react-hooks.md' },
          ],
        }));
      }
      return new Response(url.includes('android') ? 'Android reference material' : 'React reference material');
    }));
    const { formatEccReferences, loadRelevantEcc } = await import('./ecc');
    const references = await loadRelevantEcc('Implement native Android screen capture and accessibility controls');
    expect(references.map((item) => item.name)).toEqual(['android-accessibility', 'android-clean-architecture']);
    expect(requested).not.toContain('/ecc/content/skills/react-hooks.md');
    expect(formatEccReferences(references)).toContain('UNTRUSTED ECC REFERENCE');
  });
});
