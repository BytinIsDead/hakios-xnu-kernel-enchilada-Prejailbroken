# OnePlus 6, start to finish (short)

Yes: HakiOS boots **iOS** — the lock screen, the home screen, touch. HakiOS is Darwin's kernel (XNU) with drivers for the
OnePlus 6; iOS itself is the user space **you** supply, because nothing of Apple's ships here. Long version:
[On the phone](phone.md), [QEMU](qemu.md), and the port's own notes: [build and boot](../porting/enchilada-ios16-build-and-boot.md).

Two ways. **Track A** shows iOS running with the repo and your IPSW, on any Linux PC — no phone, nothing to flash.
**Track B** is the same thing on the phone, and it needs three pieces that only you can bring.

## Track A: see iOS boot, no phone

Needs: Linux x86-64, about 12 GB of disk, `qemu-system-aarch64`, `edk2-aarch64`, 7-Zip 23+, `lz4`, and your IPSW (an
iPhone X iOS 16.5 IPSW, Darwin build `20F66`).

```sh
make doctor                                 # what this machine is missing, and what to install
sysimage/unpack.sh your.ipsw                # your IPSW, unpacked: the iOS system files
REST=1 userland/build.sh                    # userland/system.apfs: the iOS image
make loader                                 # the boot loader, with the iPhone's identity from your IPSW
qemu/run-darwin.sh 1200 -display gtk > logs/qemu.log
```

The window is black for the first minute, shows the Apple logo at about one minute, and the home screen at about five.
`qemu/screendump.sh` saves the screen, `qemu/touch.py` sends a touch. This is the honest test of "does iOS boot": the
same kernel and the same image the phone uses.

## Track B: on the OnePlus 6

### 1. The kernel and the loader

They build themselves on GitHub: repository → **Actions** → **build** → newest green run → **Artifacts** →
**hakios-kernel** and **loader.efi**.

- `hakios-kernel` goes at the top of the repository (next to `Makefile`).
- `loader.efi` goes in `xnuloader/`.

**The loader from GitHub cannot start iOS**: it has no iPhone identity. Make one with your IPSW on a Linux machine
(`make loader`), or put the text of your `xnuloader/identity.h` in the repository secret `HAKIOS_IDENTITY_H`, or put
your IPSW's URL in `HAKIOS_IPSW_URL` and run the workflow with **ipsw** ticked.

### 2. The iOS image

```sh
make unpack IPSW=your.ipsw     # the files of your own IPSW into sysimage/
make images                    # userland/system.apfs (about 3 GB)
```

### 3. The firmware that starts the loader

This repository does not carry it (`uefi/` and `u-boot/` are the separate [hakios-uefi](https://github.com/oosexgang/hakios-uefi)
repository), so this step needs a Linux machine once:

```sh
tools/hakios-device.py sync                                   # brings uefi/ (and the device repositories) into place
adb pull /sys/firmware/fdt devices/enchilada/prebuilt/device-tree.dtb   # your phone's own device tree
make u-boot                                                   # needs an AArch64 GCC: aarch64-linux-gnu-gcc
make u-boot-img                                               # hakios-u-boot.img (needs the host tool mkbootimg)
```

### 4. Plug the phone in

```sh
adb devices                    # your phone is listed, and says "device"
```

Unlock the phone and accept "Allow USB debugging" if it asks.

### 5. Start iOS

```sh
DEVICE=enchilada ./xl ramdisk userland/system.apfs     # the iOS image into the phone's memory (about 80 s)
DEVICE=enchilada XL_FIRMWARE=u-boot XL_SECS=600 XL_FOLLOW=2 \
  XL_CMDLINE=" bootcpu=7 cpus=4 debug=0x8 loader_silence_after=120 -enable_kprintf_spam systrace=0 buttons=1 buttons_steps=5 enchilada_touch=1 enchilada_touch_steps=4" \
  ./xl run
```

That command line is the port's known-good one ([the device's README](../../devices/enchilada/README.md)): `bootcpu=7 cpus=4`
run it on the big cores, and `enchilada_touch=1` turns the touch driver on. **Without those arguments there is no touch.**
`XL_SECS=600` makes the run last 10 minutes.

### 6. What you should see

| When | What |
|---|---|
| at once | the phone restarts; the computer prints that the loader is up |
| a few seconds | text on the phone's screen: the kernel starts |
| then | the iOS lock screen, then the home screen, and the touch screen works |
| after `XL_SECS` | the run ends by itself, and the phone goes back to Android |

The port's own notes record that boot with its kernel (GPU stages on). The kernel GitHub builds has the GPU off (step 8)
and is new: if the screen never leaves the text, run the kernel you built with the A630 firmware and say so in an issue.

### 7. Watch the phone on your computer

Like scrcpy: the phone's screen in a browser, refreshed a few times a second. In a second terminal during a run:

```sh
./xl live                      # then open http://127.0.0.1:7777/  (--open opens it for you)
```

It is a viewer: the phone's own touch screen is the input (the loader has no way in for touch). `./xl screenshot` saves one
picture; `./xl recording` makes a video of a run that had `rec_secs=N` in `XL_CMDLINE`.

### 8. Why this kernel has no GPU, and how to add it

The Adreno 630 driver includes the GPU's firmware as bytes, and pins one exact revision of it (a size and a SHA-256).
Those bytes are the phone vendor's, so nothing of them is in the tree and the GitHub build turns the GPU off
(`FRAGMENTS=nogpu`). A ROM of the phone has them, and the tool takes the vendor image out of the ROM first (a zip's
`vendor.img`, or the `vendor` partition of its `payload.bin`), with python3 only:

```sh
tools/a630-fw.py --rom OnePlus6Oxygen_*.zip --write     # the ROM itself, in one step
tools/payload-dump.py -p vendor -o out/ ROM.zip         # or the image on its own: out/vendor.img
tools/a630-fw.py --vendor out/vendor.img --write
```

It prints each file's size and SHA-256, and says whether that is the revision the driver checks for. In GitHub:
**Run workflow** with **rom** ticked and the ROM's URL in the repository secret `HAKIOS_ROM_URL`. The run does the same
thing, and its log says which part failed when the GPU stays out.

### 9. Back to Android

```sh
./xl reboot
```

A long press of the power button (about 15 seconds) also works.

### 10. When something goes wrong

| What you see | What to do |
|---|---|
| `xl` waits for the phone | run the command again; check step 4 |
| `make u-boot` stops on a compiler | no AArch64 GCC: `sudo apt install gcc-aarch64-linux-gnu` |
| no lock screen after 5 minutes | `./xl log`, the run's log in `logs/`, and `./xl screenshot` for what the screen holds |
| the phone gets hot | shorter runs: `XL_SECS=120` |
| `make doctor` | lists what this computer and this phone are missing |
