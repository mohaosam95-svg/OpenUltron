import { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router';
import { ArrowLeft, ArrowUpRight, CalendarDays, Camera, ChevronLeft, ChevronRight, Clapperboard, Clock, FolderPlus, Film, Layers3, Loader2, Plus, Send, Settings2, Sparkles, Trash2, Video } from 'lucide-react';
import { apiFetch, synthesizeSpeech } from '../lib/api';
import { useAppStore } from '../lib/store';
import { DriveLibraryPanel } from '../components/DriveLibraryPanel';
import { AudioLibraryPanel } from '../components/AudioLibraryPanel';
import { PhoneMcpPanel } from '../components/PhoneMcpPanel';
import { DriveMemoryPanel } from '../components/DriveMemoryPanel';
import { VidrushPanel } from '../components/VidrushPanel';
import { SharedMemoryPanel } from '../components/SharedMemoryPanel';

type Category = { id: string; name: string; description: string; color: string; audio_policy?: string };
type Project = { id: string; title: string; category_id: string; prompt: string; script?: string; scene_plan?: GeneratedScene[]; format: string; duration_minutes: number; language: string; status: string; created_at: string; timeline?: { asset_id: string; duration_seconds: number; trim_start_seconds?: number }[]; audio_asset_id?: string | null; audio_volume?: number; audio_fade_in_seconds?: number; audio_fade_out_seconds?: number; include_original_audio?: boolean };
type PublishJob = { id: string; project_id: string; platforms: string[]; accounts_per_platform?: Record<string, number>; status: string; detail: string; scheduled_at?: string | null; schedule_state?: string };
type GeneratedScene = { index: number; duration_seconds: number; visual_prompt: string; narration: string; on_screen_text: string; transition: 'cut' | 'fade' | 'dissolve' | 'wipe' };
type LibraryAsset = { id: string; filename: string; size_bytes: number; content_type?: string; project_id: string; project_title: string; category_name: string; url: string; generated?: boolean; scene_index?: number; asset_type?: string };
type StudioData = { categories: Category[]; projects: Project[]; publishing: PublishJob[]; library: LibraryAsset[]; ai: { configured: boolean; mode: string; model?: string }; visual_generation?: { configured: boolean; provider: string; model: string; clip_renderer: boolean }; platforms: { id: string; name: string; connected: boolean; status: string }[] };

const panel = 'rounded-[26px] border p-5 sm:p-6';
const field = 'w-full rounded-2xl border px-4 py-3 text-sm outline-none transition focus:ring-2';
const fieldStyle = { background: 'var(--color-bg-secondary)', borderColor: 'var(--color-border)', color: 'var(--color-text)' };

function dateKey(date: Date) {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return year + '-' + month + '-' + day;
}

function localDateTimeValue(value?: string | null) {
  if (!value) return '';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '';
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

function localDateTimeIso(value: string) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) throw new Error('Selecciona una fecha y hora válidas.');
  return date.toISOString();
}

function formatScheduledAt(value: string) {
  return new Date(value).toLocaleString(undefined, {
    weekday: 'short', day: '2-digit', month: 'short',
    hour: '2-digit', minute: '2-digit',
  });
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await apiFetch('/v1/studio' + path, init);
  if (!response.ok) {
    let message = 'No se pudo completar la operación';
    try { const body = await response.json(); message = body.detail || message; } catch {}
    throw new Error(message);
  }
  return response.json();
}

