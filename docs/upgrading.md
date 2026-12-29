# Upgrading


## Rename from Direwolf Control

Version 0.4.3 renames Direwolf Control to PacketBeam. Install it the same way as any other upgrade:

~~~bash
git pull
sudo ./install.sh
~~~

If the old installation is present, the installer:

1. Stops and disables `direwolf-control.service`.
2. Moves `/etc/direwolf-control` to `/etc/packetbeam` and `/var/lib/direwolf-control` to `/var/lib/packetbeam`, keeping ownership and permissions, including the password hash.
3. Installs `packetbeam.service`, `/usr/local/bin/packetbeam`, and `/usr/local/lib/packetbeam/pb-helper`.
4. Leaves `/usr/local/bin/direwolf-control` as a symlink to `packetbeam` for one release.
5. Replaces the sudoers file for the `direwolfctl` account and checks it with `visudo`.
6. Removes the old unit file and the old program files, then starts `packetbeam.service`.

The `direwolfctl` account is not renamed. Dire Wolf and LinBPQ are not started, stopped, or restarted. Running the installer again is safe.

To choose a port, run `sudo ./install.sh --port 8766`. Without `--port`, an upgrade keeps the port already saved in `control.env`. The port conflict check and the address printed at the end use that port.

## Upgrade the dashboard

The installer can be run again safely. It keeps your existing password and does not start, stop, or restart Dire Wolf.

1. In your copy of the repository, download the new version:
   ~~~bash
   cd packetbeam
   git pull
   ~~~
2. Read [CHANGELOG.md](../CHANGELOG.md) to see what changed.
3. Run the installer:
   ~~~bash
   sudo ./install.sh
   ~~~

You should see:

~~~text
Keeping the existing dashboard password.
...
PacketBeam is installed.
...
This installer did not start Dire Wolf.
~~~

At the end, the installer runs `sudo packetbeam self-test` to verify the dashboard's permissions. If any check fails, the output names the command and explains what to do.

Restarting the dashboard signs you out. Sign in again with the same password.

Upgrades keep your AI settings and any saved AI connection keys in `/etc/packetbeam/ai-api-keys.json`. Ollama remains the active AI source unless you switch it yourself.

### Install a specific release

~~~bash
git fetch --tags
git checkout v0.1.2
sudo ./install.sh
~~~

To return to the latest development version later, run `git checkout main`.

### Roll back the dashboard

Check out an earlier release tag and run `sudo ./install.sh` again.

## Upgrade Dire Wolf

**The dashboard never upgrades Dire Wolf automatically.** You decide when to upgrade.

Upgrading can restart services or change files. Before upgrading, disconnect the radio cable or make sure no automatic transmissions are enabled.

1. Check the installed version:
   ~~~bash
   dpkg-query -W direwolf
   ~~~
2. Check what Ubuntu offers:
   ~~~bash
   apt-cache policy direwolf
   ~~~
3. Back up your configuration:
   ~~~bash
   sudo cp -a /etc/direwolf.conf /root/direwolf.conf.before-upgrade
   ~~~
4. Note whether Dire Wolf is running and whether it starts at boot:
   ~~~bash
   systemctl is-active direwolf
   systemctl is-enabled direwolf
   ~~~
5. Preview the upgrade and check that it does not remove other programs you need:
   ~~~bash
   sudo apt-get -s install --only-upgrade direwolf
   ~~~
6. Upgrade:
   ~~~bash
   sudo apt-get install --only-upgrade direwolf
   ~~~
7. Check the service state again. If Dire Wolf should remain stopped:
   ~~~bash
   sudo systemctl disable --now direwolf
   ~~~
8. Open the dashboard's **Health check** and **Configuration** pages to confirm everything still looks right.

If you installed Dire Wolf from source, follow the build instructions in the [Dire Wolf repository](https://github.com/wb2osz/direwolf).

---

[Back to README and contents](../README.md#documentation) · [Glossary](glossary.md)

## Dire Wolf and LinBPQ during an upgrade

Running `sudo ./install.sh` again installs Dire Wolf or LinBPQ only if it is missing. If Dire Wolf is already installed, the installer does not stop, disable, or upgrade it, even if it is running. If LinBPQ is already installed, its binary and `bpq32.cfg` are left alone unless you pass `--upgrade-linbpq`. That option refuses to replace the binary while LinBPQ is running, and it keeps the previous binary as `linbpq.previous`.
