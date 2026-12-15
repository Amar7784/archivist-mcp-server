"""Run the server: `python -m archivist` (stdio) or `python -m archivist --transport http`."""
from __future__ import annotations

import argparse
import os
import sys


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="archivist", description="Archivist MCP server")
    p.add_argument("--transport", choices=["stdio", "http"], default=os.environ.get("ARCHIVIST_TRANSPORT", "stdio"))
    p.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    p.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    p.add_argument("--role", help="reader, contributor or reviewer (env ARCHIVIST_ROLE)")
    p.add_argument("--actor", help="name recorded in the audit log (env ARCHIVIST_ACTOR)")
    p.add_argument("--kb-dir", help="folder of Markdown documents (env ARCHIVIST_KB_DIR)")
    p.add_argument("--state-dir", help="folder for notes, drafts and the audit log (env ARCHIVIST_STATE_DIR)")
    args = p.parse_args(argv)
    for flag, env in (("role", "ARCHIVIST_ROLE"), ("actor", "ARCHIVIST_ACTOR"), ("kb_dir", "ARCHIVIST_KB_DIR"), ("state_dir", "ARCHIVIST_STATE_DIR")):
        if getattr(args, flag):
            os.environ[env] = getattr(args, flag)

    from .config import Settings
    from .server import build_server

    settings = Settings()
    try:
        server = build_server(settings)
    except ValueError as e:
        sys.exit(f"archivist: {e}")

    if args.transport == "stdio":
        server.run("stdio")
    else:
        import uvicorn

        from .http import build_http_app

        try:
            app = build_http_app(server, settings, args.host)
        except ValueError as e:
            sys.exit(f"archivist: {e}")
        uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
