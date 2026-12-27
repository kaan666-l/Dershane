// Ölçüyü yerleşim belirler. Yükleme bilgisini ekran okuyucuya sayfanın durum metni verir.
export default function Skeleton({ className }) {
  return <span aria-hidden="true" className={'block animate-pulse rounded-control bg-line motion-reduce:animate-none ' + className} />;
}
