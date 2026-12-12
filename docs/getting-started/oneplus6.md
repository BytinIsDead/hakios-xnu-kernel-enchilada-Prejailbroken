# OnePlus 6, start to finish (short)

This starts **iOS on a OnePlus 6**: the lock screen, the home screen, and touch. It runs from the phone's memory; a
restart brings Android back. Long version: [On the phone](phone.md). The port's own notes:
[The port's build and boot notes](../porting/enchilada-ios16-build-and-boot.md).

HakiOS is Darwin's kernel (XNU) with drivers for this phone. The iOS part above it is yours: the project ships nothing
of Apple's, so you make that image yourself from your own IPSW (step 2). Nothing is installed on the phone, and the only
thing written is the loader's log, a few KB, to the phone's `logdump` partition.

## 1. What you need

- OnePlus 6 (`enchilada`), boot loader unlocked.
- The iOS 16.5 user space of an **iPhone X** (Darwin build `20F66`): an IPSW file you get yourself. Nothing of it is
  downloaded for you ([Darwin in QEMU](qemu.md#darwin-in-qemu) says how the project uses it).
- A computer with `adb` and `fastboot` ([platform-tools](https://developer.android.com/tools/releases/platform-tools)).
- This repository on that computer, and about 30 minutes.

## 2. Make the iOS system image

```sh
make unpack IPSW=your.ipsw     # the OS files of your own IPSW into sysimage/
make images                    # userland/system.apfs (and root.apfs): the iOS image, about 3 GB
```

`MODEM=1 SYSTEM=1 make images` puts the modem's firmware into the image as well.

## 3. Get the kernel and the loader

**From GitHub, the easy way.** Open the repository → **Actions** → **build** → the newest green run → **Artifacts**:
download **hakios-kernel** and **loader.efi**. Put `hakios-kernel` at the top of the repository (next to `Makefile`),
and `loader.efi` in `xnuloader/`.

**Or build them** on a Linux machine: `make enchilada_defconfig FRAGMENTS=nogpu && make kernel`, then
`make loader-open`. (Step 9 says why the GPU is off.)

## 4. Build the firmware that starts the loader

```sh
make u-boot-img                # hakios-u-boot.img
```

## 5. Plug the phone in

```sh
adb devices                    # your phone is listed, and says "device"
```

If the list is empty: unlock the phone, and accept "Allow USB debugging" on its screen.

## 6. Start iOS

```sh
DEVICE=enchilada ./xl ramdisk userland/system.apfs     # the iOS image into the phone's memory (about 80 s)
DEVICE=enchilada XL_FIRMWARE=u-boot XL_SECS=600 ./xl run
```

`xl run` gets the phone into the loader, sends the kernel, starts it, and keeps the log in `logs/`. `XL_SECS=600` makes
the run last 10 minutes.

## 7. What you should see

| When | What |
|---|---|
| at once | the phone restarts; the computer says the loader is up |
| a few seconds | text on the phone's screen: the kernel starts |
| in about 30 seconds to 3 minutes | the **iOS lock screen**, then the home screen |
| from then on | the touch screen works: swipe, open Settings, use Control Center |
| after `XL_SECS` | the run ends by itself, and the phone goes back to Android |

It is **slow**: this kernel has no GPU (step 9), so iOS draws with the processor. Touch input is quick; drawing is not.

## 8. Watch the phone on your computer

Like scrcpy: the phone's screen in a window on the computer, refreshed a few times a second. Run this in a second
terminal during a run:

```sh
./xl live                      # then open http://127.0.0.1:7777/
```

`./xl live --open` opens the page for you, `--fps 4` asks for more pictures a second, `--once f.png` saves one. It is a
viewer only: the phone's own touch screen is the input.

After a run, `./xl recording` makes a video of the screen if the run had `rec_secs=N` in `XL_CMDLINE`; `./xl screenshot`
saves one picture (`logs/screen.png`).

## 9. Why this kernel has no GPU, and how to add it

The Adreno 630 driver includes the GPU's firmware as bytes, and the driver pins one exact revision of it (a size and a
SHA-256). Those bytes are a phone vendor's along with the ROM they come from, so the GitHub build turns the GPU off
(`FRAGMENTS=nogpu`). Two ways to build with it:

- **Your own phone's firmware**, if you have it: `tools/a630-fw.py --vendor vendor.img --write` makes the three includes
  and says whether they are the revision the driver checks for.
- **A ROM's `vendor.img`** in the workflow: **Run workflow** with **rom** ticked and the URL of a OnePlus 6 ROM in the
  repository secret `HAKIOS_ROM_URL`. The job takes the three files out of it and builds with the GPU only if they match.

## 10. Back to Android

```sh
./xl reboot
```

A long press of the power button (about 15 seconds) also works.

## 11. When something goes wrong

| What you see | What to do |
|---|---|
| `xl` says it waits for the phone | run the same command again; check step 5 |
| no lock screen after 5 minutes | `./xl log` and the run's log in `logs/`; `./xl screenshot` saves what the screen has |
| the phone gets hot | shorter runs: `XL_SECS=120` |
| `make doctor` | lists what this computer and this phone are missing |
