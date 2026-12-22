import { useCallback, useEffect, useState } from 'react';
import { Cloud, HardDrive, Loader2, LogIn, LogOut, RefreshCw, Upload, Video } from 'lucide-react';
import { SUPABASE_ANON_KEY, SUPABASE_URL } from '../lib/supabase';

type LocalAsset = {
  id: string;
  filename: string;
  size_bytes: number;
  project_title: string;
  category_name: string;
  url: string;
};
type Session = {
  access_token: string;
  refresh_token: string;
  expires_at: number;
  user: { id: string; email?: string };
};
type DriveAccount = {
  provider: string;
  status: string;
  connected_account?: string | null;
  total_bytes?: number | null;
  used_bytes?: number | null;
  remaining_bytes?: number | null;
  quota_state?: string | null;
  last_error?: string | null;
};
type MirrorFile = {
  id: string;
  file_name: string;
  mime_type: string;
  size_bytes: number;
  source_object_name: string;
  google_status: string;
  assigned_provider?: string | null;
  google_web_view_link?: string | null;
  last_error?: string | null;
};
type StoredObject = { name: string; metadata?: { size?: number; mimetype?: string }; created_at?: string };

const DEFAULT_PROJECT_URL = 'https://faqfipofrexhbyhycjfq.supabase.co';
const PROJECT_URL = (SUPABASE_URL || DEFAULT_PROJECT_URL).replace(/\/+$/, '');
// Supabase publishable keys are intended for browser use; RLS and Edge Functions enforce authorization.
const STUDIO_PUBLIC_KEY = STUDIO_PUBLIC_KEY || (PROJECT_URL === DEFAULT_PROJECT_URL ? 'sb_publishable_ZWcnDolwodCyaJ6hm7EuqQ_Y3HMJcJf' : '');
const SESSION_KEY = 'ultron.studio.supabase.session';
const panel = 'rounded-[26px] border p-5 sm:p-6';

function readError(body: any, fallback: string) {
  return body?.msg || body?.message || body?.error_description || body?.error || body?.detail || fallback;
}

