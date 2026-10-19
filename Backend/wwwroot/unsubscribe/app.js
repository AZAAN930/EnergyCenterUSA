const query = new URLSearchParams(location.search);
const token = query.get('token');
const mailboxTestToken = query.get('mailboxTestToken');
const tenantToken = query.get('tenant');
const emailFromLink = query.get('email');
const title = document.querySelector('#title');
const copy = document.querySelector('#copy');
const statusMark = document.querySelector('#status-mark');
const legacyForm = document.querySelector('#legacy-form');
const email = document.querySelector('#email');
const unsubscribeSubmit = document.querySelector('#unsubscribe-submit');
const feedbackForm = document.querySelector('#feedback-form');
const feedbackSubmit = document.querySelector('#feedback-submit');
const feedbackText = document.querySelector('#feedback-text');
const feedbackStatus = document.querySelector('#feedback-status');
const otherWrap = document.querySelector('#other-wrap');
const retry = document.querySelector('#retry');

if (emailFromLink) email.value = emailFromLink;

async function loadBranding() {
  if (mailboxTestToken) {
    try {
      const response = await fetch(`/api/mailbox-test-tracking/branding/${encodeURIComponent(mailboxTestToken)}`);
      if (!response.ok) return;
      applyBranding(await response.json());
    } catch { /* Neutral branding remains usable. */ }
    return;
  }
  const params = token ? `token=${encodeURIComponent(token)}` : `tenant=${encodeURIComponent(tenantToken || '')}`;
  try {
    const response = await fetch(`/api/unsubscribe/branding?${params}`);
    if (!response.ok) return;
    applyBranding(await response.json());
  } catch { /* Neutral branding remains usable. */ }
}

function applyBranding(branding) {
  document.title = `Email preferences | ${branding.name}`;
  document.querySelector('#brand-name').textContent = branding.name;
  document.documentElement.dataset.theme = branding.theme || 'emerald';
  if (branding.logoDataUrl) {
    const logo = document.querySelector('#logo');
    logo.style.backgroundImage = `url("${branding.logoDataUrl.replaceAll('"', '%22')}")`;
    logo.hidden = false;
    document.querySelector('#brand-name').hidden = true;
  }
}

function showUnsubscribed(message) {
  statusMark.className = 'status-mark is-success';
  title.textContent = 'You have been unsubscribed';
  copy.textContent = message;
  legacyForm.hidden = true;
  retry.hidden = true;
  feedbackForm.hidden = !(token || mailboxTestToken);
}

function showError(message) {
  statusMark.className = 'status-mark is-error';
  title.textContent = 'We could not unsubscribe you';
  copy.textContent = message;
  retry.hidden = false;
}

async function unsubscribe(payload) {
  const response = await fetch(mailboxTestToken ? `/api/mailbox-test-tracking/unsubscribe/${encodeURIComponent(mailboxTestToken)}` : '/api/unsubscribe/direct', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload)
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.message || 'Please try again.');
  showUnsubscribed(data.message);
}

async function start() {
  await loadBranding();
  if (!token && !mailboxTestToken) {
    statusMark.className = 'status-mark is-ready';
    title.textContent = 'Unsubscribe from these emails';
    copy.textContent = 'Enter the email address you would like to unsubscribe.';
    legacyForm.hidden = false;
    return;
  }
  try { await unsubscribe(mailboxTestToken ? {} : { token }); }
  catch (error) { showError(error.message || 'Please try again.'); }
}

legacyForm.addEventListener('submit', async event => {
  event.preventDefault();
  unsubscribeSubmit.disabled = true;
  unsubscribeSubmit.textContent = 'Unsubscribing…';
  try { await unsubscribe({ email: email.value, tenantToken }); }
  catch (error) { showError(error.message || 'Please try again.'); }
  finally { unsubscribeSubmit.disabled = false; unsubscribeSubmit.textContent = 'Unsubscribe'; }
});

feedbackForm.addEventListener('change', () => {
  const selected = feedbackForm.elements.feedback.value;
  feedbackSubmit.disabled = !selected;
  otherWrap.hidden = selected !== 'other';
  if (selected !== 'other') feedbackText.value = '';
});

feedbackForm.addEventListener('submit', async event => {
  event.preventDefault();
  feedbackSubmit.disabled = true;
  feedbackSubmit.textContent = 'Sharing…';
  feedbackStatus.textContent = '';
  try {
    const response = await fetch(mailboxTestToken ? `/api/mailbox-test-tracking/feedback/${encodeURIComponent(mailboxTestToken)}` : '/api/unsubscribe/feedback', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...(mailboxTestToken ? {} : { token }), feedbackCode: feedbackForm.elements.feedback.value, feedbackText: feedbackText.value })
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.message || 'Please try again.');
    feedbackForm.querySelector('fieldset').disabled = true;
    feedbackText.disabled = true;
    feedbackSubmit.hidden = true;
    feedbackStatus.textContent = data.message;
    feedbackStatus.className = 'form-status is-success';
  } catch (error) {
    feedbackStatus.textContent = error.message || 'Feedback could not be saved. Please try again.';
    feedbackStatus.className = 'form-status is-error';
    feedbackSubmit.disabled = false;
    feedbackSubmit.textContent = 'Share feedback';
  }
});

retry.addEventListener('click', () => { retry.hidden = true; void start(); });
void start();
