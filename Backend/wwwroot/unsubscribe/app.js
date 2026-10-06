const form = document.querySelector('#form');
const email = document.querySelector('#email');
const reason = document.querySelector('#reason');
const submit = document.querySelector('#submit');
const copy = document.querySelector('#copy');

const emailFromLink = new URLSearchParams(location.search).get('email');
if (emailFromLink) email.value = emailFromLink;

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
        tenantToken: new URLSearchParams(location.search).get('tenant')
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