function AssetThumbnail({ url }: { url: string }) {
  const [src, setSrc] = useState('');
  useEffect(() => {
    let active = true;
    let objectUrl = '';
    void apiFetch(url)
      .then(response => {
        if (!response.ok) throw new Error('No se pudo cargar la vista previa');
        return response.blob();
      })
      .then(blob => {
        objectUrl = URL.createObjectURL(blob);
        if (active) setSrc(objectUrl);
      })
      .catch(() => undefined);
    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [url]);
  return src ? <img src={src} alt="" className="w-12 h-12 rounded-lg object-cover shrink-0" /> : <div className="w-12 h-12 rounded-lg shrink-0" style={{ background: 'var(--color-bg-secondary)' }} />;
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
  const [categoryAudioPolicy, setCategoryAudioPolicy] = useState('contextual');
  const [title, setTitle] = useState('');
  const [prompt, setPrompt] = useState('');
  const [script, setScript] = useState('');
  const [generatingScript, setGeneratingScript] = useState(false);
  const [generatingScenes, setGeneratingScenes] = useState(false);
  const [generatingVisuals, setGeneratingVisuals] = useState(false);
  const [generatedScenes, setGeneratedScenes] = useState<GeneratedScene[]>([]);
  const [generatingNarration, setGeneratingNarration] = useState(false);
  const selectedModel = useAppStore(s => s.selectedModel);
  const models = useAppStore(s => s.models);
  const [categoryId, setCategoryId] = useState('islamic');
  const [format, setFormat] = useState('vertical');
  const [duration, setDuration] = useState(1);
  const [selectedProject, setSelectedProject] = useState('');
  const [caption, setCaption] = useState('');
  const [scheduleLocal, setScheduleLocal] = useState('');
  const [calendarMonth, setCalendarMonth] = useState(() => new Date(new Date().getFullYear(), new Date().getMonth(), 1));
  const [calendarDate, setCalendarDate] = useState(() => dateKey(new Date()));
  const [editingScheduleId, setEditingScheduleId] = useState('');
  const [editingScheduleValue, setEditingScheduleValue] = useState('');
  const [platforms, setPlatforms] = useState<string[]>(['youtube']);
  const [accountsPerPlatform, setAccountsPerPlatform] = useState<Record<string, number>>({ youtube: 1, instagram: 1, tiktok: 1, facebook: 1 });
  const [timelineScenes, setTimelineScenes] = useState<{ asset_id: string; duration_seconds: number; trim_start_seconds?: number }[]>([]);
  const [audioAssetId, setAudioAssetId] = useState('');
  const [audioVolume, setAudioVolume] = useState(1);
  const [audioFadeIn, setAudioFadeIn] = useState(0);
  const [audioFadeOut, setAudioFadeOut] = useState(0);
  const [includeOriginalAudio, setIncludeOriginalAudio] = useState(true);
  const [rendering, setRendering] = useState(false);
  const [renderUrl, setRenderUrl] = useState('');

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
      const created = await request<Project>('/projects', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ title: title.trim(), prompt, script, category_id: categoryId, format, duration_minutes: duration, language: 'es' }) });
      setTitle(''); setPrompt(''); setScript(created.script ?? script); setGeneratedScenes(created.scene_plan ?? []); setSelectedProject(created.id); setTimelineScenes([]); setAudioAssetId(''); setAudioVolume(1); setAudioFadeIn(0); setAudioFadeOut(0); setIncludeOriginalAudio(true); await refresh();
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };

  const generateScript = async () => {
    if (!prompt.trim()) return;
    setGeneratingScript(true); setError('');
    try {
      const selectedCategory = data?.categories.find(item => item.id === categoryId);
      const categoryName = selectedCategory?.name ?? 'General';
      const audioPolicy = selectedCategory?.audio_policy ?? 'contextual';
      const model = selectedModel || models[0]?.id || 'default';
      const draftResponse = await apiFetch('/v1/chat/completions', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          model,
          temperature: 0.65,
          max_tokens: 5000,
          messages: [
            { role: 'system', content: 'Eres director creativo, guionista, investigador y productor audiovisual senior. Escribe en español natural. Diseña un vídeo con gancho fuerte en los primeros 2 segundos, promesa clara, ritmo que mantenga la atención, progresión narrativa, escenas visualmente distintas y cierre memorable. Entrega: título optimizado, concepto, guion con marcas de escena y duración, narración completa, indicaciones de cámara/acción/iluminación/composición, texto breve en pantalla, sonido sugerido y descripción para publicar. No inventes datos, estadísticas, testimonios, citas ni fuentes. Si el tema es islámico, no inventes ayat, hadices, traducciones o atribuciones; no representes visualmente a profetas; marca [VERIFICAR FUENTE] cuando no puedas confirmar una referencia exacta. Evita promesas engañosas, clickbait falso y repetir frases. Respeta la política de audio de la categoría.' },
            { role: 'user', content: 'Prepara el borrador de producción. Título: ' + (title.trim() || 'Por definir') + '. Categoría: ' + categoryName + '. Política de audio: ' + audioPolicy + '. Formato: ' + format + '. Duración objetivo: ' + duration + ' minutos. Brief: ' + prompt.trim() + '. Especifica qué se ve en cada escena y qué se oye.' }
          ]
        })
      });
      const draftBody = await draftResponse.json();
      if (!draftResponse.ok) throw new Error(draftBody.detail || draftBody.error?.message || 'El motor de IA no pudo generar el guion.');
      const draft = draftBody.choices?.[0]?.message?.content;
      if (!draft) throw new Error('El motor no devolvió texto para el guion.');

      let finalScript = draft;
      try {
        const reviewResponse = await apiFetch('/v1/chat/completions', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            model,
            temperature: 0.3,
            max_tokens: 6000,
            messages: [
              { role: 'system', content: 'Eres un editor ejecutivo audiovisual, verificador de hechos y supervisor de continuidad. Audita el borrador: detecta repeticiones, afirmaciones sin respaldo, escenas genéricas, saltos lógicos, exceso de texto en pantalla y problemas de ritmo. Reescribe la versión final corrigiendo esos problemas. No inventes fuentes ni afirmes haber verificado datos si no hay evidencia. Mantén [VERIFICAR FUENTE] en las afirmaciones que requieran comprobación. Para contenido islámico, jamás fabriques ayat, hadices, traducciones o atribuciones y no sugieras representar profetas. La versión final debe ser producible: cada escena necesita duración, visual concreto, cámara/acción, narración exacta, texto en pantalla corto y sonido sugerido. Respeta la política de audio. Al final incluye NARRACIÓN POR ESCENAS con solo el texto hablado, separado por escena, y DESCRIPCIÓN Y HASHTAGS. Devuelve únicamente el guion final.' },
              { role: 'user', content: 'Haz una revisión editorial exigente y mejora el borrador sin cambiar el propósito del usuario. Mantén el formato ' + format + ' y una duración de ' + duration + ' minutos. Política de audio: ' + audioPolicy + '. Brief original: ' + prompt.trim() + '\n\nBORRADOR:\n' + draft }
            ]
          })
        });
        const reviewed = await reviewResponse.json();
        const candidate = reviewed.choices?.[0]?.message?.content;
        if (reviewResponse.ok && candidate) {
          finalScript = candidate;
        } else {
          setError('La revisión editorial no estuvo disponible; se conserva el primer borrador.');
        }
      } catch {
        setError('La revisión editorial no estuvo disponible; se conserva el primer borrador.');
      }
      setScript(finalScript);
      setGeneratedScenes([]);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setGeneratingScript(false);
    }
  };

  const generateScenes = async () => {
    if (!selectedProject) {
      setError('Guarda primero el proyecto para generar sus escenas.');
      return;
    }
    setGeneratingScenes(true); setError('');
    try {
      const result = await request<{ scenes: GeneratedScene[] }>(
        '/projects/' + encodeURIComponent(selectedProject) + '/generate-scenes',
        { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ scene_count: Math.max(2, Math.min(60, duration * 4)), include_narration: true }) },
      );
      setGeneratedScenes(result.scenes);
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setGeneratingScenes(false);
    }
  };

  const generateVisuals = async (sceneIndices?: number[]) => {
    if (!selectedProject || !generatedScenes.length) return;
    if (!data?.visual_generation?.configured) {
      setError('Configura OPENAI_API_KEY en el entorno del servidor para generar imágenes originales.');
      return;
    }
    if (!data.visual_generation.clip_renderer) {
      setError('FFmpeg no está instalado en el servidor; es necesario para crear los clips MP4.');
      return;
    }
    const indices = sceneIndices?.length
      ? sceneIndices
      : generatedScenes.map(scene => scene.index);
    const batches = sceneIndices?.length
      ? [indices]
      : Array.from({ length: Math.ceil(indices.length / 20) }, (_, index) => indices.slice(index * 20, index * 20 + 20));
    setGeneratingVisuals(true); setError('');
    try {
      for (const batch of batches) {
        const result = await request<{ assets: LibraryAsset[]; timeline: { asset_id: string; duration_seconds: number; trim_start_seconds?: number }[]; generated_scenes: number[] }>(
          '/projects/' + encodeURIComponent(selectedProject) + '/generate-visuals',
          { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ scene_indices: batch }) },
        );
        setTimelineScenes(result.timeline);
      }
      await refresh();
    } catch (e) {
      await refresh();
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setGeneratingVisuals(false);
    }
  };

  const generateNarration = async () => {
    const sceneNarration = generatedScenes
      .map(scene => scene.narration.trim())
      .filter(Boolean)
      .join('\n\n');
    const spokenText = sceneNarration || script.trim();
    if (!spokenText || !selectedProject) return;
    if (spokenText.length > 5000) {
      setError('La narración supera el límite actual de 5.000 caracteres. Genera la voz por partes o reduce el texto.');
      return;
    }
    setGeneratingNarration(true); setError('');
    try {
      const audio = await synthesizeSpeech(spokenText);
      const file = new File([audio], 'narracion-ultron.wav', { type: 'audio/wav' });
      const form = new FormData();
      form.append('file', file);
      const response = await apiFetch(
        '/v1/studio/projects/' + encodeURIComponent(selectedProject) + '/assets',
        { method: 'POST', body: form },
      );
      if (!response.ok) {
        let message = 'No se pudo guardar la narración en el proyecto';
        try { const body = await response.json(); message = body.detail || message; } catch {}
        throw new Error(message);
      }
      const asset = await response.json() as { id: string };
      setAudioAssetId(asset.id);
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setGeneratingNarration(false);
    }
  };

  const createCategory = async () => {
    if (!categoryName.trim()) return;
    setBusy(true); setError('');
    try {
      const item = await request<Category>('/categories', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: categoryName.trim(), description: categoryDescription, audio_policy: categoryAudioPolicy }) });
      setCategoryName(''); setCategoryDescription(''); setCategoryAudioPolicy('contextual'); await refresh(); setCategoryId(item.id);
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

  const saveProject = async () => {
    if (!selectedProject || !title.trim()) return;
    setBusy(true); setError('');
    try {
      await request('/projects/' + encodeURIComponent(selectedProject), {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title: title.trim(),
          prompt,
          script,
          category_id: categoryId,
          format,
          duration_minutes: duration,
        }),
      });
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const publish = async () => {
    if (!selectedProject || !platforms.length) return;
    setBusy(true); setError('');
    try {
      await request<PublishJob>('/publish', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          project_id: selectedProject,
          platforms,
          accounts_per_platform: Object.fromEntries(platforms.map(id => [id, accountsPerPlatform[id] ?? 1])),
          caption,
          scheduled_at: scheduleLocal ? localDateTimeIso(scheduleLocal) : null,
        }),
      });
      setScheduleLocal('');
      await refresh();
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };

  const reschedulePublish = async (jobId: string) => {
    if (!editingScheduleValue) return;
    setBusy(true); setError('');
    try {
      await request('/publishing/' + encodeURIComponent(jobId), {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ scheduled_at: localDateTimeIso(editingScheduleValue) }),
      });
      setEditingScheduleId('');
      setEditingScheduleValue('');
      await refresh();
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };

  const cancelScheduledPublish = async (jobId: string) => {
    setBusy(true); setError('');
    try {
      await request('/publishing/' + encodeURIComponent(jobId), { method: 'DELETE' });
      if (editingScheduleId === jobId) setEditingScheduleId('');
      await refresh();
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };

  const scheduledJobs = (data?.publishing ?? []).filter(job => Boolean(job.scheduled_at));
  const calendarOffset = (new Date(calendarMonth.getFullYear(), calendarMonth.getMonth(), 1).getDay() + 6) % 7;
  const calendarDays = Array.from({ length: 42 }, (_, index) =>
    new Date(calendarMonth.getFullYear(), calendarMonth.getMonth(), 1 - calendarOffset + index),
  );
  const jobsForSelectedDate = scheduledJobs
    .filter(job => job.scheduled_at && dateKey(new Date(job.scheduled_at)) === calendarDate)
    .sort((a, b) => new Date(a.scheduled_at || 0).getTime() - new Date(b.scheduled_at || 0).getTime());

  const selectProject = (projectId: string) => {
    const project = data?.projects.find(item => item.id === projectId);
    setSelectedProject(projectId);
    setTitle(project?.title ?? '');
    setPrompt(project?.prompt ?? '');
    setScript(project?.script ?? '');
    setGeneratedScenes(project?.scene_plan ?? []);
    if (project) {
      setCategoryId(project.category_id);
      setFormat(project.format);
      setDuration(project.duration_minutes);
    }
    setTimelineScenes(project?.timeline ?? []);
    setAudioAssetId(project?.audio_asset_id ?? '');
    setAudioVolume(project?.audio_volume ?? 1);
    setAudioFadeIn(project?.audio_fade_in_seconds ?? 0);
    setAudioFadeOut(project?.audio_fade_out_seconds ?? 0);
    setIncludeOriginalAudio(project?.include_original_audio ?? true);
    setRenderUrl('');
  };

  const selectedAssets = (data?.library ?? []).filter(asset => asset.project_id === selectedProject);
  const selectedCategory = data?.categories.find(category => category.id === data?.projects.find(project => project.id === selectedProject)?.category_id);
  const videoImageAssets = selectedAssets.filter(asset => !/\.(mp3|wav|ogg|oga|opus|flac|m4a)$/i.test(asset.filename));
  const audioAssets = selectedAssets.filter(asset => /\.(mp3|wav|ogg|oga|opus|flac|m4a)$/i.test(asset.filename));

  const addTimelineScene = (assetId: string) => setTimelineScenes(current => current.some(scene => scene.asset_id === assetId) ? current : [...current, { asset_id: assetId, duration_seconds: 5, trim_start_seconds: 0 }]);
  const moveTimelineScene = (index: number, offset: number) => setTimelineScenes(current => {
    const nextIndex = index + offset;
    if (nextIndex < 0 || nextIndex >= current.length) return current;
    const next = [...current];
    [next[index], next[nextIndex]] = [next[nextIndex], next[index]];
    return next;
  });
  const saveAndRender = async () => {
    if (!selectedProject || !timelineScenes.length) return;
    setRendering(true); setError(''); setRenderUrl('');
    try {
      await request('/projects/' + encodeURIComponent(selectedProject) + '/timeline', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({
          scenes: timelineScenes,
          audio_asset_id: audioAssetId || null,
          audio_volume: audioVolume,
          audio_fade_in_seconds: audioFadeIn,
          audio_fade_out_seconds: audioFadeOut,
          include_original_audio: includeOriginalAudio,
        }) });
      const rendered = await request<{ url: string }>('/projects/' + encodeURIComponent(selectedProject) + '/render', { method: 'POST' });
      const response = await apiFetch(rendered.url);
      if (!response.ok) throw new Error('El render terminó, pero no se pudo abrir el archivo.');
      const blob = await response.blob();
      setRenderUrl(URL.createObjectURL(blob));
      await refresh();
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setRendering(false); }
  };

  useEffect(() => () => { if (renderUrl) URL.revokeObjectURL(renderUrl); }, [renderUrl]);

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

        <PhoneMcpPanel />
        <DriveMemoryPanel />
        <VidrushPanel />
        <SharedMemoryPanel />

        {error && <div role="alert" className="rounded-2xl px-4 py-3 text-sm border" style={{ color: 'var(--color-error)', borderColor: 'var(--color-error)', background: 'color-mix(in srgb, var(--color-error) 7%, transparent)' }}>{error}</div>}

        <section className={panel} style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}>
          <div className="flex items-center justify-between gap-3 mb-5">
            <div><p className="text-sm font-semibold" style={{ color: 'var(--color-text)' }}>Biblioteca de contenido</p><p className="text-xs mt-1" style={{ color: 'var(--color-text-secondary)' }}>Organiza tus canales por temática.</p></div>
            <span className="text-xs rounded-full px-3 py-1.5" style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text-secondary)' }}>{data?.categories.length ?? '—'} categorías</span>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            {(data?.categories ?? []).map(category => <button key={category.id} onClick={() => setCategoryId(category.id)} className="text-left rounded-2xl p-4 border transition hover:-translate-y-0.5" style={{ borderColor: categoryId === category.id ? category.color : 'var(--color-border)', background: categoryId === category.id ? 'color-mix(in srgb, ' + category.color + ' 8%, var(--color-bg-secondary))' : 'var(--color-bg-secondary)' }}><div className="flex items-center justify-between"><span className="w-2 h-2 rounded-full" style={{ background: category.color }}/><Layers3 size={16} style={{ color: 'var(--color-text-tertiary)' }}/></div><p className="font-medium mt-4 text-sm" style={{ color: 'var(--color-text)' }}>{category.name}</p><p className="text-xs mt-1 line-clamp-2" style={{ color: 'var(--color-text-secondary)' }}>{category.description}</p><p className="text-[10px] mt-2" style={{ color: 'var(--color-text-tertiary)' }}>{category.audio_policy === 'nasheed_only' ? 'Audio: nasheed, recitación o ambiente' : category.audio_policy === 'no_music' ? 'Audio: sin música' : category.audio_policy === 'music_ok' ? 'Audio: música permitida' : 'Audio: según el contexto'}</p></button>)}
          </div>
          <div className="grid sm:grid-cols-[1fr_1.5fr_1fr_auto] gap-2 mt-4">
            <input className={field} style={fieldStyle} placeholder="Nueva categoría" value={categoryName} onChange={e => setCategoryName(e.target.value)}/>
            <input className={field} style={fieldStyle} placeholder="Descripción (opcional)" value={categoryDescription} onChange={e => setCategoryDescription(e.target.value)}/>
            <select className={field} style={fieldStyle} aria-label="Política de audio de la categoría" value={categoryAudioPolicy} onChange={e => setCategoryAudioPolicy(e.target.value)}><option value="contextual">Audio según el contexto</option><option value="nasheed_only">Solo nasheed, recitación o ambiente</option><option value="no_music">Sin música</option><option value="music_ok">Música permitida</option></select>
            <button disabled={busy || !categoryName.trim()} onClick={() => void createCategory()} className="rounded-2xl px-4 py-3 text-sm font-medium disabled:opacity-40 flex items-center justify-center gap-2" style={{ background: 'var(--color-text)', color: 'var(--color-bg)' }}><FolderPlus size={16}/> Crear</button>
          </div>
        </section>

        <section className="grid lg:grid-cols-[1.05fr_.95fr] gap-5">
          <div className={panel} style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}>
            <div className="flex items-center justify-between gap-3 mb-5"><div className="flex items-center gap-2"><Sparkles size={17} style={{ color: 'var(--color-accent)' }}/><h2 className="font-semibold text-sm" style={{ color: 'var(--color-text)' }}>Crear un vídeo</h2></div><span className="text-[10px]" style={{ color: data?.ai.configured ? 'var(--color-success)' : 'var(--color-text-tertiary)' }}>{data?.ai.configured ? 'IA activa · ' + data.ai.mode + (data.ai.model ? ' · ' + data.ai.model : '') : 'Configura IA en Ajustes'}</span></div>
            <div className="space-y-3">
              <input className={field} style={fieldStyle} placeholder="Título del vídeo" value={title} onChange={e => setTitle(e.target.value)}/>
              <textarea className={field + ' min-h-28 resize-y'} style={fieldStyle} placeholder="Describe qué vídeo quieres crear, el tono, las escenas y el mensaje…" value={prompt} onChange={e => setPrompt(e.target.value)}/>
              <button disabled={generatingScript || !prompt.trim()} onClick={() => void generateScript()} className="w-full rounded-2xl px-4 py-3 text-sm font-medium border disabled:opacity-40 flex items-center justify-center gap-2" style={{ borderColor: 'var(--color-border)', color: 'var(--color-text)' }}><Sparkles size={16}/>{generatingScript ? 'La IA está escribiendo…' : 'Generar guion con IA'}</button>
              <textarea className={field + ' min-h-44 resize-y'} style={fieldStyle} placeholder="El guion generado aparecerá aquí. Puedes revisarlo y editarlo antes de guardar el proyecto." value={script} onChange={e => { setScript(e.target.value); setGeneratedScenes([]); }}/>
              <button disabled={generatingScenes || !selectedProject} onClick={() => void generateScenes()} className="w-full rounded-2xl px-4 py-3 text-sm font-medium border disabled:opacity-40 flex items-center justify-center gap-2" style={{ borderColor: 'var(--color-border)', color: 'var(--color-text)' }}><Clapperboard size={16}/>{generatingScenes ? 'Diseñando escenas…' : 'Generar escenas con IA'}</button>
              {generatedScenes.length > 0 && <div className="rounded-2xl border p-3 space-y-3" style={{ borderColor: 'var(--color-border)', background: 'var(--color-bg-secondary)' }}>
                <p className="text-xs font-semibold" style={{ color: 'var(--color-text)' }}>Plan de escenas generado · {generatedScenes.length}</p>
                {generatedScenes.map(scene => <div key={scene.index} className="text-xs space-y-1">
                  <p className="font-medium" style={{ color: 'var(--color-text)' }}>Escena {scene.index} · {Math.round(scene.duration_seconds)} s · {scene.transition}</p>
                  <p style={{ color: 'var(--color-text-secondary)' }}>{scene.visual_prompt}</p>
                  {scene.narration && <p style={{ color: 'var(--color-text-secondary)' }}>Voz: {scene.narration}</p>}
                  {scene.on_screen_text && <p style={{ color: 'var(--color-text-secondary)' }}>Texto: {scene.on_screen_text}</p>}
                  <button disabled={generatingVisuals || !selectedProject || !data?.visual_generation?.configured || !data?.visual_generation?.clip_renderer} onClick={() => void generateVisuals([scene.index])} className="text-[11px] rounded-lg border px-2.5 py-1.5 disabled:opacity-40" style={{ borderColor: 'var(--color-border)', color: 'var(--color-text)' }}>Crear / regenerar visual de esta escena</button>
                </div>)}
              </div>}
              <button disabled={generatingVisuals || generatingScenes || !generatedScenes.length || !selectedProject || !data?.visual_generation?.configured || !data?.visual_generation?.clip_renderer} onClick={() => void generateVisuals()} className="w-full rounded-2xl px-4 py-3 text-sm font-semibold disabled:opacity-40 flex items-center justify-center gap-2" style={{ background: 'var(--color-accent)', color: '#fff' }}><Sparkles size={16}/>{generatingVisuals ? 'Generando imágenes y clips…' : 'Crear imágenes y clips de todas las escenas'}</button>
              <p className="text-[11px]" style={{ color: 'var(--color-text-tertiary)' }}>{data?.visual_generation?.configured ? 'Imágenes originales con ' + data.visual_generation.model + '; clips MP4 con movimiento de cámara mediante FFmpeg.' : 'Falta OPENAI_API_KEY en el servidor.'} {data?.visual_generation?.clip_renderer ? '' : 'FFmpeg no está disponible.'} La generación puede consumir créditos del proveedor.</p>
              <button disabled={generatingNarration || !(generatedScenes.some(scene => scene.narration.trim()) || script.trim()) || !selectedProject} onClick={() => void generateNarration()} className="w-full rounded-2xl px-4 py-3 text-sm font-medium border disabled:opacity-40 flex items-center justify-center gap-2" style={{ borderColor: 'var(--color-border)', color: 'var(--color-text)' }}>
                <Video size={16}/>{generatingNarration ? 'Generando narración…' : 'Generar narración WAV y añadir al proyecto'}
              </button>
              <p className="text-[11px]" style={{ color: 'var(--color-text-tertiary)' }}>La voz se genera con el servicio TTS configurado en Ultron. Límite actual: 5.000 caracteres por narración.</p>
              <div className="grid grid-cols-2 gap-3">
                <label className="text-xs space-y-2" style={{ color: 'var(--color-text-secondary)' }}>Categoría<select className={field} style={fieldStyle} value={categoryId} onChange={e => setCategoryId(e.target.value)}>{data?.categories.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
                <label className="text-xs space-y-2" style={{ color: 'var(--color-text-secondary)' }}>Formato<select className={field} style={fieldStyle} value={format} onChange={e => setFormat(e.target.value)}><option value="vertical">Vertical · 9:16</option><option value="horizontal">Horizontal · 16:9</option><option value="square">Cuadrado · 1:1</option></select></label>
              </div>
              <label className="block text-xs space-y-2" style={{ color: 'var(--color-text-secondary)' }}>Duración objetivo · {duration} min<input type="range" min="1" max="90" value={duration} onChange={e => setDuration(Number(e.target.value))} className="w-full accent-current"/></label>
              <button disabled={busy || !title.trim() || loading} onClick={() => void createProject()} className="w-full rounded-2xl px-4 py-3.5 text-sm font-semibold disabled:opacity-40 flex items-center justify-center gap-2" style={{ background: 'var(--color-accent)', color: '#fff' }}><Plus size={17}/> Crear proyecto</button>
              {selectedProject && <button disabled={busy || !title.trim()} onClick={() => void saveProject()} className="w-full rounded-2xl px-4 py-3 text-sm font-medium border disabled:opacity-40" style={{ borderColor: 'var(--color-border)', color: 'var(--color-text)' }}>Guardar cambios del proyecto</button>}
              <p className="text-[11px]" style={{ color: 'var(--color-text-tertiary)' }}>El guion y las escenas se preparan con la IA. Después puedes generar imágenes originales y clips MP4 animados para cada escena, que se añaden automáticamente a la línea de tiempo.</p>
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
              <input type="file" className="hidden" accept="video/mp4,video/quicktime,video/webm,video/x-matroska,video/x-m4v,video/x-msvideo,image/jpeg,image/png,image/webp,audio/mpeg,audio/wav" disabled={!selectedProject || uploading} onChange={e => { void uploadAsset(e.target.files?.[0]); e.currentTarget.value = ''; }}/>
            </label>
            <label className="block text-xs space-y-2 mb-3" style={{ color: 'var(--color-text-secondary)' }}>
              <span className="flex items-center gap-2"><CalendarDays size={14}/> Programar fecha y hora (opcional)</span>
              <input aria-label="Fecha y hora de publicación" type="datetime-local" min={localDateTimeValue(new Date(Date.now() + 60000).toISOString())} className={field} style={fieldStyle} value={scheduleLocal} onChange={e => setScheduleLocal(e.target.value)}/>
            </label>
            <textarea className={field + ' min-h-20 mb-3 resize-y'} style={fieldStyle} placeholder="Texto de la publicación y hashtags" value={caption} onChange={e => setCaption(e.target.value)}/>
            <button disabled={busy || !selectedProject || !platforms.length} onClick={() => void publish()} className="w-full rounded-2xl px-4 py-3 text-sm font-medium disabled:opacity-40" style={{ background: 'var(--color-text)', color: 'var(--color-bg)' }}>Preparar publicación</button>
            <p className="text-[11px] mt-3" style={{ color: 'var(--color-text-tertiary)' }}>{scheduleLocal ? 'La fecha se guardará en la agenda local del estudio. El envío automático requiere conectar y autorizar cada red.' : 'Elige una fecha para añadirlo a la agenda. Sin fecha, se guardará como trabajo pendiente.'} No se afirmará que un vídeo se ha publicado hasta recibir confirmación de la plataforma.</p>
          </div>
        </section>

        <section className={panel} style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}>
          <div className="flex items-center justify-between gap-3 mb-4">
            <div><h2 className="font-semibold text-sm" style={{ color: 'var(--color-text)' }}>Editor y render</h2><p className="text-xs mt-1" style={{ color: 'var(--color-text-secondary)' }}>Ordena escenas, define su duración y añade una pista de voz o música.</p></div>
            <Film size={17} style={{ color: 'var(--color-accent)' }}/>
          </div>
          <select className={field + ' mb-3'} style={fieldStyle} value={selectedProject} onChange={e => selectProject(e.target.value)}>
            <option value="">Selecciona un proyecto</option>{data?.projects.map(p => <option key={p.id} value={p.id}>{p.title}</option>)}
          </select>
          {!selectedProject ? <p className="text-xs" style={{ color: 'var(--color-text-secondary)' }}>Selecciona un proyecto para montar el vídeo.</p> : <>
            <div className="space-y-2 mb-4">
              <p className="text-xs font-medium" style={{ color: 'var(--color-text-secondary)' }}>Material disponible</p>
              {!videoImageAssets.length ? <p className="text-xs" style={{ color: 'var(--color-text-tertiary)' }}>Sube primero vídeos o imágenes desde el panel de publicación.</p> : videoImageAssets.map(asset => <div key={asset.id} className="flex items-center gap-3 rounded-xl px-3 py-2" style={{ background: 'var(--color-bg-secondary)' }}>{/\\.png$/i.test(asset.filename) ? <AssetThumbnail url={asset.url}/> : <span className="w-12 h-12 rounded-lg shrink-0 flex items-center justify-center" style={{ background: 'var(--color-surface)', color: 'var(--color-text-tertiary)' }}><Film size={17}/></span>}<span className="flex-1 min-w-0"><span className="block text-xs truncate" style={{ color: 'var(--color-text)' }}>{asset.filename}</span><span className="block text-[10px]" style={{ color: 'var(--color-text-tertiary)' }}>{asset.generated ? 'Generado por IA · escena ' + (asset.scene_index ?? '') : 'Importado'}</span></span><button onClick={() => addTimelineScene(asset.id)} disabled={timelineScenes.some(scene => scene.asset_id === asset.id)} className="text-xs rounded-lg border px-3 py-1.5 disabled:opacity-40" style={{ borderColor: 'var(--color-border)', color: 'var(--color-text)' }}>Añadir escena</button></div>)}
            </div>
            <div className="space-y-2 mb-4">
              <p className="text-xs font-medium" style={{ color: 'var(--color-text-secondary)' }}>Línea de tiempo · {timelineScenes.length} escenas</p>
              {!timelineScenes.length ? <p className="text-xs" style={{ color: 'var(--color-text-tertiary)' }}>Añade escenas en el orden en que deben aparecer.</p> : timelineScenes.map((scene, index) => {
                const asset = selectedAssets.find(item => item.id === scene.asset_id);
                return <div key={scene.asset_id} className="flex items-center gap-2 rounded-xl p-2" style={{ background: 'var(--color-bg-secondary)' }}>
                  <span className="text-xs w-5" style={{ color: 'var(--color-text-tertiary)' }}>{index + 1}.</span>
                  <span className="flex-1 min-w-0 text-xs truncate" style={{ color: 'var(--color-text)' }}>{asset?.filename ?? 'Archivo'}</span>
                  <label className="text-[10px] flex flex-col gap-1" style={{ color: 'var(--color-text-tertiary)' }}>Inicio (s)<input aria-label="Inicio del recorte en segundos" type="number" min="0" max="86400" className="w-16 rounded-lg border px-2 py-1 text-xs" style={fieldStyle} value={scene.trim_start_seconds ?? 0} onChange={e => setTimelineScenes(current => current.map((item, i) => i === index ? { ...item, trim_start_seconds: Math.max(0, Math.min(86400, Number(e.target.value) || 0)) } : item))}/></label>
                  <label className="text-[10px] flex flex-col gap-1" style={{ color: 'var(--color-text-tertiary)' }}>Duración (s)<input aria-label="Duración de escena en segundos" type="number" min="1" max="600" className="w-16 rounded-lg border px-2 py-1 text-xs" style={fieldStyle} value={scene.duration_seconds} onChange={e => setTimelineScenes(current => current.map((item, i) => i === index ? { ...item, duration_seconds: Math.max(1, Math.min(600, Number(e.target.value) || 1)) } : item))}/></label>
                  <button aria-label="Mover escena arriba" disabled={index === 0} onClick={() => moveTimelineScene(index, -1)} className="text-xs px-1 disabled:opacity-30" style={{ color: 'var(--color-text-secondary)' }}>↑</button>
                  <button aria-label="Mover escena abajo" disabled={index === timelineScenes.length - 1} onClick={() => moveTimelineScene(index, 1)} className="text-xs px-1 disabled:opacity-30" style={{ color: 'var(--color-text-secondary)' }}>↓</button>
                  <button aria-label="Quitar escena" onClick={() => setTimelineScenes(current => current.filter((_, i) => i !== index))} className="text-xs px-2" style={{ color: 'var(--color-text-secondary)' }}>×</button>
                </div>;
              })}
            </div>
            <label className="flex items-center gap-2 text-xs mb-3" style={{ color: 'var(--color-text-secondary)' }}>
              <input type="checkbox" checked={includeOriginalAudio} onChange={e => setIncludeOriginalAudio(e.target.checked)} className="accent-current"/>
              Conservar el audio original de los clips de vídeo
            </label>
            <label className="block text-xs mb-3 space-y-2" style={{ color: 'var(--color-text-secondary)' }}>Pista de voz o música (opcional)
              <select className={field} style={fieldStyle} value={audioAssetId} onChange={e => setAudioAssetId(e.target.value)}><option value="">Sin pista externa · silencio</option>{audioAssets.map(asset => <option key={asset.id} value={asset.id}>{asset.filename}</option>)}</select>
            </label>
            <div className="grid sm:grid-cols-3 gap-3 mb-4 rounded-2xl p-3" style={{ background: 'var(--color-bg-secondary)' }}>
              <label className="text-xs space-y-2" style={{ color: 'var(--color-text-secondary)' }}>
                Volumen de mezcla · {Math.round(audioVolume * 100)}%
                <input aria-label="Volumen de la pista de audio" type="range" min="0" max="200" step="5" value={Math.round(audioVolume * 100)} onChange={e => setAudioVolume(Number(e.target.value) / 100)} className="w-full accent-current"/>
              </label>
              <label className="text-xs space-y-2" style={{ color: 'var(--color-text-secondary)' }}>
                Fundido de entrada · {audioFadeIn}s
                <input aria-label="Fundido de entrada en segundos" type="range" min="0" max="30" step="0.5" value={audioFadeIn} onChange={e => setAudioFadeIn(Number(e.target.value))} className="w-full accent-current"/>
              </label>
              <label className="text-xs space-y-2" style={{ color: 'var(--color-text-secondary)' }}>
                Fundido de salida · {audioFadeOut}s
                <input aria-label="Fundido de salida en segundos" type="range" min="0" max="30" step="0.5" value={audioFadeOut} onChange={e => setAudioFadeOut(Number(e.target.value))} className="w-full accent-current"/>
              </label>
            </div>
            {audioFadeIn + audioFadeOut > timelineScenes.reduce((sum, scene) => sum + scene.duration_seconds, 0) && <p className="text-xs mb-3" style={{ color: 'var(--color-error)' }}>Los fundidos no pueden sumar más que la duración total de la línea de tiempo.</p>}
            <button disabled={rendering || !timelineScenes.length || audioFadeIn + audioFadeOut > timelineScenes.reduce((sum, scene) => sum + scene.duration_seconds, 0)} onClick={() => void saveAndRender()} className="w-full rounded-2xl px-4 py-3 text-sm font-semibold disabled:opacity-40 flex items-center justify-center gap-2" style={{ background: 'var(--color-accent)', color: '#fff' }}><Film size={16}/>{rendering ? 'Renderizando vídeo…' : 'Guardar montaje y renderizar MP4'}</button>
            {renderUrl && <div className="mt-4 space-y-2"><video controls playsInline src={renderUrl} className="w-full rounded-xl"/><a href={renderUrl} download="ultron-studio.mp4" className="inline-flex text-xs underline" style={{ color: 'var(--color-accent)' }}>Descargar vídeo MP4</a></div>}
          </>}
          <p className="text-[11px] mt-3" style={{ color: 'var(--color-text-tertiary)' }}>El render requiere FFmpeg; FFprobe permite detectar y conservar el audio original. La pista de voz o música se mezcla con el sonido de los clips. Puedes ajustar el volumen general y los fundidos. Las transiciones y los subtítulos todavía no están implementados.</p>
        </section>

        <AudioLibraryPanel projectId={selectedProject} audioPolicy={selectedCategory?.audio_policy ?? 'contextual'} onImported={() => { void refresh(); }}/>

        <DriveLibraryPanel localAssets={data?.library ?? []}/>

        <section className={panel} style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}>
          <div className="flex items-center justify-between mb-4"><div><h2 className="font-semibold text-sm" style={{ color: 'var(--color-text)' }}>Tus proyectos</h2><p className="text-xs mt-1" style={{ color: 'var(--color-text-secondary)' }}>Borradores y trabajos recientes.</p></div><Film size={17} style={{ color: 'var(--color-text-tertiary)' }}/></div>
          {loading ? <div className="flex items-center gap-2 text-sm py-8 justify-center" style={{ color: 'var(--color-text-secondary)' }}><Loader2 size={16} className="animate-spin"/> Cargando estudio…</div> : !data?.projects.length ? <div className="text-center py-9"><Clapperboard size={26} className="mx-auto mb-2" style={{ color: 'var(--color-text-tertiary)' }}/><p className="text-sm" style={{ color: 'var(--color-text-secondary)' }}>Todavía no hay proyectos. Crea el primero arriba.</p></div> : <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-3">{data.projects.map(project => <button key={project.id} onClick={() => selectProject(project.id)} className="rounded-2xl border p-4 text-left hover:-translate-y-0.5 transition" style={{ borderColor: selectedProject === project.id ? 'var(--color-accent)' : 'var(--color-border)', background: 'var(--color-bg-secondary)' }}><span className="text-[10px] uppercase tracking-wider" style={{ color: 'var(--color-text-tertiary)' }}>{data.categories.find(c => c.id === project.category_id)?.name ?? 'Sin categoría'}</span><p className="font-medium text-sm mt-2" style={{ color: 'var(--color-text)' }}>{project.title}</p><p className="text-xs mt-2" style={{ color: 'var(--color-text-secondary)' }}>{project.format === 'vertical' ? '9:16' : project.format === 'horizontal' ? '16:9' : '1:1'} · {project.duration_minutes} min · {project.status === 'rendered' ? 'Renderizado' : 'Borrador'}</p></button>)}</div>}
        </section>
        <section className={panel} style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}>
          <div className="flex items-center justify-between gap-3 mb-4">
            <div>
              <h2 className="font-semibold text-sm flex items-center gap-2" style={{ color: 'var(--color-text)' }}><CalendarDays size={17}/> Agenda de vídeos</h2>
              <p className="text-xs mt-1" style={{ color: 'var(--color-text-secondary)' }}>{scheduledJobs.length} publicación{scheduledJobs.length === 1 ? '' : 'es'} con fecha asignada</p>
            </div>
            <div className="flex items-center gap-1">
              <button aria-label="Mes anterior" onClick={() => { const month = new Date(calendarMonth.getFullYear(), calendarMonth.getMonth() - 1, 1); setCalendarMonth(month); setCalendarDate(dateKey(month)); }} className="rounded-xl border p-2" style={{ borderColor: 'var(--color-border)', color: 'var(--color-text-secondary)' }}><ChevronLeft size={16}/></button>
              <span className="min-w-32 text-center text-xs font-medium capitalize" style={{ color: 'var(--color-text)' }}>{calendarMonth.toLocaleDateString(undefined, { month: 'long', year: 'numeric' })}</span>
              <button aria-label="Mes siguiente" onClick={() => { const month = new Date(calendarMonth.getFullYear(), calendarMonth.getMonth() + 1, 1); setCalendarMonth(month); setCalendarDate(dateKey(month)); }} className="rounded-xl border p-2" style={{ borderColor: 'var(--color-border)', color: 'var(--color-text-secondary)' }}><ChevronRight size={16}/></button>
            </div>
          </div>
          <div className="grid grid-cols-7 gap-1 mb-2">
            {['L', 'M', 'X', 'J', 'V', 'S', 'D'].map((day, index) => <span key={day + index} className="py-1 text-center text-[10px]" style={{ color: 'var(--color-text-tertiary)' }}>{day}</span>)}
          </div>
          <div className="grid grid-cols-7 gap-1">
            {calendarDays.map(day => {
              const key = dateKey(day);
              const count = scheduledJobs.filter(job => job.scheduled_at && dateKey(new Date(job.scheduled_at)) === key).length;
              const inMonth = day.getMonth() === calendarMonth.getMonth();
              return <button key={key} onClick={() => { setCalendarDate(key); if (!inMonth) setCalendarMonth(new Date(day.getFullYear(), day.getMonth(), 1)); }} className="min-h-12 sm:min-h-16 rounded-xl flex flex-col items-center justify-center gap-1 border" style={{ borderColor: calendarDate === key ? 'var(--color-accent)' : 'transparent', background: calendarDate === key ? 'var(--color-accent-subtle)' : inMonth ? 'var(--color-bg-secondary)' : 'transparent', color: inMonth ? 'var(--color-text)' : 'var(--color-text-tertiary)', opacity: inMonth ? 1 : 0.45 }}>
                <span className="text-xs">{day.getDate()}</span>
                {count > 0 && <span className="rounded-full px-1.5 py-0.5 text-[9px]" style={{ background: 'var(--color-accent)', color: '#fff' }}>{count}</span>}
              </button>;
            })}
          </div>
          <div className="mt-5 border-t pt-4" style={{ borderColor: 'var(--color-border)' }}>
            <div className="flex items-center justify-between gap-2 mb-3">
              <h3 className="text-xs font-semibold" style={{ color: 'var(--color-text)' }}>{new Date(calendarDate + 'T12:00:00').toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })}</h3>
              <button onClick={() => { const today = new Date(); setCalendarMonth(new Date(today.getFullYear(), today.getMonth(), 1)); setCalendarDate(dateKey(today)); }} className="text-[11px] underline" style={{ color: 'var(--color-accent)' }}>Hoy</button>
            </div>
            {!jobsForSelectedDate.length ? <p className="text-xs py-3" style={{ color: 'var(--color-text-tertiary)' }}>No hay vídeos programados para este día.</p> : <div className="space-y-2">
              {jobsForSelectedDate.map(job => {
                const project = data?.projects.find(item => item.id === job.project_id);
                const editing = editingScheduleId === job.id;
                return <div key={job.id} className="rounded-2xl border p-3" style={{ borderColor: 'var(--color-border)', background: 'var(--color-bg-secondary)' }}>
                  <div className="flex items-start gap-3">
                    <div className="shrink-0 rounded-xl p-2" style={{ background: 'var(--color-surface)', color: 'var(--color-accent)' }}><Clock size={16}/></div>
                    <div className="min-w-0 flex-1">
                      <p className="text-sm font-medium" style={{ color: 'var(--color-text)' }}>{project?.title ?? 'Vídeo'}</p>
                      <p className="text-xs mt-1" style={{ color: 'var(--color-text-secondary)' }}>{formatScheduledAt(job.scheduled_at || '')} · {job.platforms.join(' · ')}</p>
                      <p className="text-[10px] mt-1" style={{ color: 'var(--color-text-tertiary)' }}>{job.status === 'needs_connection' ? 'Pendiente: conectar y autorizar las redes' : job.status}</p>
                    </div>
                  </div>
                  {editing ? <div className="flex flex-wrap gap-2 mt-3">
                    <input aria-label="Nueva fecha y hora" type="datetime-local" min={localDateTimeValue(new Date(Date.now() + 60000).toISOString())} className={field + ' flex-1 min-w-44'} style={fieldStyle} value={editingScheduleValue} onChange={e => setEditingScheduleValue(e.target.value)}/>
                    <button disabled={busy || !editingScheduleValue} onClick={() => void reschedulePublish(job.id)} className="rounded-xl px-3 py-2 text-xs font-medium disabled:opacity-40" style={{ background: 'var(--color-accent)', color: '#fff' }}>Guardar</button>
                    <button onClick={() => setEditingScheduleId('')} className="rounded-xl border px-3 py-2 text-xs" style={{ borderColor: 'var(--color-border)', color: 'var(--color-text-secondary)' }}>Cerrar</button>
                  </div> : <div className="flex gap-2 mt-3">
                    <button onClick={() => { setEditingScheduleId(job.id); setEditingScheduleValue(localDateTimeValue(job.scheduled_at)); }} className="rounded-xl border px-3 py-2 text-xs" style={{ borderColor: 'var(--color-border)', color: 'var(--color-text-secondary)' }}>Cambiar fecha</button>
                    <button disabled={busy} onClick={() => void cancelScheduledPublish(job.id)} className="rounded-xl border px-3 py-2 text-xs disabled:opacity-40" style={{ borderColor: 'var(--color-border)', color: 'var(--color-error)' }}><span className="inline-flex items-center gap-1"><Trash2 size={12}/> Cancelar</span></button>
                  </div>}
                </div>;
              })}
            </div>}
          </div>
          <p className="text-[11px] mt-4" style={{ color: 'var(--color-text-tertiary)' }}>La agenda organiza y guarda las fechas en Ultron. El envío a YouTube, Instagram, TikTok o Facebook seguirá pendiente hasta integrar y autorizar la publicación oficial de cada plataforma.</p>
        </section>
        {!!data?.publishing.length && <section className={panel} style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}><h2 className="font-semibold text-sm mb-3" style={{ color: 'var(--color-text)' }}>Cola de publicación</h2>{data.publishing.map(job => <div key={job.id} className="py-3 border-t first:border-0" style={{ borderColor: 'var(--color-border)' }}><p className="text-sm" style={{ color: 'var(--color-text)' }}>{job.platforms.join(' · ')} — {job.status} · {Object.entries(job.accounts_per_platform ?? {}).map(([platform, count]) => platform + ': ' + count).join(' / ')}</p><p className="text-xs mt-1" style={{ color: 'var(--color-text-secondary)' }}>{job.detail}</p></div>)}</section>}
        <footer className="text-center text-[11px] pb-5" style={{ color: 'var(--color-text-tertiary)' }}>Ultron Studio · Tus proyectos permanecen en este dispositivo.</footer>
      </div>
    </div>
  );
}
