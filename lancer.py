"""Démarre la ligne sur le Mac et ouvre le téléphone dans Chrome."""
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
PORT = 8791
URL = f"http://127.0.0.1:{PORT}"
STATE = Path.home() / "Library/Application Support/SAWM/Appel local"


def service_environment():
    env=os.environ.copy()
    path=Path.home()/'.config/sawm/luma-overlap.json'
    if path.is_file():
        try:
            config=json.loads(path.read_text())
            if not isinstance(config,dict) or type(config.get('enabled')) is not bool:raise ValueError()
            env['LUMA_OVERLAP_ENABLED']='1' if config['enabled'] else '0'
            if 'call_memory' in config:
                if type(config['call_memory']) is not bool:raise ValueError()
                env['LUMA_CALL_MEMORY_ENABLED']='1' if config['call_memory'] else '0'
            for key,variable in (('model_dir','LUMA_OVERLAP_DIR'),('python','LUMA_OVERLAP_PYTHON'),('runtime','LUMA_OVERLAP_RUNTIME')):
                value=config.get(key)
                if value is not None:
                    if not isinstance(value,str) or not Path(value).expanduser().is_absolute():raise ValueError()
                    env[variable]=str(Path(value).expanduser())
        except (OSError,ValueError,TypeError):
            raise SystemExit('Configuration locale des voix simultanées invalide.') from None
    return env


def version():
    try:
        with urlopen(URL + "/api/ligne",timeout=.6) as response:
            data = json.load(response)
            return data.get("version",0) if data.get("service") == "sawm-appel-vocal-local" else 0
    except (OSError, ValueError, URLError):
        return 0


def retire_ancienne_version():
    # Only replace the local simulator started by the previous launcher.
    listed = subprocess.run(["/usr/sbin/lsof","-nP","-t","-iTCP@127.0.0.1:"+str(PORT),"-sTCP:LISTEN"],
                            capture_output=True, text=True, check=True).stdout.split()
    if len(listed) != 1 or not listed[0].isdigit():
        raise SystemExit("Impossible d’identifier le processus du téléphone local.")
    pid = listed[0]
    cwd = subprocess.check_output(["/usr/sbin/lsof","-a","-p",pid,"-d","cwd","-Fn"],text=True).splitlines()
    cmd = subprocess.check_output(["/bin/ps","-p",pid,"-o","uid=","-o","command="],text=True).strip().split()
    suffix = ["-m","uvicorn","serveur:create_app","--factory","--host","127.0.0.1","--port",str(PORT),
              "--no-access-log","--log-level","warning"]
    if "n"+str(HERE) not in cwd or not cmd or cmd[0]!=str(os.getuid()) or cmd[-len(suffix):]!=suffix:
        raise SystemExit("Ce processus ne correspond pas au téléphone local.")
    os.kill(int(pid), signal.SIGTERM)
    for _ in range(100):
        if version()==0:
            return
        time.sleep(.1)
    raise SystemExit("La version précédente termine encore son appel local.")


def start():
    environment=service_environment()
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (STATE / "lancement.lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        if version() in range(1,19):
            retire_ancienne_version()
        if version()!=19:
            log = STATE / "service.log"
            fd = os.open(log, os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600)
            with os.fdopen(fd,"ab") as out:
                child = subprocess.Popen([sys.executable, "-m", "uvicorn","serveur:create_app","--factory",
                    "--host","127.0.0.1","--port",str(PORT),"--no-access-log","--log-level","warning"],
                    stdin=subprocess.DEVNULL, stdout=out, stderr=out, cwd=HERE, start_new_session=True,env=environment)
            for _ in range(80):
                if version()==19:
                    break
                if child.poll() is not None:
                    raise SystemExit(f"Impossible d’ouvrir la ligne. Voir {log}")
                time.sleep(.125)
            else:
                raise SystemExit(f"La ligne tarde à répondre. Voir {log}")
    if "--sans-fenetre" not in sys.argv:
        chrome = Path("/Applications/Google Chrome.app")
        cmd = ["/usr/bin/open", "-a", str(chrome), URL+"/?v=19"] if chrome.exists() else ["/usr/bin/open",URL+"/?v=19"]
        subprocess.run(cmd, check=True)
    print(URL, flush=True)


if __name__ == "__main__":
    start()
