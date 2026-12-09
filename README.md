# Footfall counter (QOSFC turnstiles)

Counts people coming **in** through the turnstile area. A camera watches the entrance, YOLO
(`yolo11n`, person class only) finds people, ByteTrack follows each one, and an entry is
recorded when a tracked person crosses a line you draw, from the outside to the inside.
Each person (track) is counted at most once.

Only crossing events are stored: a timestamp, the direction and the track number.
**No images or video are ever written to disk.** The live preview exists only in memory.

- Web UI on port 8080: live preview with boxes and the line, line setup, today's total,
  the last 60 minutes, an hourly chart and CSV export.
- Data in the `/data` volume: `footfall.db` (SQLite) and `config.json` (the line).
- CPU only. The model weights are baked into the image, so nothing is downloaded at runtime.

## Settings

| Variable | Default | What it does |
|---|---|---|
| `CAMERA_SOURCE` | `/dev/video0` | An RTSP URL (`rtsp://user:pass@192.168.1.50:554/...`) or a USB webcam (`/dev/video0` or `0`). |
| `CONF` | `0.35` | Detection confidence (0 to 1). Raise it if shadows or posters get boxes; lower it if people are missed. |
| `FRAME_STRIDE` | `1` | Process every Nth camera frame. Raise to 2 or 3 if the CPU is struggling. |
| `ANCHOR` | `bottom` | The point on each person that has to cross the line. `bottom` (feet) for a side-on camera, `center` for an overhead camera. |
| `TZ` | `Europe/London` | Time zone for "today", the hourly chart and the CSV. |
| `BIND_IP` | `127.0.0.1` | (compose only) Which host address the UI is published on. See "Access" below. |

The camera reader always keeps just the newest frame. If detection is slower than the
camera, older frames are dropped rather than queued, so the counter never falls behind.
If the stream drops, it reconnects on its own (backing off up to 30 seconds between tries)
and the header in the UI shows the camera as offline until it is back.

## Where to put the camera

The count is only as good as the view. Aim for a view where every person walks clearly
across the line, one at a time, and is never hidden behind someone else.

- **Overhead is best** for a turnstile queue. Mount the camera 3 to 4 m up, pointing
  straight down (or nearly) over the exit side of the turnstiles, and set `ANCHOR=center`.
  People cannot hide behind each other from above.
- **Side-on also works** where you cannot mount overhead. Put the camera at about 2.5 to 3 m,
  looking across the walkway just past the turnstiles, and set `ANCHOR=bottom` so the
  line is judged at people's feet. Draw the line along the floor.
- Put the line **after** the turnstiles, where people have already come through one at a
  time, not in the queue.
- Leave a couple of metres of walkway visible on each side of the line, so the tracker has
  seen each person for a few frames before they cross.
- Avoid pointing into low sun or bright floodlights, and keep the turnstile arms and gates
  from cutting across the line.
- Use the camera's **sub-stream** (e.g. 640x360 or 704x576 at 10 to 15 fps). Higher
  resolution only costs CPU; the model works at 640 px anyway.
- Check the result: on a busy period, compare the count with the turnstile readings
  for the same half hour, and adjust `CONF` or the line if they differ.

## Deploying with Portainer

The GitHub Actions workflow builds the image, runs the tests inside it, and pushes
`ghcr.io/andycqos74/footfall-counter:latest` on every push to `main`.

1. **Let the server pull the image.** The package is private by default. Either make it
   public (GitHub > your profile > Packages > footfall-counter > Package settings), or in
   Portainer add a registry: *Registries > Add registry > Custom*, URL `ghcr.io`, username
   `andycqos74`, password a GitHub token with `read:packages` (keep it in Vaultwarden).
2. **Create the stack.** *Stacks > Add stack*, name it `footfall-counter`, choose
   *Web editor* and paste `docker-compose.yml` from this repo (or choose *Repository* and
   point it at this repo).
3. **Set the environment variables** in the stack's *Environment variables* section, at
   least `CAMERA_SOURCE` (see `.env.example`). For a USB webcam, also uncomment the
   `devices` and `group_add` lines in the compose file.
4. **Deploy**, then check the container's logs for `Camera connected`.
5. **Open the UI** (see Access), click **Set line**, click the two ends of the line on the
   preview, and check the yellow arrow points into the ground. If it points the wrong way,
   click **Flip entry side**. Walk through once and watch the count go up.

To update, push to `main`, wait for the workflow, then in Portainer open the stack and
click *Update the stack* with *Re-pull image* ticked.

To build on the server instead of using GHCR, deploy from the Git repository and swap
`image:` for `build: .` in the compose file. The build needs about 2 GB of free disk.

## Deploying with plain Docker (no Portainer)

On the Ubuntu server, with Docker Engine and the compose plugin installed
(`docker compose version` should print a version).

**1. Get the files.** You only need `docker-compose.yml`, `.env.example` and, for a USB
webcam, `docker-compose.usb.yml`. Cloning the repo is the simplest:

```bash
sudo mkdir -p /opt/footfall && sudo chown "$USER": /opt/footfall
git clone https://github.com/andycqos74/footfall.git /opt/footfall
cd /opt/footfall
```

**2. Let Docker pull the image.** If the GHCR package is public, skip this. If it is private,
log in once with a GitHub token that has `read:packages` (keep the token in Vaultwarden):

```bash
echo 'ghp_YOUR_TOKEN' | docker login ghcr.io -u andycqos74 --password-stdin
docker pull ghcr.io/andycqos74/footfall-counter:latest    # check: it downloads, no "denied"
```

**3. Set the camera and options.** Put the RTSP password in `.env` rather than on the
command line, and keep the file readable only by you:

```bash
cp .env.example .env && chmod 600 .env
nano .env        # set CAMERA_SOURCE, and BIND_IP if you want the UI on WireGuard/LAN
```

