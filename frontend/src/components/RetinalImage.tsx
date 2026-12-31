import { useEffect, useState } from 'react';
import type { ImgHTMLAttributes } from 'react';
import { api } from '../services/api';

// In strict local research mode, storage is bearer-protected. Use short-lived
// blob URLs rather than putting the bearer token in image URLs or caches.
export function RetinalImage({ src, alt, ...rest }: ImgHTMLAttributes<HTMLImageElement>) {
  const [url, setUrl] = useState('');
  useEffect(() => {
    let alive = true;
    let blobUrl = '';
    setUrl('');
    if (src) api.fetchRetinalImage(src).then(blob => {
      if (alive) { blobUrl = URL.createObjectURL(blob); setUrl(blobUrl); }
    }).catch(() => { if (alive) setUrl(''); });
    return () => { alive = false; if (blobUrl) URL.revokeObjectURL(blobUrl); };
  }, [src]);
  return url ? <img {...rest} src={url} alt={alt} /> : <span role="img" aria-label={alt || 'Retinal image unavailable'} style={{ color: 'var(--text-muted)' }}>—</span>;
}
