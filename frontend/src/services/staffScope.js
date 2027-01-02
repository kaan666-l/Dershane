const collator = new Intl.Collator('tr', { numeric: true });
const byName = (a, b) => collator.compare(a.name, b.name);

export const limitedRoles = ['öğretmen', 'rehberlik', 'öğrenci koçu'];

// Kayıtlı derslik ile aynı adı taşıyan sınıf etiketi tek seçenektir. Sunucu da ikisini aynı sınıf sayar.
export function classChoices({ rooms, students }, { class_branches: chosen }) {
  const names = new Set(rooms.map(room => room.name));
  const labels = new Set([...students.map(student => student.class_branch).filter(Boolean), ...chosen]);
  return [
    ...rooms.map(room => ({ key: room.id, room: room.id, name: room.name,
      count: students.filter(student => student.classroom_id === room.id || student.class_branch === room.name).length })),
    ...[...labels].filter(name => !names.has(name)).map(name => ({ key: 'label:' + name, name,
      count: students.filter(student => student.class_branch === name).length })),
  ].sort(byName);
}

export const chosenClasses = (choices, scope) => choices.filter(choice =>
  scope.classroom_ids.includes(choice.room) || scope.class_branches.includes(choice.name)).map(choice => choice.key);

export function scopePayload(choices, { everyone, classes, students }) {
  if (everyone) return { everyone: true };
  const picked = choices.filter(choice => classes.includes(choice.key));
  return {
    everyone: false, student_ids: students,
    classroom_ids: picked.filter(choice => choice.room).map(choice => choice.room),
    class_branches: picked.filter(choice => !choice.room).map(choice => choice.name),
  };
}
