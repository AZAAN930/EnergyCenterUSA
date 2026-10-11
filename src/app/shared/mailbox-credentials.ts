export type MailboxSecurity = 'ssl_tls' | 'starttls';

export interface ParsedMailboxCredentials {
  emailAddress: string;
  imapHost: string;
  imapPort: number;
  imapSecurity: MailboxSecurity;
  imapUsername: string;
  imapPassword: string;
  smtpHost: string;
  smtpPort: number;
  smtpSecurity: MailboxSecurity;
  smtpUsername: string;
  smtpPassword: string;
  useImapCredentials: boolean;
}

export type MailboxCredentialsParseResult =
  | { ok: true; credentials: ParsedMailboxCredentials }
  | { ok: false; message: string };

type Protocol = 'smtp' | 'imap';
type Field = 'host' | 'port' | 'username' | 'password' | 'tls';
type Values = Partial<Record<Field, string>>;

const FIELD_LINE = /^(?:(smtp|imap)\s+)?(host|port|user\s*name|password|tls|security|encryption)(?:\s*(?::|=|-)\s*(.+)|\s+(.+))?$/i;

function clean(value: string): string {
  return value.replace(/\*\*/g, '').replace(/^[|\s]+|[|\s]+$/g, '').trim();
}

function fieldName(value: string): Field {
  const normalized = value.toLowerCase().replace(/\s+/g, '');
  return normalized === 'security' || normalized === 'encryption' ? 'tls' : normalized as Field;
}

function parseCells(cells: string[]): Values {
  const result: Values = {};
  let pending: Field | null = null;
  for (const raw of cells) {
    const cell = clean(raw);
    if (!cell) continue;
    const match = cell.match(FIELD_LINE);
    if (match) {
      const field = fieldName(match[2]);
      const inline = clean(match[3] ?? match[4] ?? '');
      if (inline) result[field] = inline;
      else pending = field;
    } else if (pending) {
      result[pending] = cell;
      pending = null;
    }
  }
  return result;
}

function parseColumns(lines: string[]): Record<Protocol, Values> | null {
  const header = lines.findIndex((line) => /\bsmtp\b/i.test(line) && /\bimap\b/i.test(line));
  if (header < 0) return null;
  const split = (line: string) => line.split(/\t+|\s{2,}|\s*\|\s*/).map(clean);
  const headings = split(lines[header]);
  const smtp = headings.findIndex((cell) => /^smtp$/i.test(cell));
  const imap = headings.findIndex((cell) => /^imap$/i.test(cell));
  if (smtp < 0 || imap < 0 || smtp === imap) return null;
  const columns: Record<Protocol, string[]> = { smtp: [], imap: [] };
  for (const line of lines.slice(header + 1)) {
    const cells = split(line);
    if (cells.length <= Math.max(smtp, imap)) continue;
    columns.smtp.push(cells[smtp]);
    columns.imap.push(cells[imap]);
  }
  const parsed = { smtp: parseCells(columns.smtp), imap: parseCells(columns.imap) };
  return parsed.smtp.host && parsed.imap.host ? parsed : null;
}

