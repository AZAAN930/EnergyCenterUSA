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
type CredentialField = 'host' | 'port' | 'username' | 'password' | 'tls';
type ProtocolValues = Partial<Record<CredentialField, string>>;

const FIELD_PATTERN = '(host|port|username|user name|password|tls|security|encryption)';
const FIELD_LINE = new RegExp(`^(?:(smtp|imap)\\s+)?${FIELD_PATTERN}\\s*(?::|=|-)??\\s*(.*)$`, 'i');

function cleanCell(value: string): string {
  return value
    .replace(/\*\*/g, '')
    .replace(/^[|\s]+|[|\s]+$/g, '')
    .trim();
}

function fieldName(value: string): CredentialField {
  const normalized = value.toLowerCase().replace(/\s+/g, '');
  if (normalized === 'username') return 'username';
  if (normalized === 'security' || normalized === 'encryption') return 'tls';
  return normalized as CredentialField;
}

function parsePort(value: string | undefined): number | null {
  if (!value || !/^\d{1,5}$/.test(value.trim())) return null;
  const port = Number(value);
  return port >= 1 && port <= 65535 ? port : null;
}

function securityFrom(
  protocol: Protocol,
  port: number,
  value: string | undefined,
): MailboxSecurity | null {
  const normalized = value?.trim().toLowerCase().replace(/[\s_-]+/g, '') ?? '';
  if (['false', 'no', 'off', 'none', 'disabled', '0'].includes(normalized)) return null;
  if (normalized.includes('starttls')) return 'starttls';
  if (normalized.includes('ssl') || normalized.includes('tls') || ['true', 'yes', 'on', 'enabled', '1'].includes(normalized)) {
    return port === 465 || port === 993 ? 'ssl_tls' : 'starttls';
  }
  if (!normalized) return (protocol === 'imap' && port === 993) || (protocol === 'smtp' && port === 465)
    ? 'ssl_tls'
    : 'starttls';
  return null;
}

function parseColumn(cells: string[]): ProtocolValues {
  const values: ProtocolValues = {};
  let pending: CredentialField | null = null;
  for (const rawCell of cells) {
    const cell = cleanCell(rawCell);
    if (!cell) continue;
    const match = cell.match(FIELD_LINE);
    if (match) {
      const field = fieldName(match[2]);
      const inlineValue = cleanCell(match[3] ?? '');
      if (inlineValue) values[field] = inlineValue;
      else pending = field;
      continue;
    }
    if (pending) {
      values[pending] = cell;
      pending = null;
    }
  }
  return values;
}

function tryParseColumns(lines: string[]): Record<Protocol, ProtocolValues> | null {
  const headerIndex = lines.findIndex((line) => /\bsmtp\b/i.test(line) && /\bimap\b/i.test(line));
  if (headerIndex < 0) return null;
  const headerCells = lines[headerIndex].split(/\t+|\s{2,}|\s*\|\s*/).map(cleanCell).filter(Boolean);
  const smtpIndex = headerCells.findIndex((cell) => /^smtp$/i.test(cell));
  const imapIndex = headerCells.findIndex((cell) => /^imap$/i.test(cell));
  if (smtpIndex < 0 || imapIndex < 0 || smtpIndex === imapIndex) return null;

  const columns: Record<Protocol, string[]> = { smtp: [], imap: [] };
  let usableRows = 0;
  for (const line of lines.slice(headerIndex + 1)) {
    const cells = line.split(/\t+|\s{2,}|\s*\|\s*/).map(cleanCell);
    if (cells.length <= Math.max(smtpIndex, imapIndex)) continue;
    columns.smtp.push(cells[smtpIndex]);
    columns.imap.push(cells[imapIndex]);
    usableRows += 1;
  }
  if (!usableRows) return null;
  const parsed = { smtp: parseColumn(columns.smtp), imap: parseColumn(columns.imap) };
  return parsed.smtp.host && parsed.imap.host ? parsed : null;
}

