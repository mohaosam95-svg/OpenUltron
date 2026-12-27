import { useState } from 'react';
import { Download, ExternalLink, Loader2, Music2, Search } from 'lucide-react';
import { apiFetch } from '../lib/api';

type AudioResult = {
  id: string;
  title: string;
  artist: string;
  preview_url: string;
  source_url: string;
  source_page: string;
  license: string;
  license_url: string;
  attribution: string;
  attribution_required: boolean;
  filename: string;
  size_bytes: number;
  mime: string;
};

type Props = {
  projectId: string;
  audioPolicy: string;
  onImported: () => void;
};

const panel = 'rounded-[26px] border p-5 sm:p-6';
const field = 'w-full rounded-2xl border px-4 py-3 text-sm outline-none';
const fieldStyle = {
  background: 'var(--color-bg-secondary)',
  borderColor: 'var(--color-border)',
  color: 'var(--color-text)',
};

export function AudioLibraryPanel({ projectId, audioPolicy, onImported }: Props) {
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<AudioResult[]>([]);
  const [loading, setLoading] = useState(false);
  const [suggesting, setSuggesting] = useState(false);
  const [importing, setImporting] = useState('');
  const [error, setError] = useState('');
  const [searched, setSearched] = useState(false);

  const search = async (value = query) => {
    if (value.trim().length < 2) {
      setError('Escribe al menos dos caracteres para buscar.');
      return;
    }
    setLoading(true);
    setError('');
    setSearched(true);
    try {
      const response = await apiFetch('/v1/studio/audio/search?q=' + encodeURIComponent(value.trim()));
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail || 'No se pudo buscar audio.');
      setResults(body.results ?? []);
      if (!(body.results ?? []).length) setError('No se encontraron audios. Prueba con otros términos.');
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setResults([]);
    } finally {
      setLoading(false);
    }
  };

  const suggest = async () => {
    if (!projectId) {
      setError('Selecciona un proyecto para recibir una sugerencia contextual.');
      return;
    }
    setSuggesting(true);
    setError('');
    try {
      const response = await apiFetch('/v1/studio/projects/' + encodeURIComponent(projectId) + '/audio/suggest', { method: 'POST' });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail || 'No se pudo sugerir audio.');
      setQuery(body.query);
      await search(body.query);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSuggesting(false);
    }
  };

  const importAudio = async (item: AudioResult) => {
    if (!projectId) return;
    setImporting(item.id);
    setError('');
    try {
      const response = await apiFetch('/v1/studio/audio/import', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          project_id: projectId,
          url: item.source_url,
          title: item.filename || item.title,
          artist: item.artist,
          attribution: item.attribution,
          attribution_required: item.attribution_required,
          license: item.license,
          license_url: item.license_url,
          source_page: item.source_page,
        }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail || 'No se pudo importar el audio.');
      onImported();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setImporting('');
    }
  };

  return (
    <section className={panel} style={{ background: 'var(--color-surface)', borderColor: 'var(--color-border)' }}>
      <div className="flex items-start gap-3 mb-4">
        <div className="w-10 h-10 rounded-2xl flex items-center justify-center shrink-0" style={{ background: 'var(--color-accent-subtle)', color: 'var(--color-accent)' }}><Music2 size={19}/></div>
        <div className="min-w-0 flex-1">
          <h2 className="font-semibold text-sm" style={{ color: 'var(--color-text)' }}>Biblioteca de audio independiente</h2>
          <p className="text-xs mt-1" style={{ color: 'var(--color-text-secondary)' }}>Busca y escucha audios independientemente. Para guardarlos en tu biblioteca de proyectos, selecciona primero el vídeo al que quieres añadirlos. Fuente: Wikimedia Commons.</p>
        </div>
      </div>

      {audioPolicy === 'nasheed_only' && <p className="rounded-xl px-3 py-2 mb-3 text-xs" style={{ background: 'var(--color-accent-subtle)', color: 'var(--color-text-secondary)' }}>Esta categoría prioriza nasheeds autorizados, recitación y sonidos ambientales. Comprueba el contenido antes de añadirlo.</p>}
      {audioPolicy === 'no_music' && <p className="rounded-xl px-3 py-2 mb-3 text-xs" style={{ background: 'var(--color-accent-subtle)', color: 'var(--color-text-secondary)' }}>Esta categoría está configurada para excluir música; busca únicamente voz, recitación o ambiente.</p>}

      <form className="flex flex-col sm:flex-row gap-2" onSubmit={event => { event.preventDefault(); void search(); }}>
        <input className={field} style={fieldStyle} value={query} onChange={event => setQuery(event.target.value)} placeholder="Buscar nasheed, recitación, naturaleza, ambiente…" aria-label="Buscar audio"/>
        <button type="submit" disabled={loading || query.trim().length < 2} className="rounded-2xl px-4 py-3 text-sm font-medium disabled:opacity-40 flex items-center justify-center gap-2" style={{ background: 'var(--color-accent)', color: '#fff' }}>
          {loading ? <Loader2 size={16} className="animate-spin"/> : <Search size={16}/>} Buscar audio
        </button>
        <button type="button" disabled={!projectId || suggesting} onClick={() => void suggest()} className="rounded-2xl px-4 py-3 text-sm font-medium border disabled:opacity-40 flex items-center justify-center gap-2" style={{ borderColor: 'var(--color-border)', color: 'var(--color-text)' }}>
          {suggesting ? <Loader2 size={16} className="animate-spin"/> : <Music2 size={16}/>} Sugerir para este vídeo
        </button>
      </form>

      <div className="flex flex-wrap gap-2 mt-3">
        {['nasheed', 'Quran recitation', 'nature ambience', 'cinematic sound'].map(term => <button key={term} type="button" onClick={() => { setQuery(term); void search(term); }} className="rounded-full border px-3 py-1.5 text-[11px]" style={{ borderColor: 'var(--color-border)', color: 'var(--color-text-secondary)' }}>{term}</button>)}
      </div>
      {!projectId && <p className="text-xs mt-3" style={{ color: 'var(--color-text-secondary)' }}>Puedes buscar y escuchar ahora. Para guardar una pista, abre o crea un vídeo y vuelve a seleccionarla aquí.</p>}

      {error && <p role="status" className="text-xs mt-3" style={{ color: 'var(--color-error)' }}>{error}</p>}
      {searched && !loading && !results.length && !error && <p className="text-xs mt-4" style={{ color: 'var(--color-text-secondary)' }}>No hay resultados para esta búsqueda.</p>}

      <div className="space-y-3 mt-4">
        {results.map(item => (
          <article key={item.id} className="rounded-2xl border p-3 sm:p-4 space-y-3" style={{ borderColor: 'var(--color-border)', background: 'var(--color-bg-secondary)' }}>
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <p className="text-sm font-medium break-words" style={{ color: 'var(--color-text)' }}>{item.title}</p>
                <p className="text-xs mt-1" style={{ color: 'var(--color-text-secondary)' }}>{item.artist}</p>
                <p className="text-[11px] mt-1" style={{ color: 'var(--color-text-tertiary)' }}>Licencia: {item.license}</p>
                {item.attribution_required && <p className="text-[11px] mt-1" style={{ color: 'var(--color-text-secondary)' }}>Este audio exige atribución: {item.attribution || item.artist}</p>}
              </div>
              {item.license_url && <a href={item.license_url} target="_blank" rel="noreferrer" className="shrink-0 text-xs underline inline-flex items-center gap-1" style={{ color: 'var(--color-text-secondary)' }}>Licencia <ExternalLink size={11}/></a>}
            </div>
            <audio controls preload="none" src={item.preview_url} className="w-full"/>
            <div className="flex flex-wrap items-center justify-between gap-2">
              {item.source_page && <a href={item.source_page} target="_blank" rel="noreferrer" className="text-xs underline inline-flex items-center gap-1" style={{ color: 'var(--color-text-secondary)' }}>Ver atribución original <ExternalLink size={11}/></a>}
              <button type="button" disabled={!projectId || importing === item.id} onClick={() => void importAudio(item)} className="rounded-xl px-3 py-2 text-xs font-medium disabled:opacity-40 inline-flex items-center gap-2" style={{ background: 'var(--color-text)', color: 'var(--color-bg)' }}>
                {importing === item.id ? <Loader2 size={14} className="animate-spin"/> : <Download size={14}/>}
                {importing === item.id ? 'Guardando…' : projectId ? 'Guardar en proyecto' : 'Selecciona un proyecto'}
              </button>
            </div>
          </article>
        ))}
      </div>
      <p className="text-[11px] mt-4" style={{ color: 'var(--color-text-tertiary)' }}>Los resultados muestran su licencia y autor cuando Commons los proporciona. Revisa siempre las condiciones de reutilización y atribución antes de publicar.</p>
    </section>
  );
}
