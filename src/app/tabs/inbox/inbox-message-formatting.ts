import { campaignPlainTextToHtml } from '../campaigns/campaign-body-formatting';

export interface InboxMessageContent {
  currentHtml: string;
  quotedHtml: string;
}

export function formatInboxMessage(body: string, htmlBody: string | null): InboxMessageContent {
  const plain = splitPlainMessage(body);
  if (!htmlBody?.trim()) return {
    currentHtml: plainTextHtml(plain.current),
    quotedHtml: plainTextHtml(plain.quoted),
  };

  const template = document.createElement('template');
  template.innerHTML = htmlBody;
  const quoted = template.content.querySelector<HTMLElement>('blockquote')
    ?? template.content.querySelector<HTMLElement>('.gmail_quote, .gmail_extra, [data-skiff-mail]');
  if (!quoted) return {
    currentHtml: htmlBody,
    quotedHtml: plainTextHtml(plain.quoted),
  };

  const quotedHtml = quoted.innerHTML.trim();
  const previous = quoted.previousElementSibling;
  if (previous?.textContent?.trim().match(/^On .+wrote:$/i)) previous.remove();
  const quoteContainer = quoted.closest<HTMLElement>('.gmail_quote, .gmail_extra, [data-skiff-mail]');
  (quoteContainer ?? quoted).remove();

  return {
    currentHtml: template.innerHTML.trim() || plainTextHtml(plain.current),
    quotedHtml: quotedHtml || plainTextHtml(plain.quoted),
  };
}

function plainTextHtml(value: string): string {
  return value ? campaignPlainTextToHtml(value) : '';
}

function splitPlainMessage(body: string): { current: string; quoted: string } {
  const normalized = body.replace(/\r\n/g, '\n').trim();
  const separator = normalized.search(/\nOn [\s\S]{0,220}?wrote:\s*\n/i);
  if (separator < 0) return { current: normalized, quoted: '' };
  const quotedStart = normalized.indexOf('\n', separator + 1);
  return {
    current: normalized.slice(0, separator).trim(),
    quoted: normalized.slice(quotedStart + 1).replace(/^>\s?/gm, '').trim(),
  };
}