function parseLinear(lines: string[]): Record<Protocol, ProtocolValues> {
  const values: Record<Protocol, ProtocolValues> = { smtp: {}, imap: {} };
  const unassigned: Record<CredentialField, string[]> = { host: [], port: [], username: [], password: [], tls: [] };
  const combinedHeader = lines.find((line) => /\bsmtp\b/i.test(line) && /\bimap\b/i.test(line));
  const protocolOrder: Protocol[] = combinedHeader && combinedHeader.toLowerCase().indexOf('imap') < combinedHeader.toLowerCase().indexOf('smtp')
    ? ['imap', 'smtp']
    : ['smtp', 'imap'];
  let activeProtocol: Protocol | null = null;
  let pending: { field: CredentialField; protocol: Protocol | null } | null = null;

  for (const rawLine of lines) {
    const line = cleanCell(rawLine);
    if (!line) continue;
    if (/^smtp(?:\s+settings?)?$/i.test(line)) { activeProtocol = 'smtp'; pending = null; continue; }
    if (/^imap(?:\s+settings?)?$/i.test(line)) { activeProtocol = 'imap'; pending = null; continue; }
    if (/\bsmtp\b/i.test(line) && /\bimap\b/i.test(line)) { activeProtocol = null; pending = null; continue; }

    const match = line.match(FIELD_LINE);
    if (match) {
      const protocol = (match[1]?.toLowerCase() as Protocol | undefined) ?? activeProtocol;
      const field = fieldName(match[2]);
      const inlineValue = cleanCell(match[3] ?? '');
      if (inlineValue) {
        if (protocol) values[protocol][field] = inlineValue;
        else unassigned[field].push(inlineValue);
        pending = null;
      } else {
        pending = { field, protocol };
      }
      continue;
    }

    if (pending) {
      if (pending.protocol) values[pending.protocol][pending.field] = line;
      else unassigned[pending.field].push(line);
      pending = null;
    }
  }

  for (const field of Object.keys(unassigned) as CredentialField[]) {
    unassigned[field].forEach((value, index) => {
      const protocol = protocolOrder[index];
      if (protocol && !values[protocol][field]) values[protocol][field] = value;
    });
  }
  return values;
}

export function parseMailboxCredentials(raw: string): MailboxCredentialsParseResult {
  const lines = raw
    .replace(/\r/g, '')
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean);
  if (!lines.length) return { ok: false, message: 'Paste the SMTP and IMAP credential block first.' };

  const values = tryParseColumns(lines) ?? parseLinear(lines);
  const missing: string[] = [];
  for (const protocol of ['smtp', 'imap'] as const) {
    for (const field of ['host', 'port', 'username', 'password'] as const) {
      if (!values[protocol][field]?.trim()) missing.push(`${protocol.toUpperCase()} ${field}`);
    }
  }
  if (missing.length) {
    return { ok: false, message: `Could not find ${missing.join(', ')}. Paste the complete SMTP and IMAP block.` };
  }

  const smtpPort = parsePort(values.smtp.port);
  const imapPort = parsePort(values.imap.port);
  if (!smtpPort || !imapPort) return { ok: false, message: 'SMTP and IMAP ports must be between 1 and 65535.' };
  const smtpSecurity = securityFrom('smtp', smtpPort, values.smtp.tls);
  const imapSecurity = securityFrom('imap', imapPort, values.imap.tls);
  if (!smtpSecurity || !imapSecurity) {
    return { ok: false, message: 'TLS must be enabled for both SMTP and IMAP connections.' };
  }

  const smtpUsername = values.smtp.username!.trim();
  const imapUsername = values.imap.username!.trim();
  const smtpPassword = values.smtp.password!;
  const imapPassword = values.imap.password!;
  const emailAddress = [smtpUsername, imapUsername].find((value) => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value)) ?? '';
  return {
    ok: true,
    credentials: {
      emailAddress,
      smtpHost: values.smtp.host!.trim(),
      smtpPort,
      smtpSecurity,
      smtpUsername,
      smtpPassword,
      imapHost: values.imap.host!.trim(),
      imapPort,
      imapSecurity,
      imapUsername,
      imapPassword,
      useImapCredentials: smtpUsername === imapUsername && smtpPassword === imapPassword,
    },
  };
}
