import { useEffect, useId, useRef, useState } from 'react';
import { Search } from 'lucide-react';
import Modal from './Modal';
import { findResults, isComposing, searchKey } from '../services/navigation';

const firstId = (groups, query) => findResults(groups, query)[0]?.items[0].id;

/*
 * groups: { title, always?, items: { id, label, hint?, words?, run } }. Yalnız kullanıcının açabildiği kayıtlar verilir.
 * Arama yazılmadan sayfalar ve işlemler görünür, kişi ve sınıflar yazınca listelenir.
 */
export default function CommandPalette({ groups, notice, onClose }) {
  const id = useId();
  const input = useRef(null);
  const list = useRef(null);
  const [query, setQuery] = useState('');
  const [full, setFull] = useState([]);
  const [activeId, setActiveId] = useState(() => firstId(groups, ''));
  const found = findResults(groups, query, full);
  const options = found.flatMap(group => group.items);
  const current = options.findIndex(item => item.id === activeId);

  // Pencere açılırken tarayıcı ilk düğmeye odaklanır, arama alanı sonra seçilir.
  useEffect(() => { input.current.focus(); }, []);
  useEffect(() => { list.current?.querySelector('[aria-selected=true]')?.scrollIntoView({ block: 'nearest' }); }, [current, query]);

  function open(item) {
    if (item.next) {
      setFull([...full, item.group]);
      setActiveId(item.next);
      return;
    }
    onClose();
    item.run();
  }

  function handleKey(event) {
    // Harf birleştirmeyi iptal eden Esc pencereyi kapatmaz.
    if (isComposing(event.nativeEvent)) return event.stopPropagation();
    const action = searchKey(event.nativeEvent, options, activeId);
    if (!action) return;
    event.preventDefault();
    if (action.move) setActiveId(action.move);
    else if (action.open) open(action.open);
  }

  return <Modal title="Ara ve aç" onClose={onClose}>
    <div className="relative">
      <Search size={16} aria-hidden="true" className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink-muted" />
      <input ref={input} type="text" role="combobox" aria-expanded={options.length > 0} aria-controls={id} aria-autocomplete="list"
        aria-activedescendant={current < 0 ? undefined : id + activeId} aria-label="Öğrenci, öğretmen, sınıf veya sayfa ara" autoComplete="off"
        placeholder="Kişi, sınıf veya sayfa adı yazın" value={query} onKeyDown={handleKey}
        onChange={e => { setQuery(e.target.value); setFull([]); setActiveId(firstId(groups, e.target.value)); }}
        className="focus-ring block min-h-10 w-full rounded-control border border-line-strong bg-surface py-2 pl-9 pr-3 text-base text-ink placeholder:text-ink-muted sm:text-sm" />
    </div>
    <p role="status" className="sr-only">{found.reduce((sum, group) => sum + group.total, 0)} sonuç</p>
    {notice && <p className="mt-3 text-sm text-ink-muted">{notice}</p>}
    <div ref={list} id={id} role="listbox" aria-label="Sonuçlar" className="mt-3 max-h-[50dvh] overflow-y-auto">
      {!options.length && <p className="py-6 text-center text-sm text-ink-muted">Eşleşen kayıt bulunamadı.</p>}
      {found.map(group => <div key={group.title} role="group" aria-label={group.title} className="mb-2">
        <p aria-hidden="true" className="px-2 py-1 text-xs font-medium text-ink-muted">{group.title}</p>
        {group.items.map(item => {
          const selected = item.id === activeId;
          // Fareyle basınca odak arama alanında kalır, ok tuşları çalışmaya devam eder.
          return <div key={item.id} id={id + item.id} role="option" aria-selected={selected} onMouseDown={e => e.preventDefault()} onClick={() => open(item)}
            onMouseMove={() => { if (!selected) setActiveId(item.id); }}
            className={'flex cursor-pointer items-center justify-between gap-3 rounded-control px-2 py-2 text-sm ' + (selected ? 'bg-accent-soft text-accent-text' : '')}>
            <span className="min-w-0 wrap-anywhere font-medium">{item.label}</span>
            {item.hint && <span className="max-w-[40%] shrink-0 truncate text-xs text-ink-muted">{item.hint}</span>}
          </div>;
        })}
      </div>)}
    </div>
    <p className="mt-3 hidden text-xs text-ink-muted sm:block">Ok tuşlarıyla gezin, Enter ile açın, Esc ile kapatın.</p>
  </Modal>;
}
