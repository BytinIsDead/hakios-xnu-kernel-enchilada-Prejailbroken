# HakiOS

English · [中文](README.zh.md) · [Українська](README.uk.md)

**Apple's open-source Darwin kernel (XNU, xnu-8796.121.2) on Android phones**, the way Android is Linux on phones: a boot loader of its
own, drivers of its own, a configuration system and a version of its own. The same kernel runs in QEMU with nothing of Apple's and
nothing of any phone's (`make qemu-open`). A research bench, not a ROM: by default it runs from RAM, and a reboot gives the phone back to
Android.

**Documentation:** [docs/](docs/index.md), and the site, [hackios-web.vercel.app](https://hackios-web.vercel.app).

**News, 27 November 2026:** iOS now boots on the OnePlus 6 (128/8). With working multitouch, volume and power buttons, an with partial GPU aceleration.
(It's only with OpenGL and it has artifacts in iOS)
[Metal on the Adreno](docs/reference/metal.md),
[the measurements](docs/reference/metal-measurements.md).

<img width="2448" height="3264" alt="SGCAM_20261212_121940990" src="https://github.com/user-attachments/assets/4bb5fb3c-7994-41a5-8d58-0da782870f79" />
<img width="2448" height="3264" alt="SGCAM_20261212_121955074" src="https://github.com/user-attachments/assets/2cdf8b09-3def-4e47-a3f2-4250e0b2e57c" />
<img width="2448" height="3264" alt="SGCAM_20261212_122006907" src="https://github.com/user-attachments/assets/fbebf077-95b9-46ad-a50c-938d8c865669" />



Start with [Getting started](docs/getting-started/index.md), [On the phone](docs/getting-started/phone.md) or
[Port a device](docs/porting/index.md). What works, part by part: [the documentation's front page](docs/index.md#what-works).

## Repositories

| Repository | Contents |
|---|---|
| [hakios-xnu-kernel](https://github.com/oosexgang/hakios-xnu-kernel) | **common**: the kernel port, every common driver, the loader, user space, the tools, this documentation, and `devices/qemu` |
| [`hakios-metal/`](hakios-metal) | Metal's command model on the Adreno, through the kernel's GPU driver |
| [hakios-sm7325](https://github.com/oosexgang/hakios-sm7325) | POCO X5 Pro 5G: its defconfig, status, UEFI platform, firmware script, and its SoC's layer (Qualcomm SC7280 family) |
| [hakios-mt6768](https://github.com/oosexgang/hakios-mt6768) | Infinix Hot 20 (MediaTek Helio G85): an experimental port with its own loader. Not in this repository's manifest |
| [hakios-uefi](https://github.com/oosexgang/hakios-uefi) | the firmware that starts the loader: Mu-Silicium with HakiOS's boot path, banner and name, and HakiOS's U-Boot |
| [hackios-web](https://github.com/oosexgang/hackios-web) | the website |
| [hackios-xnu-userland](https://github.com/oosexgang/hackios-xnu-userland) | old: a pointer kept for its links. User space is `userland/` here |
| [hackios-xnu-kernel-enchilada](https://github.com/FilipIsCoolLol/hakios-xnu-kernel-enchilada) | The Main repo for the OnePlus 6 |

How they fit: [the repositories](docs/porting/repositories.md).

## What you bring, and what is never here

Nothing of Apple's and no vendor's firmware is in these repositories. The Darwin user space, if you want it, you lay out yourself from an
IPSW you get yourself, and the firmware comes off your own phone; nothing is downloaded for you, decrypted or circumvented. Apple's
services (activation, Apple ID, iCloud, the App Store) are not supported and not a goal.
[What is in the repository, and what never is](docs/index.md#what-is-in-the-repository-and-what-never-is).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) and [COMMUNITY.md](COMMUNITY.md).

## License and legal

The XNU patch and the files derived from it are under the Apple Public Source License 2.0 ([LICENSE.APSL](LICENSE.APSL)), the rest under
MIT ([LICENSE](LICENSE)), as the file headers say. Third parties: [NOTICE](NOTICE),
[THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md), [COMPLIANCE.md](COMPLIANCE.md). What is and is not distributed: [LEGAL.md](LEGAL.md).
None of this is legal advice.

HakiOS is an independent research project. It is **not affiliated with or endorsed by Apple**; "Darwin", "iPhone", "XNU" and "Apple" are
named only to describe what the code works with. If you believe a file here infringes anyone's rights, open an issue and it will be
removed.

## Team

hakios is an experimental project focused on bringing darwin to android hardware. our goal is to make hakios free and accessible to everyone.

@oodze - founder, @netusd - advertising / ceo-dev, @wannqn - dev, @hxfuxyyXD - dev, Rhaenja Hun（杭润嘉） - developer / sponsor

tym sicilium for the sources!
