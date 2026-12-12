"""Run the localhost app or an explicit, authenticated demonstration server."""
import argparse
import hashlib
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
from deployment import private_ipv4

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--mode",choices=["local","restricted"],default="local")
    parser.add_argument("--lan-ip")
    parser.add_argument("--certificate",type=Path)
    parser.add_argument("--private-key",type=Path)
    parser.add_argument("--port",type=int,default=8504)
    args=parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Choose a port between 1024 and 65535.")
    root=Path(__file__).resolve().parent
    address=args.lan_ip or "127.0.0.1"
    cmd=[sys.executable,"-m","streamlit","run","app.py" if args.mode=="local" else "restricted_demo.py"]
    env=dict(os.environ)
    env.pop("CARMATE_DEMO_SECRET_SHA256",None)
    if args.lan_ip or args.certificate or args.private_key:
        if not (args.mode=="restricted" and private_ipv4(address) and args.certificate and args.private_key):
            parser.error("LAN requires restricted mode, a private IPv4 and a certificate/key pair.")
        if not all(p.is_file() for p in (args.certificate,args.private_key)):
            parser.error("Certificate and key files must already exist.")
        try:
            with socket.socket() as probe:
                probe.bind((address,0))
        except OSError:
            parser.error("The requested IP is not bindable on this notebook.")
        cmd += ["--server.sslCertFile",str(args.certificate.resolve()),"--server.sslKeyFile",str(args.private_key.resolve())]
    if args.mode=="restricted":
        token=secrets.token_urlsafe(32)
        env["CARMATE_DEMO_SECRET_SHA256"]=hashlib.sha256(token.encode()).hexdigest()
        print("Session access code (keep private):",token,flush=True)
    cmd += ["--server.address",address,"--server.port",str(args.port),"--server.headless","true",
            "--server.enableCORS","true","--server.enableXsrfProtection","true",
            "--server.enableWebsocketCompression","false","--client.showErrorDetails","none",
            "--browser.gatherUsageStats","false","--theme.base","light"]
    if args.mode=="local":
        print(f"CarMate AI: http://{address}:{args.port}",flush=True)
    return subprocess.call(cmd,cwd=root,env=env)

if __name__=="__main__":
    raise SystemExit(main())
