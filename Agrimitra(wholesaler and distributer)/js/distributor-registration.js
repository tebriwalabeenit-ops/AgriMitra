

document.addEventListener('DOMContentLoaded', () => {
  let currentStep = 1;
  const totalSteps = 3;

  const panels = document.querySelectorAll('.wizard-step-panel');
  const stepItems = document.querySelectorAll('.wizard-step-item');

  const inputBusinessName = document.getElementById('reg-business-name');
  const inputContactPerson = document.getElementById('reg-contact-person');
  const inputPhone = document.getElementById('reg-phone');
  const selectBusinessType = document.getElementById('reg-business-type');
  const inputCity = document.getElementById('reg-city');
  const inputDistrict = document.getElementById('reg-district');
  const selectState = document.getElementById('reg-state');

  const produceCheckboxes = document.querySelectorAll('input[name="mainProduce"]');
  const selectPurchaseQty = document.getElementById('reg-purchase-qty');
  const selectStorageCap = document.getElementById('reg-storage-cap');
  const inputSupplyArea = document.getElementById('reg-supply-area');

  const inputPassword = document.getElementById('reg-password');
  const inputConfirmPassword = document.getElementById('reg-confirm-password');

  const btnStep1Next = document.getElementById('btn-step-1-next');
  const btnStep2Back = document.getElementById('btn-step-2-back');
  const btnStep2Next = document.getElementById('btn-step-2-next');
  const btnStep3Back = document.getElementById('btn-step-3-back');
  const btnCreateAccount = document.getElementById('btn-create-account');

  const wizardFormContainer = document.getElementById('registration-wizard-card');
  const successContainer = document.getElementById('registration-success-card');

  function showError(fieldId, message) {
    const errorEl = document.getElementById(`error-${fieldId}`);
    const inputEl = document.getElementById(fieldId);
    if (errorEl) {
      errorEl.textContent = message;
      errorEl.classList.add('visible');
    }
    if (inputEl) {
      inputEl.classList.add('is-invalid');
    }
  }

  function clearError(fieldId) {
    const errorEl = document.getElementById(`error-${fieldId}`);
    const inputEl = document.getElementById(fieldId);
    if (errorEl) {
      errorEl.textContent = '';
      errorEl.classList.remove('visible');
    }
    if (inputEl) {
      inputEl.classList.remove('is-invalid');
    }
  }

  const allInputs = [
    inputBusinessName,
    inputContactPerson,
    inputPhone,
    selectBusinessType,
    inputCity,
    inputDistrict,
    selectState,
    selectPurchaseQty,
    selectStorageCap,
    inputSupplyArea,
    inputPassword,
    inputConfirmPassword
  ];

  allInputs.forEach(input => {
    if (!input) return;
    input.addEventListener('input', () => clearError(input.id));
    input.addEventListener('change', () => clearError(input.id));
  });

  produceCheckboxes.forEach(cb => {
    cb.addEventListener('change', () => clearError('mainProduce'));
  });

  function setStep(stepNum) {
    currentStep = stepNum;

    panels.forEach(panel => {
      const step = parseInt(panel.getAttribute('data-step'), 10);
      if (step === currentStep) {
        panel.classList.add('active');
      } else {
        panel.classList.remove('active');
      }
    });

    stepItems.forEach(item => {
      const step = parseInt(item.getAttribute('data-step'), 10);
      item.classList.remove('active', 'completed');
      if (step === currentStep) {
        item.classList.add('active');
      } else if (step < currentStep) {
        item.classList.add('completed');
      }
    });

    if (wizardFormContainer) {
      wizardFormContainer.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  }

  function validateStep1() {
    let isValid = true;

    if (!inputBusinessName.value.trim()) {
      showError('reg-business-name', 'Please enter your business name.');
      isValid = false;
    }

    if (!inputContactPerson.value.trim()) {
      showError('reg-contact-person', "Please enter contact person's name.");
      isValid = false;
    }

    const cleanPhone = inputPhone.value.trim().replace(/\D/g, '');
    if (!cleanPhone || cleanPhone.length < 10) {
      showError('reg-phone', 'Please enter a valid 10-digit phone number.');
      isValid = false;
    }

    if (!selectBusinessType.value) {
      showError('reg-business-type', 'Please select your business type.');
      isValid = false;
    }

    if (!inputCity.value.trim()) {
      showError('reg-city', 'Please enter your area or city.');
      isValid = false;
    }

    if (!inputDistrict.value.trim()) {
      showError('reg-district', 'Please enter your district.');
      isValid = false;
    }

    return isValid;
  }

  function validateStep2() {
    let isValid = true;

    const checkedProduce = Array.from(produceCheckboxes).filter(cb => cb.checked);
    if (checkedProduce.length === 0) {
      showError('mainProduce', 'Please select at least one main produce.');
      isValid = false;
    }

    if (!selectPurchaseQty.value) {
      showError('reg-purchase-qty', 'Please select your typical purchase quantity.');
      isValid = false;
    }

    if (!selectStorageCap.value) {
      showError('reg-storage-cap', 'Please select your storage capacity.');
      isValid = false;
    }

    if (!inputSupplyArea.value.trim()) {
      showError('reg-supply-area', 'Please enter your main supply area.');
      isValid = false;
    }

    return isValid;
  }

  function validateStep3() {
    let isValid = true;

    const pass = inputPassword.value;
    const confirmPass = inputConfirmPassword.value;

    if (!pass) {
      showError('reg-password', 'Please enter a password.');
      isValid = false;
    } else if (pass.length < 6) {
      showError('reg-password', 'Password must be at least 6 characters.');
      isValid = false;
    }

    if (!confirmPass) {
      showError('reg-confirm-password', 'Please confirm your password.');
      isValid = false;
    } else if (pass !== confirmPass) {
      showError('reg-confirm-password', 'Passwords do not match.');
      isValid = false;
    }

    return isValid;
  }

  if (btnStep1Next) {
    btnStep1Next.addEventListener('click', () => {
      if (validateStep1()) {
        setStep(2);
      }
    });
  }

  if (btnStep2Back) {
    btnStep2Back.addEventListener('click', () => {
      setStep(1);
    });
  }

  if (btnStep2Next) {
    btnStep2Next.addEventListener('click', () => {
      if (validateStep2()) {
        setStep(3);
      }
    });
  }

  if (btnStep3Back) {
    btnStep3Back.addEventListener('click', () => {
      setStep(2);
    });
  }

  if (btnCreateAccount) {
    btnCreateAccount.addEventListener('click', async () => {
      if (!validateStep3()) return;

      btnCreateAccount.disabled = true;
      btnCreateAccount.innerHTML = `
        <span class="spinner"></span>
        <span>Creating account...</span>
      `;

      const selectedProduce = Array.from(produceCheckboxes)
        .filter(cb => cb.checked)
        .map(cb => cb.value);

      const registeredProfile = {
        businessName: inputBusinessName.value.trim(),
        contactPerson: inputContactPerson.value.trim(),
        phone: inputPhone.value.trim(),
        businessType: selectBusinessType.value,
        city: inputCity.value.trim(),
        district: inputDistrict.value.trim(),
        state: selectState.value,
        mainProduce: selectedProduce,
        purchaseQuantity: selectPurchaseQty.value,
        storageCapacity: selectStorageCap.value,
        mainSupplyArea: inputSupplyArea.value.trim()
      };

      if (window.AgriMitraStore) {
        window.AgriMitraStore.saveProfile(registeredProfile);
      }

      const payload = {
        full_name: registeredProfile.businessName || registeredProfile.contactPerson,
        phone: registeredProfile.phone,
        password: inputPassword.value,
        role: (registeredProfile.businessType || '').toLowerCase().includes('wholesaler') ? 'wholesaler' : 'distributor',
        business_type: registeredProfile.businessType,
        storage_capacity: registeredProfile.storageCapacity,
        city: registeredProfile.city,
        district: registeredProfile.district,
        state: registeredProfile.state
      };

      try {
        const response = await fetch('/api/auth/register', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          credentials: 'include',
          body: JSON.stringify(payload)
        });
        const data = await response.json().catch(() => ({}));

        if (response.ok && data.success) {
          if (data.user && window.AgriMitraAuth) {
            window.AgriMitraAuth.setCurrentUser(data.user);
          }

          if (wizardFormContainer && successContainer) {
            wizardFormContainer.style.display = 'none';
            successContainer.style.display = 'block';

            const successBusinessEl = document.getElementById('success-business-name');
            if (successBusinessEl) {
              successBusinessEl.textContent = registeredProfile.businessName || 'Distributor Account';
            }
          }

          const redirectUrl = data.redirect_url
            ? '/' + data.redirect_url.replace(/^\/+/, '')
            : 'distributor-dashboard.html';
          setTimeout(() => {
            window.location.href = redirectUrl;
          }, 900);
          return;
        }

        const msg = data.message || 'Registration failed. Please check your details and try again.';
        if (window.AgriMitraAuth) {
          window.AgriMitraAuth.showToast(msg, 'error', 4500);
        } else {
          alert(msg);
        }
      } catch (err) {
        console.error('Distributor registration network error:', err);
        const msg = 'Unable to reach registration server. Please try again.';
        if (window.AgriMitraAuth) {
          window.AgriMitraAuth.showToast(msg, 'error', 4500);
        } else {
          alert(msg);
        }
      }

      btnCreateAccount.disabled = false;
      btnCreateAccount.innerHTML = 'Create Distributor Account';
    });
  }

  const alreadyText = document.getElementById('already-registered-text');
  const alreadyLink = document.getElementById('link-login-distributor');

  function getLoginUrl() {
    const orgTypeEl = document.getElementById('reg-business-type');
    const selectedType = orgTypeEl ? orgTypeEl.value.toLowerCase() : '';
    const isWholesaler = selectedType.includes('wholesaler') || window.location.search.toLowerCase().includes('wholesaler');
    const role = isWholesaler ? 'wholesaler' : 'distributor';
    return '../index.html#login?role=' + role;
  }

  function updateLoginHref() {
    if (alreadyLink) {
      alreadyLink.href = getLoginUrl();
    }
  }

  if (selectBusinessType) {
    selectBusinessType.addEventListener('change', updateLoginHref);
  }

  if (alreadyLink) {
    updateLoginHref();
    alreadyLink.addEventListener('click', (e) => {
      e.preventDefault();
      window.location.href = getLoginUrl();
    });
  }

  if (alreadyText) {
    alreadyText.addEventListener('click', () => {
      window.location.href = getLoginUrl();
    });
  }
});
