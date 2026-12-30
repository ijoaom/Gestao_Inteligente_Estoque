"""Iniciador local. Use --no-browser em testes ou para abrir o navegador manualmente."""
import argparse
import logging
import socket
import threading
import webbrowser
from pathlib import Path

from waitress import serve
from estoque_web import create_app


def main():
    parser = argparse.ArgumentParser(description='Gestão Inteligente de Estoque')
    parser.add_argument('--port', type=int, default=8050)
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--data-dir', type=Path)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error('A porta precisa estar entre 1024 e 65535.')
    try:
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', args.port))
    except OSError:
        print(f'A porta {args.port} já está em uso. Feche o servidor anterior ou execute com --port 8051.')
        return 1
    app = create_app(args.data_dir)
    url = f'http://127.0.0.1:{args.port}'
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    print(f'\nGestão Inteligente de Estoque\nAbra {url}\nMantenha esta janela aberta. Para encerrar: Ctrl+C.\n', flush=True)
    if not args.no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    serve(app, host='127.0.0.1', port=args.port, threads=4, max_request_body_size=60 * 1024 * 1024)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
