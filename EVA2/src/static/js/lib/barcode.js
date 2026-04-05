// static/js/lib/barcode.js
export function parseLocationFromBarcode(raw, { totalLevels, shelfConfig }) {
  const s = String(raw).replace(/\s+/g,'').toUpperCase();
  const pats = [/^L(\d+)-?B(\d+)$/, /^(\d+)-(\d+)$/, /^(\d+),(\d+)$/, /^(\d+)_(\d+)$/, /^L(\d+)B(\d+)$/];
  for (const re of pats) {
    const m = s.match(re);
    if (m) {
      const level = +m[1], block = +m[2];
      const blocks = Number(shelfConfig[level] || 0);
      if (level>=1 && level<=totalLevels && block>=1 && block<=blocks) return { level, block };
    }
  }
  return null;
}

// bridge ให้ของเดิมเรียกชื่อเดิมได้
if (!window.parseLocationFromBarcode) {
  window.parseLocationFromBarcode = (raw) => parseLocationFromBarcode(raw, {
    totalLevels: window.TOTAL_LEVELS || 0,
    shelfConfig: window.SHELF_CONFIG || {},
  });
}
