# Installing the testbed on Ubuntu 24.04

This guide installs the testbed directly on Ubuntu 24.04 servers, without containers. The
Docker image (`docker/Dockerfile`) runs the same build scripts, so both installations contain
the same software in the same places.

| Where | What |
|---|---|
| `/opt/cps/` | Global Arrays, GridPACK (+ `pf_server`, `dsf_server`), HELICS, NS-3 (+ the network federate), Python environment `venv`, Node-RED user directory `node-red`, the testbed code `testbed` |
| `/srv/cps/` | data: `runs/` (one directory per experiment), `grids/` (uploaded grids), `legacy/`, `cluster.json`, `hostfile` |
| `/etc/cps/cps.env` | settings read by the services |
| `cps-api`, `cps-nodered` | systemd services on the head (single server): experiment API on port 8080, Node-RED on 1880 |
| `cps-node` | systemd service on a compute node |
| `cps` | the system user the services run as |

## Requirements

- Ubuntu 24.04 (server or desktop), x86-64.
- 4 or more cores, 8 GB RAM, 15 GB free disk.
- Internet access during the installation (packages, and the GridPACK, HELICS and NS-3 sources).

## Single server

```bash
git clone https://github.com/mazharulmd/cps-testbed-cluster-real.git
cd cps-testbed-cluster-real
./install.sh
```

The first run takes from 15 minutes to over an hour, mostly compiling GridPACK, HELICS and NS-3 (`--jobs N`
limits the parallel compile jobs; without it, one per 2 GB of memory). Before anything is changed the
script checks the Ubuntu version, memory, disk and internet access, and that no experiment is running. The output of the steps goes to
`/var/log/cps-install.log` (`--verbose` shows it). After an interruption run it again: finished steps
are skipped. At the end it runs `cps-verify`, a PASS/FAIL list of all parts with two short
experiments; repeat it at any time with `sudo cps-verify` (`--quick`: without the experiments).
Then it prints the next steps. The addresses:

- Dashboard: `http://<server>:1880/dashboard/guide`
- Node-RED editor: `http://<server>:1880`
- Experiment API and its documentation: `http://<server>:8080/docs`

Everything runs on this server; GridPACK uses up to as many MPI ranks as the server has cores
(`mpi_np` in a scenario file, default `CPS_MPI_NP`).

### Who can reach it

The dashboard and the API answer on the server itself only (`CPS_LISTEN=127.0.0.1` in
`/etc/cps/cps.env`); see *Remote access*. `CPS_LISTEN=0.0.0.0` opens both to the network.
**An installation from before this setting becomes local as well when it is updated**; add the
line `CPS_LISTEN=0.0.0.0` if people use it directly over the network. In Docker the variable
`CPS_PUBLISH` does the same for the published ports.

### Logins

Without a password everyone who can reach ports 1880 and 8080, including every user of the
server, can run experiments, and change the flows, which means running programs as the user
`cps`. The *Cluster* page shows a warning until one is set:

```bash
sudo cps-passwd          # asks for the password twice; sudo cps-passwd --off removes it
```

It protects the dashboard, the Node-RED editor and the experiment API with the same password
(user `admin`, set by `CPS_WEB_USER` / `NODERED_ADMIN_USER` in `/etc/cps/cps.env`), stores it
in `/etc/cps/cps.env` (for Node-RED as a bcrypt hash) and restarts both services. Use at least
8 characters and no quotes, backslashes or spaces.

The dashboard talks to the API with `CPS_WEB_PASSWORD`, so both keep working together.

### Remote access

Keep the ports closed to the internet and reach the server through the institution's VPN or an
SSH tunnel, for example from Windows with MobaXterm (*Tunneling → New SSH tunnel → Local port
forwarding*, local 1880 → `localhost:1880` on the server) or from any terminal:

```bash
ssh -L 1880:localhost:1880 -L 8080:localhost:8080 user@server
# then open http://localhost:1880/dashboard/guide
```

### HTTPS

The testbed itself speaks plain HTTP, so a password would cross the network unprotected. For
direct access without a tunnel keep `CPS_LISTEN=127.0.0.1` and put a web server with HTTPS in
front, for example Caddy (`sudo apt install caddy`), with this `/etc/caddy/Caddyfile`:

```
cps.example.edu {
    reverse_proxy 127.0.0.1:1880
}
```

