const elements = {
  rows: document.querySelector('#rows'), status: document.querySelector('#status'),
  table: document.querySelector('.table-wrap'), count: document.querySelector('#count'),
  search: document.querySelector('#search'), cargo: document.querySelector('#cargo'),
  state: document.querySelector('#state'), refresh: document.querySelector('#refresh'),
  export: document.querySelector('#export'),
  phoneType: document.querySelector('#phoneType'),
  minPowerUnits: document.querySelector('#minPowerUnits'),
  maxPowerUnits: document.querySelector('#maxPowerUnits'),
};
let carriers = [];
let visibleCarriers = [];
const clean = value => value || '—';

function displayDate(value) {
  return value?.length === 8 ? `${value.slice(4, 6)}/${value.slice(6, 8)}/${value.slice(0, 4)}` : '—';
}

function render() {
  const term = elements.search.value.trim().toLowerCase();
  visibleCarriers = carriers.filter(carrier => {
    const haystack = `${carrier.legalName} ${carrier.dbaName || ''} ${carrier.dotNumber} ${carrier.mcNumber || ''} ${carrier.city || ''} ${carrier.state || ''}`.toLowerCase();
    return (!term || haystack.includes(term)) && (!elements.cargo.value || carrier.cargo === elements.cargo.value) && (!elements.state.value || carrier.state === elements.state.value);
  });
  elements.rows.innerHTML = visibleCarriers.map(carrier => `<tr>
    <td><strong>${clean(carrier.dbaName || carrier.legalName)}</strong><small>${carrier.dbaName ? carrier.legalName : ''}</small></td>
    <td>USDOT ${carrier.dotNumber}<small>${clean(carrier.mcNumber)}</small></td>
    <td>${clean(carrier.city)}, ${clean(carrier.state)}</td>
    <td><strong>${carrier.powerUnits}</strong> power units<small>${carrier.drivers} drivers</small></td>
    <td><span class="badge">${carrier.cargo}</span></td>
    <td class="contact"><strong>${clean(carrier.officer)}</strong>${carrier.email ? `<a href="mailto:${carrier.email}">${carrier.email}</a>` : '<small>No public email</small>'}</td>
    <td class="contact">${carrier.phone ? `<a href="tel:${carrier.phone}">${carrier.phone}</a>` : '<small>No office phone</small>'}</td>
    <td class="contact">${carrier.cellPhone ? `<a href="tel:${carrier.cellPhone}">${carrier.cellPhone}</a>` : '<small>No mobile phone</small>'}</td>
    <td>${displayDate(carrier.mcs150Date)}</td>
  </tr>`).join('');
  elements.count.textContent = `${visibleCarriers.length} shown / ${carriers.length} loaded`;
  elements.export.disabled = visibleCarriers.length === 0;
}

function csvCell(value) {
  let text = value == null ? '' : String(value);
  if (/^[=+\-@]/.test(text)) text = `'${text}`;
  return `"${text.replace(/"/g, '""')}"`;
}

function exportExcel() {
  const columns = [
    ['Legal Name', 'legalName'], ['DBA Name', 'dbaName'], ['USDOT', 'dotNumber'],
    ['MC Number', 'mcNumber'], ['City', 'city'], ['State', 'state'],
    ['Power Units', 'powerUnits'], ['Drivers', 'drivers'], ['Cargo', 'cargo'],
    ['Contact', 'officer'], ['Email', 'email'], ['Office Phone', 'phone'],
    ['Mobile Phone', 'cellPhone'], ['MCS-150 Date', 'mcs150Date'],
  ];
  const rows = [columns.map(([label]) => csvCell(label)).join(',')];
  visibleCarriers.forEach(carrier => rows.push(columns.map(([, key]) => csvCell(carrier[key])).join(',')));
  const blob = new Blob([`\uFEFF${rows.join('\r\n')}`], { type: 'text/csv;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = `fmcsa-carriers-${new Date().toISOString().slice(0, 10)}.csv`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

async function load() {
  const minimum = Number(elements.minPowerUnits.value), maximum = Number(elements.maxPowerUnits.value);
  elements.maxPowerUnits.setCustomValidity(minimum > maximum ? 'Maximum must be at least the minimum.' : '');
  if (!elements.minPowerUnits.reportValidity() || !elements.maxPowerUnits.reportValidity()) return;
  carriers = []; visibleCarriers = []; render();
  elements.phoneType.disabled = true;
  elements.minPowerUnits.disabled = true; elements.maxPowerUnits.disabled = true;
  elements.refresh.disabled = true; elements.status.hidden = false; elements.table.hidden = true;
  elements.status.textContent = 'Loading carriers from FMCSA…';
  try {
    const response = await fetch(`/api/carriers?limit=100&phoneType=${encodeURIComponent(elements.phoneType.value)}&minPowerUnits=${minimum}&maxPowerUnits=${maximum}`, { cache: 'no-store' });
    if (!response.ok) throw new Error((await response.json()).message);
    const batch = await response.json();
    const hasPhone = value => /^(?:1)?[2-9]\d{2}[2-9]\d{6}$/.test(String(value ?? '').replace(/\D/g, ''));
    carriers = batch.filter(carrier => elements.phoneType.value === 'both'
      ? hasPhone(carrier.phone) && hasPhone(carrier.cellPhone)
      : hasPhone(elements.phoneType.value === 'office' ? carrier.phone : carrier.cellPhone));
    const states = [...new Set(carriers.map(x => x.state).filter(Boolean))].sort();
    elements.state.innerHTML = '<option value="">All states</option>' + states.map(x => `<option>${x}</option>`).join('');
    elements.status.hidden = carriers.length === 100;
    elements.status.textContent = carriers.length < 100 ? `Found ${carriers.length} new leads matching your fleet and phone requirements. No more unused matches were available. Widen the fleet range for more leads.` : '';
    elements.table.hidden = false; render();
  } catch (error) {
    elements.status.textContent = `${error.message} Try again.`;
  } finally { elements.refresh.disabled = false; elements.phoneType.disabled = false; elements.minPowerUnits.disabled = false; elements.maxPowerUnits.disabled = false; }
}

[elements.search, elements.cargo, elements.state].forEach(element => element.addEventListener('input', render));
elements.refresh.textContent = 'Get new batch';
elements.refresh.addEventListener('click', load);
elements.phoneType.addEventListener('change', load);
elements.export.addEventListener('click', exportExcel);
load();
