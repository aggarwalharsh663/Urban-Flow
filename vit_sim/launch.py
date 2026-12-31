# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
import os, webbrowser
os.chdir(os.path.dirname(os.path.abspath(__file__)))
class Handler(SimpleHTTPRequestHandler):
    def log_message(self,*args): pass
    def guess_type(self,path):
        return 'application/javascript' if path.endswith('.js') else super().guess_type(path)
with ThreadingHTTPServer(('127.0.0.1',0),Handler) as server:
    url='http://127.0.0.1:%d/index.html'%server.server_port
    print('Keep this window open. Ctrl+C stops the server.',url,flush=True)
    if not os.getenv('VIT_NO_OPEN'): webbrowser.open(url)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
