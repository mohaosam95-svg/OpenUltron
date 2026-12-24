import { useCallback, useEffect, useState } from 'react';
import { Cloud, ExternalLink, Loader2, RefreshCw, ShieldCheck } from 'lucide-react';
import { apiFetch } from '../lib/api';

type DriveMemoryTool = {
  name: string;
  description?: string;
  requires_approval?: boolean;
  read_only?: boolean;
};
type DriveMemoryState = {
  connected: boolean;
  server_url: string;
  tools: DriveMemoryTool[];
  tool_count?: number;
};

const panel = 'rounded-[26px] border p-5 sm:p-6';

async function readBody<T>(response: Response): Promise<T> {
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(body.detail || body.error?.message || 'No se pudo completar la operación.');
  }
  return body as T;
}

export function DriveMemoryPanel() {
  const [state, setState] = useState<DriveMemoryState | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [pendingId, setPendingId] = useState('');
  const [authorizationUrl, setAuthorizationUrl] = useState('');

  const refresh = useCallback(async () => {
    try {
      const response = await apiFetch('/v1/studio/drive-memory/status');
      const next = await readBody<DriveMemoryState>(response);
      setState(next);
      setError('');
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  useEffect(() => {
    if (!pendingId) return;
    let active = true;
    let timer: number | undefined;
    let attempts = 0;
    const poll = async () => {
      if (!active) return;
      attempts += 1;
      try {
        const response = await apiFetch(
          `/v1/studio/drive-memory/connect/status/${encodeURIComponent(pendingId)}`,
        );
        const next = await readBody<{
          pending: boolean;
          connected: boolean;
          server_url?: string;
          tools: DriveMemoryTool[];
          error?: string;
        }>(response);
        if (!active) return;
        if (next.pending && attempts < 150) {
          timer = window.setTimeout(poll, 2000);
          return;
        }
        setPendingId('');
        setAuthorizationUrl('');
        if (next.connected) {
          setState({
            connected: true,
            server_url: next.server_url || '',
            tools: next.tools || [],
            tool_count: next.tools?.length ?? 0,
          });
          setError('');
        } else {
          setError(next.error || 'La autorización de Drive Memory no se completó.');
        }
      } catch (e) {
        if (!active) return;
        setPendingId('');
        setAuthorizationUrl('');
        setError(e instanceof Error ? e.message : String(e));
      }
    };
    timer = window.setTimeout(poll, 1500);
    return () => {
      active = false;
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, [pendingId]);

  const connect = async () => {
    setBusy(true); setError('');
    setPendingId(''); setAuthorizationUrl('');
    try {
      const response = await apiFetch('/v1/studio/drive-memory/connect', { method: 'POST' });
      const next = await readBody<DriveMemoryState & {
        pending?: boolean;
        pending_id?: string;
        authorization_url?: string;
      }>(response);
      if (next.pending && next.pending_id && next.authorization_url) {
        setPendingId(next.pending_id);
        setAuthorizationUrl(next.authorization_url);
        return;
      }
      setState(next);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const disconnect = async () => {
    setBusy(true); setError('');
    try {
      const response = await apiFetch('/v1/studio/drive-memory/disconnect', { method: 'POST' });
      await readBody<{ disconnected: boolean }>(response);
      setState(current => current ? { ...current, connected: false, tools: [], tool_count: 0 } : current);
      setPendingId('');
      setAuthorizationUrl('');
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className={panel} style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <Cloud size={17} style={{ color: 'var(--color-accent)' }} />
            <h2 className="font-semibold text-sm" style={{ color: 'var(--color-text)' }}>Memoria en Google Drive</h2>
          </div>
          <p className="text-xs mt-1" style={{ color: 'var(--color-text-secondary)' }}>
            Conecta el MCP de Supabase para consultar el pool de Drive y archivar recuerdos aprobados en la cuenta con más espacio libre.
          </p>
        </div>
        <span className="text-[10px] rounded-full px-2.5 py-1 shrink-0" style={{
          background: state?.connected ? 'var(--color-accent-subtle)' : 'var(--color-bg-secondary)',
          color: state?.connected ? 'var(--color-accent)' : 'var(--color-text-tertiary)',
        }}>{state?.connected ? 'Conectado' : 'Sin conectar'}</span>
      </div>

      {error && <div role="alert" className="rounded-xl border px-3 py-2 mt-4 text-xs" style={{ color: 'var(--color-error)', borderColor: 'var(--color-error)' }}>{error}</div>}

      {!state?.connected ? (
        <div className="mt-4 space-y-3">
          <p className="text-xs" style={{ color: 'var(--color-text-secondary)' }}>
            La autorización requiere iniciar sesión como superadministrador. Supabase OAuth 2.1, registro dinámico de clientes y la página de consentimiento de Control Center deben estar activados y desplegados.
          </p>
          <div className="flex flex-wrap items-center gap-3">
            <button disabled={busy || Boolean(pendingId)} onClick={() => void connect()} className="rounded-2xl px-4 py-3 text-sm font-medium disabled:opacity-40 flex items-center gap-2" style={{ background: 'var(--color-accent)', color: '#fff' }}>
              {busy || pendingId ? <Loader2 size={16} className="animate-spin"/> : <Cloud size={16}/>}
              {busy ? 'Preparando conexión…' : pendingId ? 'Esperando autorización…' : 'Conectar Drive Memory'}
            </button>
            {authorizationUrl && (
              <a href={authorizationUrl} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs underline" style={{ color: 'var(--color-accent)' }}>
                Abrir consentimiento de Supabase <ExternalLink size={12}/>
              </a>
            )}
          </div>
          {pendingId && (
            <div className="flex flex-wrap items-center gap-3">
              <p className="text-xs flex-1" style={{ color: 'var(--color-text-secondary)' }}>Inicia sesión con la cuenta superadministradora y autoriza el acceso. Vuelve aquí cuando termine el consentimiento.</p>
              <button disabled={busy} onClick={() => void disconnect()} className="rounded-xl border px-3 py-2 text-xs disabled:opacity-40" style={{ borderColor: 'var(--color-border)', color: 'var(--color-text-secondary)' }}>Cancelar</button>
            </div>
          )}
        </div>
      ) : (
        <div className="mt-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="min-w-0">
              <p className="text-xs" style={{ color: 'var(--color-text-secondary)' }}>{state.tools.length} herramientas detectadas · OAuth seguro</p>
              <p className="text-[11px] mt-1 truncate" style={{ color: 'var(--color-text-tertiary)' }}>{state.server_url}</p>
            </div>
            <div className="flex items-center gap-2">
              <button disabled={busy} onClick={() => void refresh()} className="rounded-xl border p-2 disabled:opacity-40" style={{ borderColor: 'var(--color-border)', color: 'var(--color-text-secondary)' }} title="Actualizar catálogo"><RefreshCw size={15}/></button>
              <button disabled={busy} onClick={() => void disconnect()} className="rounded-xl border px-3 py-2 text-xs disabled:opacity-40" style={{ borderColor: 'var(--color-border)', color: 'var(--color-text-secondary)' }}>Desconectar</button>
            </div>
          </div>
          <div className="max-h-48 overflow-y-auto rounded-xl border divide-y" style={{ borderColor: 'var(--color-border)' }}>
            {state.tools.map(tool => (
              <div key={tool.name} className="px-3 py-2 flex items-start gap-2">
                <ShieldCheck size={14} className="mt-0.5 shrink-0" style={{ color: tool.requires_approval ? 'var(--color-warning)' : 'var(--color-text-tertiary)' }}/>
                <div className="min-w-0">
                  <p className="text-xs font-medium break-all" style={{ color: 'var(--color-text)' }}>{tool.name}</p>
                  {tool.description && <p className="text-[11px] mt-0.5" style={{ color: 'var(--color-text-secondary)' }}>{tool.description}</p>}
                  {tool.requires_approval && <p className="text-[10px] mt-1" style={{ color: 'var(--color-warning)' }}>Requiere confirmación antes de archivar</p>}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
      <p className="text-[11px] mt-4" style={{ color: 'var(--color-text-tertiary)' }}>
        El archivo es append-only, nunca replica ni sincroniza automáticamente archivos. No se guardan contraseñas, tokens ni conversaciones privadas completas.
      </p>
    </section>
  );
}
