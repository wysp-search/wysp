"""Imported first by every test module: turns off network connections and keeps saved files in a temp folder."""
import os
import socket
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

# No proxy either: the server's outside requests must hit the switched-off socket below.
for _k in [k for k in os.environ if k.lower() in ("http_proxy", "https_proxy", "all_proxy")]:
    del os.environ[_k]

_tmp = tempfile.mkdtemp(prefix="wysp-tests-")
os.environ.setdefault("CONFIG_PATH", os.path.join(_tmp, "config.json"))
os.environ.setdefault("REPORTS_PATH", os.path.join(_tmp, "reports.jsonl"))
os.environ.setdefault("KEYS_PATH", os.path.join(_tmp, "keys.json"))


_real_connect = socket.socket.connect


def _local_only(self, addr):
    if isinstance(addr, tuple) and addr[0] in ("127.0.0.1", "::1"):
        return _real_connect(self, addr)       # the test server in test_server.py
    raise OSError("network is off in unit tests")


socket.socket.connect = _local_only
