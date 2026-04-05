// static/js/ui/queuePager.js
(() => {
  const PAGE_SIZE = 4; // จำนวน q-item ต่อหน้า

  // สร้าง/คืน footer ใต้ queue-container
  function ensureFooter() {
    const view = document.getElementById('queueSelectionView');
    if (!view) return null;

    let footer = view.querySelector('#queuePagerFooter');
    if (!footer) {
      footer = document.createElement('div');
      footer.id = 'queuePagerFooter';
      footer.innerHTML = `
        <div class="pager-slot" data-side="place"></div>
        <div class="pager-slot" data-side="pick"></div>
      `;
      // แปะ footer ไว้ "หลัง" .queue-container (หรือท้าย view ถ้าหาไม่เจอ)
      const qc = view.querySelector('.queue-container');
      if (qc) qc.after(footer);
      else view.appendChild(footer);
    }
    return footer;
  }

  function getSlot(side) {
    const f = ensureFooter();
    return f ? f.querySelector(`.pager-slot[data-side="${side}"]`) : null;
  }

  function buildPagerForList(listEl, pageSize = PAGE_SIZE) {
    if (!listEl) return;

    // ----- SYNC processing to avoid race conditions with rapid snapshots -----
    // คลาย pager เก่า (ถ้ามี)
    const oldPager = listEl.closest('.pager');
    if (oldPager) {
      const allLis = oldPager.querySelectorAll(':scope .pager-page ul > li');
      const ul = document.createElement('ul');
      ul.className = listEl.className; ul.id = listEl.id;
      allLis.forEach(li => ul.appendChild(li));
      oldPager.replaceWith(ul);
      listEl = ul;
    }

    // ฝั่งไหน (place / pick)
    const side = /place/i.test(listEl.id) ? 'place' : 'pick';

    // นับเฉพาะลูกตรงของ UL
    const items = Array.from(listEl.children).filter(el => el.tagName === 'LI');

    // แบ่งหน้า
    const pages = [];
    for (let i = 0; i < items.length; i += pageSize) pages.push(items.slice(i, i + pageSize));
    if (pages.length === 0) pages.push([]);

    // สร้าง pager
    const pager = document.createElement('div');
    pager.className = 'pager';
    pages.forEach((chunk, idx) => {
      const page = document.createElement('div'); page.className = 'pager-page';
      const ul = document.createElement('ul'); ul.className = listEl.className; ul.id = idx === 0 ? listEl.id : '';
      chunk.forEach(li => ul.appendChild(li));
      page.appendChild(ul); pager.appendChild(page);
    });
    listEl.replaceWith(pager);

    // ------- สร้างปุ่มใน footer (นอก queue-container) -------
    const slot = getSlot(side);
    if (!slot) {
      console.warn(`[PAGER] Slot not found for ${side}`);
      return;
    }

    // เคลียร์เดิมก่อน
    slot.innerHTML = '';

    if (pages.length > 1) {
      console.log(`[PAGER] Building ${pages.length} pages for ${side}`);
      const prev = document.createElement('button');
      const label = document.createElement('span');
      const next = document.createElement('button');

      prev.className = 'pager-btn pager-prev';
      next.className = 'pager-btn pager-next';
      label.className = 'pager-label';

      prev.setAttribute('aria-label', 'Previous');
      next.setAttribute('aria-label', 'Next');
      prev.textContent = '<';
      next.textContent = '>';

      slot.append(prev, label, next);

      const pageWidth = () => pager.clientWidth || 300;
      const idx = () => Math.round(pager.scrollLeft / pageWidth());
      const go = (n) => pager.scrollTo({ left: n * pageWidth(), behavior: 'smooth' });

      function updateUI() {
        if (!pager.parentElement) return;
        const i = idx();
        label.textContent = `${i + 1}/${pages.length}`;
        prev.disabled = (i <= 0);
        next.disabled = (i >= pages.length - 1);
      }

      prev.addEventListener('click', () => go(Math.max(0, idx() - 1)));
      next.addEventListener('click', () => go(Math.min(pages.length - 1, idx() + 1)));
      pager.addEventListener('scroll', () => requestAnimationFrame(updateUI));
      window.addEventListener('resize', () => requestAnimationFrame(updateUI));

      // Initial UI update sync + fallback async
      updateUI();
      setTimeout(updateUI, 100);
    } else {
      // หน้าเดียว ไม่ต้องโชว์ปุ่ม
      slot.innerHTML = '';
    }
  }

  function initQueuePagers() {
    buildPagerForList(document.getElementById('placeQueueContainer'));
    buildPagerForList(document.getElementById('pickQueueContainer'));
  }

  window.initQueuePagers = initQueuePagers;
})();
