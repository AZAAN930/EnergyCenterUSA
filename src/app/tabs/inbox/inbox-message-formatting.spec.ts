import { formatInboxMessage } from './inbox-message-formatting';

describe('Inbox message formatting', () => {
  it('keeps the campaign HTML separate from the new reply', () => {
    const content = formatInboxMessage(
      'Sure\n\nOn Monday wrote:\n> Hi Hassan,\n> Get the guide',
      '<div>Sure</div><div class="gmail_quote"><div>On Monday wrote:</div><blockquote><p>Hi Hassan,</p><p><strong>Get the guide</strong></p></blockquote></div>',
    );

    expect(content.currentHtml).toBe('<div>Sure</div>');
    expect(content.quotedHtml).toBe('<p>Hi Hassan,</p><p><strong>Get the guide</strong></p>');
  });

  it('preserves plain-text paragraphs when HTML is unavailable', () => {
    const content = formatInboxMessage('Hi,\n\nFirst line\nSecond line', null);

    expect(content.currentHtml).toBe('<p>Hi,</p><p>First line<br>Second line</p>');
    expect(content.quotedHtml).toBe('');
  });
});
