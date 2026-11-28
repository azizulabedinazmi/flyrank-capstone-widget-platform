"""Versioned widget bundle. The version is a hash of the file's content, so a release automatically means a new URL
(/static/widget.<hash>.js). That URL can be cached for a year as `immutable`; only the tiny loader has a short TTL."""

import hashlib
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "static"


class Bundle:
    def __init__(self, source: Path):
        self.js = source.read_bytes()
        self.version = hashlib.sha256(self.js).hexdigest()[:12]
        self.path = f"/static/widget.{self.version}.js"
        self.loader_js = self._loader().encode()

    def _loader(self) -> str:
        # Finds its own <script> tag, drops a mount point right after it, queues the widget id, and loads the
        # bundle once per page, from the same origin the loader came from.
        return (
            "/*! lead-capture loader */\n"
            "(function(d,w){var s=d.currentScript;if(!s)return;var u=new URL(s.src);"
            "var id=u.searchParams.get('id');if(!id)return;"
            "var m=d.createElement('div');m.setAttribute('data-lcp-widget',id);"
            "s.parentNode.insertBefore(m,s.nextSibling);"
            "var L=w.__LCP=w.__LCP||{api:u.origin,q:[]};L.q.push({id:id,mount:m});"
            "if(L.boot){L.boot();return}"
            "if(!d.querySelector('script[data-lcp-bundle]')){var b=d.createElement('script');"
            f"b.src=u.origin+'{self.path}';b.async=true;b.setAttribute('data-lcp-bundle','');"
            "d.head.appendChild(b)}})(document,window);\n"
        )


bundle = Bundle(STATIC / "widget.js")
