"""
    python -m collect [--config FILE] [--host 127.0.0.1] [--port 8826]

    Contribution server, on a local address only: the site server (server/serve.py) relays the public routes to it.
    No access log, no Server header.
"""
import argparse
import sys

import settings

settings.load()

import uvicorn  # noqa: E402

parser = argparse.ArgumentParser(prog="python -m collect")
parser.add_argument("--host", default="127.0.0.1")
parser.add_argument("--port", type=int, default=8826)
args = parser.parse_args(settings.strip_config_args(sys.argv[1:]))
uvicorn.run("collect.server:app", host=args.host, port=args.port, access_log=False, server_header=False,
            proxy_headers=False, log_level="warning")
