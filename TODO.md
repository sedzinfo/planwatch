# TODO

## On GitHub

- Push the graph of the Wi-Fi networks and the search for more names, then check the run of
  [build-exe.yml](.github/workflows/build-exe.yml).

## To check by hand

- Install it with pipx on Ubuntu or Mint, with the steps of the README.
- The big button on [python.org](https://www.python.org/downloads/) now gives the Python install manager, not the
  installer. Try it on a PC without Python: does `build_exe.ps1` find that Python, and does the `pip install` of
  the README work? If not, name the standalone installer in both. pgpuzzles has the same script.
- Build LanWatch.exe with the code as it is now, and use it. Panda asks about each new build before it starts,
  so the smoke test (`.\build_exe.ps1 -SmokeTest`) needs somebody who chooses Allow.
- The tab Wi-Fi on Windows, on a computer that is connected by Wi-Fi: Known has to say `connected`. Then without
  the permission for the location: turn off Location services for a moment, and look for the message and its
  button.
- The name of a device that joins, on Windows: turn the Wi-Fi of a phone off and on while LanWatch.exe runs. Does
  the name come, or at least the system, such as Android 14? It comes in at the UDP port 67, so the firewall of
  Windows or Panda has to allow it first. Does one of them ask? If not, do the steps of the README for the firewall
  help?
- A mobile hotspot of Windows that is turned on while LAN Watch runs: it uses that port too, at another address, so
  both should work.
- The menu of the Wi-Fi adapters on a Linux computer that has two of them.
- The start after a login: turn on Start with Windows, sign out and in again, and look for the icon beside the
  clock. On Linux too, where it is Start after login.
