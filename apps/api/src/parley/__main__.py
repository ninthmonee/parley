"""Canonical command line entry point for ``python -m parley``."""

import argparse
import os

import uvicorn

from parley.cli import reset_password


def build_parser():
    parser = argparse.ArgumentParser(prog='parley', description='Parley — English conversation rehearsal')
    parser.add_argument('command', nargs='?', choices=('serve', 'reset-password'), default='serve')
    parser.add_argument('username', nargs='?')
    parser.add_argument('--host', default=os.environ.get('PARLEY_HOST', '127.0.0.1'))
    parser.add_argument('--port', type=int, default=int(os.environ.get('PARLEY_PORT', 8780)))
    parser.add_argument('--reload', action='store_true',
                        help='restart when Python files change (development)')
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == 'reset-password':
        if not args.username:
            parser.error('reset-password 需要用户名')
        reset_password(args.username)
        return 0
    uvicorn.run('parley.main:app', host=args.host, port=args.port, reload=args.reload)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
