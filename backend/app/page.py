"""The files of the page, answered from memory.

A visitor asks for about twenty small files. Reading each from disk through the whole app cost so
much on a free server that 30 people opening the page together made live balls 1.4 seconds late.
"""
import gzip
import hashlib

TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".webmanifest": "application/manifest+json", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2",
         ".txt": "text/plain; charset=utf-8"}
# Browsers ask for a newer version every time, and the page may only run our own scripts.
HEADERS = {"cache-control": "no-cache", "vary": "accept-encoding", "x-content-type-options": "nosniff", "referrer-policy": "same-origin",
           "content-security-policy": "default-src 'self'; connect-src 'self' ws: wss:; img-src 'self' data:; "
                                      "style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'"}


class PageFiles:
    def __init__(self, app, folder):
        self.app, self.files = app, {}
        for file in folder.rglob("*"):
            if file.suffix in TYPES:
                self.files["/" + file.relative_to(folder).as_posix()] = self.prepare(file)
        self.files["/"] = self.files["/index.html"]

    @staticmethod
    def prepare(file):
        """(etag, headers and body as they are, headers and body compressed) for one file."""
        body, headers = file.read_bytes(), HEADERS | {"content-type": TYPES[file.suffix]}
        etag = f'"{hashlib.sha256(body).hexdigest()[:20]}"'
        packed = body if file.suffix in (".png", ".woff2") else gzip.compress(body, mtime=0)

        def lines(content, **more):
            both = headers | {"etag": etag, "content-length": str(len(content))} | more
            return [(name.replace("_", "-").encode(), value.encode()) for name, value in both.items()]
        return etag.encode(), (lines(body), body), (lines(packed, content_encoding="gzip") if packed is not body else lines(body), packed)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in ("GET", "HEAD") or scope["path"] not in self.files:
            return await self.app(scope, receive, send)
        etag, plain, packed = self.files[scope["path"]]
        asked = dict(scope["headers"])
        headers, body = packed if b"gzip" in asked.get(b"accept-encoding", b"") else plain
        if etag in asked.get(b"if-none-match", b""):  # the browser already has this version
            status, body, headers = 304, b"", [line for line in headers if line[0] not in (b"content-length", b"content-encoding")]
        else:
            status = 200
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": b"" if scope["method"] == "HEAD" else body})
