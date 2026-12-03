/** Files the local back end serves (recordings, backups), turned into things the page can use. */
import { useEffect, useState } from 'react';
import { LOCAL } from './mode.js';
import { shareFile } from './native.js';

/**
 * <audio src> cannot reach the in-page back end, so in local mode the file is
 * fetched through it and played from a blob URL. Elsewhere the URL is used as is.
 */
export function useMediaSrc(url, enabled = true) {
  const local = LOCAL && typeof url === 'string' && url.startsWith('/api/');
  const [src, setSrc] = useState(local ? null : url);
  useEffect(() => {
    if (!local || !enabled) { setSrc(local ? null : url); return undefined; }
    let live = true;
    let made = null;
    fetch(url).then(r => (r.ok ? r.blob() : null)).then(blob => {
      if (!live || !blob) return;
      made = URL.createObjectURL(blob);
      setSrc(made);
    }).catch(() => {});
    return () => { live = false; if (made) URL.revokeObjectURL(made); };
  }, [url, local, enabled]);
  return src;
}

/** Download (desktop) or share (phone) a backup of all practice data. */
export async function exportBackup() {
  const res = await fetch('/api/backup');
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || '备份失败');
  const name = /filename="([^"]+)"/.exec(res.headers.get('content-disposition') || '')?.[1] || 'parley.sqlite3';
  await shareFile(name, new Uint8Array(await res.arrayBuffer()), 'application/x-sqlite3', 'Parley 数据备份');
}
