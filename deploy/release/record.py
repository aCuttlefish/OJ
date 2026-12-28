"""Windows entry point for a recorded update of the group's existing OJ installation."""
import contextlib
from datetime import datetime
import hashlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile

import pack
import screen

HOSTS = {1: "124.70.82.110", 2: "120.46.200.69"}
RUN = "ojr" + secrets.token_hex(6)
HERE = Path(__file__).resolve().parent
OUT = HERE.parent / ("部署记录-" + RUN)
BAD = re.compile(r"(?i)private key|password|令牌|口令|密码|secret|bearer |token[=:]|api[_-]?key|://[^/\s]+@|\.pem\b")


def choose_key():
    if len(sys.argv) == 2:
        return Path(sys.argv[1]).resolve()
    from tkinter import Tk, filedialog
    root = Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    p = filedialog.askopenfilename(title="选择组员 PEM 密钥，随后重新部署两台 ECS 的应用", parent=root,
                                   filetypes=[("SSH PEM", "*.pem")])
    root.destroy()
    if not p:
        raise SystemExit("已取消，未连接服务器。")
    return Path(p).resolve()


def stamp():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def log(message):
    print(message, flush=True)
    with (OUT / "执行记录.txt").open("a", encoding="utf-8") as f:
        print(message, file=f)


def stage(name):
    if os.name == "nt":
        os.system("cls")
    log("\n" + stamp() + "   " + RUN + "   " + name)


def save(name):
    log(stamp())
    for attempt in range(2):
        if screen.capture(OUT / (name + ".png")):
            log(name + "   " + screen.diagnostic)
            return
        log(screen.diagnostic)
        if attempt == 0:
            print("请将本次部署窗口保持在前台，正在重试截图。", flush=True)
            time.sleep(2)
    log(name + " 窗口未能截取，保留该步骤命令输出。")


def invoke(command, progress=None):
    # No shell interpolation of the identity file. Never record the local filename.
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace") as proc:
        for line in proc.stdout:
            line = re.sub(r"[\x00-\x1f\x7f]", "", line)
            if line and not BAD.search(line):
                log(line[:200])
                if progress and line.startswith("+ docker ps"):
                    save(progress)
                    progress = None
        if proc.wait():
            raise RuntimeError("命令执行失败，返回码 " + str(proc.returncode))


def verify_public():
    name = "10-公网题库接口"
    stage(name)
    req = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for url in ("http://" + HOSTS[1] + "/", "http://" + HOSTS[1] + "/api/v1/problems?page=1&page_size=1"):
        log("GET " + url)
        with req.open(url, timeout=15) as result:
            raw = result.read(1024 * 1024)
            if result.status != 200 or result.geturl() != url:
                raise RuntimeError("公网请求未返回预期地址和状态。")
            if url.endswith("/"):
                if b"BIT Online Judge" not in raw:
                    raise RuntimeError("公网首页标题不匹配。")
                log("HTTP 200   BIT Online Judge")
            else:
                data = json.loads(raw)["data"]
                if not data["items"] or int(data["total"]) < 1:
                    raise RuntimeError("题库列表为空。")
                log("HTTP 200   total = %d   first id = %d" % (data["total"], data["items"][0]["id"]))
    save(name)


def prepare():
    archive = OUT / pack.NAME
    script = OUT / "node.sh"
    script.write_bytes((HERE / "node.sh").read_bytes().replace(b"\r\n", b"\n"))
    stage("01-源码打包")
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        pack.package(archive)
    log(output.getvalue().strip())
    save("01-源码打包")
    if not (OUT / "01-源码打包.png").is_file():
        raise RuntimeError("截图预检失败，未连接服务器。请查看执行记录中的原因。")
    return archive, script


