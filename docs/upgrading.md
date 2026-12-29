# Upgrading

## Upgrade the dashboard

The installer can be run again safely. It keeps your existing password and does not start, stop, or restart Dire Wolf.

1. In your copy of the repository, download the new version:
   ~~~bash
   cd direwolf-control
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
Direwolf Control is installed.
...
This installer did not start Dire Wolf.
~~~

Restarting the dashboard signs you out. Sign in again with the same password.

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