function parseLinear(lines: string[]): Record<Protocol, Values> {
  const result: Record<Protocol, Values> = { smtp: {}, imap: {} };
  const unassigned: Record<Field, string[]> = { host: [], port: [], username: [], password: [], tls: [] };
  const header = lines.find((line) => /\bsmtp\b/i.test(line) && /\bimap\b/i.test(line));
  const order: Protocol[] = header && header.toLowerCase().indexOf('imap') < header.toLowerCase().indexOf('smtp')
    ? ['imap', 'smtp'] : ['smtp', 'imap'];
  let protocol: Protocol | null = null;
  let pending: { field: Field; protocol: Protocol | null } | null = null;
  for (const raw of lines) {
    const line = clean(raw);
    if (/^smtp(?:\s+settings?)?$/i.test(line)) { protocol = 'smtp'; pending = null; continue; }
    if (/^imap(?:\s+settings?)?$/i.test(line)) { protocol = 'imap'; pending = null; continue; }
    if (/\bsmtp\b/i.test(line) && /\bimap\b/i.test(line)) { protocol = null; pending = null; continue; }
    const match = line.match(FIELD_LINE);
    if (match) {
      const target = (match[1]?.toLowerCase() as Protocol | undefined) ?? protocol;
      const field = fieldName(match[2]);
      const inline = clean(match[3] ?? match[4] ?? '');
      if (inline) target ? result[target][field] = inline : unassigned[field].push(inline);
      pending = inline ? null : { field, protocol: target };
    } else if (pending) {
      pending.protocol ? result[pending.protocol][pending.field] = line : unassigned[pending.field].push(line);
      pending = null;
    }
  }
  for (const field of Object.keys(unassigned) as Field[]) {
    unassigned[field].forEach((value, index) => {
      const target = order[index];
      if (target && !result[target][field]) result[target][field] = value;
    });
  }
  return result;
}

function port(value: string | undefined): number | null {
  const parsed = value && /^\d{1,5}$/.test(value.trim()) ? Number(value) : 0;
  return parsed >= 1 && parsed <= 65535 ? parsed : null;
}

function security(protocol: Protocol, connectionPort: number, raw: string | undefined): MailboxSecurity | null {
  const value = raw?.toLowerCase().replace(/[\s_-]+/g, '') ?? '';
  if (['false', 'no', 'off', 'none', 'disabled', '0'].includes(value)) return null;
  if (value.includes('starttls')) return 'starttls';
  if (!value || value.includes('ssl') || value.includes('tls') || ['true', 'yes', 'on', 'enabled', '1'].includes(value)) {
    return (protocol === 'imap' && connectionPort === 993) || (protocol === 'smtp' && connectionPort === 465)
      ? 'ssl_tls' : 'starttls';
  }
  return null;
}

export function parseMailboxCredentials(raw: string): MailboxCredentialsParseResult {
  const lines = raw.replace(/\r/g, '').split('\n').map((line) => line.trim()).filter(Boolean);
  if (!lines.length) return { ok: false, message: 'Paste the SMTP and IMAP credential block first.' };
  const values = parseColumns(lines) ?? parseLinear(lines);
  const missing: string[] = [];
  for (const protocol of ['smtp', 'imap'] as const) {
    for (const field of ['host', 'port', 'username', 'password'] as const) {
      if (!values[protocol][field]?.trim()) missing.push(`${protocol.toUpperCase()} ${field}`);
    }
  }
  if (missing.length) return { ok: false, message: `Could not find ${missing.join(', ')}. Paste the complete SMTP and IMAP block.` };
  const smtpPort = port(values.smtp.port);
  const imapPort = port(values.imap.port);
  if (!smtpPort || !imapPort) return { ok: false, message: 'SMTP and IMAP ports must be between 1 and 65535.' };
  const smtpSecurity = security('smtp', smtpPort, values.smtp.tls);
  const imapSecurity = security('imap', imapPort, values.imap.tls);
  if (!smtpSecurity || !imapSecurity) return { ok: false, message: 'TLS must be enabled for both SMTP and IMAP connections.' };
  const smtpUsername = values.smtp.username!.trim();
  const imapUsername = values.imap.username!.trim();
  const smtpPassword = values.smtp.password!;
  const imapPassword = values.imap.password!;
  return { ok: true, credentials: {
    emailAddress: [smtpUsername, imapUsername].find((value) => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value)) ?? '',
    smtpHost: values.smtp.host!.trim(), smtpPort, smtpSecurity, smtpUsername, smtpPassword,
    imapHost: values.imap.host!.trim(), imapPort, imapSecurity, imapUsername, imapPassword,
    useImapCredentials: smtpUsername === imapUsername && smtpPassword === imapPassword,
  }};
}
