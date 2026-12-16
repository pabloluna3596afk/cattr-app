#!/usr/bin/env python3
"""Run an isolated ARM64 smoke test with credentials held only in memory."""
import argparse
import base64
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socket
import struct
import subprocess
import sys
import time
import urllib.request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", default="cattr-arm64:smoke")
    parser.add_argument("--output", type=Path, default=Path("cattr-smoke-result.json"))
    parser.add_argument("--native", action="store_true", help="Use native MySQL AIO on an ARM64 host")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    project = "cattr-smoke-" + secrets.token_hex(5)
    env = os.environ.copy()
    private = {
        "APP_KEY": "base64:" + base64.b64encode(secrets.token_bytes(32)).decode(),
        "REQUEST_SIGNATURE": secrets.token_hex(32),
        "APP_ADMIN_PASSWORD": secrets.token_urlsafe(32),
        "DB_PASSWORD": secrets.token_urlsafe(32),
        "MYSQL_ROOT_PASSWORD": secrets.token_urlsafe(32),
        "REVERB_APP_SECRET": secrets.token_hex(32),
    }
    env.update(private)
    # Reserve both loopback ports until immediately before Compose starts.
    reservations = [socket.socket(), socket.socket()]
    for reservation in reservations:
        reservation.bind(("127.0.0.1", 0))
    web_port, ws_port = [s.getsockname()[1] for s in reservations]
    assert not {web_port, ws_port} & {3000, 3161, 3181, 3400}
    env.update({
        "CATTR_SMOKE_IMAGE": args.image,
        "CATTR_NATIVE_AIO": "ON" if args.native else "OFF",
        "CATTR_WEB_PORT": str(web_port), "CATTR_WS_PORT": str(ws_port),
        "APP_URL": f"http://127.0.0.1:{web_port}",
        "FRONTEND_APP_URL": f"http://127.0.0.1:{web_port}",
        "APP_ADMIN_EMAIL": project + "@example.invalid",
        "APP_ADMIN_NAME": "Temporary smoke administrator",
        "DB_DATABASE": "cattr", "DB_USERNAME": "cattr", "SCREENSHOTS_STATE": "required",
    })
    compose = ["docker", "compose", "--project-name", project,
               "--env-file", str(root / "deploy/arm64/.env.example"),
               "-f", str(root / "deploy/arm64/docker-compose.yml"),
               "-f", str(root / "deploy/arm64/smoke.compose.yml")]
    report = {"project": project, "image": args.image, "passed": False,
              "checks": {}, "commands": [], "memory_samples": []}

    def redact(value):
        for secret in private.values():
            value = value.replace(secret, "[REDACTED]")
        return value

    def run(command, timeout=600, input_text=None):
        report["commands"].append(" ".join(command))
        result = subprocess.run(command, env=env, cwd=root, input=input_text,
                                capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=timeout)
        if result.returncode:
            raise RuntimeError("Command exited " + str(result.returncode) + ": " +
                               " ".join(command) + "\n" +
                               redact(result.stdout + result.stderr)[-12000:])
        return result.stdout.strip()

    def check(name, value):
        report["checks"][name] = value
        print(f"PASS {name}: {value}", flush=True)

    def php(source):
        return run(compose + ["run", "--rm", "--no-deps", "-T", "cattr", "exec", "php"], input_text="<?php\n" + source)

    started = time.time()
    created = False
    try:
        network_ids = run(["docker", "network", "ls", "-q"]).splitlines()
        occupied = []
        if network_ids:
            networks = run(["docker", "network", "inspect", "--format", "{{json .IPAM.Config}}", *network_ids])
            for line in networks.splitlines():
                for config in json.loads(line) or []:
                    if config.get("Subnet"):
                        occupied.append(ipaddress.ip_network(config["Subnet"]))
        candidates = list(ipaddress.ip_network("10.240.0.0/12").subnets(new_prefix=24))
        secrets.SystemRandom().shuffle(candidates)
        for subnet in candidates:
            if all(subnet.version != used.version or not subnet.overlaps(used) for used in occupied):
                env["CATTR_SMOKE_SUBNET"] = str(subnet)
                break
        else:
            raise RuntimeError("No unused smoke subnet found in 10.240.0.0/12")
        check("isolated_network", env["CATTR_SMOKE_SUBNET"])
        architecture = run(["docker", "image", "inspect", "--format", "{{.Architecture}}", args.image])
        if architecture != "arm64":
            raise RuntimeError("Image must be arm64; found " + architecture)
        check("image_architecture", architecture)
        run(compose + ["config", "--quiet"])
        config = json.loads(run(compose + ["config", "--format", "json"]))
        configured_limit_mib = sum(int(service["mem_limit"]) for service in config["services"].values()) / 1024**2
        report["configured_memory_limit_mib"] = configured_limit_mib
        check("compose_config", "valid")
        created = True
        run(compose + ["up", "-d", "--wait", "--wait-timeout", "420", "cattr-db"], timeout=480)
        check("mysql_health", "healthy")
        run(compose + ["run", "--rm", "--no-deps", "cattr", "migrate"])
        check("bootstrap_migrations", "completed with InitialSeeder")
        run(compose + ["run", "--rm", "--no-deps", "cattr", "exec", "php", "artisan",
                       "cattr:make:admin", "--o", "--no-interaction"])
        check("admin_provision", "temporary credentials; instance registration skipped")
        code = r'''require 'vendor/autoload.php';
$app = require 'bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
$user = App\Models\User::where('email', getenv('APP_ADMIN_EMAIL'))->firstOrFail();
if (!$user->isAdmin() || !Illuminate\Support\Facades\Hash::check(getenv('APP_ADMIN_PASSWORD'), $user->password)) { exit(2); }
if (App\Models\User::where('email', 'admin@cattr.app')->exists()) { exit(3); }
$migrator = $app->make('migrator');
$pending = array_diff(array_keys($migrator->getMigrationFiles(database_path('migrations'))), $migrator->getRepository()->getRan());
if (count($pending)) { exit(4); }
echo 'admin role/password verified; no default admin; no pending migrations';'''
        check("database_assertions", php(code))
        runtime = php(r'''
foreach (['php', 'caddy', 'pebble', 'supercronic'] as $tool) {
    $file = fopen('/usr/bin/' . $tool, 'rb');
    $header = fread($file, 20);
    fclose($file);
    if (substr($header, 0, 4) !== "\x7fELF" || unpack('v', substr($header, 18, 2))[1] !== 183) { exit(5); }
}
foreach (['swoole', 'redis', 'apcu', 'igbinary', 'gd', 'intl', 'pdo_mysql', 'pcntl', 'openssl', 'curl', 'zip'] as $ext) {
    if (!extension_loaded($ext)) { exit(6); }
}
if (file_exists('.env') || !is_file('public/dist/app.js') || !is_file('public/dist/app.css')) { exit(7); }
echo 'four ELF AArch64 binaries; PHP ' . PHP_VERSION . '; Swoole ' . phpversion('swoole') . '; required extensions and frontend assets present; no .env';''')
        check("runtime_arm64", runtime)
        for reservation in reservations:
            reservation.close()
        run(compose + ["up", "-d", "cattr"])
        deadline = time.time() + 240
        while True:
            try:
                run(compose + ["exec", "-T", "cattr", "php", "-r",
                               "$socket = @fsockopen('127.0.0.1', 8090, $errno, $error, 1); exit($socket ? 0 : 1);"])
                break
            except RuntimeError:
                if time.time() > deadline:
                    raise RuntimeError("Octane 8090 did not become ready")
                time.sleep(3)
        check("octane_8090", "listening before the HTTP probe")
        while True:
            try:
                with urllib.request.urlopen(env["APP_URL"], timeout=60) as response:
                    if response.status != 200 or len(response.read()) < 100:
                        raise RuntimeError("Unexpected HTTP response")
                break
            except Exception:
                if time.time() > deadline:
                    raise RuntimeError("HTTP 8080 did not become ready")
                time.sleep(3)
        check("http_8080", "200; nonempty page")
        login = urllib.request.Request(
            env["APP_URL"] + "/api/auth/login",
            data=json.dumps({"email": env["APP_ADMIN_EMAIL"],
                             "password": env["APP_ADMIN_PASSWORD"]}).encode(),
            headers={"Content-Type": "application/json", "Accept": "application/json",
                     "User-Agent": "cattr-smoke"}, method="POST")
        with urllib.request.urlopen(login, timeout=60) as response:
            account = json.load(response).get("data", {})
        if account.get("user", {}).get("email") != env["APP_ADMIN_EMAIL"] or not account.get("access_token"):
            raise RuntimeError("Administrator API login failed")
        private["API_TOKEN"] = account["access_token"]
        check("admin_api_login", "temporary administrator authenticated")
        if run(compose + ["exec", "-T", "cattr", "id", "-u"]) != "10000":
            raise RuntimeError("Unexpected runtime UID")
        check("runtime_uid", 10000)
        services = run(compose + ["exec", "-T", "cattr", "pebble", "services"])
        for service in ("app", "caddy", "queue", "reverb", "scheduler"):
            if not re.search(r"^" + service + r"\s+\S+\s+active\b", services, re.MULTILINE):
                raise RuntimeError("Service not active: " + service + "\n" + services)
        check("services", services)
        key = base64.b64encode(secrets.token_bytes(16)).decode()
        with socket.create_connection(("127.0.0.1", ws_port), timeout=15) as connection:
            request = (f"GET /app/cattr?protocol=7&client=smoke&version=1.0 HTTP/1.1\r\n"
                       f"Host: 127.0.0.1:{ws_port}\r\nOrigin: {env['APP_URL']}\r\n"
                       "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                       f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
            connection.sendall(request.encode())
            stream = connection.makefile("rb")
            status = stream.readline().decode().strip()
            headers = {}
            while (line := stream.readline()) != b"\r\n":
                if not line:
                    raise RuntimeError("Incomplete websocket upgrade")
                name, value = line.decode().split(":", 1)
                headers[name.lower()] = value.strip()
            expected = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
            if "101" not in status or headers.get("sec-websocket-accept") != expected:
                raise RuntimeError("Invalid websocket upgrade: " + status)
            first, second = stream.read(2)
            length = second & 127
            if length == 126:
                length = struct.unpack("!H", stream.read(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", stream.read(8))[0]
            payload = json.loads(stream.read(length))
            if first & 15 != 1 or payload.get("event") != "pusher:connection_established":
                raise RuntimeError("Missing Reverb connection event")
            # Send a masked normal-close frame.
            mask = secrets.token_bytes(4)
            close = struct.pack("!H", 1000)
            connection.sendall(b"\x88\x82" + mask + bytes(v ^ mask[i % 4] for i, v in enumerate(close)))
        check("websocket_8081", "101; accept hash valid; pusher:connection_established")
        ids = run(compose + ["ps", "-q"]).splitlines()
        if len(ids) != 2:
            raise RuntimeError("Both stack containers must be running before memory sampling")
        for _ in range(12):
            running = run(["docker", "inspect", "--format", "{{.State.Running}}", *ids]).splitlines()
            if running != ["true", "true"]:
                raise RuntimeError("A container stopped during memory sampling")
            sample = run(["docker", "stats", "--no-stream", "--format", "{{json .}}", *ids])
            report["memory_samples"].append([json.loads(line) for line in sample.splitlines()])
            time.sleep(5)
        units = {"B": 1, "KiB": 1024, "MiB": 1024**2, "GiB": 1024**3,
                 "kB": 1000, "MB": 1000**2, "GB": 1000**3}
        totals = []
        peaks = {}
        for sample in report["memory_samples"]:
            total = 0
            for item in sample:
                match = re.fullmatch(r"([\d.]+)(\w+)", item["MemUsage"].split(" / ")[0])
                if match is None:
                    raise RuntimeError("Unrecognized memory unit")
                usage = float(match[1]) * units[match[2]] / 1024**2
                total += usage
                peaks[item["Name"]] = max(peaks.get(item["Name"], 0), usage)
            totals.append(total)
        if len(ids) != 2 or max(totals) > configured_limit_mib:
            raise RuntimeError("Unexpected container count or memory budget exceeded")
        check("memory", {"samples": 12, "idle_total_peak_mib": round(max(totals), 2),
                         "container_peak_mib": peaks, "combined_limit_mib": configured_limit_mib})
        for container in ids:
            state = json.loads(run(["docker", "inspect", "--format", "{{json .State}}", container]))
            restarts = run(["docker", "inspect", "--format", "{{.RestartCount}}", container])
            if not state["Running"] or state["OOMKilled"] or restarts != "0":
                raise RuntimeError("Container stopped, OOM killed or restarted")
        check("container_stability", "running; no OOM; zero restarts")
        for service in ("cattr", "cattr-db"):
            events = run(compose + ["exec", "-T", service, "cat", "/sys/fs/cgroup/memory.events"])
            counters = dict(line.split() for line in events.splitlines())
            if any(int(counters.get(key, 0)) for key in ("oom", "oom_kill", "oom_group_kill")):
                raise RuntimeError("Cgroup OOM events in " + service + ": " + events)
            peak = run(compose + ["exec", "-T", service, "cat", "/sys/fs/cgroup/memory.peak"])
            check(service + "_cgroup_memory", {"events": counters, "peak_bytes": int(peak)})
        logs = run(compose + ["logs", "--no-color"])
        errors = [line for line in logs.splitlines() if re.search(
            r'(?i)(\b(?:fatal|panic|exception)\b|\.ERROR\b|"level"\s*:\s*"error"|\[error\]|FAIL:|stopped unexpectedly|on-failure action)', line)]
        if errors:
            raise RuntimeError("Errors in logs:\n" + "\n".join(errors))
        check("logs", "no error patterns detected")
        report["passed"] = True
    except Exception as error:
        report["error"] = redact(str(error))
        print("FAIL " + report["error"], flush=True)
    finally:
        for reservation in reservations:
            reservation.close()
        if created:
            try:
                logs = run(compose + ["logs", "--no-color"])
                args.output.with_suffix(".log").write_text(redact(logs), encoding="utf-8")
                run(compose + ["down", "--volumes", "--remove-orphans"], timeout=180)
                report["cleanup"] = "removed only this test's Compose project and volumes"
            except Exception as error:
                report["cleanup_error"] = redact(str(error))
                report["passed"] = False
        report["duration_seconds"] = round(time.time() - started, 1)
        args.output.write_text(redact(json.dumps(report, indent=2)), encoding="utf-8")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
