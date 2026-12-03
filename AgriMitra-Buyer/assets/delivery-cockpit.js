document.addEventListener('DOMContentLoaded', () => {
  'use strict';

  if (window.AgriMitraAuth) {
    window.AgriMitraAuth.guardRole('delivery_agent').then(user => {
      if (user && user.full_name) {
        document.querySelectorAll('.agent-name, .driver-name, #agent-name').forEach(el => {
          el.textContent = user.full_name;
        });
      }
    });

    document.querySelectorAll('.logout-trigger, [data-action="logout"]').forEach(btn => {
      btn.addEventListener('click', (e) => {
        e.preventDefault();
        window.AgriMitraAuth.logout('index.html');
      });
    });
  }

  const requirementMap = {
    'select-fm24081': { id: 1, code: 'FM-24081', crop: 'Tomatoes', qty: '354 kg' },
    'select-fm24082': { id: 2, code: 'FM-24082', crop: 'Potatoes', qty: '500 kg' },
    'select-fm24083': { id: 3, code: 'FM-24083', crop: 'Onions', qty: '720 kg' },
    'select-fm24084': { id: 4, code: 'FM-24084', crop: 'Green Peas', qty: '210 kg' }
  };

  Object.entries(requirementMap).forEach(([checkboxId, req]) => {
    const checkbox = document.getElementById(checkboxId);
    if (!checkbox) return;

    checkbox.addEventListener('change', async () => {
      if (checkbox.checked) {
        try {
          const res = await fetch(`/api/delivery/requirements/${req.id}/accept`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            credentials: 'include'
          });
          const data = await res.json().catch(() => ({}));

          if (res.ok && data.success) {
            if (window.AgriMitraAuth) {
              window.AgriMitraAuth.showToast(`Delivery Requirement #${req.code} claimed!`, 'success', 4000);
            }
          } else {
            checkbox.checked = false;
            const errMsg = res.status === 401 || res.status === 403
              ? 'Please sign in with a Delivery Agent account to claim requirements.'
              : (data.message || `Could not claim requirement #${req.code}.`);
            if (window.AgriMitraAuth) {
              window.AgriMitraAuth.showToast(errMsg, 'error', 4500);
            }
          }
        } catch (err) {
          checkbox.checked = false;
          if (window.AgriMitraAuth) {
            window.AgriMitraAuth.showToast(`Network error while claiming #${req.code}.`, 'error', 4000);
          }
        }
      }
    });
  });

  const podCheckbox = document.getElementById('pod-confirmed-toggle');
  if (podCheckbox) {
    podCheckbox.addEventListener('change', async () => {
      if (podCheckbox.checked) {
        try {
          const res = await fetch('/api/delivery/my-deliveries', { credentials: 'include' });
          const data = await res.json().catch(() => ({}));
          if (!res.ok || !data.success || !data.deliveries || data.deliveries.length === 0) {
            if (window.AgriMitraAuth) {
              window.AgriMitraAuth.showToast('Sign in with an assigned delivery to confirm proof of delivery.', 'warning', 4000);
            }
            podCheckbox.checked = false;
            return;
          }
          const active = data.deliveries.find(d => d.status === 'in_transit') || data.deliveries[0];
          const statusRes = await fetch(`/api/delivery/requirements/${active.id}/status`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            credentials: 'include',
            body: JSON.stringify({ status: 'delivered' })
          });
          const statusData = await statusRes.json().catch(() => ({}));
          if (statusRes.ok && statusData.success) {
            if (window.AgriMitraAuth) {
              window.AgriMitraAuth.showToast(`Delivery #${active.req_code} marked as Delivered.`, 'success', 4500);
            }
          } else {
            podCheckbox.checked = false;
            if (window.AgriMitraAuth) {
              window.AgriMitraAuth.showToast(statusData.message || 'Could not update delivery status.', 'error', 4000);
            }
          }
        } catch (err) {
          podCheckbox.checked = false;
          if (window.AgriMitraAuth) {
            window.AgriMitraAuth.showToast('Unable to reach server to record delivery status.', 'error', 4000);
          }
        }
      }
    });
  }

  document.querySelectorAll('a[href="#help"]').forEach(link => {
    link.addEventListener('click', (e) => {
      e.preventDefault();
      if (window.AgriMitraAuth) {
        window.AgriMitraAuth.showToast('24x7 Logistics Dispatch Helpline: 1800-AGRI-DEL (Toll Free).', 'info', 5000);
      }
    });
  });

  document.querySelectorAll('a[href="#settings"]').forEach(link => {
    link.addEventListener('click', (e) => {
      e.preventDefault();
      const user = window.AgriMitraAuth ? window.AgriMitraAuth.getCurrentUser() : null;
      if (window.AgriMitraAuth) {
        const msg = user
          ? `Agent Profile: ${user.full_name} (${user.phone})`
          : 'Please sign in to inspect delivery agent profile settings.';
        window.AgriMitraAuth.showToast(msg, 'info', 4000);
      }
    });
  });
});
