# OnePlus 6, start to finish (short)

This page is the short way: get HakiOS onto a OnePlus 6 and start it. Long version: [On the phone](phone.md), the port's own
notes: [The port's build and boot notes](../porting/enchilada-ios16-build-and-boot.md).

**What happens to your phone: nothing is installed.** The boot loader, the kernel and the system image are sent into the
phone's memory. A restart brings Android back. The only thing written is the loader's log, a few KB, to the phone's
`logdump` partition.

## 1. What you need

- OnePlus 6 (`enchilada`), boot loader unlocked.
- A computer with `adb` and `fastboot` ([platform-tools](https://developer.android.com/tools/releases/platform-tools)).
- This repository on that computer: `git clone <this repository> && cd <it>`.
- About 20 minutes.

## 2. Get the two files

You need `hakios-kernel` (the kernel) and `loader.efi` (the boot loader).

**Easy way: from GitHub.** Open the repository on GitHub → **Actions** → **build** → the newest green run → scroll to
**Artifacts** → download **hakios-kernel** and **loader.efi**. Unzip them and put `hakios-kernel` at the top of the
repository (next to `Makefile`), and `loader.efi` in `xnuloader/`.

**Or build them yourself**, if your computer has the tools: `make enchilada_defconfig FRAGMENTS=nogpu && make kernel`,
then `make loader-open`. `nogpu` is explained in step 8.

## 3. Get the firmware that starts the loader

HakiOS's U-Boot starts the loader on the phone. Build it once:

```sh
make u-boot-img          # hakios-u-boot.img
```

`make u-boot-img` makes one file with U-Boot in it. `xl` (step 5) uses the same file.

## 4. Plug the phone in

```sh
adb devices             # your phone must be listed, and say "device"
```

If the list is empty: unlock the phone, and accept the "Allow USB debugging" question on its screen.

## 5. Start it

```sh
DEVICE=enchilada XL_FIRMWARE=u-boot XL_SECS=600 ./xl run
```

`xl run` does four things: it gets the phone into the loader, sends the kernel, starts it, and keeps the phone's log in
`logs/`. `XL_SECS=600` makes the run last 10 minutes.

With the Darwin system image in place (`userland/system.apfs`), send it once per loader session first:

```sh
DEVICE=enchilada ./xl ramdisk userland/system.apfs
```

## 6. What you should see

| When | What |
|---|---|
| at once | the phone restarts, and the computer prints the loader coming up |
| a few seconds | text on the phone's screen: the kernel starts |
| then | the touch screen works, and the buttons wake the phone |
| after `XL_SECS` | the run ends by itself, and the phone goes back to Android |

The screen stays black until Darwin's own screen comes up. The first minute of a run is text only.

## 7. Back to Android

```sh
./xl reboot
```

A long press of the power button (about 15 seconds) also works, if the phone is stuck in the loader.

## 8. What this build has, and what it has not

The GitHub build turns the GPU off (`FRAGMENTS=nogpu`), because the Adreno 630 driver includes GPU firmware as bytes that
only a phone has. To build with the GPU, put your own `drivers/gpu/hakios.a630.{gmu,sqe,zap}.inc` in place, or give the
workflow a ROM: **Run workflow** with **rom** ticked, and the URL of a OnePlus 6 ROM in the repository secret
`HAKIOS_ROM_URL`. The job takes the three files out of that ROM's `vendor.img` and builds with the GPU — if they are the
revision the driver checks for. A phone's own firmware is the safest source: `tools/a630-fw.py --vendor vendor.img --write`
does the same on your machine.

To boot the iOS interface you also need the Darwin user space (`userland/system.apfs`), which you make yourself from your
own IPSW ([Darwin in QEMU](qemu.md#darwin-in-qemu)), and the phone's own firmware.

## 9. When something goes wrong

| What you see | What to do |
|---|---|
| `xl` says it waits for the phone | run the same command again; check step 4 |
| the loader comes up, then nothing | `./xl log` shows the kernel's last words; the whole run is in `logs/` |
| the phone stays on a black screen for minutes | normal at the start of a run; `./xl screenshot` saves what the screen holds |
| the phone gets hot | short runs: `XL_SECS=120` |
| `make doctor` | lists what this computer and this phone are missing, and what to install |