export function DriveLibraryPanel({ localAssets = [] }: { localAssets?: LocalAsset[] }) {
  const [session, setSession] = useState<Session | null>(null);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [accounts, setAccounts] = useState<DriveAccount[]>([]);
  const [files, setFiles] = useState<Array<{ id: string; name: string; size: number; status: string; href: string; detail: string }>>([]);
  const [loading, setLoading] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const saveSession = useCallback((next: Session | null) => {
    setSession(next);
    if (next) sessionStorage.setItem(SESSION_KEY, JSON.stringify(next));
    else sessionStorage.removeItem(SESSION_KEY);
  }, []);

  const withFreshSession = useCallback(async (current: Session): Promise<Session> => {
    if (current.expires_at * 1000 > Date.now() + 60_000) return current;
    const response = await fetch(PROJECT_URL + '/auth/v1/token?grant_type=refresh_token', {
      method: 'POST',
      headers: { apikey: STUDIO_PUBLIC_KEY, 'Content-Type': 'application/json' },
      body: JSON.stringify({ refresh_token: current.refresh_token }),
    });
    const body = await response.json();
    if (!response.ok || !body.access_token) throw new Error(readError(body, 'La sesión de almacenamiento ha caducado.'));
    const next: Session = { ...body, expires_at: Math.floor(Date.now() / 1000) + Number(body.expires_in || 3600) };
    saveSession(next);
    return next;
  }, [saveSession]);

  const load = useCallback(async (current: Session) => {
    if (!current || !STUDIO_PUBLIC_KEY) return;
    setLoading(true);
    setError('');
    try {
      const fresh = await withFreshSession(current);
      const headers = { apikey: STUDIO_PUBLIC_KEY, Authorization: 'Bearer ' + fresh.access_token };
      const [accountResponse, mirrorResponse, objectResponse] = await Promise.all([
        fetch(PROJECT_URL + '/rest/v1/external_storage_connections?select=provider,status,connected_account,total_bytes,used_bytes,remaining_bytes,quota_state,last_error&order=provider.asc', { headers }),
        fetch(PROJECT_URL + '/rest/v1/storage_mirror_files?select=id,file_name,mime_type,size_bytes,source_object_name,google_status,assigned_provider,google_web_view_link,last_error&source_bucket=eq.reciter-media&order=created_at.desc&limit=100', { headers }),
        fetch(PROJECT_URL + '/storage/v1/object/list/reciter-media', {
          method: 'POST', headers: { ...headers, 'Content-Type': 'application/json' },
          body: JSON.stringify({ prefix: fresh.user.id + '/studio/', limit: 100, offset: 0, sortBy: { column: 'created_at', order: 'desc' } }),
        }),
      ]);
      const [accountBody, mirrorBody, objectBody] = await Promise.all([
        accountResponse.json(), mirrorResponse.json(), objectResponse.json(),
      ]);
      if (!accountResponse.ok) throw new Error(readError(accountBody, 'No se pudieron leer las cuatro cuentas de Drive. Comprueba que has iniciado sesión como administrador.'));
      if (!mirrorResponse.ok) throw new Error(readError(mirrorBody, 'No se pudo consultar el índice de la biblioteca.'));
      const accountRows = Array.isArray(accountBody) ? accountBody as DriveAccount[] : [];
      const mirrorRows = Array.isArray(mirrorBody) ? mirrorBody as MirrorFile[] : [];
      const objectRows = objectResponse.ok && Array.isArray(objectBody) ? objectBody as StoredObject[] : [];
      const byPath = new Map(mirrorRows.map(row => [row.source_object_name, row]));
      const cloudFiles = objectRows
        .filter(row => (row.metadata?.mimetype || '').startsWith('video/'))
        .map(row => {
          const path = fresh.user.id + '/studio/' + row.name;
          const mirror = byPath.get(path);
          const href = mirror?.google_web_view_link || PROJECT_URL + '/storage/v1/object/public/reciter-media/' + path.split('/').map(encodeURIComponent).join('/');
          return {
            id: mirror?.id || path,
            name: mirror?.file_name || row.name,
            size: Number(row.metadata?.size || 0),
            status: mirror?.google_status || 'pending',
            href,
            detail: mirror?.assigned_provider || 'Copia original en Supabase',
          };
        });
      setAccounts(accountRows);
      setFiles(cloudFiles);
      setSession(fresh);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      if (/caducad|refresh token|invalid grant/i.test(e instanceof Error ? e.message : String(e))) saveSession(null);
    } finally {
      setLoading(false);
    }
  }, [withFreshSession, saveSession]);

  useEffect(() => {
    try {
      const raw = sessionStorage.getItem(SESSION_KEY);
      if (raw) {
        const restored = JSON.parse(raw) as Session;
        if (restored.access_token && restored.refresh_token && restored.user?.id) {
          saveSession(restored);
          void load(restored);
        }
      }
    } catch {
      sessionStorage.removeItem(SESSION_KEY);
    }
  }, [load, saveSession]);

  const signIn = async () => {
    if (!STUDIO_PUBLIC_KEY) {
      setError('Falta VITE_STUDIO_PUBLIC_KEY en la compilación de Ultron. No introduzcas aquí una clave secreta.');
      return;
    }
    setLoading(true); setError(''); setNotice('');
    try {
      const response = await fetch(PROJECT_URL + '/auth/v1/token?grant_type=password', {
        method: 'POST',
        headers: { apikey: STUDIO_PUBLIC_KEY, 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: email.trim(), password }),
      });
      const body = await response.json();
      if (!response.ok || !body.access_token) throw new Error(readError(body, 'No se pudo iniciar sesión en Supabase.'));
      const next: Session = { ...body, expires_at: Math.floor(Date.now() / 1000) + Number(body.expires_in || 3600) };
      saveSession(next); setPassword(''); setNotice('Sesión de almacenamiento iniciada.');
      await load(next);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setLoading(false);
    }
  };

  const signOut = async () => {
    if (session) {
      try { await fetch(PROJECT_URL + '/auth/v1/logout', { method: 'POST', headers: { apikey: STUDIO_PUBLIC_KEY, Authorization: 'Bearer ' + session.access_token } }); } catch {}
    }
    saveSession(null); setAccounts([]); setFiles([]); setNotice('Sesión cerrada.');
  };

  const connectAccount = async (slot: number) => {
    if (!session) return;
    setLoading(true); setError('');
    try {
      const fresh = await withFreshSession(session);
      const response = await fetch(PROJECT_URL + '/functions/v1/google-drive-oauth-start', {
        method: 'POST',
        headers: { apikey: STUDIO_PUBLIC_KEY, Authorization: 'Bearer ' + fresh.access_token, 'Content-Type': 'application/json' },
        body: JSON.stringify({ slot }),
      });
      const body = await response.json();
      if (!response.ok || !body.url) throw new Error(readError(body, 'No se pudo iniciar la autorización de Google Drive.'));
      window.location.assign(body.url);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setLoading(false);
    }
  };

  const uploadVideo = async (file?: File) => {
    if (!file || !session) return;
    if (!['video/mp4', 'video/webm'].includes(file.type)) {
      setError('La biblioteca admite vídeos MP4 y WebM.');
      return;
    }
    if (file.size > 200 * 1024 * 1024) {
      setError('El límite de este espacio de Drive es 200 MB por vídeo.');
      return;
    }
    setUploading(true); setError(''); setNotice('');
    try {
      const fresh = await withFreshSession(session);
      const safeName = file.name.normalize('NFKC').replace(/[^\p{L}\p{N}._-]+/gu, '-').slice(0, 150) || 'video.mp4';
      const path = fresh.user.id + '/studio/' + crypto.randomUUID() + '-' + safeName;
      const headers = { apikey: STUDIO_PUBLIC_KEY, Authorization: 'Bearer ' + fresh.access_token };
      const upload = await fetch(PROJECT_URL + '/storage/v1/object/reciter-media/' + path.split('/').map(encodeURIComponent).join('/'), {
        method: 'POST',
        headers: { ...headers, 'Content-Type': file.type, 'x-upsert': 'false' },
        body: file,
      });
      const uploadBody = await upload.json().catch(() => ({}));
      if (!upload.ok) throw new Error(readError(uploadBody, 'No se pudo guardar el vídeo en el almacenamiento principal.'));
      const sync = await fetch(PROJECT_URL + '/functions/v1/google-drive-pool-sync', {
        method: 'POST',
        headers: { ...headers, 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'sync', bucket: 'reciter-media', path, file_name: file.name, mime_type: file.type }),
      });
      const syncBody = await sync.json().catch(() => ({}));
      if (!sync.ok || !syncBody.ok) {
        setNotice('El original está guardado en Supabase, pero la copia a Google Drive necesita revisión: ' + readError(syncBody, 'sin detalle'));
      } else {
        setNotice(syncBody.status === 'uploaded' ? 'Vídeo guardado y copiado a ' + syncBody.provider + '.' : 'Vídeo guardado. Estado de Drive: ' + (syncBody.status || 'pendiente') + '.');
      }
      await load(fresh);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setUploading(false);
    }
  };

  const bytes = (value?: number | null) => value == null ? '—' : (value / (1024 ** 3)).toFixed(2) + ' GB';
  const connected = accounts.filter(account => account.status === 'connected').length;

  return (
    <section className={panel} style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}>
      <div className="flex items-center justify-between gap-3 mb-4">
        <div><h2 className="font-semibold text-sm" style={{ color: 'var(--color-text)' }}>Biblioteca de vídeos · Google Drive</h2><p className="text-xs mt-1" style={{ color: 'var(--color-text-secondary)' }}>Una biblioteca central con reparto automático entre tus cuatro cuentas.</p></div>
        <div className="flex items-center gap-2"><span className="text-xs rounded-full px-3 py-1.5" style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text-secondary)' }}>{connected}/4 conectadas</span>{session && <button onClick={() => session && void load(session)} className="p-2 rounded-xl border" style={{ borderColor: 'var(--color-border)', color: 'var(--color-text-secondary)' }} title="Actualizar"><RefreshCw size={15}/></button>}</div>
      </div>
      {!session ? (
        <div className="rounded-2xl p-4 space-y-3" style={{ background: 'var(--color-bg-secondary)' }}>
          <p className="text-xs" style={{ color: 'var(--color-text-secondary)' }}>Inicia sesión con tu cuenta administradora de Masjid Al-Sunnah. La contraseña no se guarda; el token se conserva solo en esta pestaña.</p>
          <div className="grid sm:grid-cols-[1fr_1fr_auto] gap-2">
            <input type="email" autoComplete="username" value={email} onChange={e => setEmail(e.target.value)} placeholder="Correo de administrador" className="rounded-xl border px-3 py-2.5 text-sm" style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)', color: 'var(--color-text)' }}/>
            <input type="password" autoComplete="current-password" value={password} onChange={e => setPassword(e.target.value)} placeholder="Contraseña" className="rounded-xl border px-3 py-2.5 text-sm" style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)', color: 'var(--color-text)' }}/>
            <button disabled={loading || !email.trim() || !password} onClick={() => void signIn()} className="rounded-xl px-4 py-2.5 text-sm font-medium disabled:opacity-40 flex items-center justify-center gap-2" style={{ background: 'var(--color-accent)', color: '#fff' }}><LogIn size={15}/> Entrar</button>
          </div>
        </div>
      ) : (
        <>
          <div className="flex items-center justify-between gap-3 mb-4"><p className="text-xs truncate" style={{ color: 'var(--color-text-secondary)' }}>Conectado como {session.user.email || 'administrador'}</p><button onClick={() => void signOut()} className="text-xs flex items-center gap-1.5" style={{ color: 'var(--color-text-secondary)' }}><LogOut size={14}/> Salir</button></div>
          <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-3 mb-5">
            {[1,2,3,4].map(slot => {
              const account = accounts.find(row => row.provider === 'google_drive_' + slot);
              const ready = account?.status === 'connected';
              return <div key={slot} className="rounded-2xl border p-3" style={{ borderColor: 'var(--color-border)', background: 'var(--color-bg-secondary)' }}>
                <div className="flex items-center justify-between gap-2"><span className="text-xs font-medium" style={{ color: 'var(--color-text)' }}>Google Drive {slot}</span><span className="w-2 h-2 rounded-full" style={{ background: ready ? 'var(--color-success)' : 'var(--color-text-tertiary)' }}/></div>
                <p className="text-[11px] mt-2 truncate" style={{ color: 'var(--color-text-secondary)' }}>{account?.connected_account || 'Sin cuenta conectada'}</p>
                <p className="text-[10px] mt-1" style={{ color: 'var(--color-text-tertiary)' }}>{ready ? bytes(account?.remaining_bytes) + ' libres' : account?.status || 'No conectada'}</p>
                {account?.last_error && <p className="text-[10px] mt-1 line-clamp-2" style={{ color: 'var(--color-error)' }}>{account.last_error}</p>}
                {!ready && <button onClick={() => void connectAccount(slot)} disabled={loading} className="text-[10px] mt-2 underline disabled:opacity-40" style={{ color: 'var(--color-accent)' }}>Conectar cuenta</button>}
              </div>;
            })}
          </div>
          <label className="flex items-center justify-center gap-2 rounded-2xl border border-dashed px-4 py-4 mb-4 text-xs cursor-pointer hover:opacity-75" style={{ borderColor: 'var(--color-border)', color: 'var(--color-text-secondary)' }}>
            <Upload size={16}/> {uploading ? 'Subiendo y sincronizando…' : 'Añadir vídeo MP4 o WebM · máximo 200 MB'}
            <input type="file" className="hidden" accept="video/mp4,video/webm" disabled={uploading} onChange={e => { void uploadVideo(e.target.files?.[0]); e.currentTarget.value = ''; }}/>
          </label>
          {loading && <div className="flex items-center gap-2 justify-center py-3 text-xs" style={{ color: 'var(--color-text-secondary)' }}><Loader2 size={14} className="animate-spin"/> Consultando cuentas y biblioteca…</div>}
          <div className="space-y-2">
            {files.map(file => <a key={file.id} href={file.href} target="_blank" rel="noreferrer" className="flex items-center gap-3 rounded-xl border p-3 hover:opacity-80" style={{ borderColor: 'var(--color-border)', background: 'var(--color-bg-secondary)' }}><div className="w-9 h-9 rounded-xl flex items-center justify-center" style={{ background: 'var(--color-surface)', color: 'var(--color-accent)' }}><Video size={17}/></div><span className="flex-1 min-w-0"><span className="block text-xs font-medium truncate" style={{ color: 'var(--color-text)' }}>{file.name}</span><span className="block text-[10px] mt-1" style={{ color: 'var(--color-text-secondary)' }}>{(file.size / 1048576).toFixed(1)} MB · {file.detail}</span></span><span className="text-[10px]" style={{ color: file.status === 'uploaded' ? 'var(--color-success)' : 'var(--color-text-tertiary)' }}>{file.status}</span></a>)}
            {!loading && !files.length && <div className="text-center py-5"><HardDrive size={22} className="mx-auto mb-2" style={{ color: 'var(--color-text-tertiary)' }}/><p className="text-xs" style={{ color: 'var(--color-text-secondary)' }}>Todavía no hay vídeos en esta biblioteca.</p></div>}
          </div>
        </>
      )}
      {!!notice && <p className="text-xs mt-3" style={{ color: 'var(--color-success)' }}>{notice}</p>}
      {!!error && <p role="alert" className="text-xs mt-3" style={{ color: 'var(--color-error)' }}>{error}</p>}
      {!!localAssets.length && <div className="mt-5 pt-4 border-t" style={{ borderColor: 'var(--color-border)' }}><p className="text-xs font-medium mb-2" style={{ color: 'var(--color-text-secondary)' }}>Archivos locales de proyectos</p><div className="grid sm:grid-cols-2 gap-2">{localAssets.map(asset => <a key={asset.id} href={asset.url} target="_blank" rel="noreferrer" className="rounded-xl border p-3 text-xs truncate" style={{ borderColor: 'var(--color-border)', color: 'var(--color-text)' }}>{asset.filename} · {asset.project_title} / {asset.category_name}</a>)}</div></div>}
      {!STUDIO_PUBLIC_KEY && <p className="text-[10px] mt-3" style={{ color: 'var(--color-text-tertiary)' }}>La integración de Drive necesita VITE_STUDIO_PUBLIC_KEY configurada en la compilación de Ultron.</p>}
      <p className="text-[10px] mt-3 flex items-center gap-1" style={{ color: 'var(--color-text-tertiary)' }}><Cloud size={12}/> El original queda en Supabase; el sistema elige una de las cuatro cuentas de Drive con más espacio libre.</p>
    </section>
  );
}