**4. Start it.**

RTSP camera:

```bash
docker compose up -d
```

USB webcam (passes `/dev/video0` through and adds the host's `video` group):

```bash
ls -l /dev/video0                              # check: the camera is there
getent group video | cut -d: -f3               # put this number in .env as VIDEO_GID if it is not 44
# (CAMERA_SOURCE in .env is ignored here; set USB_DEVICE if it is not /dev/video0)
docker compose -f docker-compose.yml -f docker-compose.usb.yml up -d
```

**5. Check it.**

```bash
docker compose ps                    # STATUS shows "healthy" after about a minute
docker compose logs -f footfall      # look for "Camera connected"; Ctrl+C to stop following
curl -s http://127.0.0.1:8080/healthz    # {"ok":true}
```

Then open the UI (see Access below) and set the line as in step 5 of the Portainer section.

**Updating** (after a push to `main` and a green GitHub Actions run):

```bash
cd /opt/footfall
git pull                             # only needed if the compose files changed
docker compose pull && docker compose up -d
docker image prune -f                # remove the old image
```

(Add `-f docker-compose.yml -f docker-compose.usb.yml` to each `docker compose` command
for a USB webcam.)

**Other useful commands**

```bash
docker compose restart footfall      # e.g. after changing .env (or "up -d" to apply .env changes)
docker compose down                  # stop; the counts in the footfall-data volume are kept
docker compose cp footfall:/data/footfall.db ./footfall-backup.db   # back up the counts
```

It restarts on its own after a reboot or crash (`restart: unless-stopped`), and Docker must be
enabled at boot (`sudo systemctl enable docker`).

To build the image on the server instead of pulling it, in `docker-compose.yml` comment out
`image:` and uncomment `build: .`, then run `docker compose up -d --build`.

### Access

The UI has no login, and anyone who can reach it can move the line. So the compose file
publishes port 8080 on `127.0.0.1` only. Remember that Docker port mappings bypass `ufw`,
so do not publish it on `0.0.0.0` on a server with a public IP. Ways in:

- SSH tunnel: `ssh -L 8080:127.0.0.1:8080 you@server`, then browse to http://localhost:8080
- Over WireGuard or the LAN: set `BIND_IP` to the server's WireGuard or LAN address.
- From outside: a Cloudflare Tunnel with Cloudflare Access in front of it.

### Camera on the network

If the server is not at the ground, the camera's RTSP stream has to reach it, for example
over the WireGuard link. Use the sub-stream: at 640x360 and 10 fps that is roughly
0.5 to 1 Mbit/s. A USB webcam only works when the server is physically next to the camera.

### Monitoring

`GET /healthz` returns 200 while frames are being processed and 503 if nothing has been
processed for 30 seconds (camera down). The container's Docker health check uses it, and
an Uptime Kuma HTTP monitor can point at it too.

## API

| Endpoint | |
|---|---|
| `GET /stream.mjpg` | Live annotated preview (MJPEG). |
| `GET /api/stats` | `{"date", "hour", "today", "last_hour", "hourly": [24 counts]}` |
| `GET /api/line`, `POST /api/line` | The line, as `{"p1": [x, y], "p2": [x, y], "flip": bool}` with x and y from 0 to 1. |
| `GET /export.csv?from=YYYY-MM-DD&to=YYYY-MM-DD` | Every entry between the two dates (inclusive, local time). |
| `GET /api/status`, `GET /healthz` | Camera and processing status. |

To read the database directly, copy it out of the volume
(`docker cp footfall-counter:/data/footfall.db .`) and open it in DBeaver. The `events` table
has `ts` (Unix time, UTC), `direction` and `track_id`.

## Tests

```bash
docker run --rm --entrypoint python ghcr.io/andycqos74/footfall-counter:latest -m pytest -q tests
```

- `tests/test_counter.py`: the line geometry (direction, flip, once per track, jitter on the line).
- `tests/test_synthetic_video.py`: builds a synthetic video of a real person cut-out (from
  the sample photo inside the ultralytics package) walking across the line, runs it through
  the full YOLO + ByteTrack pipeline and checks the count goes up by **exactly 1**. It also
  checks that walking the other way counts 0, and that flipping the line makes it count.
- `tests/test_web.py`: saving the line to `config.json`, the stats and the CSV export.

## GDPR and CCTV signage

This is a CCTV system under UK GDPR and the Data Protection Act 2018, even though it keeps
no footage: the camera processes images of identifiable people in real time. The club is
the controller. Before switching it on:

- **Put up signs** at the approach to the turnstiles, before people enter the camera's view.
  Say that CCTV is in use, that it is operated by the club, the purpose
  (counting the number of people entering, for safety and crowd management), and who to
  contact (email or address). Point to the club's privacy notice for the rest.
- **Update the privacy notice** to cover this camera: purpose, lawful basis (legitimate
  interests: ground safety and attendance management), that no images or video are recorded
  or kept, that only anonymous counts with times are stored, and how long the counts are kept.
- **Write a short legitimate interests assessment**, and consider a DPIA (the ICO expects one
  for most new CCTV). The fact that nothing is recorded, no faces are identified and only
  counts are kept is the main point in your favour; write it down.
- **Keep it to the purpose.** Point the camera at the turnstile area only, not at the street,
  neighbouring property or staff areas. Do not add recording without revisiting all of the above.
- **Protect the live view.** The preview shows live images, so keep the UI behind the access
  controls above and limit who has the link.
- Data subject requests: there is no footage to provide, and the stored events cannot be
  linked to a person. Say so in your response, but still answer within a month.

See the ICO's guidance on video surveillance (including guidance on the use of CCTV) for
the current detail. This note is a practical checklist, not legal advice.
