import { Component, Suspense } from 'react';
import { RefreshCw, TriangleAlert } from 'lucide-react';
import Button from './Button';
import EmptyState from './EmptyState';
import Skeleton from './Skeleton';

// İsteğe bağlı yüklenen sayfayı bekler, gelmezse hatayı yalnız kendi alanında gösterir. Menü çalışmaya devam eder.
// React.lazy başarısız yüklemeyi hatırlar, bu yüzden tek gerçek kurtarma yolu sayfayı yenilemektir.
// section: sayfanın içindeki bölüm. onBack: menüsü olmayan tam ekran sayfa.
export default class PageBoundary extends Component {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    const { children, section, dark, onBack } = this.props;
    const frame = content => onBack
      ? <main className={'grid min-h-dvh place-items-center bg-canvas px-4 py-8 text-ink ' + (dark ? 'scheme-dark' : '')}>
        <div className="w-full max-w-md">{content}</div>
      </main>
      : content;

    if (this.state.failed) return frame(<EmptyState role="alert" icon={TriangleAlert} title="Bu bölüm açılamadı"
      action={<div className="flex flex-wrap justify-center gap-2">
        <Button variant="primary" icon={RefreshCw} onClick={() => window.location.reload()}>Sayfayı yenile</Button>
        {onBack && <Button onClick={onBack}>Giriş ekranına dön</Button>}
      </div>}>
      Bağlantınız kesilmiş veya uygulama güncellenmiş olabilir. Bağlantınızı kontrol edip sayfayı yenileyin.
      Yenileyince kaydetmediğiniz bilgiler silinir.
    </EmptyState>);

    return <Suspense fallback={frame(<div className="space-y-4">
      <p role="status" className="sr-only">Sayfa yükleniyor…</p>
      {!section && <Skeleton className="h-8 w-56 max-w-full" />}
      <Skeleton className={section ? 'h-16' : 'h-80'} />
    </div>)}>{children}</Suspense>;
  }
}