Then `sudo systemctl reload caddy` and open port 443. Caddy gets the certificate itself if the
name is public and port 80 or 443 is reachable from the internet; inside an institution add
`tls internal` (browsers then ask to trust Caddy's own authority) or
`tls /path/cert.pem /path/key.pem`. Browsers do not need port 8080,
so it can stay closed. Set the password first with `sudo cps-passwd`.

### Services

```bash
systemctl status cps-api cps-nodered          # state
journalctl -u cps-api -f                      # API and experiment queue log
journalctl -u cps-nodered -f                  # Node-RED log
sudo systemctl restart cps-api cps-nodered    # after changing /etc/cps/cps.env
```

Experiments started from the dashboard, the API or `cps-run` write to
`/srv/cps/runs/<date>_<time>_<name>/` (summary, configurations, federate logs, CSV files).

### Command line

```bash
sudo -u cps cps-run --case 118 --duration 10 --mpi-np 4 \
    --event avr:49:1.12:4 --attack fdi-simple --target 49 --fake 1.02 --attack-start 4 --attack-end 9
sudo -u cps cps-run --help
```

### Updating

```bash
cd cps-testbed-cluster-real && git pull
./install.sh
```

The libraries that are already built are kept (GridPACK is rebuilt only when its patches in
`gridpack/patches` changed, which takes most of an hour); the testbed code, the NS-3 federate,
`pf_server` and `dsf_server` are rebuilt, and the services restart. A Node-RED `flows.json`
that was changed in the editor is saved as `flows.json.bak-<date>` before the new one is
installed.

## Cluster

A cluster has one **head** (dashboard, API, HELICS brokers, usually the grid federate) and
one or more **compute nodes** (GridPACK MPI ranks, and the NS-3 or control-center federates
if you place them there).

1. **Install every machine.** On the head `./install.sh`, on each compute node
   `./install.sh --role node`. All machines need the same user `cps` (the
   installer creates it; give it the same UID on every machine if the shared directory is NFS
   without ID mapping).
2. **Share `/srv/cps`.** Export it from the head (or a file server) over NFS and mount it at
   `/srv/cps` on every node, writable for `cps`. For example on the head:
   `sudo apt install nfs-kernel-server`, add `/srv/cps 10.0.0.0/24(rw,sync,no_subtree_check)`
   to `/etc/exports`, `sudo exportfs -ra`; on each node `sudo apt install nfs-common` and add
   `head:/srv/cps /srv/cps nfs defaults 0 0` to `/etc/fstab`.
3. **Names and network.** Every machine must resolve the others' host names (DNS or
   `/etc/hosts`) and reach them on TCP: ssh (22), the HELICS ports (23500 and up) and MPI
   (dynamic ports). If a machine has several network interfaces, set
   `OMPI_MCA_btl_tcp_if_include` and `OMPI_MCA_oob_tcp_if_include` in `/etc/cps/cps.env` to
   the cluster interface.
4. **Describe the cluster on the head**, either on the dashboard's *Cluster* page (nodes and
   their MPI slots, where NS-3 and the control center run, default MPI ranks, experiments at
   the same time; *Save* applies it at once and reports nodes that do not answer) or in
   `/etc/cps/cps.env`:

   ```bash
   CPS_NODES=node1:16,node2:16     # MPI hosts and slots (cores for GridPACK)
   CPS_PLACE_NS3=node1             # NS-3 network federate
   CPS_PLACE_CC=node2              # control-center federate
   CPS_MPI_NP=16                   # default ranks per experiment
   CPS_MAX_JOBS=2                  # experiments at the same time
   ```

   then `sudo systemctl restart cps-api`. Settings saved on the dashboard are kept in
   `/srv/cps/cluster_settings.json` and take precedence; *Use the settings file* on the
   *Cluster* page goes back to `cps.env`. The head creates the cluster's SSH key in
   `/srv/cps/.ssh`, the `cps-node` service on each node installs it, and the head checks that
   every node answers over ssh (`journalctl -u cps-api` shows "node1 reachable").
5. **Check** on the dashboard's *Cluster* page: every node is listed with its cores, MPI
   slots and roles.

An experiment starts only when its MPI ranks fit in the free slots; others wait in the queue.
Each experiment checks the nodes when it starts and leaves out those that do not answer (its
log says which); it stops with a message when a federate's node is down or the remaining
slots are too few for its MPI ranks.

## Uninstall

```bash
sudo systemctl disable --now cps-api cps-nodered cps-node 2>/dev/null
sudo rm -f /etc/systemd/system/cps-*.service /usr/local/bin/cps-{run,passwd,verify} /etc/ld.so.conf.d/cps-testbed.conf
sudo ldconfig && sudo systemctl daemon-reload
sudo rm -rf /opt/cps /etc/cps          # software and settings
sudo rm -rf /srv/cps                   # results and uploaded grids (keep if you need them)
sudo userdel -r cps
```

## Troubleshooting

Start with `sudo cps-verify`; it names the part that fails. Common problems of a new installation
(tunnel, ports, browser cache) are in the [README](../README.md#if-something-does-not-work).

| Problem | What to do |
|---|---|
| Login fails on the dashboard or editor | The user is `admin`; set the password again with `sudo cps-passwd` (passwords written into `/etc/cps/cps.env` by hand with `sed` break on characters such as `&`, `/`, `|`) |
| The dashboard says "Experiment API not reachable" | `systemctl status cps-api`; `journalctl -u cps-api` |
| A job fails | The log under the job on the *Experiments* page; the federate logs (`grid.log`, `ns3.log`, `cc.log`, `broker.log`, `gridpack/pf_server.log`) in the run directory |
| A node is shown as not reachable | `sudo -u cps ssh node1 true` on the head; check that `/srv/cps` is mounted on the node and `systemctl status cps-node` there |
| MPI hangs between nodes | Set `OMPI_MCA_btl_tcp_if_include` / `OMPI_MCA_oob_tcp_if_include` to the interface that connects the nodes; open the firewall between them |
| A grid upload is rejected | The message names the problem (missing `mpc.gen`, no slack bus, power flow does not converge) |
