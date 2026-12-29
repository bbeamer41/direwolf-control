# Uninstall

These steps remove the dashboard only. They do not remove Dire Wolf and do not change other programs such as Graywolf or Crossbeam.

## Remove the dashboard

You can run the uninstall script from the repository:

~~~bash
sudo ./scripts/uninstall.sh
~~~

Pass `--purge` to also remove `/etc/packetbeam` and `/var/lib/packetbeam`. Or run the commands by hand:

~~~bash
sudo systemctl disable --now packetbeam.service
sudo rm -f /etc/systemd/system/packetbeam.service
sudo rm -f /etc/sudoers.d/direwolfctl
sudo rm -f /usr/local/bin/packetbeam
sudo rm -rf /opt/packetbeam /usr/local/lib/packetbeam
sudo systemctl daemon-reload
~~~

Check the sudo configuration afterwards:

~~~bash
sudo visudo -c
~~~

## Keep or delete settings and backups

The steps above leave these directories in place:

| Directory | Contents |
| --- | --- |
| `/etc/packetbeam` | The dashboard password hash and settings, and possibly the initial password. |
| `/var/lib/packetbeam` | Configuration backups, the setup-complete marker, and the AI helper settings and optional token, and the on-air responder settings. |

Keep them if you might reinstall the dashboard. To delete them permanently:

~~~bash
sudo rm -rf /etc/packetbeam /var/lib/packetbeam
~~~

The backed-up configuration files may contain your APRS-IS passcode.

## Remove the direwolfctl user

Remove this user only if you no longer use it, including for SSH administration:

~~~bash
sudo userdel --remove direwolfctl
~~~

## Dire Wolf and LinBPQ installed by PacketBeam

By default, uninstalling PacketBeam leaves Dire Wolf and LinBPQ installed. To remove the Dire Wolf and LinBPQ that the PacketBeam installer installed, run:

~~~bash
sudo ./scripts/uninstall.sh --purge-radio-software
~~~

This removes only software recorded as installed by the PacketBeam installer. It keeps `/etc/direwolf.conf` and `/opt/linbpq/bpq32.cfg`. Dire Wolf or LinBPQ that was already present before PacketBeam is not removed.

## Dire Wolf

Your Dire Wolf configuration remains at `/etc/direwolf.conf`. Dire Wolf continues to run or remain stopped as it was.

If you also want to remove Dire Wolf:

~~~bash
sudo systemctl disable --now direwolf
sudo apt-get remove direwolf
~~~

---

[Back to README and contents](../README.md#documentation) · [Glossary](glossary.md)
