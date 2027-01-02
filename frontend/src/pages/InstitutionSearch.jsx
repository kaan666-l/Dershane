import { useEffect, useState } from 'react';
import { API_BASE } from '../services/api';

export default function InstitutionSearch({ code, onChange, dark }) {
  const [query, setQuery] = useState('');
  const [results, setResults] = useState(null);
  const [index, setIndex] = useState(-1);
  const [manual, setManual] = useState(false);
  const [open, setOpen] = useState(false);
  const [error, setError] = useState(false);
  const active = open && !manual && !code && query.trim().length > 0;

  useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const res = await fetch(API_BASE + '/auth/institutions?q=' + encodeURIComponent(query.trim()), { signal: controller.signal });
        if (!res.ok) throw new Error();
        const data = await res.json();
        if (!controller.signal.aborted) setResults(data);
      } catch {
        if (!controller.signal.aborted) setError(true);
      }
    }, 200);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [active, query]);

  function edit(value) {
    setError(false);
    setResults(null);
    setIndex(-1);
    setQuery(value);
    setOpen(true);
    onChange('');
  }

  function pick(item) {
    setQuery(item.name);
    onChange(item.code);
    setOpen(false);
  }

  function keyDown(e) {
    if (e.key === 'Escape') setOpen(false);
    if (!active) return;
    if (e.key === 'Enter') {
      e.preventDefault();
      if (index >= 0) pick(results[index]);
    }
    if (results?.length && ['ArrowDown', 'ArrowUp'].includes(e.key)) {
      e.preventDefault();
      const next = e.key === 'ArrowDown' ? (index + 1) % results.length : index <= 0 ? results.length - 1 : index - 1;
      setIndex(next);
      document.getElementById('org-' + next)?.scrollIntoView?.({ block: 'nearest' });
    }
  }

  const input = 'mt-1 w-full rounded-xl border border-slate-500/40 bg-transparent pl-4 pr-20 py-2.5';
  return <div className="relative text-sm">
    <div className="flex items-center justify-between gap-2">
      <label htmlFor="institution">{manual ? 'Kurum kodu' : 'Kurum adı'} (isteğe bağlı)</label>
      <button type="button" className={'font-medium ' + (dark ? 'text-indigo-300' : 'text-indigo-700')} onClick={() => { edit(''); setManual(!manual); }}>
        {manual ? 'İsimle ara' : 'Kurum kodunu yaz'}
      </button>
    </div>
    {manual ? <input id="institution" className={input} value={code} onChange={e => onChange(e.target.value)} /> :
      <div className="relative">
        <input autoComplete="off" id="institution" role="combobox" aria-autocomplete="list" aria-controls="institutions"
          aria-expanded={active} aria-activedescendant={active && index >= 0 ? 'org-' + index : undefined}
          value={query} maxLength={100} className={input} placeholder="Dershane adı yazın"
          onFocus={() => setOpen(true)} onBlur={() => setOpen(false)} onKeyDown={keyDown} onChange={e => edit(e.target.value)}
          pattern={query.trim() && !code ? '(?!)' : undefined} title="Listeden kurum seçin veya alanı temizleyin." />
        {query && <button type="button" onClick={() => edit('')} className="absolute right-3 top-4 text-xs font-medium">Temizle</button>}
        {active && <ul id="institutions" role="listbox" className={'absolute z-10 mt-1 max-h-52 w-full overflow-y-auto rounded-xl border border-slate-500/30 p-1 shadow-xl ' + (dark ? 'bg-slate-900' : 'bg-white')}>
          {error ? <li className="p-3">Arama yapılamadı. Bekleyin veya kodla girin.</li> :
            !results ? <li className="p-3">Aranıyor…</li> : !results.length ? <li className="p-3">Kurum bulunamadı.</li> :
              results.map((item, i) => <li key={item.code} id={'org-' + i} role="option" aria-selected={index === i}
                className="cursor-pointer rounded-lg p-3 hover:bg-indigo-500/10 aria-selected:bg-indigo-500/20"
                onMouseDown={e => e.preventDefault()} onClick={() => pick(item)}>{item.name} · {item.code}</li>)}
        </ul>}
        {code && <small className={'block pt-1 ' + (dark ? 'text-emerald-300' : 'text-emerald-700')}>Seçili kurum · {code}</small>}
        {!code && query.trim() && !active && <small>Listeden kurum seçin veya alanı temizleyin.</small>}
      </div>}
  </div>;
}
