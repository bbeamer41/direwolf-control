# Contributing

Thanks for helping improve Direwolf Control. This project aims to make packet radio easy for newcomers.

## Set up development

You need Python 3. The code has no third-party dependencies.

~~~bash
git clone https://github.com/bbeamer41/direwolf-control.git
cd direwolf-control
python3 -m unittest discover -s tests -v
~~~

Read [Architecture](architecture.md) for an overview of the code.

Do not develop by pointing the dashboard at a live radio. Use temporary configuration files and mocked system calls.

## Run checks

~~~bash
python3 -m py_compile direwolf_control/*.py
python3 -m unittest discover -s tests -v
python3 scripts/check_links.py
~~~

If Node.js is available, check the browser script:

~~~bash
node --check direwolf_control/static/app.js
~~~

If you change the installer, run `bash -n install.sh`.

## Make a change

1. Create a branch for your change.
2. Make the change and add tests for any behavior you fix or add.
3. Update the documentation if users will notice the change.
4. Run the checks.
5. Open a pull request describing what changed and how you tested it.

Keep secrets out of the repository. Use `N0CALL` and placeholders such as `<your-passcode>` in examples.

## Commit style

- Write a short subject line in the imperative mood, such as "Fix wizard completion after saving".
- Separate unrelated changes into different commits.
- Set your Git name and email for the repository if you use a project-specific identity:
  ~~~bash
  git config user.name "Your Name"
  git config user.email "you@example.com"
  ~~~

## Release process

Maintainers release versions in these steps:

1. Make sure all checks pass.
2. Update `__version__` in `direwolf_control/__init__.py` and `server_version` in `direwolf_control/server.py`.
3. Add an entry to the top of `CHANGELOG.md`.
4. Commit and push to `main`.
5. Create and push an annotated tag:
   ~~~bash
   git tag -a v0.1.2 -m "Direwolf Control v0.1.2"
   git push origin main
   git push origin v0.1.2
   ~~~
6. Create a GitHub release with the changelog notes:
   ~~~bash
   gh release create v0.1.2 --title "Direwolf Control v0.1.2" --notes-file release-notes.txt
   ~~~
7. Deploy the dashboard to the target computer by running `sudo ./install.sh` there. See [Upgrading](upgrading.md).

A Direwolf Control release never upgrades Dire Wolf itself.

---

[Back to README and contents](../README.md#documentation) · [Glossary](glossary.md)
