const allowedTags = new Set(['A', 'BR', 'DIV', 'EM', 'I', 'LI', 'OL', 'P', 'STRONG', 'U', 'UL']);

function escapeHtml(value: string): string {
  return value.replace(/[&<>"']/g, (character) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  })[character]!);
}

function safeNodeHtml(node: Node): string {
  if (node.nodeType === Node.TEXT_NODE) return escapeHtml(node.textContent ?? '');
  if (!(node instanceof HTMLElement)) return '';
  if (node.matches('script,style,iframe,object,embed')) return '';
  const content = Array.from(node.childNodes).map(safeNodeHtml).join('');
  if (!allowedTags.has(node.tagName)) return content;
  if (node.tagName === 'BR') return '<br>';
  if (node.tagName === 'DIV') return `<p>${content}</p>`;
  if (node.tagName === 'A') {
    const href = node.getAttribute('href') ?? '';
    try {
      const url = new URL(href);
      return url.protocol === 'http:' || url.protocol === 'https:'
        ? `<a href="${escapeHtml(url.href)}">${content}</a>`
        : content;
    } catch {
      return content;
    }
  }
  return `<${node.tagName.toLowerCase()}>${content}</${node.tagName.toLowerCase()}>`;
}

export function campaignPlainTextToHtml(value: string): string {
  return value.replace(/\r\n?/g, '\n').split(/\n{2,}/).map((paragraph) =>
    `<p>${escapeHtml(paragraph).replace(/\n/g, '<br>')}</p>`,
  ).join('');
}

export function campaignPastedHtml(value: string): string {
  const template = document.createElement('template');
  template.innerHTML = value;
  return Array.from(template.content.childNodes).map(safeNodeHtml).join('').trim();
}

export function campaignHtmlToPlainText(value: string): string {
  const textarea = document.createElement('textarea');
  textarea.innerHTML = value
    .replace(/<br\s*\/?>/gi, '\n')
    .replace(/<\/(p|div|li)>/gi, '\n')
    .replace(/<[^>]+>/g, '');
  return textarea.value.replace(/\n{3,}/g, '\n\n').trim();
}
