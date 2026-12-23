import { useCallback, useEffect, useMemo, useState } from 'react';
import { ExternalLink, Loader2, Plug, PlugZap, RefreshCw, ShieldCheck } from 'lucide-react';
import { apiFetch } from '../lib/api';

type VidRushTool = {
  name: string;
  description?: string;
  inputSchema?: Record<string, unknown>;
  requires_approval?: boolean;
};
type VidRushState = {
  server_url: string;
  connected: boolean;
  tools: VidRushTool[];
};

const panel = 'rounded-[26px] border p-5 sm:p-6';
const field = 'w-full rounded-2xl border px-4 py-3 text-sm outline-none';
const fieldStyle = {
  background: 'var(--color-bg-secondary)',
  borderColor: 'var(--color-border)',
  color: 'var(--color-text)',
};

async function readBody<T>(response: Response): Promise<T> {
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(body.detail || body.error?.message || 'La operación no se pudo completar.');
  }
  return body as T;
}

export function VidRushPanel() {
  const [state, setState] = useState<VidRushState | null>(null);
  const [selectedTool, setSelectedTool] = useState('');
  const [argumentsText, setArgumentsText] = useState('{}');
  const [approved, setApproved] = useState(false);
  const [result, setResult] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [pendingId, setPendingId] = useState('');
  const [authorizationUrl, setAuthorizationUrl] = useState('');

  const selected = useMemo(
    () => state?.tools.find(tool => tool.name === selectedTool),
    [state?.tools, selectedTool],
  );

  const refresh = useCallback(async () => {
    try {
      const response = await apiFetch('/v1/studio/vidrush/status');
      const next = await readBody<VidRushState>(response);
      setState(next);
      setSelectedTool(current =>
        next.tools.some(tool => tool.name === current)
          ? current
          : next.tools[0]?.name ?? '',
      );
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
          `/v1/studio/vidrush/connect/status/${encodeURIComponent(pendingId)}`,
        );
        const next = await readBody<{
          pending: boolean;
          connected: boolean;
          server_url?: string;
          tools: VidRushTool[];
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
            server_url: next.server_url || 'https://mcp.vidrush.ai/mcp',
            connected: true,
            tools: next.tools || [],
          });
          setSelectedTool(next.tools?.[0]?.name ?? '');
          setError('');
        } else {
          setError(next.error || 'La autorización de VidRush no se completó.');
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
    setBusy(true); setError(''); setResult('');
    setPendingId(''); setAuthorizationUrl('');
    try {
      const response = await apiFetch('/v1/studio/vidrush/connect', { method: 'POST' });
      const next = await readBody<VidRushState & {
        pending?: boolean;
        pending_id?: string;
        authorization_url?: string;
      }>(response);
      if (next.pending && next.pending_id && next.authorization_url) {
        setPendingId(next.pending_id);
        setAuthorizationUrl(next.authorization_url);
        return;
      }
      setState({ ...next, connected: true });
      setSelectedTool(next.tools[0]?.name ?? '');
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const disconnect = async () => {
    setBusy(true); setError(''); setResult('');
    try {
      const response = await apiFetch('/v1/studio/vidrush/disconnect', { method: 'POST' });
      await readBody<{ disconnected: boolean }>(response);
      setState(current => current ? { ...current, connected: false, tools: [] } : current);
      setSelectedTool('');
      setApproved(false);
      setPendingId('');
      setAuthorizationUrl('');
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const callTool = async () => {
    if (!selected) return;
    let args: Record<string, unknown>;
    try {
      const parsed: unknown = JSON.parse(argumentsText);
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
        throw new Error('Los argumentos deben ser un objeto JSON.');
      }
      args = parsed as Record<string, unknown>;
    } catch (e) {
      setError(e instanceof Error ? e.message : 'JSON no válido.');
      return;
    }
    setBusy(true); setError(''); setResult('');
    try {
      const response = await apiFetch('/v1/studio/vidrush/call', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          tool_name: selected.name,
          arguments: args,
          approved,
        }),
      });
      const body = await readBody<unknown>(response);
      setResult(JSON.stringify(body, null, 2));
      setApproved(false);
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
            <PlugZap size={17} style={{ color: 'var(--color-accent)' }} />
            <h2 className="font-semibold text-sm" style={{ color: 'var(--color-text)' }}>Generación avanzada con VidRush</h2>
          </div>
          <p className="text-xs mt-1" style={{ color: 'var(--color-text-secondary)' }}>
            Conecta tu cuenta mediante OAuth oficial y usa las herramientas MCP de VidRush desde Ultron Studio.
          </p>
        </div>
        <span className="text-[10px] rounded-full px-2.5 py-1 shrink-0" style={{
          background: state?.connected ? 'var(--color-accent-subtle)' : 'var(--color-bg-secondary)',
          color: state?.connected ? 'var(--color-accent)' : 'var(--color-text-tertiary)',
        }}>{state?.connected ? 'Conectado' : 'Sin conectar'}</span>
      </div>

      {error && <div role="alert" className="rounded-xl border px-3 py-2 mt-4 text-xs" style={{ color: 'var(--color-error)', borderColor: 'var(--color-error)' }}>{error}</div>}

      {!state?.connected ? (
        <div className="mt-4 flex flex-wrap items-center gap-3">
          <button disabled={busy || Boolean(pendingId)} onClick={() => void connect()} className="rounded-2xl px-4 py-3 text-sm font-medium disabled:opacity-40 flex items-center gap-2" style={{ background: 'var(--color-accent)', color: '#fff' }}>
            {busy || pendingId ? <Loader2 size={16} className="animate-spin"/> : <Plug size={16}/>}
            {busy ? 'Preparando autorización…' : pendingId ? 'Esperando autorización…' : 'Conectar cuenta VidRush'}
          </button>
          {authorizationUrl && (
            <a href={authorizationUrl} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs underline" style={{ color: 'var(--color-accent)' }}>
              Abrir VidRush para autorizar <ExternalLink size={12}/>
            </a>
          )}
          {pendingId && <p className="text-xs" style={{ color: 'var(--color-text-secondary)' }}>Completa el acceso en la pestaña de VidRush y vuelve aquí. Comprobaremos la conexión automáticamente.</p>}
          <a href="https://docs.vidrush.ai/docs/mcp" target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs underline" style={{ color: 'var(--color-text-secondary)' }}>
            Cómo funciona OAuth <ExternalLink size={12}/>
          </a>
        </div>
      ) : (
        <div className="mt-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs" style={{ color: 'var(--color-text-secondary)' }}>{state.tools.length} herramientas detectadas · conexión segura</p>
            <div className="flex items-center gap-2">
              <button disabled={busy} onClick={() => void refresh()} className="rounded-xl border p-2 disabled:opacity-40" style={{ borderColor: 'var(--color-border)', color: 'var(--color-text-secondary)' }} title="Actualizar herramientas"><RefreshCw size={15}/></button>
              <button disabled={busy} onClick={() => void disconnect()} className="rounded-xl border px-3 py-2 text-xs disabled:opacity-40" style={{ borderColor: 'var(--color-border)', color: 'var(--color-text-secondary)' }}>Desconectar</button>
            </div>
          </div>
          <label className="block text-xs space-y-2" style={{ color: 'var(--color-text-secondary)' }}>
            Herramienta MCP
            <select className={field} style={fieldStyle} value={selectedTool} onChange={event => { setSelectedTool(event.target.value); setApproved(false); setResult(''); }}>
              {state.tools.map(tool => <option key={tool.name} value={tool.name}>{tool.name}</option>)}
            </select>
          </label>
          {selected?.description && <p className="text-xs" style={{ color: 'var(--color-text-secondary)' }}>{selected.description}</p>}
          {selected?.inputSchema && (
            <details className="rounded-xl border p-3" style={{ borderColor: 'var(--color-border)' }}>
              <summary className="cursor-pointer text-xs" style={{ color: 'var(--color-text-secondary)' }}>Ver estructura de argumentos</summary>
              <pre className="mt-2 max-h-48 overflow-auto text-[11px] whitespace-pre-wrap break-words" style={{ color: 'var(--color-text-secondary)' }}>
                {JSON.stringify(selected.inputSchema, null, 2)}
              </pre>
            </details>
          )}
          <label className="block text-xs space-y-2" style={{ color: 'var(--color-text-secondary)' }}>
            Argumentos JSON
            <textarea className={field + ' min-h-28 font-mono resize-y'} style={fieldStyle} value={argumentsText} onChange={event => setArgumentsText(event.target.value)} spellCheck={false}/>
          </label>
          {selected?.requires_approval && (
            <label className="flex items-start gap-2 rounded-xl border p-3 text-xs" style={{ borderColor: 'var(--color-border)', color: 'var(--color-text-secondary)' }}>
              <input type="checkbox" checked={approved} onChange={event => setApproved(event.target.checked)} className="mt-0.5"/>
              <span className="flex gap-2"><ShieldCheck size={15} className="shrink-0"/> Entiendo que esta acción puede consumir créditos o modificar un proyecto y la autorizo.</span>
            </label>
          )}
          <button disabled={busy || !selected || (Boolean(selected.requires_approval) && !approved)} onClick={() => void callTool()} className="rounded-2xl px-4 py-3 text-sm font-medium disabled:opacity-40 flex items-center gap-2" style={{ background: 'var(--color-text)', color: 'var(--color-bg)' }}>
            {busy ? <Loader2 size={16} className="animate-spin"/> : <PlugZap size={16}/>}
            {busy ? 'Ejecutando herramienta…' : 'Ejecutar herramienta'}
          </button>
          {result && <pre className="max-h-64 overflow-auto rounded-xl p-3 text-[11px] whitespace-pre-wrap break-words" style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text-secondary)' }}>{result}</pre>}
        </div>
      )}
      <p className="text-[11px] mt-4" style={{ color: 'var(--color-text-tertiary)' }}>
        VidRush puede generar el vídeo en la nube y devolver el proyecto/progreso. La edición final y la exportación se completan en su editor; la publicación en redes sigue siendo un flujo separado.
      </p>
    </section>
  );
}
