# TODO

## On GitHub

- Push the change in `planwatch/test_app.py`: without it [build-exe.yml](.github/workflows/build-exe.yml) stops
  at the tests. Then check its run, the LanWatch.exe that it keeps, and the steps and links of the README that
  need GitHub: the installation with pip and pipx, the download of the executable, and the badges.

## To check by hand

- Build LanWatch.exe with the code as it is now, and use it. Panda asks about each new build before it starts,
  so the smoke test (`.\build_exe.ps1 -SmokeTest`) needs somebody who chooses Allow.
- The tab Wi-Fi on Windows, on a computer that is connected by Wi-Fi: Known has to say `connected`. Then without
  the permission for the location: turn off Location services for a moment, and look for the message and its
  button.
- The start after a login: turn on Start with Windows, sign out and in again, and look for the icon beside the
  clock. On Linux too, where it is Start after login.
