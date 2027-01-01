# planwatch: who is on your network

[Windows executable](#windows-executable) · [Screenshots](#screenshots)

## What it does

LAN Watch is a window that shows the devices on your home network, and warns when a new one joins. You
decide which devices you trust. It also shows the Wi-Fi networks in reach, and how well they are
protected. It is written in Python with tkinter and needs nothing else. On Windows it also comes as one
executable that runs without Python.

For each device it shows:

| What | Where it comes from |
|---|---|
| Name | The name that you give it, or the one that it has itself: by mDNS, UPnP, LLMNR, NetBIOS, DHCP or the router |
| IP address | The network, with the addresses that the device had before |
| MAC address | The network |
| Manufacturer | The public lists of the makers of network cards, from the IEEE |
| Make and model | The device itself, if it tells: many TVs, printers, speakers and routers do. Some phones tell at least their system, such as Android 14 |
| Type | A guess from the above, such as camera, printer, phone or computer |
| Security | Its open ports and what they mean, and the ports that the router opens to the internet for it |
| First and last seen | The looks at the network |

It works on Windows and Linux.

## Features

- **Warnings**: a window comes up when a new device joins, with what is known about it and the buttons
  Trust and Don't trust. In the table the device is red until you trust it, and it warns again each time
  it comes back after 10 minutes or more.
- **Intervals**: it looks at the network every minute, every 5, 10 or 30 minutes, every hour, or only
  when you ask.
- **Log file**: if you want, every event goes to a CSV file as well, in a place that you choose.
- **Security notes**: warnings for what is risky, such as Telnet, FTP, Android debugging or a port that is
  open to the internet, and hints for what is good to know, such as file sharing.
- **Wi-Fi networks**: a tab with all networks in reach, how they are protected, how strong they are and on
  which channel, with a warning when one may be an imitation of another. With several Wi-Fi adapters, you can
  choose which one to use.
- **Graph of the channels**: the same networks as arches over the channels that they use. It shows who shares your
  channel, and where there is room.
- **The router**: a warning when it suddenly has another MAC address, as another device can pose as the
  router to read what goes through it.
- **Other networks**: on a laptop, it does not watch the network of somebody else, unless you ask.
- **History**: what happened and when.
- **Beside the clock**: on Windows it keeps watching when you close the window. Its icon has a red dot
  while a device is there that you do not trust.

## Installation

To use the executable on Windows, go to [Windows executable](#windows-executable): it needs none of
this.

### 1. Install Python

Install Python 3.9 or newer from [python.org](https://www.python.org/downloads/). It comes with
tkinter on Windows. On Linux, install tkinter with your package manager as well, such as
`sudo apt install python3-tk`.

### 2. Install planwatch

From GitHub:

```
pip install git+https://github.com/sedzinfo/planwatch
```

This needs [Git](https://git-scm.com/downloads). Without Git, install the zip of the `main` branch:

```
pip install https://github.com/sedzinfo/planwatch/archive/refs/heads/main.zip
```

On Ubuntu, and on other Linux systems where pip stops with `externally-managed-environment`, install
it with pipx instead, and then open a new terminal:

```
sudo apt install git pipx python3-tk
pipx install git+https://github.com/sedzinfo/planwatch
pipx ensurepath
```

Or from a clone of the repository, in its top folder:

```
git clone https://github.com/sedzinfo/planwatch
cd planwatch
pip install -e .
```

A clone also runs without installing, and so without pip, as under Usage.

## Usage

Start it:

```
planwatch
```

In a clone that is not installed, run `python -m planwatch` in its top folder. On Linux, write
`python3` instead of `python`. To try it with made-up devices, without a look at your network, add
`--demo`.

### The first start

The first look takes about 6 seconds. Every device is new then, and no warning comes up for the first 5
minutes. Choose the devices that you know and press Trust, or press Trust all when you know them all.
From then on, a new device is worth a warning.

What a device is takes some seconds more to find out. A phone often has neither a name nor a maker:
phones, and some laptops, make up a MAC address for each network for privacy. You can give every device
a name of your own, and you need to trust a phone again when it changes its address. In the settings of
the phone you can turn that off for your own Wi-Fi. There are [more ways](#devices-without-a-name) to find out
which device it is.

A computer with a cable and Wi-Fi has two network cards, and so two lines in the table.

If Windows or your antivirus asks whether LAN Watch may use the network, allow it, also on public networks, as
Windows counts many home networks as public. Without that, some names are missing. The app listens only while it
is on your own network.

### How often it looks

Choose it in the menu at the top right. Every minute is the usual interval, and the best one for a
warning: with longer intervals, a device that comes for a few minutes can be missed. A look is cheap: it
sends a few tiny packets to each address of the network. Look now, or F5, looks at once. Both hold for the
Wi-Fi networks too, while their tab shows.

What a device is, and its open ports, are found out when the app starts, when the device is new or has a new
address, and then every 6 hours. Check now does it again at once. The ports are not checked when the switch
Check open ports is off.

### Devices without a name

The app asks every device for its name, in all the ways that are usual at home. Some never tell one, such as many
gadgets, and a phone answers only while somebody uses it. So the app asks those that gave neither a name nor a model
again every 5 minutes, and when they come back. You can find out more:

- **Let it join again.** Most devices tell the router their name when they join, and on Windows the app hears that
  too. (On Linux only root may.) While LAN Watch runs, turn the Wi-Fi of the phone off and on again, or unplug the
  gadget for a moment. Since Android 15 a phone has a switch for it: Send device name, under Privacy in the settings
  of your Wi-Fi. An iPhone with a private address says only iPhone, or nothing.
- **Use it, and press Check now** while its screen is on.
- **Open the tab Wi-Fi once** for a router, a repeater or an access point: its Wi-Fi often tells the model.
- **Look at the page of the router.** Many list the names that the devices told when they joined.
- **Turn it off.** When you have a guess which device it is, turn that one off. If you are right, the dot at the start
  of its line is hollow a few minutes later.

Then write a name in the field Your name for it. It stays, also when the device says another one.

If no device ever tells its name when it joins, the firewall is probably in between. Add LanWatch.exe under Windows
Security > Firewall & network protection > Allow an app through firewall, for private and public networks.

### The Wi-Fi networks in reach

The tab Wi-Fi shows the Wi-Fi networks around the computer, the strongest first. This needs a Wi-Fi adapter, but
the computer can be connected with a cable. Each row is an access point: most routers have one at 2.4 GHz and
one at 5 GHz, with the same name.

| Column | What it tells |
|---|---|
| Known | `connected`: this computer uses it. `yours`: it belongs to a device on your network that you trust, such as the router. `saved`: this computer has its password |
| Security | WPA3 is the best protection, and WPA2 is good with a long password. What is risky is red: no password, only the old WEP or WPA, or a network that may be an imitation |
| Signal, Band, Channel, Standard | How well it reaches you, and how it sends. Your own network is slower when many others are on its channel |
| MAC address, Manufacturer, Make and model | The access point itself, as far as it tells |

Choose a network to see more: the device that it belongs to, how many devices are on it, and whether WPS is on,
which makes it easier to join, also for others.

The buttons Table and Graph at the top choose how the networks show. In the graph, each access point is an arch
over the channels that it uses, and the stronger its signal is, the higher the arch. The bands are side by side:
2.4 GHz, 5 GHz and 6 GHz, each of them only when your adapter hears a network there. Networks whose arches overlap
have to share the air, and that slows them down. If your router lets you choose the channel, take one with few
arches over it. At 2.4 GHz take 1, 6 or 11: these three do not overlap. The networks that you know are blue, what is
risky is red, and the others are gray. Point at an arch to see what it is, and click it to see all about it. Where
many are close together, only the names that have room show.

A computer can have several Wi-Fi adapters, such as one inside and one at USB. All of them listen, and the one that
hears a network best counts. To use only one, choose it in the menu at the top, which is there when the computer
has more than one. That also shows how well each of them hears: some know only 2.4 GHz. One that you plug in later
is in the menu after the next look.

An imitation has the name of a network that you know, so that your devices join it by mistake. There is a
warning when a network has no password and others with its name have one. There is a hint when a network has the
name of your Wi-Fi but the app does not see it on your network, which can also be a repeater of yours.

Windows 11 shows Wi-Fi networks only to apps that may use the location, as the networks around you tell where
you are. If the tab says so, turn on Location services and Let desktop apps access your location, in Settings >
Privacy & security > Location. The app does not use the location itself. It looks only while the tab shows, and
Windows can show its location sign beside the clock then.

On Linux it needs NetworkManager, which most desktops have. That does not tell the standard, the model, WPS and
the number of devices. Only version 1.46 and newer tell how wide the channel of a network is, and not at 6 GHz.
Otherwise each arch of the graph is 20 MHz wide, the least that Wi-Fi uses.

### To keep a device out

The app only tells you that a device is there. The router can keep it out. Open its page with its IP address in
the browser, and then:

- **Change the password of the Wi-Fi** when you don't know whose device it is, as its owner has the password. All
  devices have to sign in again with the new one, and those without it stay out. Use WPA2 or WPA3, and turn WPS
  off.
- **Block its MAC address** when you want only this device out. Routers call that MAC filter, access control or
  black list. To copy the address, right-click the device in the table and choose Copy MAC address. It is not a
  strong lock: a device can change its MAC address, and phones do that by themselves.
- **Use the guest network** for what may go to the internet but not to your other devices, such as the phone of a
  visitor or a camera.
- **Pull out its cable** if it has one. The password of the Wi-Fi does not stop it.

### The log file

Turn on the switch Log file, and choose where to keep the file. Each event is a row:

| Column | What it holds |
|---|---|
| `time` | When it happened, such as 2027-01-01 12:41:03 |
| `event` | `new device`, `online`, `offline`, `trusted`, `not trusted`, `port opened`, `router changed`, `no network`, `forgotten`, `started`, `stopped`, `error`, `log started` or `log ended` |
| `name`, `ip`, `mac`, `manufacturer`, `model`, `type`, `trust` | The device, as it was then. Empty when the event is not about a device |
| `note` | More about the event, such as which port opened |

The file grows until you turn the log off or choose another file. It opens in Excel. While Excel has it open,
the app can't write to it, so the rows wait until Excel closes it. In R, this reads it:

```r
events <- read.csv(file = "LAN Watch log.csv", fileEncoding = "UTF-8-BOM")
```

### The start after a login

The switch Start with Windows (Start after login on Linux) starts the app after each login, without its
window.

On Windows, a click on the icon beside the clock opens the window, and a right click has the menu with
Quit. Windows may keep the icon behind the small arrow there. On Linux there is no such icon: the app stays
in the taskbar, and closing its window ends it.

### What it can't do

- It can't keep a device out, but [the router can](#to-keep-a-device-out).
- It sees only the network that the computer is on, not the guest network of the router.
- A device whose address is outside the range of the network shows only if it has one of the usual addresses of
  routers, such as 192.168.1.1. An old router that serves as an access point is often like that.
- A device can copy the MAC address of one that you trust. Then it looks like that one.
- A type is a guess, and the names are what the devices say themselves. Some [say none](#devices-without-a-name).
- It tells which ports are open, not whether the device behind them is safe.
- It watches only while the computer is on.

### Your data

The app sends nothing about your network to the internet. It asks only the devices on your own network. To the
Wi-Fi networks, and to what devices tell the router when they join, it only listens. It downloads the lists of
makers from the [IEEE](https://standards-oui.ieee.org/), once a month at most.

The list of devices, the history and the lists of makers are in `%LOCALAPPDATA%\planwatch` on Windows and
in `~/.config/planwatch` on Linux. To remove the app, turn off the start after a login, quit it, and delete
this folder and the executable, or run `pip uninstall planwatch`.

At its very first start the app takes over the devices that
[lan_watch.py](https://github.com/sedzinfo/shell_scripts#lan_watchpy) trusts, the script that it grew out of.

Use it only on your own network, or where you may: it connects to the ports of every device on it, which
others can take for an attack.

## Windows executable

Every push builds LanWatch.exe, which runs on Windows without Python. The GitHub Actions workflow
[build-exe.yml](.github/workflows/build-exe.yml) runs the tests, builds the file with
[build_exe.ps1](build_exe.ps1), checks that the app opens and works, and keeps the file for 30 days. To
download it, sign in to GitHub, and then:

1. Open the [successful builds](https://github.com/sedzinfo/planwatch/actions/workflows/build-exe.yml?query=is%3Asuccess)
   and click the newest one.
2. At the bottom of its page, under Artifacts, click LanWatch-windows.
3. Unzip the file you get, LanWatch-windows.zip: it holds LanWatch.exe.
4. Put LanWatch.exe in a folder where it can stay, as the start after a login uses it from there.

After 30 days the file of a build is gone. Then start a new build with Run workflow on the same page
(this needs write access to the repository), or build the file yourself, as below.

With the [GitHub CLI](https://cli.github.com/), signed in, these lines in PowerShell download the
newest build:

```
$run = gh run list --repo sedzinfo/planwatch --workflow build-exe.yml --status success --limit 1 --json databaseId -q '.[0].databaseId'
gh run download $run --repo sedzinfo/planwatch --name LanWatch-windows --dir "$HOME\Downloads\LanWatch-$run"
```

The executable is not signed, so Windows SmartScreen may warn the first time it runs: choose More
info, then Run anyway. Some antivirus programs, such as Panda, ask first whether an unknown application
may run: choose Allow. Until then it does not start, and they ask again for each new build. It is a single
file that unpacks itself on start, so the start can take a few seconds.

To build it yourself on Windows, run [build_exe.ps1](build_exe.ps1) in PowerShell in the top folder:

```
.\build_exe.ps1
```

If PowerShell says that running scripts is disabled, run
`powershell -ExecutionPolicy Bypass -File .\build_exe.ps1` instead, with the same switches after it.

You can also right-click the file in Explorer and choose Run with PowerShell, if running scripts is
allowed. Its window then waits for Enter before it closes, so that you can read what the script did.

It needs Python 3.9 or newer, as under Installation, and the internet the first time. It installs
PyInstaller in a Python environment of its own in your temp folder, so your Python stays as it is,
and writes LanWatch.exe in the top folder. Quit LAN Watch before you build it again.

- `-SmokeTest` then starts the app with made-up devices, as the workflow does: it uses each of its parts
  once and closes.
- `-Python` builds with another Python, given by the path of its python.exe, such as
  `-Python C:\Python313\python.exe`.
- `-CompileBootloader` compiles the start-up code of the .exe, as the workflow does, instead of using
  the one that comes with PyInstaller, which antivirus programs flag more often. It needs a C
  compiler, such as Visual Studio Build Tools, and the internet each time.

## Screenshots

The devices and networks in these pictures are made up. The pictures follow your GitHub theme, dark or light.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="screenshots/window-dark.png">
  <img src="screenshots/window-light.png" alt="The window: a table of twelve devices with their names, addresses, makers, models, types and security, two of them new and a camera that is not trusted. Below it is what is known about the camera, with a warning about its Telnet port" width="100%">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="screenshots/wifi-dark.png">
  <img src="screenshots/wifi-light.png" alt="The Wi-Fi tab: a table of twelve access points with their names, security, signal, band, channel, standard, addresses and makers. Three are red: one that may be an imitation of the own network, a cafe without a password and an old network with WEP" width="100%">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="screenshots/graph-dark.png">
  <img src="screenshots/graph-light.png" alt="The graph in the Wi-Fi tab: the same access points as arches over the channels of 2.4 GHz and 5 GHz, as high as their signal. Three known ones are blue, three risky ones at 2.4 GHz are red, and the others are gray. Below it is what is known about one that may be an imitation of the own network" width="100%">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="screenshots/warning-dark.png">
  <img src="screenshots/warning-light.png" alt="The warning about a new device, with its name, type and addresses, and the buttons Show, Don't trust and Trust" width="45%">
</picture>

## Development

The package [planwatch](planwatch) has these parts:

- [app.py](planwatch/app.py): the window and the warnings;
- [network.py](planwatch/network.py): finds the network of this computer and the devices on it;
- [identify.py](planwatch/identify.py): finds out what a device is;
- [dhcp.py](planwatch/dhcp.py): hears the name that a device tells when it joins;
- [security.py](planwatch/security.py): the ports that are checked, and what they mean;
- [wifi.py](planwatch/wifi.py): finds the Wi-Fi networks in reach, and what matters about them for security;
- [wifi_tab.py](planwatch/wifi_tab.py): the tab that shows them;
- [wifi_graph.py](planwatch/wifi_graph.py): the graph in that tab;
- [picture.py](planwatch/picture.py): draws its lines with smooth edges, which Tk can't;
- [table.py](planwatch/table.py): what the tables of the devices and of the Wi-Fi networks share;
- [devices.py](planwatch/devices.py): the list of devices, its file, the history and the log file. What is
  new, online or back after a while is decided here;
- [worker.py](planwatch/worker.py): the threads for what takes time, so that the window never stops for it;
- [tray.py](planwatch/tray.py): the icon beside the clock of Windows;
- [icon.py](planwatch/icon.py): draws the icon of the app;
- [autostart.py](planwatch/autostart.py): the start after a login;
- [demo.py](planwatch/demo.py): the made-up devices and networks for `--demo`, the screenshots and the smoke
  test;
- [helpers.py](planwatch/helpers.py): the small parts that the others share.

Everything that a device or an access point sends can be made up, so [identify.py](planwatch/identify.py),
[dhcp.py](planwatch/dhcp.py) and [wifi.py](planwatch/wifi.py) trust none of it: texts are cleaned and cut, pages are
read only from the device that answered, and only their start.

Run the tests in the top folder. They use neither your network nor your list of devices, and no window
shows:

```
python -m unittest
```

## License

GPL-3: see [LICENSE](LICENSE).

![Stars](https://img.shields.io/github/stars/sedzinfo/planwatch)
![Watchers](https://img.shields.io/github/watchers/sedzinfo/planwatch)
![Repo Size](https://img.shields.io/github/repo-size/sedzinfo/planwatch)
![Open Issues](https://img.shields.io/github/issues/sedzinfo/planwatch)
![Forks](https://img.shields.io/github/forks/sedzinfo/planwatch)
![Last Commit](https://img.shields.io/github/last-commit/sedzinfo/planwatch)
![Contributors](https://img.shields.io/github/contributors/sedzinfo/planwatch)
![License](https://img.shields.io/github/license/sedzinfo/planwatch)
![Workflow Status](https://img.shields.io/github/actions/workflow/status/sedzinfo/planwatch/build-exe.yml)
