document.addEventListener('DOMContentLoaded', () => {
  'use strict';

  if (window.AgriMitraAuth) {
    window.AgriMitraAuth.guardRole('wholesaler').then(user => {
      if (user) {
        const nameBadge = document.querySelector('.user-profile-badge div div:first-child');
        if (nameBadge && user.full_name) nameBadge.textContent = user.full_name;
        const avatarBadge = document.querySelector('.user-profile-badge .user-avatar-circle');
        if (avatarBadge && user.full_name) avatarBadge.textContent = user.full_name.slice(0, 2).toUpperCase();
      }
    });

    const badge = document.querySelector('.user-profile-badge');
    if (badge) {
      badge.dataset.noProfileToast = '1';
      badge.style.cursor = 'pointer';
      badge.title = 'Click to Sign Out';
      badge.addEventListener('click', () => {
        if (confirm('Do you want to sign out of the Mandi Trading Cockpit?')) {
          window.AgriMitraAuth.logout();
        }
      });
    }
  }

  const searchInput = document.querySelector('.search-input-field');
  const cards = document.querySelectorAll('.trading-card');

  if (searchInput) {
    searchInput.addEventListener('input', () => {
      const q = searchInput.value.trim().toLowerCase();
      cards.forEach(card => {
        card.style.display = (!q || card.textContent.toLowerCase().includes(q)) ? '' : 'none';
      });
    });
  }

  const categoryPills = document.querySelectorAll('.filter-pills-row[aria-label="Commodity Category Filters"] .filter-pill');
  categoryPills.forEach(pill => {
    pill.addEventListener('click', (e) => {
      e.preventDefault();
      categoryPills.forEach(p => p.classList.remove('active'));
      pill.classList.add('active');

      const cat = pill.textContent.trim().toLowerCase();
      cards.forEach(card => {
        if (cat === 'all') {
          card.style.display = '';
          return;
        }
        const text = card.textContent.toLowerCase();
        const matches = (
          (cat === 'grains' && (text.includes('wheat') || text.includes('rice') || text.includes('paddy') || text.includes('barley'))) ||
          (cat === 'vegetables' && (text.includes('potato') || text.includes('onion') || text.includes('tomato') || text.includes('cauliflower'))) ||
          (cat === 'fruits' && (text.includes('apple') || text.includes('mango') || text.includes('banana') || text.includes('grape'))) ||
          (cat === 'pulses' && (text.includes('chana') || text.includes('chickpea') || text.includes('dal') || text.includes('gram') || text.includes('moong')))
        );
        card.style.display = matches ? '' : 'none';
      });
    });
  });

  document.querySelectorAll('.trading-card button').forEach(btn => {
    if (btn.textContent.trim().toLowerCase().includes('reminder')) {
      btn.addEventListener('click', () => {
        const isSet = btn.getAttribute('data-reminder-set') === 'true';
        if (isSet) {
          btn.setAttribute('data-reminder-set', 'false');
          btn.textContent = 'SET REMINDER';
          btn.style.backgroundColor = '';
          btn.style.color = '';
        } else {
          btn.setAttribute('data-reminder-set', 'true');
          btn.textContent = '✓ REMINDER SET';
          btn.style.backgroundColor = '#1b4332';
          btn.style.color = '#ffffff';
          if (window.AgriMitraAuth) {
            window.AgriMitraAuth.showToast('Local session reminder noted.', 'info', 3000);
          }
        }
      });
    }
  });

  const flashSaleBuyButtons = document.querySelectorAll('#mandi-flash .trading-card button');
  flashSaleBuyButtons.forEach(btn => {
    if (btn.textContent.trim().includes('BUY NOW')) {
      btn.addEventListener('click', async () => {
        const card = btn.closest('.trading-card');
        const title = card ? (card.querySelector('.trading-card-title')?.textContent.trim() || 'Premium Wheat') : 'Premium Wheat';
        const priceText = card ? (card.querySelector('.special-flash-price')?.textContent.trim() || '25') : '25';
        const priceNum = parseFloat(priceText.replace(/[^0-9.]/g, '')) || 25;
        const catalogName = title.includes('(Mandi Flash Sale)') ? title : `${title} (Mandi Flash Sale)`;

        btn.disabled = true;
        const origText = 'BUY NOW';
        btn.textContent = 'Placing Order...';

        try {
          const res = await fetch('/api/orders', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            credentials: 'include',
            body: JSON.stringify({
              name: catalogName,
              quantity: 100,
              price_per_unit: priceNum,
              delivery_address: 'Central Grain Yard Mandi Depot, Delhi NCR',
              idempotency_key: `flash-${catalogName}-${Date.now()}`
            })
          });

          const data = await res.json().catch(() => ({}));
          if (res.ok && data.success && data.order) {
            btn.textContent = `✓ ORDER #${data.order.order_code} (AWAITING PAYMENT)`;
            btn.style.backgroundColor = '#1F5C33';
            btn.style.borderColor = '#1F5C33';
            if (window.AgriMitraAuth) {
              window.AgriMitraAuth.showToast(`Flash Sale Order #${data.order.order_code} created (Awaiting Payment Verification).`, 'success', 5500);
            }
          } else {
            btn.disabled = false;
            btn.textContent = origText;
            const errMsg = res.status === 401 || res.status === 403
              ? 'Please sign in as an authorized Wholesaler or Distributor to place orders.'
              : (data.message || 'Could not place order.');
            if (window.AgriMitraAuth) window.AgriMitraAuth.showToast(errMsg, 'error', 4500);
          }
        } catch (err) {
          btn.disabled = false;
          btn.textContent = origText;
          if (window.AgriMitraAuth) {
            window.AgriMitraAuth.showToast('Unable to reach server to place Flash Sale order.', 'error', 4500);
          }
        }
      });
    }
  });

  document.querySelectorAll('.trading-card .btn-primary, .trading-card .btn-secondary').forEach(link => {
    if (link.textContent.trim().includes('VIEW TRADING') || link.textContent.trim().includes('VIEW SESSION')) {
      link.addEventListener('click', () => {
        const card = link.closest('.trading-card');
        if (!card) return;
        const title = card.querySelector('.trading-card-title')?.textContent.trim();
        const fpo = card.querySelector('.trading-card-fpo')?.textContent.trim();
        const bannerImg = card.querySelector('.trading-card-banner img')?.getAttribute('src');

        if (title && document.getElementById('selected-session')) {
          const mainTitle = document.querySelector('#selected-session h3');
          if (mainTitle) mainTitle.textContent = title.toUpperCase();
          const mainFpo = document.querySelector('#selected-session .selected-produce-card > div > div:first-child > div:last-child');
          if (mainFpo && fpo) mainFpo.textContent = fpo;
          const mainImg = document.querySelector('#selected-session .selected-produce-image-frame img');
          if (mainImg && bannerImg) mainImg.src = bannerImg;
        }
      });
    }
  });
});
