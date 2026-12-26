from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
import os

DIST = Path(__file__).parent / "frontend" / "dist"

class SPAHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(DIST), **kwargs)

    def do_GET(self):
        requested = self.translate_path(self.path)

        if not Path(requested).exists():
            self.path = "/index.html"

        super().do_GET()

server = ThreadingHTTPServer(("0.0.0.0", 5173), SPAHandler)
print("Frontend running at http://localhost:5173")
server.serve_forever()
