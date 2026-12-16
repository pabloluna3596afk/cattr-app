# ARM64 verification and operating notes

The short Spanish operating guide is [README.md](README.md). This document keeps the technical evidence separate. Preserve the SSPL 1.0 license and upstream notices. No VPS, panel, or remote repository was modified by this agent.

## Release workflow

The destination is the public fork `pabloluna3596afk/cattr-app`. The workflow lives on its `main` branch and runs only through `workflow_dispatch`. An explicit `version` selects that upstream tag. An empty value uses only the official `/repos/cattr-app/server-application/releases/latest` endpoint, which excludes drafts and prereleases; it does not build the latest branch or an unpublished tag.

The workflow checks out the fork tools and the selected official upstream tag into separate directories. It applies `patches/arm64/*.patch` in order and stops with the patch name if one fails. It regenerates ARM64 download URLs and checksums using the mise image specified by that upstream Dockerfile. Tool versions therefore follow the chosen release rather than a fork-owned dependency list.

The `ubuntu-24.04-arm` runner builds one ARM64 image, runs the smoke test natively, and publishes only after it passes:

- `ghcr.io/pabloluna3596afk/cattr:<version>`
- `ghcr.io/pabloluna3596afk/cattr:sha-<seven upstream commit characters>`
- `ghcr.io/pabloluna3596afk/cattr:stable`

The published digest appears in the log and job summary. Labels record the upstream revision and the fork's patch revision. Smoke JSON/logs are retained as the `cattr-arm64-smoke` artifact; the summary includes actual memory measurements. No scheduled or push-triggered builds were added. Existing upstream workflows remain unchanged: disable inherited automatic workflows in the fork's Actions settings if only manual builds are wanted.

