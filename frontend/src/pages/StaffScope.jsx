import { useEffect, useRef, useState } from 'react';
import Button from '../components/Button';
import Input from '../components/Input';
import Modal from '../components/Modal';
import Skeleton from '../components/Skeleton';
import api from '../services/api';
import { plainReason, reasonOf } from '../services/schoolLanguage';
import { chosenClasses, classChoices, scopePayload } from '../services/staffScope';
import { getAssignmentOptions } from '../services/studySessionService';

const list = 'grid max-h-52 gap-1 overflow-y-auto rounded-control border border-line p-2 sm:grid-cols-2';
const item = 'flex min-w-0 cursor-pointer items-center gap-3 rounded-control p-2';
const toggled = (values, value, on) => on ? [...values, value] : values.filter(other => other !== value);

// Öğretmen, rehberlik ve koç yalnız burada verilen, ders programından gelen ve yakın zamanda etüt yaptığı öğrencileri görür.
export default function StaffScope({ person, onSaved, onClose }) {
  const [data, setData] = useState(null);
  const [draft, setDraft] = useState(null);
  const [search, setSearch] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const problem = useRef(null);
  const teaches = person.roles.includes('öğretmen');

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    setError('');
    Promise.all([api.get(`/users/${person.id}/scope`, { signal }), getAssignmentOptions(signal)]).then(([{ data: scope }, options]) => {
      if (signal.aborted) return;
      const classes = classChoices(options, scope);
      setData({ classes, students: options.students, lessons: scope.lessons });
      setDraft({ everyone: scope.everyone, classes: chosenClasses(classes, scope), students: scope.student_ids });
    }).catch(() => { if (!signal.aborted) setError('Sorumluluk bilgisi alınamadı.'); });
    return () => controller.abort();
  }, [person.id, attempt]);

  useEffect(() => { if (error) problem.current.focus(); }, [error]);

  async function save(event) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await api.put(`/users/${person.id}/scope`, scopePayload(data.classes, draft), { timeout: 10000 });
      onSaved();
    } catch (err) {
      setError(err.response?.status === 422 ? plainReason(null, 422, 'Bir seferde en fazla 500 öğrenci seçin. Daha fazlası için sınıf seçin.')
        : reasonOf(err, 'Kayıt doğrulanamadı. Pencereyi kapatıp listeyi kontrol edin.'));
      setBusy(false);
    }
  }

  const wanted = search.trim().toLocaleLowerCase('tr');
  const name = student => `${student.first_name} ${student.last_name}`;
  const found = data?.students.filter(student => draft.students.includes(student.id) || !wanted
    || `${name(student)} ${student.class_branch || ''}`.toLocaleLowerCase('tr').includes(wanted));

  return <Modal wide title={person.name + ' · Sorumlu olduğu öğrenciler'} locked={busy} onClose={onClose}>
    {error && <p ref={problem} tabIndex={-1} role="alert" className="focus-ring mb-4 text-sm font-medium text-danger">{error}</p>}
    {!data ? error ? <Button onClick={() => setAttempt(value => value + 1)}>Tekrar dene</Button> : <Skeleton className="h-40" /> :
      <form onSubmit={save} className="space-y-5 text-sm">
        <p className="leading-6">Bu kişi yalnız burada seçtiğiniz öğrencileri görür. {teaches && (data.lessons.length
          ? `Ders programındaki sınıflarını da kendiliğinden görür: ${data.lessons.join(', ')}. `
          : 'Ders programına eklediğiniz sınıfları da kendiliğinden görür, şu an programında sınıf yok. ')}
          {!person.roles.includes('rehberlik') && 'Etüt veya görüşme yaptığı öğrenciler 30 gün listesinde kalır.'}</p>
        <fieldset disabled={busy} className="min-w-0 space-y-5">
          <label className={item + ' border border-line'}>
            <input type="checkbox" className="focus-ring size-4 accent-accent" checked={draft.everyone}
              onChange={event => setDraft({ ...draft, everyone: event.target.checked })} />
            <span><strong className="block">Bütün kurum</strong>Kurumdaki bütün öğrencileri görür. Yalnız gerçekten gerekiyorsa seçin.</span>
          </label>
          {!draft.everyone && <>
            <section className="space-y-2" aria-labelledby="scope-classes">
              <h3 id="scope-classes" className="font-semibold">Sınıflar</h3>
              {!data.classes.length ? <p>Kayıtlı sınıf yok.</p> : <div className={list}>{data.classes.map(choice =>
                <label key={choice.key} className={item}>
                  <input type="checkbox" className="focus-ring size-4 shrink-0 accent-accent" checked={draft.classes.includes(choice.key)}
                    onChange={event => setDraft({ ...draft, classes: toggled(draft.classes, choice.key, event.target.checked) })} />
                  <span className="min-w-0 wrap-anywhere">{choice.name} <span className="tabular-nums text-ink-muted">· {choice.count} öğrenci</span></span>
                </label>)}</div>}
            </section>
            <section className="space-y-2" aria-labelledby="scope-students">
              <h3 id="scope-students" className="font-semibold">Tek tek öğrenciler <span className="font-normal tabular-nums text-ink-muted">· {draft.students.length} seçili</span></h3>
              <Input label="Öğrenci ara" help="Ad veya sınıf yazın. Seçtikleriniz listede kalır." value={search}
                onChange={event => setSearch(event.target.value)}
                onKeyDown={event => { if (event.key === 'Enter') event.preventDefault(); }} />
              {!found.length ? <p>{data.students.length ? 'Aramaya uyan öğrenci yok.' : 'Kurumda aktif öğrenci yok.'}</p> :
                <div className={list}>{found.map(student => <label key={student.id} className={item}>
                  <input type="checkbox" className="focus-ring size-4 shrink-0 accent-accent" checked={draft.students.includes(student.id)}
                    onChange={event => setDraft({ ...draft, students: toggled(draft.students, student.id, event.target.checked) })} />
                  <span className="min-w-0 wrap-anywhere">{name(student)} {student.class_branch && <span className="text-ink-muted">· {student.class_branch}</span>}</span>
                </label>)}</div>}
            </section>
          </>}
        </fieldset>
        <div className="flex flex-wrap justify-end gap-2">
          <Button aria-disabled={busy} onClick={() => { if (!busy) onClose(); }}>Vazgeç</Button>
          <Button type="submit" variant="primary" aria-disabled={busy}>{busy ? 'Kaydediliyor…' : 'Kaydet'}</Button>
        </div>
      </form>}
  </Modal>;
}
