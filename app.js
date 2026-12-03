

document.addEventListener('DOMContentLoaded', () => {

  const loginDialog = document.getElementById('login-dialog');
  const registerDialog = document.getElementById('register-dialog');
  const aboutDialog = document.getElementById('about-dialog');

  const headerLoginBtn = document.getElementById('header-login-btn');
  const mainLoginBtn = document.getElementById('main-login-btn');
  const headerRegisterBtn = document.getElementById('header-register-btn');
  const mainRegisterBtn = document.getElementById('main-register-btn');
  const navAboutLink = document.getElementById('nav-about-link');
  const footerAboutLink = document.getElementById('footer-about-link');

  function syncBodyScrollLock() {
    const hasOpenModal = Boolean(document.querySelector('dialog[open]'));
    document.documentElement.classList.toggle('modal-open', hasOpenModal);
    document.body.classList.toggle('modal-open', hasOpenModal);
  }

  function openDialog(dialog) {
    if (dialog && typeof dialog.showModal === 'function') {
      if (!dialog.open) {
        dialog.showModal();
      }
      const bodyEl = dialog.querySelector('.modal-body');
      if (bodyEl) {
        bodyEl.scrollTop = 0;
      }
      syncBodyScrollLock();
    }
  }

  function closeDialog(dialog) {
    if (dialog && typeof dialog.close === 'function' && dialog.open) {
      dialog.close();
    }
    syncBodyScrollLock();
  }

  if (headerLoginBtn) headerLoginBtn.addEventListener('click', () => openDialog(loginDialog));
  if (mainLoginBtn) mainLoginBtn.addEventListener('click', () => openDialog(loginDialog));

  if (headerRegisterBtn) headerRegisterBtn.addEventListener('click', () => openDialog(registerDialog));
  if (mainRegisterBtn) mainRegisterBtn.addEventListener('click', () => openDialog(registerDialog));

  if (navAboutLink) navAboutLink.addEventListener('click', (e) => {
    e.preventDefault();
    openDialog(aboutDialog);
  });
  if (footerAboutLink) footerAboutLink.addEventListener('click', (e) => {
    e.preventDefault();
    openDialog(aboutDialog);
  });

  const heroVideo = document.querySelector('.hero-bg-video');
  if (heroVideo) {
    heroVideo.muted = true;
    heroVideo.play().catch(() => {});
  }

  function handleUrlHash() {
    const hash = window.location.hash;
    if (!hash) return;
    if (hash === '#register' || hash === '#role-selection') {
      openDialog(registerDialog);
    } else if (hash === '#login' || hash.startsWith('#login')) {
      openDialog(loginDialog);
      const roleMatch = hash.match(/role=([a-z_-]+)/i);
      let targetRole = roleMatch ? roleMatch[1].toLowerCase() : null;
      if (targetRole === 'delivery_agent' || targetRole === 'delivery-agent') {
        targetRole = 'delivery';
      }
      if (targetRole) {
        const loginRole = document.getElementById('login-role');
        if (loginRole) {
          loginRole.value = targetRole;
          loginRole.dispatchEvent(new Event('change'));
        }
      }
    } else if (hash === '#about-modal') {
      openDialog(aboutDialog);
    }
  }

  handleUrlHash();
  window.addEventListener('hashchange', handleUrlHash);

  document.querySelectorAll('[data-close-modal]').forEach(btn => {
    btn.addEventListener('click', () => {
      const dialogId = btn.getAttribute('data-close-modal');
      const targetDialog = document.getElementById(dialogId);
      closeDialog(targetDialog);
    });
  });

  [loginDialog, registerDialog, aboutDialog].forEach(dialog => {
    if (!dialog) return;
    dialog.addEventListener('close', syncBodyScrollLock);
    dialog.addEventListener('click', (event) => {
      if (event.target !== dialog) return;
      const rect = dialog.getBoundingClientRect();
      const isInDialog = (
        rect.top <= event.clientY &&
        event.clientY <= rect.top + rect.height &&
        rect.left <= event.clientX &&
        event.clientX <= rect.left + rect.width
      );
      if (!isInDialog) {
        closeDialog(dialog);
      }
    });
  });

  const langDropdown = document.getElementById('lang-selector-dropdown');
  const langToggle = document.getElementById('lang-selector-toggle');
  const langOptions = document.querySelectorAll('.lang-option');

  if (langToggle && langDropdown) {

    langToggle.addEventListener('click', (e) => {
      e.stopPropagation();
      const isOpen = langDropdown.classList.toggle('open');
      langToggle.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
    });

    langOptions.forEach(opt => {
      opt.addEventListener('click', () => {
        const selectedLang = opt.getAttribute('data-lang');
        if (selectedLang && window.AgriMitraI18n) {
          window.AgriMitraI18n.setLanguage(selectedLang);
        }
        langDropdown.classList.remove('open');
        langToggle.setAttribute('aria-expanded', 'false');
        langToggle.focus();
      });

      opt.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          opt.click();
        }
      });
    });

    document.addEventListener('click', (e) => {
      if (!langDropdown.contains(e.target)) {
        langDropdown.classList.remove('open');
        langToggle.setAttribute('aria-expanded', 'false');
      }
    });

    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && langDropdown.classList.contains('open')) {
        langDropdown.classList.remove('open');
        langToggle.setAttribute('aria-expanded', 'false');
        langToggle.focus();
      }
    });
  }

  const roleRegistrationRoutes = {
    farmer: 'AgriMitra-Farmer/farmer/register.html',
    buyer: 'AgriMitra-Buyer/buyer.html',
    fpo: 'AgriMitra- FPO/fpo-register.html',
    wholesaler: 'Agrimitra(wholesaler and distributer)/register-distributor.html',
    distributor: 'Agrimitra(wholesaler and distributer)/register-distributor.html',
    delivery: 'AgriMitra-delivery agent/delivery-agent.html',
    delivery_agent: 'AgriMitra-delivery agent/delivery-agent.html'
  };

  const roleDashboardRoutes = {
    farmer: 'AgriMitra-Farmer/farmer/dashboard.html',
    buyer: 'buyer-dashboard.html',
    fpo: 'fpo-dashboard.html',
    wholesaler: 'wholesaler-dashboard.html',
    distributor: 'Agrimitra(wholesaler and distributer)/distributor-dashboard.html',
    delivery: 'delivery-dashboard.html',
    delivery_agent: 'delivery-dashboard.html'
  };

  document.querySelectorAll('.modal-role-trigger').forEach(link => {
    link.addEventListener('click', (e) => {
      const role = link.getAttribute('data-role');
      if (role && roleRegistrationRoutes[role]) {
        e.preventDefault();
        window.location.href = roleRegistrationRoutes[role];
      } else {
        e.preventDefault();
        openDialog(registerDialog);
      }
    });
  });

  document.querySelectorAll('.role-select-card').forEach(card => {
    card.addEventListener('click', (e) => {
      const role = card.getAttribute('data-role');
      const targetUrl = card.getAttribute('href') || (role ? roleRegistrationRoutes[role] : null);
      if (targetUrl && targetUrl !== '#') {
        closeDialog(registerDialog);
        window.location.href = targetUrl;
      }
    });
  });

  const demoButtons = document.querySelectorAll('.demo-account-btn');
  const roleSelect = document.getElementById('login-role');
  const phoneInput = document.getElementById('login-phone');
  const passwordInput = document.getElementById('login-password');
  const demoStatusDiv = document.getElementById('demo-account-status');

  demoButtons.forEach(btn => {
    btn.addEventListener('click', () => {
      demoButtons.forEach(b => b.classList.remove('active'));
      btn.classList.add('active');

      const role = btn.getAttribute('data-role');
      const phone = btn.getAttribute('data-phone');
      const pass = btn.getAttribute('data-pass');

      if (roleSelect) roleSelect.value = role;
      if (phoneInput) phoneInput.value = phone;
      if (passwordInput) passwordInput.value = pass;

      const errorDiv = document.getElementById('login-error-msg');
      if (errorDiv) errorDiv.remove();

      if (demoStatusDiv) {
        demoStatusDiv.style.display = 'flex';
        const roleName = btn.querySelector('.demo-btn-role') ? btn.querySelector('.demo-btn-role').textContent : role;
        demoStatusDiv.innerHTML = `<span class="status-check">✓</span> <span>Pre-filled <strong>${roleName}</strong> credentials: <code>${phone}</code> • Ready to sign in!</span>`;
      }
    });
  });

  const loginForm = document.getElementById('login-form');
  if (loginForm) {
    function showLoginError(message) {
      const existing = document.getElementById('login-error-msg');
      if (existing) existing.remove();
      const errorDiv = document.createElement('div');
      errorDiv.id = 'login-error-msg';
      errorDiv.setAttribute('role', 'alert');
      errorDiv.style.cssText = 'color: #DC2626; background: #FEF2F2; border: 1px solid #FCA5A5; padding: 8px 12px; border-radius: 6px; font-size: 0.825rem; margin-top: 10px; text-align: center;';
      errorDiv.textContent = message;
      const modalBody = loginForm.querySelector('.modal-body');
      if (modalBody) {
        modalBody.appendChild(errorDiv);
        errorDiv.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      }
    }

    loginForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      const submitBtn = loginForm.querySelector('button[type="submit"]');

      const selectedRole = roleSelect ? roleSelect.value : 'farmer';
      const phoneRaw = phoneInput ? phoneInput.value.trim() : '';
      const password = passwordInput ? passwordInput.value : '';

      const existingErr = document.getElementById('login-error-msg');
      if (existingErr) existingErr.remove();

      if (!phoneRaw) {
        showLoginError('Please enter your 10-digit registered phone number.');
        if (phoneInput) phoneInput.focus();
        return;
      }

      if (!phoneRaw.includes('@')) {
        const digits = phoneRaw.replace(/\D/g, '');
        if (digits.length < 10) {
          showLoginError('Please enter a valid 10-digit phone number (or registered email).');
          if (phoneInput) phoneInput.focus();
          return;
        }
      }

      if (!password) {
        showLoginError('Please enter your account password.');
        if (passwordInput) passwordInput.focus();
        return;
      }

      if (submitBtn) {
        submitBtn.disabled = true;
        submitBtn.textContent = 'Authenticating...';
      }

      try {
        const activeLang = window.AgriMitraI18n ? window.AgriMitraI18n.getCurrentLanguage() : 'en';
        const response = await fetch('/api/auth/login', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          credentials: 'include',
          body: JSON.stringify({ phone: phoneRaw, password, role: selectedRole, preferred_language: activeLang })
        });

        const data = await response.json().catch(() => ({}));

        if (response.ok && data.success) {
          if (data.user) {
            localStorage.setItem('krishilink_user', JSON.stringify(data.user));
            localStorage.setItem('agrimitra_user', JSON.stringify(data.user));
            if (window.AgriMitraAuth) {
              window.AgriMitraAuth.setCurrentUser(data.user);
            }
            if (data.user.preferred_language && window.AgriMitraI18n) {
              window.AgriMitraI18n.setLanguage(data.user.preferred_language);
            }
          }
          const actualRole = (data.user && data.user.role) ? data.user.role : selectedRole;

          let targetDashboard = roleDashboardRoutes[selectedRole] || roleDashboardRoutes[actualRole];
          if (selectedRole === 'buyer') {
            targetDashboard = 'buyer-dashboard.html';
          } else if (selectedRole === 'wholesaler') {
            targetDashboard = 'wholesaler-dashboard.html';
          } else if (selectedRole === 'distributor') {
            targetDashboard = 'Agrimitra(wholesaler and distributer)/distributor-dashboard.html';
          } else if (selectedRole === 'delivery' || actualRole === 'delivery_agent') {
            targetDashboard = 'delivery-dashboard.html';
          } else if (selectedRole === 'fpo') {
            targetDashboard = 'fpo-dashboard.html';
          }

          const rootRedirect = data.redirect_url
            ? '/' + data.redirect_url.replace(/^\/+/, '')
            : '/' + (targetDashboard || 'AgriMitra-Farmer/farmer/dashboard.html').replace(/^\/+/, '');
          closeDialog(loginDialog);
          window.location.href = rootRedirect;
        } else {
          showLoginError(data.message || `Authentication failed (HTTP ${response.status}). Please verify credentials.`);
        }
      } catch (networkErr) {
        console.error('[KrishiLink] Authentication server unreachable:', networkErr);
        showLoginError('Unable to reach authentication server. Ensure Flask is running on http://127.0.0.1:5055/ and try again.');
      } finally {
        if (submitBtn) {
          submitBtn.disabled = false;
          submitBtn.textContent = 'Login to Dashboard';
        }
      }
    });
  }
});