def deploy(key, archive, script):
    flags = ["-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes", "-o", "ConnectTimeout=12",
             "-o", "ServerAliveInterval=20", "-o", "StrictHostKeyChecking=accept-new", "-i", str(key)]
    for role, ip in HOSTS.items():
        name = f"0{1+role}-上传并核验ECS-{role}"
        stage(name)
        host = "ojteam@" + ip
        log(f"ssh {host}   mkdir {RUN}")
        invoke(["ssh", *flags, host, f"umask 077 && mkdir {RUN}"])
        log(f"scp {pack.NAME} node.sh {host}:{RUN}/")
        invoke(["scp", *flags, "-q", str(archive), str(script), f"{host}:{RUN}/"])
        invoke(["ssh", *flags, host, f"cd {RUN} && bash node.sh {role} receive {pack.EXPECTED} {pack.NAME}"])
        save(name)

    def remote(role, action):
        host = "ojteam@" + HOSTS[role]
        cmd = f"cd {RUN} && bash node.sh {role} {action}"
        log(f"ssh {host}   {cmd}")
        invoke(["ssh", *flags, host, cmd], f"0{5+role}-启动过程ECS-{role}" if action == "apply" else None)

    for role in HOSTS:
        name = f"0{3+role}-构建镜像ECS-{role}"
        stage(name)
        print("正在云端执行构建，完成后显示 Docker 输出。请保持窗口在前台。", flush=True)
        remote(role, "build")
        save(name)
    changed = []
    try:
        # Keep the existing app instances running until BOTH builds have succeeded.
        for phase, base, title in [("apply", 5, "更新应用"), ("check", 7, "部署核验")]:
            for role in HOSTS:
                name = f"0{base+role}-{title}ECS-{role}"
                stage(name)
                remote(role, phase)
                if phase == "apply":
                    changed.append(role)
                save(name)
    except (Exception, KeyboardInterrupt):
        log("中途断连时，需核对正在更新的主机及其备份。已完成的节点将尝试回退。")
        for role in reversed(changed):
            try:
                remote(role, "rollback")
            except Exception:
                log(f"ECS-{role} 回退未确认，请核对该节点的 {RUN}/backups 和容器状态。")
        raise
    log("两台主机的应用镜像和健康检查均已核对。")
    log("接下来从本机验证公网访问。公网不可达时会保留已通过内部检查的部署。")
    verify_public()
    log(stamp() + "   从独立浏览器访问 http://" + HOSTS[1] + "/")
    if screen.capture_site(OUT / "11-公网题库.png"):
        log(stamp() + "   已保存 11-公网题库.png，请检查页面是否加载完整。")
    else:
        log("未截取到本次浏览器窗口，请保留公网接口核验结果。无需重复部署。")


def bundle():
    # An explicit allowlist keeps credentials, scripts and archives out of the evidence.
    files = sorted(p for p in OUT.iterdir() if p.name == "执行记录.txt" or
                   re.fullmatch(r"[01]\d-[^/]+\.png", p.name))
    path = OUT.with_suffix(".zip")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            z.write(p, p.name)
        z.writestr("校验值.txt", "".join(hashlib.sha256(p.read_bytes()).hexdigest() +
                                 "  " + p.name + "\n" for p in files))
    return path


def main():
    if os.name != "nt" or not all(shutil.which(x) for x in ("ssh", "scp")):
        raise SystemExit("需要 Windows 及系统自带的 OpenSSH 客户端。")
    print("本次会在两台 ECS 重新构建、替换 OJ 应用并截图，可能短暂中断。数据库和中间件保留。")
    print("先进行本机截图预检，成功后再选择密钥。运行时请保持本窗口在前台。")
    OUT.mkdir()
    screen.start_console()
    rc = 0
    try:
        archive, script = prepare()
        print("截图预检通过。选择 PEM 后会实际替换两台 ECS 上的应用，取消则不连接。")
        key = choose_key()
        if not key.is_file() or key.suffix.lower() != ".pem":
            raise SystemExit("没有选择有效的 PEM 文件。")
        deploy(key, archive, script)
        log("部署和公网接口验证完成。")
    except (Exception, KeyboardInterrupt) as exc:
        rc = 1
        reason = str(exc) if isinstance(exc, (RuntimeError, ValueError)) else type(exc).__name__
        log("本次流程未完成，请核对最后一步输出。 " + reason)
        if (OUT / "01-源码打包.png").is_file():
            save("19-执行中断")
    finally:
        path = bundle()
        print("截图与执行记录保存在", path, flush=True)
        subprocess.Popen(["explorer.exe", "/select,", str(path)])
    return rc


if __name__ == "__main__":
    sys.exit(main())
