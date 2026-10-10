const form = document.querySelector('#form');
const email = document.querySelector('#email');
const reason = document.querySelector('#reason');
const submit = document.querySelector('#submit');
const copy = document.querySelector('#copy');
const query = new URLSearchParams(location.search);
const tenantToken = query.get('tenant');
const companyName = document.querySelector('#company-name');
const companyNameSmall = document.querySelector('#company-name-small');
const brandName = document.querySelector('#brand-name');
const logo = document.querySelector('#logo');

const emailFromLink = query.get('email');
if (emailFromLink) email.value = emailFromLink;

async function loadBranding() {
  if (!tenantToken) return;
  try {
    const response = await fetch(`/api/unsubscribe/branding?tenant=${encodeURIComponent(tenantToken)}`);
    if (!response.ok) return;
    const branding = await response.json();
    document.title = `Unsubscribe | ${branding.name}`;
    brandName.textContent = branding.name;
    companyName.textContent = branding.name;
    companyNameSmall.textContent = branding.name;
    document.documentElement.dataset.theme = branding.theme || 'emerald';
    if (branding.logoDataUrl) {
      logo.style.backgroundImage = `url("${branding.logoDataUrl}")`;
      logo.hidden = false;
      brandName.hidden = true;
    }
  } catch {
    // Keep neutral fallback copy when branding cannot be loaded.
  }
}

void loadBranding();

form.addEventListener('submit', async (event) => {
  event.preventDefault();
  submit.disabled = true;
  submit.textContent = 'Unsubscribing…';
  copy.textContent = 'Processing your request…';

  try {
    const response = await fetch('/api/unsubscribe/direct', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        email: email.value,
        reason: reason.value,
        tenantToken
      })
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.message || 'Request failed.');

    document.querySelector('section').classList.add('success');
    document.querySelector('h1').textContent = 'You’re unsubscribed';
    copy.textContent = data.message;
    form.hidden = true;
  } catch (error) {
    copy.textContent = error.message || 'We could not process your request. Please try again.';
    submit.disabled = false;
    submit.textContent = 'Unsubscribe';
  }
});
