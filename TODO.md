# TODO

## On GitHub

- Push the new checks (trap ports, imitations of the Wi-Fi, DHCP and DNS) and the column Ping, then check the run of
  [build-exe.yml](.github/workflows/build-exe.yml).

## To check by hand

- Install it with pipx on Ubuntu or Mint, with the steps of the README.
- The big button on [python.org](https://www.python.org/downloads/) now gives the Python install manager, not the
  installer. Try it on a PC without Python: does `build_exe.ps1` find that Python, and does the `pip install` of
  the README work? If not, name the standalone installer in both. pgpuzzles has the same script.
- Build LanWatch.exe with the code as it is now, and use it. Panda asks about each new build before it starts,
  so the smoke test (`.\build_exe.ps1 -SmokeTest`) needs somebody who chooses Allow. Does the column Ping have
  numbers? With Python it has.
- The tab Wi-Fi on Windows, on a computer that is connected by Wi-Fi: Known has to say `connected`. Then without
  the permission for the location: turn off Location services for a moment, and look for the message and its
  button.
- The name of a device that joins, on Windows: turn the Wi-Fi of a phone off and on while LanWatch.exe runs. Does
  the name come, or at least the system, such as Android 14? It comes in at the UDP port 67, so the firewall of
  Windows or Panda has to allow it first. Does one of them ask? If not, do the steps of the README for the firewall
  help?
- A mobile hotspot of Windows that is turned on while LAN Watch runs: it uses that port too, at another address, so
  both should work.
- The trap ports with LanWatch.exe: open `http://<address of this computer>:5555` in the browser of a phone. Does the
  warning about the phone come, also with the firewall of Windows or Panda as it is? With Python instead of the exe it
  came. Then look at the notes about the router: do they say who gives out the IP addresses (DHCP)?
- What touches the trap ports by itself in the first weeks, such as the antivirus program of another computer. If one
  kind of device does it all the time, the text of the warning can name it.
- The warning about a new access point with the name of your Wi-Fi: turn on the hotspot of a phone with that name and a
  password, and wait for 10 minutes, or open the tab Wi-Fi.
- The menu of the Wi-Fi adapters on a Linux computer that has two of them.
- The start after a login: turn on Start with Windows, sign out and in again, and look for the icon beside the
  clock. On Linux too, where it is Start after login.

## Code that is hard to follow

- [app.py](planwatch/app.py) has 1,390 lines, and its class `App` 78 functions that share about 80 values. Take the
  warnings, the history with the log file and the card of a device out of it, as
  [wifi_tab.py](planwatch/wifi_tab.py) is already.
- `see()` in [devices.py](planwatch/devices.py) and `identify()` in [identify.py](planwatch/identify.py) do too much in
  one function. Split them into steps with names.
- [wifi.py](planwatch/wifi.py) and [dhcp.py](planwatch/dhcp.py) read packets by bare numbers, such as 48, 221, 12 and 60.
  Give the numbers names, and link the standards (IEEE 802.11, RFC 2131 and 2132).
- The section Development of the README lists the files. It does not say how a look goes through them, nor what to change
  for a new column, port or check.
