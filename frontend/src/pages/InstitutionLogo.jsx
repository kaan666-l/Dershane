import { useEffect, useState } from 'react';
import api from '../services/api';

export default function InstitutionLogo({ logo }) {
  const [url, setUrl] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    let source;
    function show(file) {
      if (controller.signal.aborted) return;
      source = URL.createObjectURL(file);
      setUrl(source);
    }
    if (logo instanceof File) show(logo);
    else api.get('/tenants/me/logo/' + logo, { signal: controller.signal, responseType: 'blob' })
      .then(res => show(res.data)).catch(() => { if (!controller.signal.aborted) setUrl(''); });
    return () => {
      controller.abort();
      if (source) URL.revokeObjectURL(source);
    };
  }, [logo]);
  return url && <img className="h-11 w-11 shrink-0 rounded-lg bg-white object-contain" alt="Kurum logosu" src={url} />;
}