The first native build and publication succeeded on commit `777f5bf10d452be5c847cd8d42f7f8769b33f136`: [Actions run](https://github.com/pabloluna3596afk/cattr-app/actions/runs/49888842162). It preceded the native smoke gate. Execution of that newer gate is still **unverified** until the PM pushes and runs the follow-up commit.

## Local build and smoke test

Native runners are documented by [GitHub](https://docs.github.com/en/actions/reference/runners/github-hosted-runners). For an amd64 build runner, use `ubuntu-24.04` with Buildx and QEMU. In that disposable runner, QEMU can be installed with:

```sh
docker run --privileged --rm --name cattr-binfmt --label created-by=claude-pm tonistiigi/binfmt --install arm64
```

Use the normal smoke invocation there, without `--native`. This PC already advertised ARM64 emulation; no new binfmt registration was installed.

The patched Dockerfile builds CPU-independent web assets on `$BUILDPLATFORM`; PHP, Caddy, Pebble, supercronic and the final runtime target ARM64. The frontend base image is supplied from the selected upstream Dockerfile through `MISE_FRONTEND_IMAGE`.

Example for Linux/WSL with Docker integration, from the fork after `git fetch upstream --tags`:

```sh
version=v4.5.0
source_dir=$(mktemp -d -t cattr-arm64-XXXXXX)
git archive "$version" | tar -x -C "$source_dir"
bash deploy/arm64/apply-patches.sh "$source_dir"
bash deploy/arm64/lock-runtime.sh "$source_dir"
mise_image=$(awk '$1 == "FROM" && $2 ~ /^ghcr[.]io\/jdx\/mise:/ {print $2; exit}' "$source_dir/Dockerfile")
docker buildx build --platform linux/arm64 --build-arg "APP_VERSION=${version#v}" --build-arg "MISE_FRONTEND_IMAGE=$mise_image" --label created-by=claude-pm --tag cattr-arm64:smoke --load --progress plain "$source_dir"
python3 deploy/arm64/smoke.py --image cattr-arm64:smoke --output cattr-smoke-result.json
```

The script needs Python 3.10+, Docker Compose v2 and cgroup v2 memory counters. It uses the Python standard library. Credentials are generated only in memory, and reports/logs redact them. Each run chooses free loopback ports, a unique `cattr-smoke-*` project and a /24 subnet within `10.240.0.0/12` that does not overlap existing Docker networks. The host's IPv4 routes were also checked before using that range on this PC. No ports 3000, 3161, 3181 or 3400 are used.

The QEMU override disables InnoDB native AIO, which this emulation does not support. `--native` enables it in the native ARM64 job. The production Compose retains MySQL's native behavior.

The test runs migrations and `InitialSeeder`, provisions a temporary administrator with `--o`, verifies its role/password, absence of the default admin and pending migrations, then starts `all`. Expensive PHP assertions run before the service stack starts so the probe itself does not add a complete Laravel process to its startup peak. It checks:

- AArch64 ELF headers for all four runtime executables, required PHP extensions, frontend assets and absence of a runtime `.env` file.
- UID 10000, all five Pebble services active, Octane readiness and HTTP 200 on 8080.
- Actual administrator API login and a valid WebSocket upgrade, accept hash and `pusher:connection_established` event on 8081.
- Twelve memory samples, cgroup peaks and OOM counters, container/service stability, and logs without error patterns.

It removes only its own project, network and volumes, including on failure. Idle smoke measurements do not establish concurrent-user capacity or validate the VPS proxy.

## Environment and first administrator

Use `deploy/arm64/docker-compose.yml` and this directory's `.env.example`; the upstream files at the repository root stay untouched. The image is exactly `ghcr.io/pabloluna3596afk/cattr:${CATTR_VERSION:-v4.5.0}`. Required empty values prevent deployment.

Create `APP_KEY` from 32 random bytes with a `base64:` prefix. Generate distinct secrets for the administrator, database/root passwords, request signature and Reverb:

```sh
python3 -c "import base64,secrets; print('base64:'+base64.b64encode(secrets.token_bytes(32)).decode())"
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

Enter values privately in Dokploy; never commit them. Supply a personal admin email/name and a database application user other than `root`. `APP_URL` and `FRONTEND_APP_URL` should be the same public HTTPS URL. Keep the public Reverb key `cattr`, which is compiled into the frontend, and preserve its secret and app ID. `REQUEST_SIGNATURE` exists in upstream's example, but no use was found in server code; its effect remains **unverified**.

The `all` entrypoint performs migrations, seeding and provisioning (`init/container-entrypoint.sh:94`, `:102`, `:174`). Administrator values come from the real environment even with Laravel configuration caching (`app/Console/Commands/MakeAdmin.php:38`, `:79`, `:91`). An existing email skips creation (`:46`); changing environment variables does not reset that user's password.

Initial automatic provisioning attempts to register the admin email, version and modules with Cattr's statistics service (`MakeAdmin.php:54`; `app/Console/Commands/RegisterInstance.php:46`). To skip registration, provision before the first `all` startup:

```sh
docker compose -f deploy/arm64/docker-compose.yml up -d --wait cattr-db
docker compose -f deploy/arm64/docker-compose.yml run --rm --no-deps cattr migrate
docker compose -f deploy/arm64/docker-compose.yml run --rm --no-deps cattr exec php artisan cattr:make:admin --o --no-interaction
docker compose -f deploy/arm64/docker-compose.yml up -d cattr
```

Let Docker initialize the new storage volume with UID/GID 10000 ownership. Preserve `cattr_storage` and `cattr_db` and the instance keys. Back up and test restoration of both volumes before using real data. An image downgrade alone does not undo database migrations.

## HTTPS and real-time connections

Connect Traefik to Cattr's network. Route the HTTPS domain to HTTP port 8080 and the same host's `/app/` path, with higher priority and WebSocket upgrades preserved, to HTTP port 8081. Browsers use `wss://<domain>/app/cattr`; backend event publication uses internal HTTP `127.0.0.1:8081`. Caddy can also proxy upgrades through 8080 (`runtime/caddy/Caddyfile:53`, `:67`); use one effective routing path. Do not publish MySQL or Octane 8090 on the host.

Actual Dokploy/Traefik routing and desktop installation remain **unverified**: the VPS and its panels were outside this task.

## Memory and pilot

The owner increased the budget to **2.5 GiB** after tighter limits caused QEMU OOM kills. The current ceilings are **2048 MiB for Cattr + 512 MiB for MySQL**, with no extra swap. These are ceilings with headroom, not reserved or claimed usage. MySQL uses a 64 MiB buffer pool, at most 20 connections and smaller table caches; Performance Schema and the unused X protocol are disabled. Cattr has one HTTP worker, one task worker and up to two CPUs (`config/octane.php:51`).

On December 16, 2026, the successful local ARM64/QEMU smoke run measured a **1364.01 MiB (1.33 GiB) combined idle peak** across twelve samples. Separate cgroup peaks were **1174.97 MiB for Cattr** and **225.28 MiB for MySQL**; these peaks need not be simultaneous. Both OOM counters and restart counts were zero, and no log error patterns were found. The 2048/512 ceilings retain margin above those measurements. Evidence is stored with the external task report.

Use the native job's measurements and the intended pilot load to review these limits. Native ARM64/VPS usage remains **unverified** until measured there. Traefik, Dokploy and the host consume memory outside these two limits; screenshots also need disk capacity and a retention policy.

Before expanding the pilot, create an ordinary user/project/task, connect the official desktop client, track a short session and check time, captures and real-time updates. Exercise pause, exit, disconnection, synchronization and deletion of an owned interval. Confirm isolation from other users' intervals. Measure under the intended workload and check backup restoration.

## Ordinary-user permissions in server v4.5.0

These findings come from source inspection; the desktop was not installed. Paths are relative to the upstream root.

| Action | Verified behavior and source |
| --- | --- |
| Pause/stop tracking | The server accepts completed start/end intervals and does not force a desktop process to stay alive (`app/Http/Requests/Interval/CreateTimeIntervalRequest.php:38`). The official desktop offers **Stop current task** and **Quit**; see its separate revision below. |
| Close a window | Actual hide-versus-exit behavior and OS policies are **unverified**. Closing the web page does not establish that the desktop tracker stopped. |
| Edit owned intervals | Ownership authorizes update (`app/Policies/TimeIntervalPolicy.php:68`). The exposed bulk edit reassigns a task and reauthorizes the target, rather than freely changing start/end (`app/Http/Requests/Interval/BulkEditTimeIntervalRequest.php:26`, `:53`; `app/Http/Controllers/Api/IntervalController.php:160`). |
| Delete owned intervals | Allowed by `destroy` and `bulkDestroy` (`app/Policies/TimeIntervalPolicy.php:91`, `:103`), with UI controls in `resources/frontend/core/modules/Dashboard/components/TimeIntervalEdit.vue:24`, `:129`. No environment switch preventing owners from deleting intervals was found. |
| Enter manual time | Depends on `manual_time` and project/task authorization (`app/Policies/TimeIntervalPolicy.php:27`). An ordinary user cannot grant that permission to themselves (`app/Policies/UserPolicy.php:14`, `:54`). |
| Required screenshots | `SCREENSHOTS_STATE=required` overrides company/project/user settings (`app/Enums/ScreenshotsState.php:57`; `app/Models/Project.php:191`; `app/Models/User.php:304`). Creation still permits an absent screenshot because its rule is `sometimes|required|image` (`app/Http/Requests/Interval/CreateTimeIntervalRequest.php:55`). The policy proves neither continuous captures nor an inability to stop the client. |
| Roles | Admin=0, Manager=1, User=2, Auditor=3 (`app/Enums/Role.php:9`). Admin bypasses these policies; manager can administer projects, auditor has broad interval visibility (`app/Policies/ProjectPolicy.php:15`, `:30`; `app/Scopes/TimeIntervalAccessScope.php:30`). Ordinary users primarily see their own intervals, extended by project roles (`:35`), and cannot create/delete users or promote themselves (`app/Policies/UserPolicy.php:46`, `:54`, `:71`). This was not an exhaustive endpoint audit. |

The [official desktop downloads](https://cattr.app/desktop/) and [desktop source](https://github.com/cattr-app/desktop-application) were inspected on December 16, 2026. Stop/exit evidence is from desktop revision `be2ca7db04c746b178c8096da996c6596dff23dd`: [tray.js:74](https://github.com/cattr-app/desktop-application/blob/be2ca7db04c746b178c8096da996c6596dff23dd/app/src/components/tray.js#L74), [Tracker.vue:174](https://github.com/cattr-app/desktop-application/blob/be2ca7db04c746b178c8096da996c6596dff23dd/app/renderer/js/components/user/tasks/Tracker.vue#L174). Compatibility of downloaded desktop packages with this server is **unverified**.

## Following upstream

Keep fork-owned files in `deploy/arm64`, `patches/arm64` and the new workflow. All original files on the branch match current upstream `main`. Patch only the separate release checkout. Dependency version bumps are handled by the runtime lock regeneration; patches were also checked against the newer dependency versions on current upstream `main`. A deliberately incompatible frontend definition correctly stopped patch application before publication. Structural upstream changes can still require patch maintenance; never disable checks or silently substitute a different version.