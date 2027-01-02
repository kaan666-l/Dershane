import Input from '../components/Input';
import { weekdays } from '../services/calendarLayout';

export const lessonMessages = {
  subject: 'Dersin adını yazın.',
  start_time: 'Başlangıç saatini kontrol edin.',
  end_time: 'Ders bitişi başlangıçtan sonra olmalı.',
};

// İlk eksik alanın adı. Alanlar tamamsa boş döner.
export const missingField = values => !values.subject.trim() ? 'subject' : !values.start_time ? 'start_time' : values.start_time >= values.end_time ? 'end_time' : '';

// Sabit programa ve taslağa ders eklerken kullanılan ortak alanlar.
export default function LessonFields({ rooms, teachers, value = {}, invalid }) {
  const error = name => invalid === name && lessonMessages[name];
  return <>
    <Input label="Ders" name="subject" maxLength={200} required defaultValue={value.subject} error={error('subject')} />
    <Input label="Sınıf" name="classroom_id" required defaultValue={value.classroom_id}>
      {value.classroom_id && !rooms.some(room => room.id === value.classroom_id) && <option value={value.classroom_id}>{value.classroom}</option>}
      {rooms.map(room => <option key={room.id} value={room.id}>{room.name}</option>)}
    </Input>
    <Input label="Öğretmen" name="teacher_id" required defaultValue={value.teacher_id}>
      {value.teacher_id && !teachers.some(teacher => teacher.id === value.teacher_id) && <option value={value.teacher_id}>{value.teacher}</option>}
      {teachers.map(teacher => <option key={teacher.id} value={teacher.id}>{teacher.first_name} {teacher.last_name}</option>)}
    </Input>
    <Input label="Gün" name="day_of_week" defaultValue={value.day_of_week}>
      {weekdays.map((label, index) => <option key={label} value={index}>{label}</option>)}
    </Input>
    <Input label="Başlangıç" name="start_time" type="time" required defaultValue={value.start_time?.slice(0, 5)} error={error('start_time')} />
    <Input label="Bitiş" name="end_time" type="time" required defaultValue={value.end_time?.slice(0, 5)} error={error('end_time')} />
  </>;
}
