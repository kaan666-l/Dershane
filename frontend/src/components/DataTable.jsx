import { useRef, useState } from 'react';
import { ArrowDown, ArrowUp, ArrowUpDown, Search, SearchX, Users } from 'lucide-react';
import Button from './Button';
import EmptyState from './EmptyState';
import Input from './Input';
import Skeleton from './Skeleton';

const size = 20;
const collator = new Intl.Collator('tr', { numeric: true });
const compare = (a, b) => typeof a === 'number' && typeof b === 'number' ? a - b : collator.compare(a, b);

// Türkçe İ/i ve I/ı eşleşir. İkinci karşılaştırma, büyük harfle yazılan e-postaları da bulur.
function matches(text, query) {
  return query.trim().split(/\s+/).every(word =>
    text.toLocaleLowerCase('tr').includes(word.toLocaleLowerCase('tr')) ||
    text.toLowerCase().includes(word.toLowerCase()));
}

/*
 * columns: { key, label, value(row), render?(row), className? }. İlk sütun satır başlığıdır, value vermeyen sütun işlem sütunudur.
 * sortBy: ilk açılışta sıralanan sütun, verilmezse ilk sütun.
 * filters: { key, label, value(row) → metin veya dizi, options? }. options yoksa seçenekler kayıtlardan çıkar.
 */
