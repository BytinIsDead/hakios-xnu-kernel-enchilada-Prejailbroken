# Building from source

`prebuilt/` has what most people need. Build when you change something, and to check that the source is what was shipped.

## The kernel

Apple's XNU sources (the release Darwin userland 16.5 was built from) with this port laid over them:

```sh
make redwood_defconfig   # or any device's defconfig; without a .config every driver is built
make kernel              # xnu/apply.sh (once), xnu-deps/setup.sh (once), then the build
```

`make kernel` is `tools/make-kernel.sh`: it copies the drivers you edited into the tree (`xnu/sync-drivers.sh`), puts the
configuration's choice of drivers where XNU's build reads it (`tools/hakios-config.py kernel`), builds, and judges the result by
what failed rather than by the exit status (the last steps of XNU's own build always fail on this machine configuration, for kext
symbol sets this kernel does not have; any other failure is a failure). The kernel is **`hakios-kernel`** at the top of the
repository (XNU's build calls it `mach.development.bcm2837` in `xnu-src/.../BUILD/obj/DEVELOPMENT_ARM64_BCM2837/`; every tool
takes the copy named `hakios-kernel`, and `prebuilt/hakios-kernel` when there is none).

| Host | Toolchain |
|---|---|
| Linux | theos with its cctools and `iPhoneOS16.5.sdk`; `xnu-deps/setup.sh` lays it out |
| macOS | Xcode or the command-line tools; the SDK is fetched for you |

### Changing the kernel

The kernel's changes live in this repository in two forms: `xnu/hakios.patch` (Apple's files, changed) and `xnu/files/` (new
files), with the drivers by subsystem in `drivers/`. Work in the tree (`xnu-src/xnu-8796.121.2`), then save it:

```sh
xnu/export.sh                       # the tree -> xnu/hakios.patch, xnu/files/, drivers/
python3 tools/drivers-check.py      # drivers/map and drivers/*/conf agree
```

A driver you edit in `drivers/` goes into the tree by itself on the next `make kernel`.

## On GitHub's machines

Without the machine for it, GitHub's runners build the kernel: [`.github/workflows/build.yml`](../../.github/workflows/build.yml).
Actions tab → **build** → **Run workflow** (or push to the branch it names). It runs `make enchilada_defconfig FRAGMENTS=nogpu`,
`xnu/apply.sh`, both stages of `xnu-deps/setup.sh` and `make kernel` on an Ubuntu 24.04 runner, and the run keeps the
result as the artifact **hakios-kernel**: open the run, Actions' artifacts, download it. That is the same file `make
kernel` leaves at the top of the tree, so put it there and `xl` takes it.

Two boxes in **Run workflow** bring in what the repository does not carry: **ipsw** (`HAKIOS_IPSW_URL` repository
secret, for the loader's identity) and **rom** (`HAKIOS_ROM_URL` repository secret, or the OxygenOS 11.1.2.2 full
package when that secret is empty or fails, for the GPU's firmware). Unticked, nothing is downloaded. The **rom** box
does on the runner what `tools/a630-fw.py --rom ROM.zip --write` does on your machine, and a **rom** that gives no
firmware fails the run:
[OnePlus 6](oneplus6.md#8-why-this-kernel-has-no-gpu-and-how-to-add-it).

The loader is built there too, as the artifact **loader.efi**. Its `xnuloader/identity.h` comes from the device tree of
your own IPSW, and nothing of Apple's is downloaded, so without that header the job builds the placeholder loader (the
open kernel only). To get the loader that starts Darwin, either make the header on your machine with `make loader` once and put its
text in the repository secret `HAKIOS_IDENTITY_H`, or put the URL of an IPSW in the secret `HAKIOS_IPSW_URL` and run
the workflow with **ipsw** ticked: the job downloads that file with `curl` and takes the identity out of it. Nothing is
downloaded unless you ask for it, and nothing of the IPSW is committed or kept. Without **rom** ticked, the GPU is off
there too (`configs/nogpu.config`): the Adreno 630 driver includes the GPU's GMU, SQE and ZAP firmware as bytes
(`drivers/gpu/hakios.a630.*.inc`), which are not in the repository. The **rom** run takes the ZAP firmware from the
phone's ROM and the GMU and SQE firmware from linux-firmware ([OnePlus 6](oneplus6.md#8-why-this-kernel-has-no-gpu-and-how-to-add-it)).
The full port's notes are in [enchilada-ios16-build-and-boot.md](../porting/enchilada-ios16-build-and-boot.md).
Everything else of the phone's configuration is built. Another phone: change `DEVICE` at the top of the workflow to its
directory under `devices/`.

## The loader

```sh
make loader          # xnuloader/build.sh: clang and lld-link, an EFI application without EDK2
```

The header `xnuloader/identity.h`, the properties by which Darwin tells which iPhone it is, is not kept in the repository:
`xnuloader/mkidentity.sh` makes it at build time from the device tree in your own IPSW (`sysimage/unpack.sh` leaves it in `sysimage/`). `make loader-open` makes the placeholder
loader that boots the open kernel only.

## User space and the images

```sh
REST=1 userland/build.sh      # programs, libraries, the Metal plug-in, the APFS images
GL=1 REST=1 userland/build.sh # ... with Mesa, for gpu=1
```

`MODEM=1 SYSTEM=1` put the modem's firmware into the system image.

## The checks

What CI runs, and what to run before a pull request:

```sh
python3 tools/hakios-config-test.py     # configurations, drivers' choice
python3 tools/hakios-device-test.py     # SoC and device repositories
python3 tools/hakios-device.py check    # every device and SoC checked out holds together
python3 tools/drivers-check.py          # drivers/map, drivers/*/conf
python3 tools/boot-args.py --check      # the boot-argument catalogue is current
python3 tools/docs-gen.py --check       # the made documentation pages are current
python3 tools/docs-check.py             # every link of the documentation goes somewhere
python3 tools/provenance-check.py       # nothing in the tree that must not be
sh tools/metallib-test.sh               # the Metal plug-in's metallib reader, under sanitizers
tools/metal-plugin-test.sh              # (macOS) the Metal plug-in's objects on the Mac's own Metal
```

`python3 tools/docs-check.py` checks that every link of the documentation goes somewhere. The website (`hakios-web`) shows these
same pages; its `npm run docs` takes them from this repository.
