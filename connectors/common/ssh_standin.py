"""A stand-in for a computer reached over SSH, for tests: it listens on 127.0.0.1, takes one made-up password and
answers each command through a function of the test. Python scripts that a map source sends can be run for real against
made-up files and programs (run_python), so that their parsing is tested without any other machine.

Needs paramiko, which the SSH connectors need anyway. Used by their standin.py only, never by a connector.
"""
import base64
import pickle
import shlex
import socket
import subprocess
import sys
import threading
import time

import paramiko

# Runs a script with made-up files and programs: {path: text or bytes} and [(words that the command line holds, output)].
_SANDBOX = r'''
import base64,builtins,fnmatch,glob,io,os,pickle,subprocess,sys
files,commands,script=pickle.loads(base64.b64decode(sys.stdin.buffer.read()))
real_open,real_exists,real_isfile=builtins.open,os.path.exists,os.path.isfile
def made(p): return isinstance(p,str) and p.startswith(("/","~"))
def norm(p): return p.replace("\\","/")
def folders(): return {k.rsplit("/",i)[0] for k in files for i in range(1,k.count("/"))}
def fake_open(p,mode="r",*a,**k):
    if not made(p): return real_open(p,mode,*a,**k)
    if norm(p) not in files: raise FileNotFoundError(p)
    data=files[norm(p)]
    if "b" in mode: return io.BytesIO(data if isinstance(data,bytes) else data.encode())
    return io.StringIO(data if isinstance(data,str) else data.decode("utf-8","replace"))
def fake_glob(pattern,**k):
    p=norm(pattern); return sorted(f for f in set(files)|folders() if fnmatch.fnmatchcase(f,p) and f.count("/")==p.count("/"))
class Done:
    def __init__(self,out,text):
        self.returncode=0 if out is not None else 127
        self.stdout=(out or "") if text else (out or "").encode(); self.stderr="" if text else b""
def fake_run(args,*a,**k):
    line=" ".join(args) if isinstance(args,(list,tuple)) else args
    out=next((o for words,o in commands if words in line),None)
    return Done(out,bool(k.get("text") or k.get("universal_newlines")))
builtins.open,glob.glob,subprocess.run=fake_open,fake_glob,fake_run
os.getuid=lambda:1000
os.path.expanduser=lambda p:p.replace("~","/Users/example",1) if p.startswith("~") else p
os.path.exists=lambda p:(norm(p) in files or norm(p) in folders()) if made(p) else real_exists(p)
os.path.isfile=lambda p:norm(p) in files if made(p) else real_isfile(p)
os.path.isdir=lambda p:norm(p) in folders()
exec(compile(script,"<remote>","exec"),{"__name__":"__main__"})
'''


def run_python(script, files, commands):
    """(exit code, output) of a script against made-up files and programs."""
    data = base64.b64encode(pickle.dumps((files, commands, script)))
    done = subprocess.run([sys.executable, "-I", "-c", _SANDBOX], input=data, capture_output=True, timeout=60)
    return done.returncode, (done.stdout + done.stderr).decode("utf-8", "replace")


def start(password, answer, state):
    """Listen on 127.0.0.1. answer(command) -> output or (exit code, output). Returns (port, stop).
    state collects "commands", "logins" and "refused"."""
    state.update(commands=[], logins=0, refused=0)
    host_key = paramiko.RSAKey.generate(2048)
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(8)
    transports = []

    def reply(channel, command):
        time.sleep(0.05)  # the client first has to hear that the command was taken
        try:
            words = shlex.split(command)
            inner = words[-1] if words[:1] in (["bash"], ["sudo"], ["/bin/zsh"]) else command
            state["commands"].append(inner)
            try:
                channel.settimeout(2)
                while channel.recv(1024):
                    pass
            except socket.timeout:
                pass
            out = answer(inner)
            code, out = out if isinstance(out, tuple) else (0, out)
            channel.sendall(out.encode("utf-8"))
        except Exception as e:  # a fault of the stand-in shows in the test's output
            code = 99
            channel.sendall(("stand-in: %s: %s" % (type(e).__name__, e)).encode())
        channel.send_exit_status(code)
        channel.shutdown_write()
        channel.close()

    class Server(paramiko.ServerInterface):
        def get_allowed_auths(self, username):
            return "password"

        def check_auth_password(self, username, sent):
            ok = sent == password
            state["logins" if ok else "refused"] += 1
            return paramiko.AUTH_SUCCESSFUL if ok else paramiko.AUTH_FAILED

        def check_channel_request(self, kind, chanid):
            return paramiko.OPEN_SUCCEEDED

        def check_channel_exec_request(self, channel, command):
            threading.Thread(target=reply, args=(channel, command.decode("utf-8")), daemon=True).start()
            return True

    def accept():
        while True:
            try:
                connection, _ = listener.accept()
            except OSError:
                return
            transport = paramiko.Transport(connection)
            transport.add_server_key(host_key)
            transports.append(transport)
            try:
                transport.start_server(server=Server())
            except (paramiko.SSHException, EOFError, OSError):
                pass

    threading.Thread(target=accept, daemon=True).start()

    def stop():
        listener.close()
        for t in transports:
            t.close()

    return listener.getsockname()[1], stop
