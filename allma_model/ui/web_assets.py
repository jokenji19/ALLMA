"""Offline CSS bundle for the Android WebView's synthetic HTTPS origin."""
import base64
import re
from pathlib import Path


def configure_webview(settings):
    """Mandatory isolation for the bundled document; errors must stop loading."""
    settings.setJavaScriptEnabled(True)
    settings.setDomStorageEnabled(True)
    settings.setAllowFileAccess(False)
    settings.setAllowContentAccess(False)
    settings.setBlockNetworkLoads(True)
    if (settings.getAllowFileAccess() or settings.getAllowContentAccess()
            or not settings.getBlockNetworkLoads()):
        raise RuntimeError('WebView isolation unavailable')


def isolate_document(html):
    # Event attributes are still used by the local UI. Inline scripts/styles
    # stay supported; remote scripts, network, frames and plugins do not.
    policy = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
              "img-src data:; font-src data:; media-src data:; connect-src 'none'; object-src 'none'; "
              "frame-src 'none'; base-uri 'none'; form-action 'none'")
    return html.replace('<head>', '<head><meta http-equiv="Content-Security-Policy" content="'+policy+'">', 1)


def inline_stylesheets(html, asset_dir):
    """Preserve document stylesheet order and embed local font resources."""
    root = Path(asset_dir).resolve()

    def local_path(name):
        path = (root / name.split('?', 1)[0]).resolve()
        if not path.is_relative_to(root):
            raise ValueError('Asset outside web directory')
        return path

    def font(match):
        name = match.group(1)
        data = base64.b64encode(local_path(name).read_bytes()).decode('ascii')
        return "url('data:font/woff2;base64," + data + "')"

    def sheet(match):
        tag = match.group(0)
        href = re.search(r'href=[\"\']([^\"\']+)[\"\']', tag, re.I)
        if not href:
            raise ValueError('Stylesheet without href')
        css = local_path(href.group(1)).read_text(encoding='utf-8')
        css = re.sub(r"url\(['\"]?(fonts/[^'\")]+\.woff2)['\"]?\)", font, css)
        return '<style>' + css + '</style>'

    html = re.sub(r'<link[^>]+rel=[\"\']stylesheet[\"\'][^>]*>', sheet, html, flags=re.I)
    def image(match):
        path = local_path(match.group(2))
        data = base64.b64encode(path.read_bytes()).decode('ascii')
        return f'{match.group(1)}data:image/{path.suffix[1:].lower()};base64,{data}{match.group(3)}'
    return re.sub(r'(<img\b[^>]*\bsrc=[\"\'])(images/[^\"\']+\.(?:png|webp))([\"\'])', image, html, flags=re.I)