export default function DataTable({ label, rows, columns, filters = [], searchText, searchLabel, searchHelp, emptyText, loading, sortBy = columns[0].key }) {
  const [query, setQuery] = useState('');
  const [chosen, setChosen] = useState({});
  const [sort, setSort] = useState({ key: sortBy, descending: false });
  const [page, setPage] = useState(1);
  const results = useRef(null);

  // Kayıtlardan kalkan bir seçenek görünmeden süzmeye devam etmez.
  const active = filters.map(filter => {
    const options = filter.options || [...new Set(rows.flatMap(filter.value))].sort(compare);
    return { ...filter, options, selected: options.includes(chosen[filter.key]) ? chosen[filter.key] : '' };
  });
  const filtering = Boolean(query.trim()) || active.some(filter => filter.selected);
  const found = rows.filter(row => matches(searchText(row), query) &&
    active.every(({ selected, value }) => !selected || [value(row)].flat().includes(selected)));

  const { value } = columns.find(column => column.key === sort.key);
  const sorted = [...found].sort((a, b) => {
    const [x, y] = [value(a), value(b)];
    if (x == null || y == null) return (x == null) - (y == null);
    return sort.descending ? compare(y, x) : compare(x, y);
  });

  const pages = Math.max(1, Math.ceil(sorted.length / size));
  const current = Math.min(page, pages);
  const visible = sorted.slice((current - 1) * size, current * size);

  // Basılan düğme kapanabilir veya kalkabilir. Odak sonuçların başına geçer.
  function turn(next) {
    setPage(next);
    results.current.focus();
  }

  function clear() {
    setQuery('');
    setChosen({});
    turn(1);
  }

  return <section aria-label={label} aria-busy={Boolean(loading)} className="space-y-4 text-ink">
    <div className="flex flex-wrap items-start gap-3">
      <Input type="search" label={searchLabel} help={searchHelp} icon={Search} className="w-full sm:w-72 sm:flex-1" autoComplete="off"
        value={query} onChange={e => { setQuery(e.target.value); setPage(1); }} />
      {active.map(filter => <Input key={filter.key} label={filter.label} className="min-w-32 flex-1 sm:w-48 sm:flex-none" value={filter.selected}
        onChange={e => { setChosen({ ...chosen, [filter.key]: e.target.value }); setPage(1); }}>
        <option value="">Tümü</option>
        {filter.options.map(option => <option key={option} value={option}>{option}</option>)}
      </Input>)}
    </div>
    <div ref={results} tabIndex={-1} className="focus-ring space-y-3 rounded-panel">
      <div className="flex min-h-9 flex-wrap items-center justify-between gap-2">
        <p role="status" className="text-sm tabular-nums text-ink-muted">{loading ? 'Kayıtlar yükleniyor…'
          : filtering ? `${rows.length} kayıttan ${found.length} sonuç` : `${rows.length} kayıt`}
          {pages > 1 && <span className="hidden print:inline"> · Bu çıktıda {(current - 1) * size + 1}–{(current - 1) * size + visible.length} arası yer alır</span>}</p>
        {filtering && <Button variant="quiet" onClick={clear}>Filtreleri temizle</Button>}
      </div>
      {loading ? <div className="divide-y divide-line rounded-panel border border-line bg-surface">
        {[1, 2, 3, 4, 5].map(n => <div key={n} className="flex justify-between gap-6 p-4">
          <Skeleton className="h-5 w-2/5" /><Skeleton className="h-5 w-24" />
        </div>)}
      </div> : !rows.length ? <EmptyState icon={Users} title="Henüz kayıt yok">{emptyText}</EmptyState>
        : !found.length ? <EmptyState icon={SearchX} title="Sonuç bulunamadı">
          Aramayı veya filtreleri değiştirin ya da temizleyin.
        </EmptyState>
        // Dar ekranda satırlar kart düzenine geçer. Açık roller tablo anlamını ve aria-sort bilgisini korur.
        : <div className="relative rounded-panel border border-line bg-surface">
          <table role="table" aria-label={label} className="w-full text-left text-sm max-md:block">
            <thead role="rowgroup" className="max-md:block max-md:print:hidden">
              <tr role="row" className="border-b border-line text-ink-muted max-md:flex max-md:flex-wrap max-md:items-center max-md:gap-x-4 max-md:px-4 max-md:py-2">
                {columns.map(column => {
                  const sorting = column.key === sort.key;
                  const Icon = !sorting ? ArrowUpDown : sort.descending ? ArrowDown : ArrowUp;
                  return <th key={column.key} role="columnheader" scope="col"
                    aria-sort={!sorting ? undefined : sort.descending ? 'descending' : 'ascending'}
                    className={'whitespace-nowrap font-medium md:px-4 md:py-2 ' + (column.value ? '' : 'max-md:sr-only md:text-right print:hidden')}>
                    {column.value ? <button type="button" title="Sıralamayı değiştir"
                      className={'print-keep focus-ring inline-flex min-h-9 items-center gap-1.5 rounded-control hover:text-ink ' + (sorting ? 'font-semibold text-ink' : '')}
                      onClick={() => { setSort({ key: column.key, descending: sorting && !sort.descending }); setPage(1); }}>
                      {column.label}<Icon size={14} aria-hidden="true" className="shrink-0" />
                    </button> : column.label}
                  </th>;
                })}
              </tr>
            </thead>
            <tbody role="rowgroup" className="divide-y divide-line max-md:block">
              {visible.map(row => <tr key={row.id} role="row" className="max-md:block max-md:space-y-2 max-md:p-4">
                {columns.map((column, index) => {
                  const content = column.render ? column.render(row) : column.value(row) ?? '—';
                  if (!index) return <th key={column.key} role="rowheader" scope="row"
                    className="wrap-anywhere font-semibold max-md:block max-md:text-base md:px-4 md:py-3">{content}</th>;
                  return <td key={column.key} role="cell"
                    className={'max-md:flex max-md:items-center max-md:justify-between max-md:gap-4 md:px-4 md:py-3 ' + (column.value ? '' : 'print:hidden ') + (column.className || '')}>
                    {column.value && <span aria-hidden="true" className="shrink-0 text-ink-muted md:hidden">{column.label}</span>}
                    <div className={'min-w-0 wrap-anywhere ' + (column.value ? 'max-md:text-right' : 'flex justify-end gap-2 max-md:w-full')}>{content}</div>
                  </td>;
                })}
              </tr>)}
            </tbody>
          </table>
        </div>}
    </div>
    {!loading && pages > 1 && <nav aria-label={label + ' sayfaları'} className="flex items-center justify-between gap-2 text-sm">
      <Button disabled={current === 1} onClick={() => turn(current - 1)}>Önceki</Button>
      <span className="tabular-nums text-ink-muted">Sayfa {current} / {pages}</span>
      <Button disabled={current === pages} onClick={() => turn(current + 1)}>Sonraki</Button>
    </nav>}
  </section>;
}
