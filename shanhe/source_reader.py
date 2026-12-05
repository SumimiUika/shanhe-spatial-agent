"""Bounded reading of public HTML and text-bearing PDF sources."""

from __future__ import annotations

import ipaddress
import json
import socket
from html.parser import HTMLParser
from io import BytesIO
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


def public_url(url):
    parsed = urlsplit(url)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or parsed.port not in (None, 443):
        raise ValueError('Provide a public HTTPS source URL')
    addresses = socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(address[4][0]).is_global for address in addresses):
        raise ValueError('The source host must resolve to public addresses')
    return url


class PublicRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, file, code, message, headers, new_url):
        return super().redirect_request(request, file, code, message, headers, public_url(new_url))


class ArticleText(HTMLParser):
    excluded = {'script', 'style', 'noscript', 'footer', 'nav', 'svg', 'form'}
    blocks = {'p', 'article', 'br', 'h1', 'h2', 'h3', 'li', 'section'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.values = []
        self.skip = 0

    def handle_starttag(self, tag, _):
        if tag in self.excluded:
            self.skip += 1
        elif not self.skip and tag in self.blocks:
            self.values.append('\n')

    def handle_endtag(self, tag):
        if tag in self.excluded and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.values.append(data.strip())


def read_source(url, max_pages=8):
    if not 1 <= max_pages <= 16:
        raise ValueError('max_pages must be between 1 and 16')
    request = Request(public_url(url), headers={'User-Agent': 'ShanheYouji/1.0 (historical-geography source reader)', 'Accept': 'text/html, application/pdf, text/plain, application/json'})
    with build_opener(PublicRedirect).open(request, timeout=18) as response:
        source = response.geturl()
        media = response.headers.get_content_type()
        is_pdf = media == 'application/pdf' or source.lower().split('?')[0].endswith('.pdf')
        limit = 12_000_000 if is_pdf else 1_800_000
        body = response.read(limit + 1)
    if len(body) > limit:
        raise ValueError('Source exceeds the reading limit')
    if is_pdf or body.startswith(b'%PDF'):
        from pypdf import PdfReader

        pdf = PdfReader(BytesIO(body))
        pages = [{'page': index + 1, 'text': (page.extract_text() or '')[:1600]} for index, page in enumerate(pdf.pages[:max_pages])]
        return {'source': source, 'kind': 'pdf_text', 'page_count': len(pdf.pages), 'pages': pages,
                'has_text': any(page['text'] for page in pages)}
    if media == 'text/html':
        reader = ArticleText()
        reader.feed(body.decode('utf-8', errors='replace'))
        text = '\n'.join(' '.join(line.split()) for line in ' '.join(reader.values).splitlines() if line.strip())
        return {'source': source, 'kind': 'web_text', 'text': text[:9000]}
    if media == 'application/json':
        return {'source': source, 'kind': 'metadata', 'text': json.dumps(json.loads(body), ensure_ascii=False)[:9000]}
    if media.startswith('text/'):
        return {'source': source, 'kind': 'plain_text', 'text': body.decode('utf-8', 'replace')[:9000]}
    raise ValueError(f'Unsupported source media type: {media}')
