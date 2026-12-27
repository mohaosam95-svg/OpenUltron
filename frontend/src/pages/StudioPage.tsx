import { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router';
import { ArrowLeft, ArrowUpRight, Camera, Clapperboard, FolderPlus, Film, Layers3, Loader2, Plus, Send, Settings2, Sparkles, Video } from 'lucide-react';
import { apiFetch } from '../lib/api';
import { useAppStore } from '../lib/store';
import { DriveLibraryPanel } from '../components/DriveLibraryPanel';

type Category = { id: string; name: string; description: string; color: string };
type Project = { id: string; title: string; category_id: string; prompt: string; script?: string; format: string; duration_minutes: number; language: string; status: string; created_at: string };
type PublishJob = { id: string; project_id: string; platforms: string[]; accounts_per_platform?: Record<string, number>; status: string; detail: string };
type AudioResult = { title: string; url: string; mime: string; artist: string; license: string; license_url: string; description_url: string; source: string };
type LibraryAsset = { id: string; filename: string; size_bytes: number; content_type: string; kind?: string; project_id: string; project_title: string; category_name: string; url: string };
type StudioData = { categories: Category[]; projects: Project[]; publishing: PublishJob[]; library: LibraryAsset[]; ai: { configured: boolean; mode: string }; platforms: { id: string; name: string; connected: boolean; status: string }[] };

const panel = 'rounded-[26px] border p-5 sm:p-6';
const field = 'w-full rounded-2xl border px-4 py-3 text-sm outline-none transition focus:ring-2';
const fieldStyle = { background: 'var(--color-bg-secondary)', borderColor: 'var(--color-border)', color: 'var(--color-text)' };

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await apiFetch('/v1/studio' + path, init);
  if (!response.ok) {
    let message = 'No se pudo completar la operación';
    try { const body = await response.json(); message = body.detail || message; } catch {}
    throw new Error(message);
  }
  return response.json();
}

