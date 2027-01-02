import api from '../services/api';
import { netOf, splitTopic } from '../services/examAnalysis';

export const panel = 'rounded-control border border-line bg-surface p-4 sm:p-5';
export const number = value => value.toLocaleString('tr-TR', { maximumFractionDigits: 2 });

export async function downloadTemplate(path, name, extension) {
  const { data } = await api.get(path, { params: { extension }, responseType: 'blob' });
  const link = document.createElement('a');
  link.href = URL.createObjectURL(data);
  link.download = name + '.' + extension;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

export function TopicTable({ topics, divisor }) {
  return <div className="max-h-96 overflow-auto rounded-control border border-line" tabIndex={0} role="region" aria-label="Konu sonuçları">
    <table className="w-full text-left text-sm">
      <thead className="sticky top-0 bg-surface text-ink-muted"><tr className="border-b border-line">
        <th scope="col" className="px-3 py-2 font-medium">Ders ve konu</th>
        {['D', 'Y', 'B', 'Net'].map(name => <th key={name} scope="col" className="px-2 py-2 text-right font-medium">
          <abbr className="no-underline" title={{ D: 'Doğru', Y: 'Yanlış', B: 'Boş', Net: 'Net' }[name]}>{name}</abbr></th>)}
      </tr></thead>
      <tbody className="divide-y divide-line">{topics.map(topic => {
        const { lesson, name } = splitTopic(topic.topic);
        return <tr key={topic.topic}>
          <th scope="row" className="wrap-anywhere px-3 py-2 font-normal"><span className="block text-xs text-ink-muted">{lesson}</span>{name}</th>
          {[topic.correct, topic.wrong, topic.blank, number(netOf(topic, divisor))].map((value, index) =>
            <td key={index} className="px-2 py-2 text-right tabular-nums">{value}</td>)}
        </tr>;
      })}</tbody>
    </table>
  </div>;
}
