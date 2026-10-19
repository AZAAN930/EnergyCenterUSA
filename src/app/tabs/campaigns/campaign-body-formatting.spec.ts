import {
  campaignHtmlToPlainText,
  campaignPastedHtml,
  campaignPlainTextToHtml,
} from './campaign-body-formatting';

describe('campaign body formatting', () => {
  it('preserves plain-text paragraphs and line breaks as HTML', () => {
    expect(campaignPlainTextToHtml('Hi,\n\nFirst line\nSecond line')).toBe(
      '<p>Hi,</p><p>First line<br>Second line</p>',
    );
  });

  it('escapes plain text instead of treating it as HTML', () => {
    expect(campaignPlainTextToHtml('Hi <script>alert(1)</script>')).toBe(
      '<p>Hi &lt;script&gt;alert(1)&lt;/script&gt;</p>',
    );
  });

  it('keeps safe pasted HTML and removes executable content', () => {
    expect(campaignPastedHtml(
      '<p>Hello <strong>there</strong><script>alert(1)</script></p>',
    )).toBe('<p>Hello <strong>there</strong></p>');
  });

  it('creates the matching plain-text body', () => {
    expect(campaignHtmlToPlainText('<p>Hi &amp; welcome</p><p>Book<br>today</p>')).toBe(
      'Hi & welcome\nBook\ntoday',
    );
  });
});