export function StudioPage() {
  const navigate = useNavigate();
  const [data, setData] = useState<StudioData | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState('');
  const [categoryName, setCategoryName] = useState('');
  const [categoryDescription, setCategoryDescription] = useState('');
  const [title, setTitle] = useState('');
  const [prompt, setPrompt] = useState('');
  const [script, setScript] = useState('');
  const [narrationText, setNarrationText] = useState('');
  const [voice, setVoice] = useState('es-ES-ElviraNeural');
  const [generatingVoice, setGeneratingVoice] = useState(false);
  const [generatingScript, setGeneratingScript] = useState(false);
  const selectedModel = useAppStore(s => s.selectedModel);
  const models = useAppStore(s => s.models);
  const [categoryId, setCategoryId] = useState('islamic');
  const [format, setFormat] = useState('vertical');
  const [duration, setDuration] = useState(1);
  const [selectedProject, setSelectedProject] = useState('');
  const [sceneAssetIds, setSceneAssetIds] = useState<string[]>([]);
  const [sceneDurations, setSceneDurations] = useState<Record<string, number>>({});
  const [narrationAssetId, setNarrationAssetId] = useState('');
  const [musicAssetId, setMusicAssetId] = useState('');
  const [rendering, setRendering] = useState(false);
  const [renderNotice, setRenderNotice] = useState('');
  const [audioQuery, setAudioQuery] = useState('');
  const [audioResults, setAudioResults] = useState<AudioResult[]>([]);
  const [searchingAudio, setSearchingAudio] = useState(false);
  const [importingAudio, setImportingAudio] = useState('');
  const [caption, setCaption] = useState('');
  const [platforms, setPlatforms] = useState<string[]>(['youtube']);
  const [accountsPerPlatform, setAccountsPerPlatform] = useState<Record<string, number>>({ youtube: 1, instagram: 1, tiktok: 1, facebook: 1 });

  const refresh = useCallback(async () => {
    try { setData(await request<StudioData>('')); setError(''); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { void refresh(); }, [refresh]);

  const createProject = async () => {
    if (!title.trim() || !data?.categories.length) return;
    setBusy(true); setError('');
    try {
      await request<Project>('/projects', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ title: title.trim(), prompt, script, category_id: categoryId, format, duration_minutes: duration, language: 'es' }) });
      setTitle(''); setPrompt(''); setScript(''); await refresh();
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };

  const generateScript = async () => {
    if (!prompt.trim()) return;
    setGeneratingScript(true); setError('');
    try {
      const categoryName = data?.categories.find(c => c.id === categoryId)?.name ?? 'General';
      const response = await apiFetch('/v1/chat/completions', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          model: selectedModel || models[0]?.id || 'default',
          temperature: 0.65,
          max_tokens: 4096,
          messages: [
            { role: 'system', content: 'Eres director creativo, guionista, investigador y productor audiovisual. Escribe en español. Entrega un guion listo para producir, con gancho inicial, narración completa, escenas numeradas con duración aproximada, indicaciones visuales, texto en pantalla, música/sonido y cierre con llamada a la acción. Respeta el formato y la duración solicitados. No inventes datos, citas, fuentes ni estadísticas. Si el tema es islámico, no inventes ayat ni hadices: incluye referencias verificables cuando las conozcas y marca explícitamente lo que deba verificarse antes de publicar.' },
            { role: 'user', content: 'Crea el guion de este vídeo. Título: ' + (title.trim() || 'Por definir') + '. Categoría: ' + categoryName + '. Formato: ' + format + '. Duración objetivo: ' + duration + ' minutos. Brief del usuario: ' + prompt.trim() + '. Devuelve el guion estructurado y las escenas.' }
          ]
        })
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail || body.error?.message || body.error || 'El motor de IA no pudo generar el guion.');
      const draft = body.choices?.[0]?.message?.content;
      if (!draft) throw new Error('El motor no devolvió texto para el guion.');

      // A separate editorial pass improves retention, visual specificity and factual care.
      const reviewResponse = await apiFetch('/v1/chat/completions', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          model: selectedModel || models[0]?.id || 'default',
          temperature: 0.35,
          max_tokens: 6000,
          messages: [
            { role: 'system', content: 'Eres un editor ejecutivo audiovisual exigente, verificador de hechos y supervisor de continuidad. Revisa y mejora el borrador sin inventar datos, fuentes, testimonios, citas ni referencias. Conserva el idioma español. Si es contenido islámico, nunca fabriques ayat, hadices, traducciones ni atribuciones; marca [VERIFICAR FUENTE] cuando no puedas garantizar una referencia exacta. Mejora el gancho, ritmo, claridad, coherencia, transiciones y variedad visual. Cada escena debe indicar duración, narración exacta, plano/acción, prompt visual independiente sin texto incrustado, texto en pantalla y diseño sonoro. Mantén una narración natural, no repitas ideas y adapta la densidad al tiempo solicitado. Devuelve el guion completo y al final una sección NARRACIÓN COMPLETA con solo las palabras que debe pronunciar la voz, sin instrucciones de cámara.' },
            { role: 'user', content: 'Haz una revisión crítica y entrega la versión final lista para producción. Brief: ' + prompt.trim() + '\nTítulo: ' + (title.trim() || 'Por definir') + '\nCategoría: ' + categoryName + '\nFormato: ' + format + '\nDuración: ' + duration + ' minutos.\nBORRADOR:\n' + draft }
          ]
        })
      });
      const reviewed = await reviewResponse.json();
      if (!reviewResponse.ok) throw new Error(reviewed.detail || reviewed.error?.message || 'La revisión editorial no se pudo completar.');
      const finalScript = reviewed.choices?.[0]?.message?.content;
      if (!finalScript) throw new Error('El revisor no devolvió la versión final.');
      setScript(finalScript);
      const narration = finalScript.match(/NARRACIÓN COMPLETA\\s*[:\\n]([\\s\\S]*?)(?=\\n(?:FUENTES|VERIFICACIÓN|HASHTAGS|DESCRIPCIÓN)\\b|$)/i);
      setNarrationText(narration?.[1]?.trim() || '');
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setGeneratingScript(false);
    }
  };

  const createCategory = async () => {
    if (!categoryName.trim()) return;
    setBusy(true); setError('');
    try {
      const item = await request<Category>('/categories', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: categoryName.trim(), description: categoryDescription }) });
      setCategoryName(''); setCategoryDescription(''); await refresh(); setCategoryId(item.id);
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };

  const uploadAsset = async (file?: File) => {
    if (!file || !selectedProject) return;
    setUploading(true); setError('');
    try {
      const form = new FormData(); form.append('file', file);
      const response = await apiFetch('/v1/studio/projects/' + encodeURIComponent(selectedProject) + '/assets', { method: 'POST', body: form });
      if (!response.ok) { let message = 'No se pudo subir el archivo'; try { const body = await response.json(); message = body.detail || message; } catch {} throw new Error(message); }
      await refresh();
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setUploading(false); }
  };

  const searchAudio = async () => {
    if (audioQuery.trim().length < 2) return;
    setSearchingAudio(true); setError('');
    try { const result = await request<{ results: AudioResult[] }>('/audio/search?q=' + encodeURIComponent(audioQuery.trim())); setAudioResults(result.results); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setSearchingAudio(false); }
  };


  const generateVoice = async () => {
    if (!selectedProject || narrationText.trim().length < 20) return;
    setGeneratingVoice(true); setError('');
    try {
      const asset = await request<{ id: string }>('/voice/generate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ project_id: selectedProject, text: narrationText.trim(), voice, rate: 0 })
      });
      setNarrationAssetId(asset.id);
      await refresh();
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setGeneratingVoice(false); }
  };

  const importAudio = async (audio: AudioResult) => {
    if (!selectedProject) return;
    setImportingAudio(audio.url); setError('');
    try {
      await request('/audio/import', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ project_id: selectedProject, url: audio.url, title: audio.title, artist: audio.artist, license: audio.license, license_url: audio.license_url }) });
      await refresh();
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setImportingAudio(''); }
  };

  const renderVideo = async () => {
    if (!selectedProject || !sceneAssetIds.length) return;
    setRendering(true); setError(''); setRenderNotice('');
    try {
      const result = await request<{ filename: string; url: string }>('/projects/' + encodeURIComponent(selectedProject) + '/render', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ scene_asset_ids: sceneAssetIds, scene_durations: sceneAssetIds.map(id => sceneDurations[id] ?? 5), format, scene_seconds: 5, narration_asset_id: narrationAssetId || null, music_asset_id: musicAssetId || null, music_volume: 0.16, narration_volume: 1.0 })
      });
      setRenderNotice('Vídeo renderizado: ' + result.filename); await refresh();
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setRendering(false); }
  };

  const toggleSceneAsset = (id: string) => setSceneAssetIds(current => current.includes(id) ? current.filter(x => x !== id) : [...current, id]);

  const moveScene = (id: string, delta: number) => setSceneAssetIds(current => {
    const index = current.indexOf(id);
    const next = index + delta;
    if (index < 0 || next < 0 || next >= current.length) return current;
    const copy = [...current];
    [copy[index], copy[next]] = [copy[next], copy[index]];
    return copy;
  });

  const selectProject = (id: string) => {
    setSelectedProject(id);
    setSceneAssetIds([]);
    setSceneDurations({});
    setNarrationAssetId('');
    setMusicAssetId('');
    setRenderNotice('');
    const project = data?.projects.find(item => item.id === id);
    if (project && ['vertical', 'horizontal', 'square'].includes(project.format)) {
      setFormat(project.format);
    }
  };

  const publish = async () => {
    if (!selectedProject || !platforms.length) return;
    setBusy(true); setError('');
    try {
      await request<PublishJob>('/publish', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ project_id: selectedProject, platforms, accounts_per_platform: Object.fromEntries(platforms.map(id => [id, accountsPerPlatform[id] ?? 1])), caption }) });
      await refresh();
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };

  const togglePlatform = (id: string) => setPlatforms(current => current.includes(id) ? current.filter(x => x !== id) : [...current, id]);

  return (
    <div className="flex-1 min-h-0 overflow-y-auto">
      <div className="max-w-6xl mx-auto px-4 sm:px-7 py-6 sm:py-9 space-y-7">
        <header className="flex items-start justify-between gap-4">
          <div className="min-w-0">
            <button onClick={() => navigate('/')} className="inline-flex items-center gap-2 text-xs mb-5 hover:opacity-70" style={{ color: 'var(--color-text-secondary)' }}><ArrowLeft size={14}/> Volver a Ultron</button>
            <div className="flex items-center gap-3 mb-2"><div className="w-10 h-10 rounded-2xl flex items-center justify-center" style={{ background: 'var(--color-accent-subtle)', color: 'var(--color-accent)' }}><Clapperboard size={20}/></div><span className="text-xs tracking-[0.18em] uppercase" style={{ color: 'var(--color-text-tertiary)' }}>Ultron Studio</span></div>
            <h1 className="text-3xl sm:text-4xl font-semibold tracking-tight" style={{ color: 'var(--color-text)' }}>Tu estudio creativo.</h1>
            <p className="mt-2 text-sm sm:text-base" style={{ color: 'var(--color-text-secondary)' }}>Ideas, vídeos y publicaciones en un solo lugar.</p>
          </div>
          <button onClick={() => navigate('/settings')} className="shrink-0 rounded-full p-3 border hover:opacity-75" style={{ borderColor: 'var(--color-border)', color: 'var(--color-text-secondary)' }} title="Configurar IA"><Settings2 size={18}/></button>
        </header>

        {error && <div role="alert" className="rounded-2xl px-4 py-3 text-sm border" style={{ color: 'var(--color-error)', borderColor: 'var(--color-error)', background: 'color-mix(in srgb, var(--color-error) 7%, transparent)' }}>{error}</div>}

        <section className={panel} style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}>
          <div className="flex items-center justify-between gap-3 mb-5">
            <div><p className="text-sm font-semibold" style={{ color: 'var(--color-text)' }}>Biblioteca de contenido</p><p className="text-xs mt-1" style={{ color: 'var(--color-text-secondary)' }}>Organiza tus canales por temática.</p></div>
            <span className="text-xs rounded-full px-3 py-1.5" style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text-secondary)' }}>{data?.categories.length ?? '—'} categorías</span>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            {(data?.categories ?? []).map(category => <button key={category.id} onClick={() => setCategoryId(category.id)} className="text-left rounded-2xl p-4 border transition hover:-translate-y-0.5" style={{ borderColor: categoryId === category.id ? category.color : 'var(--color-border)', background: categoryId === category.id ? 'color-mix(in srgb, ' + category.color + ' 8%, var(--color-bg-secondary))' : 'var(--color-bg-secondary)' }}><div className="flex items-center justify-between"><span className="w-2 h-2 rounded-full" style={{ background: category.color }}/><Layers3 size={16} style={{ color: 'var(--color-text-tertiary)' }}/></div><p className="font-medium mt-4 text-sm" style={{ color: 'var(--color-text)' }}>{category.name}</p><p className="text-xs mt-1 line-clamp-2" style={{ color: 'var(--color-text-secondary)' }}>{category.description}</p></button>)}
          </div>
          <div className="grid sm:grid-cols-[1fr_1.5fr_auto] gap-2 mt-4">
            <input className={field} style={fieldStyle} placeholder="Nueva categoría" value={categoryName} onChange={e => setCategoryName(e.target.value)}/>
            <input className={field} style={fieldStyle} placeholder="Descripción (opcional)" value={categoryDescription} onChange={e => setCategoryDescription(e.target.value)}/>
            <button disabled={busy || !categoryName.trim()} onClick={() => void createCategory()} className="rounded-2xl px-4 py-3 text-sm font-medium disabled:opacity-40 flex items-center justify-center gap-2" style={{ background: 'var(--color-text)', color: 'var(--color-bg)' }}><FolderPlus size={16}/> Crear</button>
          </div>
        </section>

        <section className="grid lg:grid-cols-[1.05fr_.95fr] gap-5">
          <div className={panel} style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}>
            <div className="flex items-center justify-between gap-3 mb-5"><div className="flex items-center gap-2"><Sparkles size={17} style={{ color: 'var(--color-accent)' }}/><h2 className="font-semibold text-sm" style={{ color: 'var(--color-text)' }}>Crear un vídeo</h2></div><span className="text-[10px]" style={{ color: data?.ai.configured ? 'var(--color-success)' : 'var(--color-text-tertiary)' }}>{data?.ai.configured ? 'IA activa · ' + data.ai.mode : 'Configura IA en Ajustes'}</span></div>
            <div className="space-y-3">
              <input className={field} style={fieldStyle} placeholder="Título del vídeo" value={title} onChange={e => setTitle(e.target.value)}/>
              <textarea className={field + ' min-h-28 resize-y'} style={fieldStyle} placeholder="Describe qué vídeo quieres crear, el tono, las escenas y el mensaje…" value={prompt} onChange={e => setPrompt(e.target.value)}/>
              <button disabled={generatingScript || !prompt.trim()} onClick={() => void generateScript()} className="w-full rounded-2xl px-4 py-3 text-sm font-medium border disabled:opacity-40 flex items-center justify-center gap-2" style={{ borderColor: 'var(--color-border)', color: 'var(--color-text)' }}><Sparkles size={16}/>{generatingScript ? 'La IA está escribiendo…' : 'Generar guion con IA'}</button>
              <textarea className={field + ' min-h-44 resize-y'} style={fieldStyle} placeholder="El guion generado aparecerá aquí. Puedes revisarlo y editarlo antes de guardar el proyecto." value={script} onChange={e => setScript(e.target.value)}/>
              <div className="rounded-2xl border p-3 space-y-2" style={{ borderColor: 'var(--color-border)', background: 'var(--color-bg-secondary)' }}>
                <div><p className="text-xs font-semibold" style={{ color: 'var(--color-text)' }}>Narración para la voz</p><p className="text-[11px]" style={{ color: 'var(--color-text-secondary)' }}>La IA editorial intenta extraer el texto hablado. Revísalo para eliminar cualquier indicación que no deba pronunciarse.</p></div>
                <textarea className={field + ' min-h-24 resize-y'} style={fieldStyle} placeholder="Texto exacto que pronunciará la voz…" value={narrationText} onChange={e => setNarrationText(e.target.value)}/>
                <div className="grid grid-cols-[1fr_auto] gap-2">
                  <select className={field} style={fieldStyle} value={voice} onChange={e => setVoice(e.target.value)}><option value="es-ES-ElviraNeural">Español · voz femenina</option><option value="es-ES-AlvaroNeural">Español · voz masculina</option></select>
                  <button disabled={generatingVoice || !selectedProject || narrationText.trim().length < 20} onClick={() => void generateVoice()} className="rounded-2xl px-3 text-xs font-semibold disabled:opacity-40" style={{ background: 'var(--color-accent)', color: '#fff' }}>{generatingVoice ? 'Creando voz…' : 'Generar voz IA'}</button>
                </div>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <label className="text-xs space-y-2" style={{ color: 'var(--color-text-secondary)' }}>Categoría<select className={field} style={fieldStyle} value={categoryId} onChange={e => setCategoryId(e.target.value)}>{data?.categories.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
                <label className="text-xs space-y-2" style={{ color: 'var(--color-text-secondary)' }}>Formato<select className={field} style={fieldStyle} value={format} onChange={e => setFormat(e.target.value)}><option value="vertical">Vertical · 9:16</option><option value="horizontal">Horizontal · 16:9</option><option value="square">Cuadrado · 1:1</option></select></label>
              </div>
              <label className="block text-xs space-y-2" style={{ color: 'var(--color-text-secondary)' }}>Duración objetivo · {duration} min<input type="range" min="1" max="90" value={duration} onChange={e => setDuration(Number(e.target.value))} className="w-full accent-current"/></label>
              <button disabled={busy || !title.trim() || loading} onClick={() => void createProject()} className="w-full rounded-2xl px-4 py-3.5 text-sm font-semibold disabled:opacity-40 flex items-center justify-center gap-2" style={{ background: 'var(--color-accent)', color: '#fff' }}><Plus size={17}/> Crear proyecto</button>
              <p className="text-[11px]" style={{ color: 'var(--color-text-tertiary)' }}>Ultron redacta el guion y realiza una segunda revisión editorial. Después puedes generar narración española, añadir música y montar el vídeo.</p>
            </div>
          </div>

          <div className={panel} style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}>
            <div className="flex items-center justify-between mb-5"><div><h2 className="font-semibold text-sm" style={{ color: 'var(--color-text)' }}>Publicación automática</h2><p className="text-xs mt-1" style={{ color: 'var(--color-text-secondary)' }}>Prepara destinos y programación.</p></div><Send size={17} style={{ color: 'var(--color-accent)' }}/></div>
            <div className="space-y-2 mb-4">
              {(data?.platforms ?? []).map(p => <button key={p.id} onClick={() => togglePlatform(p.id)} className="w-full flex items-center gap-3 rounded-2xl border p-3 text-left" style={{ borderColor: platforms.includes(p.id) ? 'var(--color-accent)' : 'var(--color-border)', background: platforms.includes(p.id) ? 'var(--color-accent-subtle)' : 'var(--color-bg-secondary)' }}><span className="w-8 h-8 rounded-xl flex items-center justify-center" style={{ background: 'var(--color-surface)', color: 'var(--color-text-secondary)' }}>{p.id === 'youtube' ? <Video size={17}/> : p.id === 'instagram' ? <Camera size={17}/> : <ArrowUpRight size={17}/>}</span><span className="flex-1"><span className="block text-sm font-medium" style={{ color: 'var(--color-text)' }}>{p.name}</span><span className="block text-[11px]" style={{ color: 'var(--color-text-secondary)' }}>{p.connected ? 'Conectada' : 'Requiere autorización oficial'}</span></span><span className="text-[10px] rounded-full px-2 py-1" style={{ background: 'var(--color-bg-tertiary)', color: 'var(--color-text-tertiary)' }}>{p.connected ? 'Lista' : 'OAuth'}</span></button>)}
            </div>
            <div className="space-y-2 mb-3">{(data?.platforms ?? []).filter(p => platforms.includes(p.id)).map(p => <label key={p.id} className="flex items-center justify-between gap-3 rounded-xl px-3 py-2 text-xs" style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text-secondary)' }}>{p.name}<select className="rounded-lg border px-2 py-1.5" style={fieldStyle} value={accountsPerPlatform[p.id] ?? 1} onChange={e => setAccountsPerPlatform(current => ({ ...current, [p.id]: Number(e.target.value) }))}>{Array.from({ length: 10 }, (_, i) => i + 1).map(n => <option key={n} value={n}>{n} cuenta{n > 1 ? 's' : ''}</option>)}</select></label>)}</div>
            <select className={field + ' mb-3'} style={fieldStyle} value={selectedProject} onChange={e => selectProject(e.target.value)}><option value="">Selecciona un proyecto</option>{data?.projects.map(p => <option key={p.id} value={p.id}>{p.title}</option>)}</select>
            <label className="flex items-center justify-center gap-2 rounded-2xl border border-dashed px-4 py-4 mb-3 text-xs cursor-pointer hover:opacity-75" style={{ borderColor: 'var(--color-border)', color: 'var(--color-text-secondary)' }}>
              <Film size={16}/> {uploading ? 'Subiendo archivo…' : 'Añadir vídeo, imagen o audio · máx. 512 MB'}
              <input type="file" className="hidden" accept="video/mp4,video/quicktime,video/webm,video/x-matroska,image/jpeg,image/png,image/webp,audio/mpeg,audio/wav,audio/ogg,audio/flac,audio/mp4" disabled={!selectedProject || uploading} onChange={e => { void uploadAsset(e.target.files?.[0]); e.currentTarget.value = ''; }}/>
            </label>
            <div className="rounded-2xl border p-3 space-y-3" style={{ borderColor: 'var(--color-border)', background: 'var(--color-bg-secondary)' }}>
              <div><p className="text-sm font-semibold" style={{ color: 'var(--color-text)' }}>Buscador independiente de audio</p><p className="text-[11px] mt-1" style={{ color: 'var(--color-text-secondary)' }}>Busca música y efectos en Wikimedia Commons. Guarda una pista en el proyecto con su licencia y atribución para usarla en el montaje.</p></div>
              <div className="flex gap-2"><input className={field} style={fieldStyle} placeholder="Ej. ambiente tranquilo, naturaleza, percusión…" value={audioQuery} onChange={e => setAudioQuery(e.target.value)}/><button disabled={searchingAudio || audioQuery.trim().length < 2} onClick={() => void searchAudio()} className="rounded-2xl px-3 text-xs font-medium disabled:opacity-40" style={{ background: 'var(--color-text)', color: 'var(--color-bg)' }}>{searchingAudio ? 'Buscando…' : 'Buscar'}</button></div>
              {!!audioResults.length && <div className="space-y-2 max-h-56 overflow-y-auto">{audioResults.map((audio, index) => <div key={audio.url + index} className="rounded-xl border p-2 text-xs" style={{ borderColor: 'var(--color-border)' }}><p className="font-medium" style={{ color: 'var(--color-text)' }}>{audio.title}</p><p className="mt-1" style={{ color: 'var(--color-text-secondary)' }}>{audio.artist} · {audio.license}</p><div className="flex gap-3 mt-2"><a className="underline" href={audio.url} target="_blank" rel="noreferrer" style={{ color: 'var(--color-accent)' }}>Escuchar / abrir audio</a><a className="underline" href={audio.description_url} target="_blank" rel="noreferrer" style={{ color: 'var(--color-text-secondary)' }}>Ver atribución</a>{selectedProject && <button disabled={!!importingAudio} onClick={() => void importAudio(audio)} className="underline disabled:opacity-40" style={{ color: 'var(--color-accent)' }}>{importingAudio === audio.url ? 'Guardando…' : 'Guardar en proyecto'}</button>}</div></div>)}</div>}
              {audioResults.length === 0 && audioQuery && !searchingAudio && <p className="text-[11px]" style={{ color: 'var(--color-text-tertiary)' }}>Aún no hay resultados para esta búsqueda.</p>}
            </div>
                        {selectedProject && <div className="rounded-2xl border p-3 space-y-3" style={{ borderColor: 'var(--color-border)', background: 'var(--color-bg-secondary)' }}>
              <div><p className="text-sm font-semibold" style={{ color: 'var(--color-text)' }}>Montaje y render</p><p className="text-[11px] mt-1" style={{ color: 'var(--color-text-secondary)' }}>Selecciona imágenes en el orden de las escenas. Puedes añadir narración y música por separado.</p></div>
              <div className="space-y-1.5">
                <p className="text-xs font-medium" style={{ color: 'var(--color-text-secondary)' }}>Escenas · imágenes y clips</p>
                {(data?.library ?? []).filter(a => a.project_id === selectedProject && (a.content_type?.startsWith('image/') || a.content_type?.startsWith('video/'))).map(asset => <div key={asset.id} className="flex items-center justify-between gap-2 text-xs" style={{ color: 'var(--color-text)' }}><label className="flex min-w-0 items-center gap-2"><input type="checkbox" checked={sceneAssetIds.includes(asset.id)} onChange={() => toggleSceneAsset(asset.id)}/><span className="truncate">{asset.filename}</span></label>{sceneAssetIds.includes(asset.id) && <label className="flex shrink-0 items-center gap-1" style={{ color: 'var(--color-text-secondary)' }}>seg.<input type="number" min={2} max={30} className="w-14 rounded-lg border px-2 py-1" style={fieldStyle} value={sceneDurations[asset.id] ?? 5} onChange={e => setSceneDurations(current => ({ ...current, [asset.id]: Math.max(2, Math.min(30, Number(e.target.value) || 2)) }))}/></label>}</div>)}
                {!(data?.library ?? []).some(a => a.project_id === selectedProject && a.content_type?.startsWith('image/')) && <p className="text-[11px]" style={{ color: 'var(--color-text-tertiary)' }}>Sube primero imágenes o clips de vídeo para construir las escenas.</p>}
                {!!sceneAssetIds.length && <div className="pt-2 border-t space-y-1" style={{ borderColor: 'var(--color-border)' }}><p className="text-[11px] font-semibold" style={{ color: 'var(--color-text-secondary)' }}>Orden del montaje · {sceneAssetIds.reduce((sum, id) => sum + (sceneDurations[id] ?? 5), 0)} segundos</p>{sceneAssetIds.map((id, index) => <div key={id} className="flex items-center gap-2 text-[11px]" style={{ color: 'var(--color-text-secondary)' }}><span className="w-5">{index + 1}.</span><span className="flex-1 truncate">{data?.library.find(a => a.id === id)?.filename ?? 'Escena'}</span><button disabled={index === 0} onClick={() => moveScene(id, -1)} className="px-1 disabled:opacity-30" aria-label="Subir escena">↑</button><button disabled={index === sceneAssetIds.length - 1} onClick={() => moveScene(id, 1)} className="px-1 disabled:opacity-30" aria-label="Bajar escena">↓</button></div>)}</div>}
              </div>
              <label className="block text-xs space-y-1" style={{ color: 'var(--color-text-secondary)' }}>Narración (opcional)
                <select className={field} style={fieldStyle} value={narrationAssetId} onChange={e => setNarrationAssetId(e.target.value)}><option value="">Sin narración</option>{(data?.library ?? []).filter(a => a.project_id === selectedProject && a.content_type?.startsWith('audio/')).map(a => <option key={a.id} value={a.id}>{a.filename}</option>)}</select>
              </label>
              <label className="block text-xs space-y-1" style={{ color: 'var(--color-text-secondary)' }}>Música / ambiente (opcional)
                <select className={field} style={fieldStyle} value={musicAssetId} onChange={e => setMusicAssetId(e.target.value)}><option value="">Sin música</option>{(data?.library ?? []).filter(a => a.project_id === selectedProject && a.content_type?.startsWith('audio/')).map(a => <option key={a.id} value={a.id}>{a.filename}</option>)}</select>
              </label>
              <button disabled={rendering || !sceneAssetIds.length} onClick={() => void renderVideo()} className="w-full rounded-2xl px-4 py-3 text-sm font-semibold disabled:opacity-40 flex items-center justify-center gap-2" style={{ background: 'var(--color-accent)', color: '#fff' }}><Film size={16}/>{rendering ? 'Renderizando vídeo…' : 'Renderizar MP4'}</button>
              {renderNotice && <p className="text-xs" role="status" style={{ color: 'var(--color-success)' }}>{renderNotice}</p>}
              <p className="text-[10px]" style={{ color: 'var(--color-text-tertiary)' }}>El render requiere FFmpeg instalado en el equipo servidor. Duración editable por escena (2–30 s); salida H.264/AAC y formato seleccionado.</p>
            </div>}
            <textarea className={field + ' min-h-20 mb-3 resize-y'} style={fieldStyle} placeholder="Texto de la publicación y hashtags" value={caption} onChange={e => setCaption(e.target.value)}/>
            <button disabled={busy || !selectedProject || !platforms.length} onClick={() => void publish()} className="w-full rounded-2xl px-4 py-3 text-sm font-medium disabled:opacity-40" style={{ background: 'var(--color-text)', color: 'var(--color-bg)' }}>Preparar publicación</button>
            <p className="text-[11px] mt-3" style={{ color: 'var(--color-text-tertiary)' }}>No se publicará nada hasta completar la conexión oficial de cada cuenta y validar el vídeo.</p>
          </div>
        </section>

        <DriveLibraryPanel localAssets={data?.library ?? []}/>

        <section className={panel} style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}>
          <div className="flex items-center justify-between mb-4"><div><h2 className="font-semibold text-sm" style={{ color: 'var(--color-text)' }}>Tus proyectos</h2><p className="text-xs mt-1" style={{ color: 'var(--color-text-secondary)' }}>Borradores y trabajos recientes.</p></div><Film size={17} style={{ color: 'var(--color-text-tertiary)' }}/></div>
          {loading ? <div className="flex items-center gap-2 text-sm py-8 justify-center" style={{ color: 'var(--color-text-secondary)' }}><Loader2 size={16} className="animate-spin"/> Cargando estudio…</div> : !data?.projects.length ? <div className="text-center py-9"><Clapperboard size={26} className="mx-auto mb-2" style={{ color: 'var(--color-text-tertiary)' }}/><p className="text-sm" style={{ color: 'var(--color-text-secondary)' }}>Todavía no hay proyectos. Crea el primero arriba.</p></div> : <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-3">{data.projects.map(project => <button key={project.id} onClick={() => selectProject(project.id)} className="rounded-2xl border p-4 text-left hover:-translate-y-0.5 transition" style={{ borderColor: selectedProject === project.id ? 'var(--color-accent)' : 'var(--color-border)', background: 'var(--color-bg-secondary)' }}><span className="text-[10px] uppercase tracking-wider" style={{ color: 'var(--color-text-tertiary)' }}>{data.categories.find(c => c.id === project.category_id)?.name ?? 'Sin categoría'}</span><p className="font-medium text-sm mt-2" style={{ color: 'var(--color-text)' }}>{project.title}</p><p className="text-xs mt-2" style={{ color: 'var(--color-text-secondary)' }}>{project.format === 'vertical' ? '9:16' : project.format === 'horizontal' ? '16:9' : '1:1'} · {project.duration_minutes} min · Borrador</p></button>)}</div>}
        </section>
        {!!data?.publishing.length && <section className={panel} style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}><h2 className="font-semibold text-sm mb-3" style={{ color: 'var(--color-text)' }}>Cola de publicación</h2>{data.publishing.map(job => <div key={job.id} className="py-3 border-t first:border-0" style={{ borderColor: 'var(--color-border)' }}><p className="text-sm" style={{ color: 'var(--color-text)' }}>{job.platforms.join(' · ')} — {job.status} · {Object.entries(job.accounts_per_platform ?? {}).map(([platform, count]) => platform + ': ' + count).join(' / ')}</p><p className="text-xs mt-1" style={{ color: 'var(--color-text-secondary)' }}>{job.detail}</p></div>)}</section>}
        <footer className="text-center text-[11px] pb-5" style={{ color: 'var(--color-text-tertiary)' }}>Ultron Studio · Tus proyectos permanecen en este dispositivo.</footer>
      </div>
    </div>
  );
}
