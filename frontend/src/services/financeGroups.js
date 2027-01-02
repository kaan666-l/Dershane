// Sözleşmeleri öğrenciye göre toplar. Tutarlar kuruş olarak toplanır, ondalık yuvarlama hatası birikmez.
export const cents = amount => Math.round(Number(amount) * 100);
const total = items => items.reduce((sum, item) => sum + cents(item.amount), 0) / 100;
const byDate = (a, b) => a.due_date.localeCompare(b.due_date) || a.installment_number - b.installment_number;

export function groupByStudent(contracts, students, today) {
  const groups = new Map();
  for (const contract of contracts) {
    const id = contract.student_id;
    if (!groups.has(id)) {
      const student = students.find(row => row.id === id);
      groups.set(id, { id, name: student?.name || '', grade: student?.grade || '', contracts: [], overdue: [], soon: [], later: [], paid: [] });
    }
    const group = groups.get(id);
    group.contracts.push(contract);
    for (const item of contract.installments) {
      const key = item.status === 'PAID' ? 'paid' : item.status === 'OVERDUE' || item.due_date < today ? 'overdue' : item.due_soon ? 'soon' : 'later';
      group[key].push(item);
    }
  }
  return [...groups.values()].map(group => {
    for (const key of ['overdue', 'soon', 'later', 'paid']) group[key].sort(byDate);
    const open = [...group.overdue, ...group.soon, ...group.later];
    return { ...group, remaining: total(open), overdueTotal: total(group.overdue), next: open[0] || null };
  }).sort((a, b) => b.overdue.length - a.overdue.length || b.soon.length - a.soon.length || a.name.localeCompare(b.name, 'tr'));
}

export function searchGroups(groups, query) {
  const words = query.toLocaleLowerCase('tr').trim().split(/\s+/);
  return groups.filter(group => {
    const text = `${group.name} ${group.grade}`.toLocaleLowerCase('tr');
    return words.every(word => text.includes(word));
  });
}
