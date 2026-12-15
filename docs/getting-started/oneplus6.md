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

The Adreno 630 driver includes the GPU's firmware as bytes, and pins the sizes and SHA-256s of the files it was
written against. The bytes are not in the repository, so the GitHub build turns the GPU off (`FRAGMENTS=nogpu`)
unless a run asks for them. The firmware has two sources:

- `a630_gmu.bin` and `a630_sqe.fw`: open firmware in linux-firmware. `tools/a630-fw.py` downloads both from
  kernel.org (or takes them from a local linux-firmware checkout with `--lf DIR`). The driver pins the SQE file's
  size (34,188 bytes) and SHA-256 (`1c21b527…a90c`); for the GMU it checks the size (32,768 bytes).
- `a630_zap.mbn` and `a630_zap.mdt`: the phone's signed ZAP shader firmware. These come from the vendor partition of
  a full OnePlus 6 ROM: `/firmware/a630_zap.elf` and `/firmware/a630_zap.mdt` (some ROMs have `a630_zap.mdt` with
  `a630_zap.b00/.b01/.b02`; the tool builds the same ELF from those). The ROM's own `a630_gmu.bin` and
  `a630_sqe.fw` are not used.

Use OnePlus's full system package, OxygenOS 11.1.2.2 for the OnePlus 6: about 2.0 GB (2,107,631,950 bytes), MD5
`ddd0d5f6a4a25d44e1ba958a16a13298`,
[OnePlus6Oxygen_22.J.62_OTA_0620_all_2111252336_14afec75dd6fa.zip](https://otafsg1.h2os.com/patch/amazone2/GLO/OnePlus6Oxygen/OnePlus6Oxygen_22.J.62_GLO_0620_2111252336/OnePlus6Oxygen_22.J.62_OTA_0620_all_2111252336_14afec75dd6fa.zip).
Its name has `OTA` in it, but it is the whole ROM: the name has `_all_`, and its `payload.bin` holds every partition as
a whole image. Do **not** use the incremental update (about 380 MB, `_patch_` in its name): it holds only the changes
from OxygenOS 11.1.1.1 and gives no image by itself.

```sh
curl -fL -C - -o OnePlus6Oxygen_22.J.62_OTA_0620_all_2111252336_14afec75dd6fa.zip \
  https://otafsg1.h2os.com/patch/amazone2/GLO/OnePlus6Oxygen/OnePlus6Oxygen_22.J.62_GLO_0620_2111252336/OnePlus6Oxygen_22.J.62_OTA_0620_all_2111252336_14afec75dd6fa.zip
tools/a630-fw.py --rom OnePlus6Oxygen_22.J.62_OTA_0620_all_2111252336_14afec75dd6fa.zip --write   # the ROM itself, in one step
tools/payload-dump.py -p vendor -o out/ OnePlus6Oxygen_22.J.62_OTA_0620_all_2111252336_14afec75dd6fa.zip   # or out/vendor.img on its own
tools/a630-fw.py --vendor out/vendor.img --write
```

It prints each file's size, SHA-256 and where it came from, and says whether it matches the driver's pins. For this ROM
the ZAP is `a630_zap.elf`, 14,256 bytes, SHA-256 `e08cc351…f057` (with its 6,684-byte `a630_zap.mdt`). The original
port pinned another OxygenOS build's ZAP (`978095…`); the pin is now OxygenOS 11.1.2.2's official ZAP (`e08cc351…f057`),
which has the same ELF layout and load segment. This revision has not been run on a phone here: if a GPU stage fails,
say so in an issue with the kernel log. The tool writes `drivers/gpu/hakios.a630.{gmu,sqe,zap}.inc` only when every pin
matches; `--force` writes another revision, which the driver refuses at run time. For a machine without network access,
`--lf linux-firmware/` reads the two open files from a local linux-firmware checkout instead of kernel.org.

With `--dir DIR` the tool takes the ZAP files from DIR and a matching `a630_gmu.bin` or `a630_sqe.fw` there if present
(so a full local folder works without network); a ROM or vendor image always uses linux-firmware's GMU and SQE.

In GitHub: **Run workflow** with **rom** ticked. The run downloads the full package with `curl` (about 2 GB): it uses
the URL in the repository secret `HAKIOS_ROM_URL` if that is set, and OxygenOS 11.1.2.2's URL above if the secret is
empty or fails. The tool fetches the two small linux-firmware files and reads the ZAP files from the ROM. Its log says
which part failed when the GPU stays out.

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
| the tool says the ROM is an incremental (delta) OTA | that is the update for a phone on 11.1.1.1, not the whole ROM: use the 2.0 GB full system package of step 8 (`_all_` in its name) |
| the tool says `another revision` | the ZAP files are not the OxygenOS 11.1.2.2 ones: use the full system package of step 8; the tool prints the file's SHA-256 for comparison |
| the tool cannot fetch linux-firmware | it needs `qcom/a630_gmu.bin` and `qcom/a630_sqe.fw` from kernel.org: use `--lf DIR` with a local linux-firmware checkout |
| `make doctor` | lists what this computer and this phone are missing |
