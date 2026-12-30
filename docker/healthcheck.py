"""Ask the local server for /healthz/ with a host name that it accepts."""

import os
import urllib.request

host = os.environ.get("ALLOWED_HOSTS", "").split(",")[0].lstrip(".") or "localhost"
request = urllib.request.Request("http://127.0.0.1:8000/healthz/", headers={"Host": host})
urllib.request.urlopen(request, timeout=4)  # noqa: S310 - fixed local address
