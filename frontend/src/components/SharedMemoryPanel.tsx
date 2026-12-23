import { useCallback, useEffect, useState } from 'react';
import { GitBranch, RefreshCw, ShieldAlert, ShieldCheck } from 'lucide-react';
import { apiFetch } from '../lib/api';

type SharedMemoryStatus = {
  untrusted?: string;
  data?: {
    configured?: boolean;
    reachable?: boolean;
    repo?: string;
    branch?: string;
    repository_private?: boolean;
    safe_for_sensitive_memory?: boolean;
    warning?: string | null;
    error?: string;
  };
};
type SharedMemoryTool = {
  function?: { name?: string; description?: string };
};

async function readBody<T>(response: Response): Promise<T> {
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(body.detail || body.error?.message || 'No se pudo consultar la conexión.');
  }
  return body as T;
}

export function SharedMemoryPanel() {
  const [status, setStatus] = useState<SharedMemoryStatus | null>(null);
  const [tools, setTools] = useState<SharedMemoryTool[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const refresh = useCallback(async () => {
    setBusy(true);
    try {
      const [statusResponse, toolsResponse] = await Promise.all([
        apiFetch('/v1/studio/shared-memory/status'),
        apiFetch('/v1/studio/shared-memory/tools'),
      ]);
      const [nextStatus, nextTools] = await Promise.all([
        readBody<SharedMemoryStatus>(statusResponse),
        readBody<{ tools: SharedMemoryTool[] }>(toolsResponse),
      ]);
      setStatus(nextStatus);
      setTools(nextStatus.data?.configured && nextStatus.data?.reachable ? nextTools.tools || [] : []);
      setError('');
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  const data = status?.data;
  const connected = data?.configured === true && data?.reachable === true;
  const privateRepo = data?.repository_private === true;

  return (
    <section className="rounded-[26px] border p-5 sm:p-6" style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <GitBranch size={17} style={{ color: 'var(--color-accent)' }} />
            <h2 className="font-semibold text-sm" style={{ color: 'var(--color-text)' }}>Memoria compartida y tareas con ChatGPT</h2>
          </div>
          <p className="text-xs mt-1" style={{ color: 'var(--color-text-secondary)' }}>
            Cola de tareas compartida entre ChatGPT y OpenUltron, con memoria GitHub protegida por reglas de privacidad.
          </p>
        </div>
        <span className="text-[10px] rounded-full px-2.5 py-1 shrink-0" style={{
          background: connected ? 'var(--color-accent-subtle)' : 'var(--color-bg-secondary)',
          color: connected ? 'var(--color-accent)' : 'var(--color-text-tertiary)',
        }}>{connected ? 'Conectado' : 'No configurado'}</span>
      </div>

      {error && <div role="alert" className="rounded-xl border px-3 py-2 mt-4 text-xs" style={{ color: 'var(--color-error)', borderColor: 'var(--color-error)' }}>{error}</div>}

      <div className="mt-4 flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          {data?.repo && <p className="text-xs font-medium break-all" style={{ color: 'var(--color-text)' }}>{data.repo}</p>}
          {data?.branch && <p className="text-[11px] mt-1" style={{ color: 'var(--color-text-tertiary)' }}>Rama: {data.branch}</p>}
          {connected && <p className="text-xs mt-1" style={{ color: 'var(--color-text-secondary)' }}>{tools.length} herramientas disponibles</p>}
        </div>
        <button disabled={busy} onClick={() => void refresh()} className="rounded-xl border p-2 disabled:opacity-40" style={{ borderColor: 'var(--color-border)', color: 'var(--color-text-secondary)' }} title="Comprobar GitHub"><RefreshCw size={15}/></button>
      </div>

      {connected ? (
        <div className="mt-3 rounded-xl border p-3" style={{ borderColor: 'var(--color-border)' }}>
          <div className="flex items-center gap-2">
            {privateRepo ? <ShieldCheck size={15} style={{ color: 'var(--color-accent)' }}/> : <ShieldAlert size={15} style={{ color: 'var(--color-warning)' }}/>}
            <p className="text-xs font-medium" style={{ color: 'var(--color-text)' }}>
              {privateRepo ? 'Repositorio privado: memoria y tareas disponibles' : 'Repositorio público: solo tareas sanitizadas'}
            </p>
          </div>
          <p className="text-xs mt-2" style={{ color: 'var(--color-text-secondary)' }}>
            {data?.warning || 'Las tareas compartidas se pueden crear, reclamar y completar desde ambos agentes.'}
          </p>
        </div>
      ) : (
        <p className="text-xs mt-3 rounded-xl border p-3" style={{ borderColor: 'var(--color-border)', color: 'var(--color-text-secondary)' }}>
          Configura ULTRON_SHARED_MEMORY_GITHUB_TOKEN en el entorno seguro del servidor. No introduzcas el token en esta página ni en el chat.
          {data?.error ? ' Detalle: ' + data.error : ''}
        </p>
      )}
      <p className="text-[11px] mt-4" style={{ color: 'var(--color-text-tertiary)' }}>
        La escritura de memoria personal está bloqueada en repositorios públicos. Para recuerdos privados usa el pool de Google Drive.
      </p>
    </section>
  );
}
