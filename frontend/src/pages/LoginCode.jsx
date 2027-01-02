import Button from '../components/Button';
import Modal from '../components/Modal';
import { stamp } from '../services/schoolLanguage';

// E-posta alamayan kişi şifresini bu kodla belirler. Kod yalnız bu pencerede görünür, sonradan yeniden gösterilemez.
export default function LoginCode({ person, onClose }) {
  return <Modal title={'Giriş kodu · ' + person.name} onClose={onClose}>
    <p className="rounded-control border border-line py-4 text-center text-3xl font-semibold tracking-[0.3em] tabular-nums">{person.code}</p>
    <ol className="mt-4 list-decimal space-y-1 pl-5 text-sm leading-6">
      <li>Giriş sayfasında “Şifremi unuttum” düğmesine bassın.</li>
      <li>E-posta adresini yazsın: <strong className="wrap-anywhere">{person.email}</strong></li>
      <li>“Kurumdan giriş kodu aldım” seçeneğiyle bu kodu girsin ve yeni şifresini yazsın.</li>
    </ol>
    <p className="mt-4 text-sm text-ink-muted">{'Kod ' + stamp(person.expires_at) + ' saatine kadar geçerlidir ve bir kez kullanılır. Pencere kapanınca yeniden gösterilmez.'}</p>
    <div className="mt-6 flex justify-end"><Button variant="primary" onClick={onClose}>Kapat</Button></div>
  </Modal>;
}
